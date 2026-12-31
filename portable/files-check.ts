// Run tests/files.duo natively and here. Both have to print the same, and nothing of a file below
// /dev/shm may reach the disk. Then a disk that fails, and signatures.
import { spawnSync } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { browserFiles } from "./browserdisk";
import { type Disk, DiskError } from "./disk";
import type { Site } from "./files";
import { runWasm } from "./host";
import { ownSite } from "./nodedisk";
import { strict, translate } from "./translate";

strict.on = true;
const folder = mkdtempSync(join(tmpdir(), "files-"));
const build = (source: string) => {
	writeFileSync(join(folder, "main.duo"), source);
	const built = spawnSync(resolve("duoryn"), ["build", "main.duo", "-o", "program"], { cwd: folder, encoding: "utf8" });
	if (built.status) throw Error(built.stderr);
	return translate(readFileSync(join(folder, "program")));
};
const same = (what: string, got: unknown, expected: unknown) => {
	if (JSON.stringify(got) !== JSON.stringify(expected)) throw Error(`${what}\n  got      ${JSON.stringify(got)}\n  expected ${JSON.stringify(expected)}`);
	console.log(what + " passed");
};
// The files of this system, with other answers for some of the requests
const changed = (own: Partial<Disk>): Site => {
	const site = ownSite()!, { disk } = site;
	const all = new Proxy(disk, { get: (_, name) => (own as never)[name] ?? ((...values: unknown[]) => (disk[name as keyof Disk] as Function)(...values)) });
	return { ...site, disk: all };
};
const run = (wasm: ReturnType<typeof translate>, args: string[], site: Site) => {
	const said: Uint8Array[] = [];
	const result = runWasm(wasm, "", args, (_, chunk) => said.push(chunk.slice()), site);
	return [result.exitCode, Buffer.concat(said).toString() + result.stderr];
};

