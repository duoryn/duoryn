// The files of a program. The runtime of Duoryn asks Linux for them, and here a host answers with
// the few operations of a Disk: node:fs in Node.js, Bun and Deno, or files that only live in memory.

export type Kind = "file" | "folder" | "link" | "other";
// changed counts in nanoseconds, and id is the same for two names of one file.
export type About = { kind: Kind; size: number; changed: bigint; mode: number; owner: number; group: number; id: [bigint, bigint] };
export type Way = { write: boolean; create: boolean; alone: boolean; empty: boolean; mode: number };
// What fails throws an error whose code is the name that Linux and Node.js have for it.
export interface Disk {
	open(path: string, way: Way): number;
	read(file: number, at: number, into: Uint8Array): number;
	write(file: number, at: number, from: Uint8Array): number;
	resize(file: number, size: number): void;
	// Returns when the data is on the disk and would survive a power cut.
	sync(file: number): void;
	close(file: number): void;
	about(file: number): About;
	look(path: string, follow: boolean): About;
	list(path: string): string[];
	createDir(path: string, mode: number): void;
	removeDir(path: string): void;
	remove(path: string): void;
	rename(from: string, to: string): void;
	// The entries of a folder reach the disk.
	syncDir(path: string): void;
	mayWrite(path: string): void;
	mode(path: string, mode: number): void;
	// What a symbolic link says, or EINVAL for what is none
	target(path: string): string;
	link(path: string, target: string): void;
	space(path: string): { size: number; free: number };
	// How this file is locked from now on. False when somebody else has it.
	lock(file: number, how: "alone" | "shared" | "none"): boolean;
}

export class DiskError extends Error {
	constructor(readonly code: string) {
		super(code);
	}
}

const numbers: Record<string, number> = {
	EPERM: 1, ENOENT: 2, EIO: 5, EBADF: 9, EAGAIN: 11, ENOMEM: 12, EACCES: 13, EBUSY: 16, EEXIST: 17, EXDEV: 18, ENOTDIR: 20, EISDIR: 21,
	EINVAL: 22, ENFILE: 23, EMFILE: 24, ETXTBSY: 26, EFBIG: 27, ENOSPC: 28, EROFS: 30, EPIPE: 32, ENAMETOOLONG: 36, ENOTEMPTY: 39, ELOOP: 40, EDQUOT: 122,
};
// The number of an error for the program. Whatever is no answer of a disk goes on.
export function refusal(error: unknown) {
	const code = (error as { code?: unknown } | undefined)?.code;
	if (typeof code !== "string" || !/^E[A-Z]+$/.test(code)) throw error;
	return -(numbers[code] ?? 5);
}

// The bytes of one file
export interface Content {
	size(): number;
	read(at: number, into: Uint8Array): number;
	write(at: number, from: Uint8Array): number;
	resize(size: number): void;
	sync(): void;
}
export type Node = {
	kind: "file" | "folder";
	mode: number;
	changed: bigint;
	id: bigint;
	content: Content | undefined;
	names: Map<string, Node>;
	// How many have it open, and whether it still has a name
	opens: number;
	named: boolean;
	alone: number;
	shared: Set<number>;
};
const refuse = (code: string): never => {
	throw new DiskError(code);
};

// Folders, names and locks of a disk that keeps them itself. Where the bytes of a file stand, and
// how the names outlive the program, is up to each kind of it.
export abstract class Tree implements Disk {
	// A program can have files of several such disks, and those with the same id count as one file.
	private static disks = 0n;
	private device = --Tree.disks;
	protected last = 1n;
	protected top = this.node("folder", 0o777);
	private open_ = new Map<number, Node>();
	private next = 1;
	constructor(private readonly root = "") {}
	// Room for a new file, and what to do when nobody needs it any more
	protected abstract make(): Content;
	protected abstract drop(content: Content): void;
	// The names have changed, and now they have to outlive a power cut.
	protected renamed() {}
	protected syncNames() {}
	protected abstract room(): { size: number; free: number };
	space(path: string) {
		this.find(path);
		return this.room();
	}

