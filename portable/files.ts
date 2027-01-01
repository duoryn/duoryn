// Answers the calls of Linux for files and folders with a Disk of the host, see disk.ts.
import { type About, type Disk, DiskError, MemoryDisk, refusal } from "./disk";
import type { Backing, Room, Shared } from "./shared";

// What the host gives to a program. rest is for what a disk can only do between two calls. The memory disk outlives the program, as it would on Linux.
export type Site = { disk: Disk; folder: string; process: number; environment: Record<string, string | undefined>; memory: MemoryDisk; rest?: () => void };
export const site = (disk: Disk, folder = "/", process = 1, environment = {}): Site => ({ disk, folder, process, environment, memory: new MemoryDisk(inMemory) });

// Everything below this folder stays in the memory of the host.
const inMemory = "/dev/shm";
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", { fatal: true });

// One open file, which several numbers and parts of shared memory can use
class Open {
	users = 1;
	at = 0;
	key: string;
	constructor(readonly disk: Disk, readonly file: number, readonly path: string, readonly writes: boolean, readonly appends: boolean) {
		this.key = disk.about(file).id.join();
	}
	size() {
		return this.disk.about(this.file).size;
	}
}
// The file whose parts stand in shared memory. Everybody who has the same file open shares it.
class Standing implements Backing {
	constructor(public open: Open) {}
	get leaves() {
		return !(this.open.disk instanceof MemoryDisk);
	}
	size() {
		return this.open.size();
	}
	load(at: number, into: Uint8Array) {
		const data = new Uint8Array(into.length);
		for (let n = 0, got = 1; n < data.length && got > 0; n += got) got = this.open.disk.read(this.open.file, at + n, data.subarray(n));
		into.set(data);
	}
	save(at: number, from: Uint8Array) {
		// The memory of the program can grow or move, so the disk gets bytes of its own.
		const data = from.slice();
		for (let n = 0; n < data.length; ) n += this.open.disk.write(this.open.file, at + n, data.subarray(n));
	}
}
type Folder = { path: string; disk: Disk; left: string[] };