try {
	const main = build(readFileSync("tests/files.duo", "utf8"));
	const [a, b] = [mkdtempSync(join(folder, "a")), mkdtempSync(join(folder, "b"))];
	const native = spawnSync(join(folder, "program"), [a, "memory"], { encoding: "utf8" });
	const reached: Buffer[] = [], { disk } = ownSite()!;
	// Paths and bytes, all that the disk is told
	const watched = changed({});
	watched.disk = new Proxy(watched.disk, {
		get: (all, name) => (...values: unknown[]) => {
			for (const v of values) if (typeof v === "string") reached.push(Buffer.from(v + "\n"));
			if (name === "write") reached.push(Buffer.from(values[2] as Uint8Array));
			return (all[name as keyof Disk] as Function)(...values);
		},
	});
	same("files, folders and shared memory", run(main, [b, "memory"], watched), [native.status, native.stdout + native.stderr]);
	const all = Buffer.concat(reached);
	same("the look at what reaches the disk", all.includes("second, longer") && all.includes("THE"), true);
	for (const secret of ["this stays in memory", "and so does this", "nor this", "/dev/shm"]) same(`"${secret}" stays in the memory:`, all.includes(secret), false);

	// Files that killed programs have left behind have the names that the next one would take.
	const writing = build('fn main() uses files, args { writeFile(arg(0), "new")? }'), stale = mkdtempSync(join(folder, "left"));
	const { now } = performance;
	let asked = 0;
	const time = (n: number) => Math.floor(n / 4) / 10;
	for (let n = 0; n < 400; n++) writeFileSync(join(stale, `.duoryn-${process.pid}-${Math.floor(time(n) * 1e6)}`), "left");
	performance.now = () => time(asked++);
	const wrote = run(writing, [join(stale, "x")], changed({}));
	performance.now = now;
	same("names that are taken", [wrote, asked > 400, readFileSync(join(stale, "x"), "utf8")], [[0, ""], true, "new"]);

	const failing = build(`fn main() uses files, args, console, workspace {
		let a = openFile(arg(0), true)?
		resizeFile(a, 8192)?
		mapShared(a, 0, 0, 8192)?
		print(writeAt(a, 0, "one").isOk(), syncFile(a).isOk())
		setSharedInt(4096, 7)
		print(syncFile(a).isOk(), syncFile(a).isOk())
	}`);
	let calls = 0;
	const sync = (file: number) => {
		if (++calls > 1) throw new DiskError("EIO");
		disk.sync(file);
	};
	same("a disk that cannot sync", run(failing, [join(folder, "c")], changed({ sync })), [0, "true true\nfalse false\n"]);
	let writes = 0;
	const write = (file: number, at: number, from: Uint8Array) => {
		if (++writes > 1) throw new DiskError("ENOSPC");
		return disk.write(file, at, from);
	};
	same("a full disk", run(failing, [join(folder, "d")], changed({ write })), [1, "true true\nfalse false\nthe last changes of a file in shared memory are lost: ENOSPC\n"]);

	const seals = build(readFileSync("tests/seals.duo", "utf8")), seed = String(Math.random());
	same("digests and sealed data, from " + seed, run(seals, [seed], ownSite()!), [0, spawnSync(join(folder, "program"), [seed], { encoding: "utf8" }).stdout]);

	const signing = build(readFileSync("tests/signatures.duo", "utf8"));
	for (const [size, rounds] of [[2048, 60], [3072, 1], [4096, 1]] as const) {
		const pem = generateKeyPairSync("rsa", { modulusLength: size, privateKeyEncoding: { type: "pkcs8", format: "pem" }, publicKeyEncoding: { type: "spki", format: "pem" } }).privateKey;
		const native = spawnSync(join(folder, "program"), [pem, String(rounds)], { encoding: "utf8" }), from = performance.now();
		same(`curves and RSA with ${size} bits`, run(signing, [pem, String(rounds)], ownSite()!), [0, native.stdout]);
		console.log(Math.round(performance.now() - from) + " ms");
	}

	// The files of a browser and a power cut at any place. What was written and not yet flushed is
	// there afterwards, or only a part of it, or nothing, and not in the order of the writes.
	type Bytes = Uint8Array<ArrayBuffer>;
	type Kept = { safe: Bytes; now: Bytes; since: ((data: Bytes) => Bytes)[] };
	let kept = new Map<string, Kept>(), left = Infinity;
	const cut = (data: Bytes, size: number) => {
		const next = new Uint8Array(size);
		next.set(data.subarray(0, size));
		return next;
	};
	const put = (data: Bytes, at: number, part: Bytes) => {
		const next = cut(data, Math.max(data.length, at + part.length));
		next.set(part, at);
		return next;
	};
	const change = (file: Kept, how: (data: Bytes) => Bytes) => {
		if (!left--) throw Error("power cut");
		file.now = how(file.now);
		file.since.push(how);
	};
	const handle = (file: Kept) => ({
		read: (into: Uint8Array, { at }: { at: number }) => {
			const part = file.now.subarray(at, at + into.length);
			into.set(part);
			return part.length;
		},
		write: (from: Uint8Array, { at }: { at: number }) => {
			const part = from.slice() as Bytes, some = part.subarray(0, Math.floor(Math.random() * part.length));
			change(file, (data) => put(data, at, left < 0 && Math.random() < 0.3 ? some : part));
			return part.length;
		},
		truncate: (size: number) => change(file, (data) => cut(data, size)),
		getSize: () => file.now.length,
		flush: () => {
			if (!left--) throw Error("power cut");
			file.safe = file.now;
			file.since = [];
		},
		close: () => {},
	});
	const browser = {
		getDirectoryHandle: async () => browser,
		getFileHandle: async (name: string) => {
			if (!kept.has(name)) kept.set(name, { safe: new Uint8Array(0), now: new Uint8Array(0), since: [] });
			return { createSyncAccessHandle: async () => handle(kept.get(name)!) };
		},
		keys: async function* () {
			yield* [...kept.keys()];
		},
	};
	Object.assign(globalThis, { FileSystemFileHandle: class { createSyncAccessHandle() {} } });
	const locks = { request: async (_: string, __: object, work: (lock: object) => unknown) => work({}) };
	Object.defineProperty(globalThis, "navigator", { value: { locks, storage: { getDirectory: async () => browser, estimate: async () => ({}) } } });
	const text = (disk: Disk, path: string) => {
		const file = disk.open(path, { create: false, alone: false, empty: false, write: false, mode: 0 } as never), data = new Uint8Array(disk.about(file).size);
		disk.read(file, 0, data);
		disk.close(file);
		return new TextDecoder().decode(data);
	};
	// What has to be there, and what the step in progress would have made of one of them
	const known = new Map<string, string>();
	let doing: [string, string | undefined] | undefined, cuts = 0, before = 0;
	const crash = () => {
		cuts++;
		// Only the page ends, and the system still has every write, but it is not on the disk yet.
		if (Math.random() < 0.3) return;
		for (const file of kept.values()) {
			for (const how of file.since) if (Math.random() < 0.6) file.safe = how(file.safe);
			file.now = file.safe;
			file.since = [];
		}
	};
	for (let round = 0; round < 1500; round++) {
		// The next cut can come while the files are opened.
		for (left = Math.floor(Math.random() * 8); ; left = Infinity)
			try {
				var own = await browserFiles("cut", { spare: 6 });
				break;
			} catch (error) {
				if (!/EIO|power cut/.test(String(error))) throw error;
				crash();
			}
		left = Infinity;
		const { disk } = own;
		const found = new Map(disk.list("/").filter((name) => name !== "new").map((name) => [name, text(disk, "/" + name)]));
		if (doing) {
			const [name, value] = doing, now = found.get(name);
			if (now === value) before++;
			if (now === value && now !== undefined) known.set(name, now);
			else if (now === undefined && value === undefined) known.delete(name);
		}
		const sorted = (all: Map<string, string>) => JSON.stringify([...all].sort());
		if (sorted(found) !== sorted(known)) throw Error(`round ${round}, after a power cut in ${doing}\n  found    ${sorted(found)}\n  expected ${sorted(known)}`);
		doing = undefined;
		left = Math.floor(Math.random() * 60);
		try {
			for (let step = 0; ; step++) {
				const name = "f" + Math.floor(Math.random() * 8);
				if (known.has(name) && Math.random() < 0.3) {
					doing = [name, undefined];
					disk.remove("/" + name);
					disk.syncDir("/");
					known.delete(name);
				} else {
					const value = `${round}.${step} `.repeat(1 + Math.floor(Math.random() * 20));
					doing = [name, value];
					const file = disk.open("/new", { create: true, alone: false, empty: true, write: true, mode: 0o600 } as never);
					disk.write(file, 0, new TextEncoder().encode(value));
					disk.sync(file);
					disk.close(file);
					disk.rename("/new", "/" + name);
					disk.syncDir("/");
					known.set(name, value);
				}
				doing = undefined;
			}
		} catch (error) {
			if (!/EIO|power cut/.test(String((error as { code?: string }).code) + error)) throw error;
		}
		crash();
	}
	same("files of a browser after " + cuts + " power cuts, " + (before > 50 ? "also with the step that was not finished" : "too few in a step"), before > 50, true);
} finally {
	rmSync(folder, { recursive: true });
}