	protected node(kind: "file" | "folder", mode: number, content?: Content): Node {
		return { kind, mode, changed: this.now(), id: this.last++, content, names: new Map(), opens: 0, named: true, alone: 0, shared: new Set() };
	}
	private now() {
		return BigInt(Math.round((performance.timeOrigin + performance.now()) * 1000)) * 1000n;
	}
	// The folder of a path and the name in it
	private way(path: string): [Node, string] {
		const names = path.slice(this.root.length).split("/").filter(Boolean), name = names.pop() ?? "";
		let at = this.top;
		for (const n of names) {
			at = at.names.get(n) ?? refuse("ENOENT");
			if (at.kind !== "folder") refuse("ENOTDIR");
		}
		return [at, name];
	}
	private find(path: string) {
		const [folder, name] = this.way(path);
		return (name ? folder.names.get(name) : this.top) ?? refuse("ENOENT");
	}
	private file(file: number) {
		const node = this.open_.get(file);
		return { node: node!, content: node?.content ?? refuse("EBADF") };
	}
	private unname(node: Node) {
		node.named = false;
		if (!node.opens && node.content) this.drop(node.content);
	}
	open(path: string, way: Way) {
		const [folder, name] = this.way(path);
		let node = name ? folder.names.get(name) : this.top;
		if (node && way.create && way.alone) refuse("EEXIST");
		if (!node) {
			if (!way.create) refuse("ENOENT");
			node = this.node("file", way.mode, this.make());
			folder.names.set(name, node);
			this.renamed();
		} else if (node.kind === "folder") refuse("EISDIR");
		node.opens++;
		this.open_.set(this.next, node);
		if (way.empty) this.resize(this.next, 0);
		return this.next++;
	}
	read(file: number, at: number, into: Uint8Array) {
		return this.file(file).content.read(at, into);
	}
	write(file: number, at: number, from: Uint8Array) {
		const { node, content } = this.file(file);
		node.changed = this.now();
		return content.write(at, from);
	}
	resize(file: number, size: number) {
		const { node, content } = this.file(file);
		node.changed = this.now();
		content.resize(size);
	}
	sync(file: number) {
		this.file(file).content.sync();
		this.syncNames();
	}
	close(file: number) {
		const { node, content } = this.file(file);
		this.lock(file, "none");
		this.open_.delete(file);
		if (!--node.opens && !node.named) this.drop(content);
	}
	private tell(node: Node): About {
		return { kind: node.kind, size: node.content?.size() ?? 0, changed: node.changed, mode: node.mode, owner: 0, group: 0, id: [this.device, node.id] };
	}
	about(file: number) {
		return this.tell(this.file(file).node);
	}
	look(path: string) {
		return this.tell(this.find(path));
	}
	list(path: string) {
		const node = this.find(path);
		if (node.kind !== "folder") refuse("ENOTDIR");
		return [...node.names.keys()];
	}
	createDir(path: string, mode: number) {
		const [folder, name] = this.way(path);
		if (!name || folder.names.has(name)) refuse("EEXIST");
		folder.names.set(name, this.node("folder", mode));
		this.renamed();
	}
	removeDir(path: string) {
		const [folder, name] = this.way(path), node = this.find(path);
		if (node.kind !== "folder") refuse("ENOTDIR");
		if (!name) refuse("EBUSY");
		if (node.names.size) refuse("ENOTEMPTY");
		folder.names.delete(name);
		this.renamed();
	}
	remove(path: string) {
		const [folder, name] = this.way(path), node = this.find(path);
		if (node.kind === "folder") refuse("EISDIR");
		folder.names.delete(name);
		this.renamed();
		this.unname(node);
	}
	rename(from: string, to: string) {
		const [folder, name] = this.way(from), node = this.find(from), [goal, next] = this.way(to), old = next ? goal.names.get(next) : this.top;
		if (!name || !next) refuse("EBUSY");
		if (to.startsWith(from + "/")) refuse("EINVAL");
		if (old === node) return;
		if (old && old.kind !== node.kind) refuse(old.kind === "folder" ? "EISDIR" : "ENOTDIR");
		if (old?.names.size) refuse("ENOTEMPTY");
		folder.names.delete(name);
		goal.names.set(next, node);
		this.renamed();
		if (old) this.unname(old);
	}
	syncDir(path: string) {
		if (this.find(path).kind !== "folder") refuse("ENOTDIR");
		this.syncNames();
	}
	mayWrite(path: string) {
		this.find(path);
	}
	// A browser has no links.
	target(path: string): string {
		this.find(path);
		throw new DiskError("EINVAL");
	}
	link() {
		throw new DiskError("EPERM");
	}
	mode(path: string, mode: number) {
		this.find(path).mode = mode;
		this.renamed();
	}
	lock(file: number, how: "alone" | "shared" | "none") {
		const { node } = this.file(file);
		if (how !== "none" && ((node.alone && node.alone !== file) || (how === "alone" && [...node.shared].some((f) => f !== file)))) return false;
		if (node.alone === file) node.alone = 0;
		node.shared.delete(file);
		if (how === "alone") node.alone = file;
		if (how === "shared") node.shared.add(file);
		return true;
	}
}

const part = 65536;
// The bytes of a file in memory. A part of it takes memory when somebody writes to it.
class Parts implements Content {
	private parts = new Map<number, Uint8Array>();
	private length = 0;
	size() {
		return this.length;
	}
	read(at: number, into: Uint8Array) {
		const count = Math.max(0, Math.min(into.length, this.length - at));
		for (let done = 0; done < count; ) {
			const from = (at + done) % part, n = Math.min(count - done, part - from), data = this.parts.get(Math.floor((at + done) / part));
			if (data) into.set(data.subarray(from, from + n), done);
			else into.fill(0, done, done + n);
			done += n;
		}
		return count;
	}
	write(at: number, from: Uint8Array) {
		for (let done = 0; done < from.length; ) {
			const to = (at + done) % part, n = Math.min(from.length - done, part - to), i = Math.floor((at + done) / part);
			let data = this.parts.get(i);
			if (!data) this.parts.set(i, (data = new Uint8Array(part)));
			data.set(from.subarray(done, done + n), to);
			done += n;
		}
		this.length = Math.max(this.length, at + from.length);
		return from.length;
	}
	resize(size: number) {
		if (size < this.length) {
			for (const i of [...this.parts.keys()]) if (i * part >= size) this.parts.delete(i);
			this.parts.get(Math.floor(size / part))?.fill(0, size % part);
		}
		this.length = size;
	}
	sync() {}
}

// Files that never leave the memory of the host, such as those below /dev/shm
export class MemoryDisk extends Tree {
	protected make() {
		return new Parts();
	}
	protected drop() {}
	protected room() {
		// Linux says the same of a folder in memory that has no limit of its own.
		return { size: 0, free: 0 };
	}
}