export class Files {
	private numbers = new Map<number, Open | Folder>();
	private mapped = new Map<string, Standing>();
	constructor(private readonly site: Site, private readonly shared: Shared, private readonly room: Room) {}
	private bytes() {
		return new Uint8Array(this.room.memory.buffer);
	}
	private view(at: number) {
		return new DataView(this.room.memory.buffer, this.room.low(at));
	}
	// The whole path of the name at an address, without dots, and the disk that has it
	private where(at: number): { disk: Disk; path: string } {
		const all = this.bytes().subarray(this.room.low(at), this.room.low(at) + 4097), end = all.indexOf(0);
		let name: string;
		try {
			name = decoder.decode(all.slice(0, end));
		} catch {
			throw new DiskError("EINVAL");
		}
		if (!name) throw new DiskError("ENOENT");
		const names: string[] = [];
		for (const part of (name.startsWith("/") ? name : this.site.folder + "/" + name).split("/")) {
			if (part === "..") names.pop();
			else if (part && part !== ".") names.push(part);
		}
		const path = "/" + names.join("/");
		return { disk: path === inMemory || path.startsWith(inMemory + "/") ? this.site.memory : this.site.disk, path };
	}
	private number(one: Open | Folder) {
		let fd = 4;
		while (this.numbers.has(fd)) fd++;
		this.numbers.set(fd, one);
		return fd;
	}
	private file(fd: number) {
		const one = this.numbers.get(fd);
		if (!one) throw new DiskError("EBADF");
		if (!(one instanceof Open)) throw new DiskError("EISDIR");
		return one;
	}
	private release(one: Open) {
		if (--one.users) return;
		one.disk.close(one.file);
	}
	// The file whose pages stand in shared memory, for another number of the same file
	private standing(one: Open) {
		return this.mapped.get(one.key);
	}
	private open(at: number, flags: number, mode: number) {
		const { disk, path } = this.where(at), writes = (flags & 3) !== 0, create = (flags & 0o100) !== 0;
		if (flags & 0o400000 && this.kind(disk, path) === "link") throw new DiskError("ELOOP");
		let kind: string | undefined;
		if (!writes || flags & 0o200000) {
			// A folder is open only to read its names or to bring them to the disk.
			kind = create ? undefined : disk.look(path, true).kind;
			if (kind === "folder") return this.number({ path, disk, left: ["", ...(flags & 0o200000 ? disk.list(path) : [])] });
			if (flags & 0o200000 && !create) throw new DiskError("ENOTDIR");
		}
		const file = disk.open(path, { write: writes, create, alone: (flags & 0o200) !== 0, empty: (flags & 0o1000) !== 0, mode });
		return this.number(new Open(disk, file, path, writes, (flags & 0o2000) !== 0));
	}
	private kind(disk: Disk, path: string) {
		try {
			return disk.look(path, false).kind;
		} catch {
			return undefined;
		}
	}
	private tell(a: About, at: number) {
		const v = this.view(at);
		for (let i = 0; i < 144; i += 8) v.setBigUint64(i, 0n, true);
		v.setBigInt64(0, BigInt.asIntN(64, a.id[0]), true);
		v.setBigInt64(8, BigInt.asIntN(64, a.id[1]), true);
		v.setBigUint64(16, 1n, true);
		v.setUint32(24, ({ file: 8, folder: 4, link: 10, other: 1 }[a.kind] << 12) | a.mode, true);
		v.setUint32(28, a.owner, true);
		v.setUint32(32, a.group, true);
		v.setBigInt64(48, BigInt(a.size), true);
		v.setBigInt64(56, 4096n, true);
		v.setBigInt64(64, BigInt(Math.ceil(a.size / 512)), true);
		for (const i of [72, 88, 104]) {
			v.setBigInt64(i, a.changed / 1000000000n, true);
			v.setBigInt64(i + 8, a.changed % 1000000000n, true);
		}
		return 0;
	}
	private read(one: Open, at: number, to: number, count: number) {
		const data = new Uint8Array(Math.min(count, 1 << 24)), n = one.disk.read(one.file, at, data), got = data.subarray(0, n);
		const standing = this.standing(one);
		if (standing) this.shared.overlay(standing, at, got, false);
		this.shared.write(to, got);
		return n;
	}
	private write(one: Open, at: number, from: number, count: number) {
		if (!one.writes) throw new DiskError("EBADF");
		const data = this.shared.copy(from, Math.min(count, 1 << 24)), n = one.disk.write(one.file, at, data);
		const standing = this.standing(one);
		if (standing) this.shared.overlay(standing, at, data.subarray(0, n), true);
		return n;
	}
	private sync(fd: number) {
		const one = this.numbers.get(fd);
		if (one && !(one instanceof Open)) {
			one.disk.syncDir(one.path);
			return 0;
		}
		const file = this.file(fd), standing = this.standing(file);
		if (standing) this.shared.flush(standing);
		// Changes through another number of the same file count as well.
		if (standing && standing.open !== file) standing.open.disk.sync(standing.open.file);
		file.disk.sync(file.file);
		return 0;
	}
	// A part of a file in memory that only this program sees
	copy(fd: number, start: number, to: number, count: number) {
		return this.answer(() => {
			const one = this.file(fd);
			for (let n = 0, got = 1; n < count && got > 0; n += got) got = this.read(one, start + n, to + n, count - n);
			return 0;
		});
	}
	private close(fd: number) {
		const one = this.numbers.get(fd);
		if (!one) return -9;
		this.numbers.delete(fd);
		if (!(one instanceof Open)) return 0;
		const standing = this.standing(one);
		// A part of the memory can go on with the file, as on Linux.
		try {
			if (standing) this.shared.flush(standing);
		} finally {
			this.release(one);
		}
		return 0;
	}
	// Put a part of a file into shared memory.
	map(fd: number, start: number, a: number, count: number) {
		return this.answer(() => {
			const one = this.file(fd);
			let standing = this.standing(one);
			if (!standing) {
				one.users++;
				this.mapped.set(one.key, (standing = new Standing(one)));
			} else if (one.writes && !standing.open.writes) {
				// The changes need the one that can write.
				one.users++;
				this.release(standing.open);
				standing.open = one;
			}
			this.shared.put(standing, start, a, count);
			this.tidy();
			return a;
		});
	}
	unmap(a: number, count: number) {
		return this.answer(() => {
			this.shared.takeBack(a, count);
			this.tidy();
			return a;
		});
	}
	private tidy() {
		for (const [key, one] of this.mapped) {
			if (this.shared.uses(one)) continue;
			this.mapped.delete(key);
			this.release(one.open);
		}
	}
	private list(folder: Folder, to: number, room: number) {
		let at = 0;
		while (folder.left.length > 1) {
			const name = encoder.encode(folder.left[1]!), size = (19 + name.length + 1 + 7) & ~7;
			if (at + size > room) break;
			const v = this.view(to + at);
			v.setBigUint64(0, 1n, true);
			v.setBigUint64(8, 0n, true);
			v.setUint16(16, size, true);
			this.bytes().fill(0, this.room.low(to) + at + 18, this.room.low(to) + at + size).set(name, this.room.low(to) + at + 19);
			folder.left.splice(1, 1);
			at += size;
		}
		return at;
	}
	private answer(what: () => number) {
		try {
			return what();
		} catch (error) {
			return refusal(error);
		}
	}
	// What one of the calls gives back, or undefined for one that is not about files
	call(op: number, a: number, b: number, c: number, d: number, e: number): number | undefined {
		const known = [0, 1, 2, 3, 4, 5, 6, 8, 17, 18, 21, 39, 72, 73, 74, 75, 77, 79, 82, 83, 84, 87, 88, 89, 90, 91, 93, 95, 137, 217, 285];
		return known.includes(op) ? this.answer(() => this.does(op, a, b, c, d, e)) : undefined;
	}
	private does(op: number, a: number, b: number, c: number, d: number, e: number): number {
		if (op === 0) {
			const one = this.file(a), n = this.read(one, one.at, b, c);
			one.at += n;
			return n;
		}
		if (op === 1) {
			const one = this.file(a), n = this.write(one, one.appends ? one.size() : one.at, b, c);
			one.at += n;
			return n;
		}
		if (op === 2) return this.open(a, b, c);
		if (op === 3) return this.close(a);
		if (op === 4 || op === 6) {
			const { disk, path } = this.where(a);
			return this.tell(disk.look(path, op === 4), b);
		}
		if (op === 5) {
			const one = this.numbers.get(a);
			if (!one) return -9;
			return this.tell(one instanceof Open ? one.disk.about(one.file) : one.disk.look(one.path, true), b);
		}
		if (op === 8) {
			const one = this.file(a);
			return (one.at = c === 2 ? one.size() + b : c === 1 ? one.at + b : b);
		}
		if (op === 17) return d < 0 ? -22 : this.read(this.file(a), d, b, c);
		if (op === 18) return d < 0 ? -22 : this.write(this.file(a), d, b, c);
		if (op === 21) {
			const { disk, path } = this.where(a);
			disk.mayWrite(path);
			return 0;
		}
		if (op === 39) return this.site.process;
		if (op === 72) {
			const one = this.numbers.get(a);
			if (!one) return -9;
			if (b === 3) return one instanceof Open && one.writes ? 2 : 0;
			// Another number for the same open file
			if (b !== 1030) return -22;
			if (one instanceof Open) one.users++;
			return this.number(one);
		}
		if (op === 73) {
			const one = this.file(a), how = b & 8 ? "none" : b & 2 ? "alone" : "shared";
			for (let pause = 1; !one.disk.lock(one.file, how); pause = Math.min(50, pause * 2)) {
				if (b & 4) return -11;
				wait(pause);
			}
			return 0;
		}
		if (op === 74 || op === 75) return this.sync(a);
		if (op === 77) {
			const one = this.file(a), standing = this.standing(one);
			if (!one.writes) return -22;
			if (standing) this.shared.flush(standing);
			one.disk.resize(one.file, b);
			if (standing) this.shared.cut(standing, b);
			return 0;
		}
		if (op === 79) {
			const path = encoder.encode(this.site.folder + "\0");
			if (path.length > b) return -34;
			this.bytes().set(path, this.room.low(a));
			return path.length;
		}
		if (op === 82) {
			const from = this.where(a), to = this.where(b);
			if (from.disk !== to.disk) return -18;
			from.disk.rename(from.path, to.path);
			return 0;
		}
		if (op === 95) return 18;
		if (op === 91 || op === 93) {
			const one = this.file(a);
			if (op === 91) one.disk.mode(one.path, b);
			return 0;
		}
		if (op === 217) {
			const one = this.numbers.get(a);
			return !one ? -9 : one instanceof Open ? -20 : this.list(one, b, c);
		}
		if (op === 285) {
			// There is no such request here, so the room is only made.
			const one = this.file(a);
			if (!one.writes) return -9;
			if (one.size() < c + d) one.disk.resize(one.file, c + d);
			return 0;
		}
		if (op === 88) {
			const { disk, path } = this.where(b), all = this.bytes().subarray(this.room.low(a), this.room.low(a) + 4097);
			disk.link(path, decoder.decode(all.slice(0, all.indexOf(0))));
			return 0;
		}
		if (op === 89) {
			const { disk, path } = this.where(a);
			// The program itself is no file here.
			if (path === "/proc/self/exe") return -38;
			const target = encoder.encode(disk.target(path));
			if (target.length > c) return -36;
			this.bytes().set(target, this.room.low(b));
			return target.length;
		}
		const { disk, path } = this.where(a);
		if (op === 83) disk.createDir(path, b);
		if (op === 84) disk.removeDir(path);
		if (op === 87) disk.remove(path);
		if (op === 90) disk.mode(path, b);
		if (op === 137) {
			const v = this.view(b), { size, free } = disk.space(path);
			for (let i = 0; i < 120; i += 8) v.setBigInt64(i, 0n, true);
			for (const [i, n] of [[8, 4096], [16, Math.floor(size / 4096)], [24, Math.floor(free / 4096)], [32, Math.floor(free / 4096)], [72, 4096]] as const) v.setBigInt64(i, BigInt(n), true);
		}
		return 0;
	}
	// The program has ended, in whatever way. Linux would keep what stands in the shared memory of
	// a file, and close everything.
	end() {
		try {
			this.shared.flush();
		} finally {
			for (const one of this.numbers.values()) if (one instanceof Open) this.release(one);
			for (const one of this.mapped.values()) this.release(one.open);
			this.numbers.clear();
			this.mapped.clear();
		}
	}
}

// Wait without giving the thread back, because the program cannot stop in between.
export function wait(milliseconds: number) {
	if (!(milliseconds > 0)) return;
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
