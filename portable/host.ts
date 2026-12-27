import { cipher } from "./ciphers";
import { imageLimit, mask, stackBytes, stackTop, translate, usesWorkspace, workspaceAt, workspaceBytes } from "./translate";

export type Mode = "run" | "check" | "explain" | "library" | "doc";
export type Result = {
	stdout: string;
	stderr: string;
	exitCode: number;
	reason: string;
	elapsed: number;
};
export type ReadInput = (buffer: Uint8Array) => number;

const encoder = new TextEncoder();
const decoder = new TextDecoder();
const page = 65536;
const ceiling = 256 * 1024 * 1024;
// The longest source and what a program may print when nobody takes it at once
export const sourceLimit = 256 * 1024;
const outputLimit = 64 * 1024;
const round = (n: number) => Math.ceil(n / 4096) * 4096;

// Emulate anonymous pages with ranges inside one Wasm linear memory. The
// Duoryn allocator can release subranges, including the middle of a mapping.
class Pages {
	memory: WebAssembly.Memory;
	free: { start: number; end: number }[];
	constructor(private heap: number) {
		this.memory = new WebAssembly.Memory({
			initial: stackTop / page + 1,
			maximum: ceiling / page,
		});
		this.free = [{ start: heap, end: ceiling }];
	}
	reach(end: number) {
		const used = this.memory.buffer.byteLength;
		if (end > used) this.memory.grow(Math.ceil((end - used) / page));
	}
	map(bytes: number) {
		const size = round(bytes);
		if (size <= 0 || size > ceiling) return -1;
		const i = this.free.findIndex(({ start, end }) => end - start >= size);
		if (i < 0) return -1;
		const range = this.free[i]!;
		const at = range.start,
			end = at + size;
		const used = this.memory.buffer.byteLength;
		this.reach(end);
		if (at < used)
			new Uint8Array(this.memory.buffer).fill(0, at, Math.min(end, used));
		range.start = end;
		if (range.start === range.end) this.free.splice(i, 1);
		return at;
	}
	unmap(start: number, bytes: number) {
		const end = start + round(bytes);
		if (
			start < this.heap ||
			start % 4096 ||
			end <= start ||
			end > this.memory.buffer.byteLength
		)
			return -1;
		let i = 0;
		while (this.free[i] && this.free[i]!.start < start) i++;
		const left = this.free[i - 1],
			right = this.free[i];
		if ((left && left.end > start) || (right && right.start < end)) return -1;
		const joinLeft = left?.end === start,
			joinRight = right?.start === end;
		this.free.splice(
			joinLeft ? i - 1 : i,
			Number(joinLeft) + Number(joinRight),
			{
				start: joinLeft ? left.start : start,
				end: joinRight ? right.end : end,
			},
		);
		return 0;
	}
	resize(at: number, before: number, after: number) {
		if (
			at < this.heap ||
			before <= 0 ||
			after <= before ||
			at + before > this.memory.buffer.byteLength
		)
			return -1;
		const next = this.map(after);
		if (next < 0) return -1;
		new Uint8Array(this.memory.buffer).copyWithin(next, at, at + before);
		return this.unmap(at, before) === 0 ? next : -1;
	}
}

// What a program asks the system for that only Linux can do.
function missing(op: number) {
	let what = "This operation";
	if ([2, 5, 8, 17, 18, 72, 73, 74, 75, 76, 77, 80, 82, 83, 84, 87, 217, 257].includes(op)) what = "Work with files";
	if ((op > 40 && op < 56) || [232, 233, 281, 288, 291].includes(op)) what = "A network connection";
	if ([9, 56, 57, 59, 61, 62, 204, 293].includes(op)) what = "Work with other processes";
	if (op === 36 || op === 38) what = "timeLimit";
	if (op === 7) what = "inputWaiting";
	return Error(what + " needs Duoryn for Linux x86-64. A portable program can use the console, arguments, input, memory, the clock and random numbers.");
}

