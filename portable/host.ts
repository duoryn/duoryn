import { Files, type Site, wait as pause } from "./files";
import { Shared, isShared } from "./shared";
import { argumentBytes, globalsAt, stackBytes, workspaceAt } from "./layout";

export type Mode = "run" | "check" | "explain" | "library" | "doc";
export type ReadInput = (buffer: Uint8Array) => number;

const encoder = new TextEncoder();
const decoder = new TextDecoder();
const page = 65536;
// What a program may print when nobody takes it at once
const outputLimit = 64 * 1024;
const round = (n: number) => Math.ceil(n / 4096) * 4096;

// Emulate anonymous pages with ranges inside one Wasm linear memory. The
// Duoryn allocator can release subranges, including the middle of a mapping.
class Pages {
	readonly memory: WebAssembly.Memory;
	readonly top: number;
	private readonly mask: number;
	private free: { start: number; end: number }[];
	// The module knows how much memory it may have, and growing beyond that fails.
	constructor({ memory, top, mask }: WebAssembly.Exports) {
		this.memory = memory as WebAssembly.Memory;
		this.top = (top as WebAssembly.Global).value;
		this.mask = (mask as WebAssembly.Global).value;
		this.free = [{ start: this.memory.buffer.byteLength, end: 65536 * page }];
	}
	// The place in linear memory of an address that is not one of shared memory
	low(at: number) {
		return (at & this.mask) >>> 0;
	}
	// Whether the memory comes to here now
	reach(end: number) {
		const used = this.memory.buffer.byteLength;
		try {
			if (end > used) this.memory.grow(Math.ceil((end - used) / page));
			return true;
		} catch {
			return false;
		}
	}
	// Take a fixed place, which nobody has so far.
	claim(address: number, bytes: number) {
		const start = this.low(address), end = start + round(bytes);
		if (!this.reach(end)) return false;
		this.free = this.free.flatMap((r) => [{ start: r.start, end: Math.min(r.end, start) }, { start: Math.max(r.start, end), end: r.end }].filter((p) => p.start < p.end));
		return true;
	}
	map(bytes: number) {
		const size = round(bytes);
		if (size <= 0) return -1;
		const i = this.free.findIndex(({ start, end }) => end - start >= size);
		if (i < 0) return -1;
		const range = this.free[i]!;
		const at = range.start,
			end = at + size;
		const used = this.memory.buffer.byteLength;
		if (!this.reach(end)) return -1;
		if (at < used)
			new Uint8Array(this.memory.buffer).fill(0, at, Math.min(end, used));
		range.start = end;
		if (range.start === range.end) this.free.splice(i, 1);
		return at;
	}
	unmap(start: number, bytes: number) {
		const end = start + round(bytes);
		if (
			start < this.top ||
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
			at < this.top ||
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

// Without these calls a program could not go on in a sensible way, so it ends. For a connection or
// another process it gets an error instead, see absent.
function missing(op: number) {
	const names: Record<number, string> = { 2: "Work with files", 7: "inputWaiting", 36: "timeLimit", 38: "timeLimit" };
	return Error((names[op] ?? "The system call " + op) + " is missing here. It needs Duoryn for Linux, or for files Node.js, Bun, Deno or browserFiles in a browser.");
}
// Sockets, processes, the limits and properties of this one, and links
const absent = new Set([22, 40, 41, 53, 56, 57, 59, 80, 86, 88, 89, 97, 98, 110, 112, 157, 160, 203, 204, 257, 263, 271, 283, 284, 289, 290, 291, 293, 302, 316, 319, 322, 424, 434, 435, 436, 444]);

// The calls that name an open file by its number
const ofNumber = new Set([0, 1, 3, 5, 8, 17, 18, 72, 73, 74, 75, 77, 91, 93, 217, 285]);
// A folder has no bytes.
type File = { bytes: Uint8Array | null; pos: number };
export type SourceFiles = Record<string, string>;
// Finds a file that the compiler asks for by its path, null for a folder. It
// runs in the folder cwd, where relative paths start.
export type Reader = { cwd: string; read: (path: string) => Uint8Array | null | undefined };
export class Exit {
	constructor(readonly code: number) {}
}

// The compiler can only see the supplied source files. A separate
// instance for the application has no file handles beyond stdin/out/err.
function launch(...how: Parameters<typeof prepare>) {
	const program = prepare(...how), result = program.run();
	try {
		program.end();
	} catch (error) {
		if (!result.exitCode) return { ...result, stderr: result.stderr + "the last changes of a file in shared memory are lost: " + (error as Error).message + "\n", exitCode: 1 };
	}
	return result;
}

// After a failure an instance is of no use any more, because nobody has released what the
// program had.
export function prepare(
	module: WebAssembly.Module,
	argv: string[],
	input: string | ReadInput,
	files?: Reader,
	write?: (fd: number, chunk: Uint8Array) => void,
	site?: Site,
) {
	const instance = new WebAssembly.Instance(module, {
		env: {
			sys: (op: bigint, a: bigint, b: bigint, c: bigint, d: bigint, e: bigint, from: bigint) =>
				op >= 0x20000n
					? shared.call(Number(op), Number(a), b, Number(c), Number(d))
					: BigInt(syscall(Number(op), Number(a), Number(b), Number(c), Number(d), Number(e), Number(from))),
		},
	});
	const pages = new Pages(instance.exports), low = (at: number) => pages.low(at), stackTop = pages.top;
	const shared = new Shared(pages);
	const disk = site && new Files(site, shared, pages);
	const bytes = () => new Uint8Array(pages.memory.buffer);
	const stack = new DataView(pages.memory.buffer, stackTop);
	stack.setBigUint64(0, BigInt(argv.length), true);
	// The arguments, a zero, the environment, and zeros for what else Linux would tell
	const given = argv.concat("", Object.entries(site?.environment ?? {}).map(([name, value]) => name + "=" + value));
	let arg = 8 * (given.length + 4);
	for (const [i, s] of given.entries()) {
		if (i === argv.length) continue;
		const buf = encoder.encode(s);
		if (arg + buf.length + 1 > argumentBytes || buf.includes(0))
			throw Error("The arguments and the environment of a portable program may have 256 KiB, without zero bytes.");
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
		const buf = bytes().subarray(low(at), low(at) + 4096);
		const end = buf.indexOf(0);
		return end === -1 ? "" : decoder.decode(buf.subarray(0, end));
	};
	// Nobody else can change the number or wake the program, so it waits for its whole time.
	function wait(a: number, how: number, value: number, until: number) {
		if (how !== 9) return 0;
		const [part] = isShared(a) ? shared.parts(a, 4, false) : [bytes().subarray(low(a), low(a) + 4)];
		if (new DataView(part!.buffer, part!.byteOffset).getUint32(0, true) !== value) return -11;
		const time = new DataView(pages.memory.buffer, low(until));
		pause(Number(time.getBigInt64(0, true)) * 1000 + Number(time.getBigInt64(8, true)) / 1e6 - performance.now());
		return -110;
	}
	function syscall(op: number, a: number, b: number, c: number, d: number, e: number, from: number): number {
		if (op === 60) throw new Exit(a);
		if (op === 97 && a === 3) {
			const limit = new DataView(pages.memory.buffer, low(b));
			limit.setBigUint64(0, BigInt(stackBytes), true);
			limit.setBigUint64(8, BigInt(stackBytes), true);
			return 0;
		}
		if (op === 228 && a < 2) {
			const milliseconds = a ? performance.now() : performance.timeOrigin + performance.now();
			const time = new DataView(pages.memory.buffer, low(b));
			time.setBigInt64(0, BigInt(Math.floor(milliseconds / 1000)), true);
			time.setBigInt64(8, BigInt(Math.floor((milliseconds % 1000) * 1e6)), true);
			return 0;
		}
		if (op === 318 && b >= 0) {
			// The source of random numbers gives 64 KiB at once, and not into WebAssembly memory everywhere.
			for (let at = 0; at < b; at += 65536) bytes().set(crypto.getRandomValues(new Uint8Array(Math.min(65536, b - at))), low(a) + at);
			return b;
		}
		// At its start a program asks which of the three standard streams are closed.
		if (op === 7 && b === 3 && c === 0) return 0;
		// A file always has its next bytes, or its end.
		if (disk && op === 7 && b === 1 && new DataView(pages.memory.buffer, low(a)).getInt32(0, true) > 2) {
			new DataView(pages.memory.buffer, low(a)).setInt16(6, 1, true);
			return 1;
		}
		if (op === 7 && b === 1 && typeof input === "string") {
			// All of the input is there, so the next read returns at once.
			const asked = new DataView(pages.memory.buffer, low(a));
			if (asked.getInt32(0, true) === 0) {
				asked.setInt16(6, 1, true);
				return 1;
			}
		}
		// No signal ever comes here.
		if (op === 13 || op === 14) return 0;
		if (op === 35) {
			const time = new DataView(pages.memory.buffer, low(a));
			pause(Number(time.getBigInt64(0, true)) * 1000 + Number(time.getBigInt64(8, true)) / 1e6);
			return 0;
		}
		if (files && op === 5) {
			// All that the compiler wants to know is whether this is a folder.
			if (handles.get(a)?.bytes !== null) return -1;
			new DataView(pages.memory.buffer, low(b)).setBigUint64(24, 0x4000n, true);
			return 0;
		}
		// The cells of the workspace and the global words have fixed places.
		if (op === 9 && (a === workspaceAt || a === globalsAt)) return pages.claim(a, b) ? a : -12;
		// Shared memory takes nothing before somebody writes to it, and nobody else has it.
		if (isShared(a) && op === 9) {
			shared.begin();
			if (d & 32) return disk ? disk.unmap(a, b) : a;
			return disk ? disk.map(e, from, a, b) : -19;
		}
		if (disk && op === 9 && a === 0 && d === 2) {
			const at = pages.map(b), code = at < 0 ? -12 : disk.copy(e, from, at, b);
			if (code < 0 && at > 0) pages.unmap(at, b);
			return code < 0 ? code : at;
		}
		// The three standard streams are no files of the disk.
		if (disk && (a > 2 || !ofNumber.has(op))) {
			const answer = disk.call(op, a, b, c, d, e);
			if (answer !== undefined) return answer;
		}
		if (isShared(a) && op === 10) return 0;
		if (isShared(a) && op === 28) {
			if (c === 9) shared.drop(a, b);
			return 0;
		}
		if (op === 202) return wait(a, b, c, d);
		// Memory of its own, also when Linux is asked to provide the pages at once or to share them
		// with processes that this one starts, because there are none.
		if (op === 9 && a === 0 && c === 3 && ((d & 0x7fff) === 34 || d === 33)) return pages.map(b);
		if (op === 11) return pages.unmap(a, b);
		if (op === 25) return pages.resize(a, b, c);
		if (op === 28) return 0;
		if (op === 0) {
			const file = handles.get(a);
			if (!file || c < 0) return -1;
			if (!file.bytes) return -21; // It is a folder.
			if (a === 0 && typeof input === "function") {
				return input(bytes().subarray(low(b), low(b) + c));
			}
			const n = Math.min(c, file.bytes.length - file.pos);
			bytes().set(file.bytes.subarray(file.pos, file.pos + n), low(b));
			file.pos += n;
			return n;
		}
		if (op === 1) {
			if (
				c < 0 ||
				low(b) + c > pages.memory.buffer.byteLength
			)
				return -1;
			const chunk = bytes().subarray(low(b), low(b) + c);
			if (a === 3 && files && image.length === 0) {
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
		if (!files && absent.has(op)) return -38;
		if (op === 39) return 1;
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
			const about = new DataView(pages.memory.buffer, low(b), 144);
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
			bytes().set(path, low(a));
			return path.length;
		}
		if (op === 89) {
			const name = encoder.encode("/duoryn");
			bytes().set(name, low(b));
			return name.length;
		}
		if (op === 91 && a === 3) return 0;
		if (op === 95) return 18;
		throw Error("The portable compiler does not know the operation " + op + " of the system.");
	}
	const main = instance.exports.main as (top: bigint, frame: bigint) => bigint;
	const own = instance.exports.again as (top: bigint, frame: bigint) => bigint;
	let started = false;
	// Run main with this input. The variables, the cells and the open files stay from one time to
	// the next, until something goes wrong.
	const again = (text: string) => {
		handles.set(0, { bytes: encoder.encode(text), pos: 0 });
		out = err = 0;
		const start = started ? own : main;
		started = true;
		return run(start);
	};
	// Everything that the program has open goes to its files, also after a failure.
	const end = () => disk?.end();
	return { run, again, end };

	function run(start = main) {
		let exitCode = 0;
		try {
			start(BigInt(stackTop), 0n);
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
			? ["build", name, "-o", "program", ...options]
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
	);
}

export function runWasm(
	wasm: Uint8Array<ArrayBuffer>,
	input: string | ReadInput,
	args: string[] = [],
	write?: (fd: number, chunk: Uint8Array) => void,
	site?: Site,
) {
	return launch(
		new WebAssembly.Module(wasm),
		["main", ...args],
		input,
		undefined,
		write,
		site,
	);
}