// Wait without giving the thread back, because the program cannot stop in between.
function pause(milliseconds: number) {
	if (typeof SharedArrayBuffer === "function") {
		try {
			Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, milliseconds);
			return;
		} catch {
			// The main thread of a browser refuses to wait.
		}
	}
	const end = performance.now() + milliseconds;
	while (performance.now() < end);
}

// A folder has no bytes.
type File = { bytes: Uint8Array | null; pos: number };
type SourceFiles = Record<string, string>;
// Finds a file that the compiler asks for by its path, null for a folder. It
// runs in the folder cwd, where relative paths start.
export type Reader = { cwd: string; read: (path: string) => Uint8Array | null | undefined };
class Exit {
	constructor(readonly code: number) {}
}

// The compiler can only see the supplied source files. A separate
// instance for the application has no file handles beyond stdin/out/err.
function launch(...how: Parameters<typeof prepare>) {
	return prepare(...how).run();
}

// An instance can run its program again with other input. After a failure it is
// of no use any more, because nobody has released what the program had.
export function prepare(
	module: WebAssembly.Module,
	argv: string[],
	input: string | ReadInput,
	files?: Reader,
	workspace = false,
	write?: (fd: number, chunk: Uint8Array) => void,
) {
	const pages = new Pages(workspace ? (workspaceAt & mask) + workspaceBytes : stackTop + page);
	const bytes = () => new Uint8Array(pages.memory.buffer);
	const stack = new DataView(pages.memory.buffer, stackTop);
	stack.setBigUint64(0, BigInt(argv.length), true);
	let arg = 8 * (argv.length + 4);
	for (const [i, s] of argv.entries()) {
		const buf = encoder.encode(s);
		if (arg + buf.length + 1 > page || buf.includes(0))
			throw Error("The arguments of a portable program may have 64 KiB, without zero bytes.");
		stack.setBigUint64(8 + i * 8, BigInt(stackTop + arg), true);
		bytes().set(buf, stackTop + arg);
		arg += buf.length + 1;
	}
	const handles = new Map<number, File>([
		[
			0,
			{ bytes: encoder.encode(typeof input === "string" ? input : ""), pos: 0 },
		],
	]);
	let fd = 4;
	const stdout = new Uint8Array(outputLimit),
		stderr = new Uint8Array(outputLimit);
	let out = 0,
		err = 0;
	let image = new Uint8Array(0);
	const readName = (at: number) => {
		const buf = bytes().subarray(at & mask, (at & mask) + 4096);
		const end = buf.indexOf(0);
		return end === -1 ? "" : decoder.decode(buf.subarray(0, end));
	};
	function syscall(op: number, a: number, b: number, c: number, d: number) {
		if (op === 60) throw new Exit(a);
		if (op > 0x10000) return cipher(op - 0x10000, new DataView(pages.memory.buffer), a, mask);
		if (op === 97 && a === 3) {
			const limit = new DataView(pages.memory.buffer, b & mask);
			limit.setBigUint64(0, BigInt(stackBytes), true);
			limit.setBigUint64(8, BigInt(stackBytes), true);
			return 0;
		}
		if (op === 228 && a < 2) {
			const milliseconds = a ? performance.now() : performance.timeOrigin + performance.now();
			const time = new DataView(pages.memory.buffer, b & mask);
			time.setBigInt64(0, BigInt(Math.floor(milliseconds / 1000)), true);
			time.setBigInt64(8, BigInt(Math.floor((milliseconds % 1000) * 1e6)), true);
			return 0;
		}
		if (op === 318 && b >= 0 && b <= 65536) {
			// The source of random numbers does not write to WebAssembly memory everywhere.
			bytes().set(crypto.getRandomValues(new Uint8Array(b)), a & mask);
			return b;
		}
		// At its start a program asks which of the three standard streams are closed.
		if (op === 7 && b === 3 && c === 0) return 0;
		if (op === 7 && b === 1 && typeof input === "string") {
			// All of the input is there, so the next read returns at once.
			const asked = new DataView(pages.memory.buffer, a & mask);
			if (asked.getInt32(0, true) === 0) {
				asked.setInt16(6, 1, true);
				return 1;
			}
		}
		// No signal ever comes here.
		if (op === 13 || op === 14) return 0;
		if (op === 35) {
			const time = new DataView(pages.memory.buffer, a & mask);
			pause(Number(time.getBigInt64(0, true)) * 1000 + Number(time.getBigInt64(8, true)) / 1e6);
			return 0;
		}
		if (files && op === 5) {
			// All that the compiler wants to know is whether this is a folder.
			if (handles.get(a)?.bytes !== null) return -1;
			new DataView(pages.memory.buffer, b & mask).setBigUint64(24, 0x4000n, true);
			return 0;
		}
		// The workspace has its fixed place. There is no room for the large one.
		if (op === 9 && a === workspaceAt) {
			if (b > workspaceBytes) return -12;
			pages.reach((a & mask) + b);
			return a;
		}
		// The global words, whose place is always there
		if (op === 9 && a === 0x10000000) return a;
		// Private memory, also when Linux is asked to provide the pages at once.
		if (op === 9 && a === 0 && c === 3 && (d & 0x7fff) === 34) return pages.map(b);
		if (op === 11) return pages.unmap(a, b);
		if (op === 25) return pages.resize(a, b, c);
		if (op === 28) return 0;
		if (op === 0) {
			const file = handles.get(a);
			if (!file || c < 0) return -1;
			if (!file.bytes) return -21; // It is a folder.
			if (a === 0 && typeof input === "function") {
				return input(bytes().subarray(b & mask, (b & mask) + c));
			}
			const n = Math.min(c, file.bytes.length - file.pos);
			bytes().set(file.bytes.subarray(file.pos, file.pos + n), b & mask);
			file.pos += n;
			return n;
		}
		if (op === 1) {
			if (
				c < 0 ||
				c > ceiling ||
				(b & mask) + c > pages.memory.buffer.byteLength
			)
				return -1;
			const chunk = bytes().subarray(b & mask, (b & mask) + c);
			if (a === 3 && files && image.length === 0 && c <= imageLimit) {
				image = new Uint8Array(chunk);
				return c;
			}
			if (a !== 1 && a !== 2) return -1;
			if (write) {
				write(a, chunk);
				return c;
			}
			if (out + err + c > outputLimit) throw Error("Output exceeded 64 KiB.");
			if (a === 1) {
				stdout.set(chunk, out);
				out += c;
			} else {
				stderr.set(chunk, err);
				err += c;
			}
			return c;
		}
		if (!files) throw missing(op);
		if (op === 2) {
			const name = readName(a);
			if (b === 193 && name === "program") return 3;
			const found = b === 2048 ? files.read(name) : undefined;
			if (found === undefined) return -2;
			handles.set(fd, { bytes: found, pos: 0 });
			return fd++;
		}
		if (op === 4) {
			const found = files.read(readName(a));
			if (found === undefined) return -2;
			const about = new DataView(pages.memory.buffer, b & mask, 144);
			for (let i = 0; i < 144; i += 8) about.setBigUint64(i, 0n, true);
			about.setUint32(24, found ? 0x8000 : 0x4000, true);
			about.setBigUint64(48, BigInt(found?.length ?? 0), true);
			return 0;
		}
		if (op === 3) {
			handles.delete(a);
			return 0;
		}
		if (op === 8) {
			const f = handles.get(a);
			if (!f || b !== 0 || (c !== 0 && c !== 2)) return -1;
			return (f.pos = c === 2 ? (f.bytes?.length ?? 0) : 0);
		}
		if (op === 79) {
			const path = encoder.encode(files.cwd + "\0");
			if (path.length > b) return -34;
			bytes().set(path, a & mask);
			return path.length;
		}
		if (op === 89) {
			const name = encoder.encode("/duoryn");
			bytes().set(name, b & mask);
			return name.length;
		}
		if (op === 91 && a === 3) return 0;
		if (op === 95) return 18;
		throw Error("The portable compiler does not know the operation " + op + " of the system.");
	}
	const instance = new WebAssembly.Instance(module, {
		env: {
			memory: pages.memory,
			sys: (op: bigint, a: bigint, b: bigint, c: bigint, d: bigint) =>
				BigInt(syscall(Number(op), Number(a), Number(b), Number(c), Number(d))),
		},
	});
	const main = instance.exports.main as (top: bigint, frame: bigint) => bigint;
	const again = (text: string) => {
		handles.set(0, { bytes: encoder.encode(text), pos: 0 });
		out = err = 0;
		return run();
	};
	return { run, again, size: () => pages.memory.buffer.byteLength };

	function run() {
		let exitCode = 0;
		try {
			main(BigInt(stackTop), 0n);
		} catch (error) {
			if (error instanceof Exit) exitCode = error.code;
			else {
				const message =
					error instanceof Error ? error.message : "Execution failed.";
				return {
					stdout: decoder.decode(stdout.subarray(0, out)),
					stderr: decoder.decode(stderr.subarray(0, err)) + message + "\n",
					exitCode: 1,
					image,
				};
			}
		}
		return {
			stdout: decoder.decode(stdout.subarray(0, out)),
			stderr: decoder.decode(stderr.subarray(0, err)),
			exitCode,
			image,
		};
	}
}

export type Request = { source: string; input: string; mode: Mode };
// The native and browser builds should produce identical images. Keep the
// compiler stage separate so the test suite can verify this before translation.
export function compile(
	compiler: WebAssembly.Module,
	lib: SourceFiles | Reader,
	source: string,
	mode: Mode,
	name = "main.duo",
	options: string[] = [],
) {
	const others = typeof lib.read === "function"
		? (lib as Reader)
		: { cwd: "/", read: (path: string) => (Object.hasOwn(lib, path) ? encoder.encode((lib as SourceFiles)[path]!) : undefined) };
	const argv =
		mode === "run"
			? ["build", name, "-o", "program"]
			: mode === "library"
				? ["build", name, "--library", "-o", "program"]
			: mode === "doc"
				? ["doc", name, "--json"]
			: mode === "explain"
				? ["explain", name, "--memory"]
				: ["check", name, ...options];
	return launch(
		compiler,
		["duoryn", ...argv],
		"",
		{ cwd: others.cwd, read: (path) => (path === name ? encoder.encode(source) : others.read(path)) },
		true,
	);
}

export function program(image: Uint8Array) {
	return {
		wasm: translate(image),
		workspace: usesWorkspace(new DataView(image.buffer, image.byteOffset, image.byteLength)),
	};
}

export function runWasm(
	wasm: Uint8Array<ArrayBuffer>,
	workspace: boolean,
	input: string | ReadInput,
	args: string[] = [],
	write?: (fd: number, chunk: Uint8Array) => void,
) {
	return launch(
		new WebAssembly.Module(wasm),
		["main", ...args],
		input,
		undefined,
		workspace,
		write,
	);
}

export function execute(
	compiler: WebAssembly.Module,
	lib: SourceFiles,
	request: Request,
): Result {
	const start = performance.now();
	const { source, input, mode } = request;
	if (input.length > 8192 || encoder.encode(input).length > 8192)
		throw Error("Input exceeds 8 KiB.");
	if (encoder.encode(source).length > sourceLimit) throw Error("Source exceeds 256 KiB.");
	let result = compile(compiler, lib, source, mode);
	if (mode === "run" && !result.exitCode) {
		const { workspace, wasm } = program(result.image);
		result = runWasm(wasm, workspace, input);
	}
	const { stdout, stderr, exitCode } = result;
	return {
		stdout,
		stderr,
		exitCode,
		reason: "",
		elapsed: Math.round(performance.now() - start),
	};
}
