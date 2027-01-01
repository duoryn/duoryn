// The files of Node.js, Bun and Deno
import type * as Fs from "node:fs";
import type * as Os from "node:os";
import { type About, type Disk, DiskError, type Way } from "./disk";
import { site } from "./files";

// A library stands in one module that also runs in a browser, so nothing is imported here.
const builtin = globalThis.process?.getBuiltinModule;
const fs = builtin?.("node:fs") as typeof Fs;
const windows = globalThis.process?.platform === "win32";
// Duoryn knows paths with / alone. C:\work stands there as /C:/work.
const local = (path: string) => (windows ? path.replace(/^\/(?=[A-Za-z]:)/, "") : path);
const workFolder = () => (windows ? process.cwd().replaceAll("\\", "/").replace(/^[A-Za-z]:\//, "/$&") : process.cwd());

const about = (s: Fs.BigIntStats): About => ({
	kind: s.isFile() ? "file" : s.isDirectory() ? "folder" : s.isSymbolicLink() ? "link" : "other",
	size: Number(s.size), changed: s.mtimeNs, mode: Number(s.mode) & 0o7777, owner: Number(s.uid), group: Number(s.gid), id: [s.dev, s.ino],
});

// Node.js cannot lock a file. So each lock is a small file in the folder for temporary files, with
// the file that it is for and the process that has it in its name. It counts for all portable
// programs of this machine, as long as that process lives.
const lives = (pid: number) => {
	try {
		process.kill(pid, 0);
		return true;
	} catch (error) {
		return (error as { code?: string }).code === "EPERM";
	}
};

// The files of the system where this program runs, or undefined in a browser
export const ownSite = () => (builtin ? site(new NodeDisk(), workFolder(), process.pid, process.env) : undefined);

class NodeDisk implements Disk {
	private readonly locks = (builtin("node:os") as typeof Os).tmpdir() + "/duoryn-locks/";
	private locked = new Map<number, string>();
	open(path: string, way: Way) {
		const c = fs.constants;
		const flags = (way.write ? c.O_RDWR : c.O_RDONLY) | (way.create ? c.O_CREAT : 0) | (way.alone ? c.O_EXCL : 0) | (way.empty ? c.O_TRUNC : 0);
		const file = fs.openSync(local(path), flags | (c.O_NONBLOCK ?? 0), way.mode);
		if (!fs.fstatSync(file).isDirectory()) return file;
		fs.closeSync(file);
		throw new DiskError("EISDIR");
	}
	read(file: number, at: number, into: Uint8Array) {
		return into.length ? fs.readSync(file, into, 0, into.length, at) : 0;
	}
	write(file: number, at: number, from: Uint8Array) {
		return from.length ? fs.writeSync(file, from, 0, from.length, at) : 0;
	}
	resize(file: number, size: number) {
		fs.ftruncateSync(file, size);
	}
	sync(file: number) {
		fs.fsyncSync(file);
	}
	close(file: number) {
		this.lock(file, "none");
		fs.closeSync(file);
	}
	about(file: number) {
		return about(fs.fstatSync(file, { bigint: true }));
	}
	look(path: string, follow: boolean) {
		return about(follow ? fs.statSync(local(path), { bigint: true }) : fs.lstatSync(local(path), { bigint: true }));
	}
	list(path: string) {
		return fs.readdirSync(local(path));
	}
	createDir(path: string, mode: number) {
		fs.mkdirSync(local(path), { mode });
	}
	removeDir(path: string) {
		fs.rmdirSync(local(path));
	}
	remove(path: string) {
		fs.unlinkSync(local(path));
	}
	rename(from: string, to: string) {
		fs.renameSync(local(from), local(to));
	}
	syncDir(path: string) {
		// Windows has no such request, it writes its folders by itself.
		if (windows) return void this.look(path, true);
		const file = fs.openSync(local(path), "r");
		try {
			if (!fs.fstatSync(file).isDirectory()) throw new DiskError("ENOTDIR");
			fs.fsyncSync(file);
		} finally {
			fs.closeSync(file);
		}
	}
	mayWrite(path: string) {
		fs.accessSync(local(path), fs.constants.W_OK);
	}
	link(path: string, target: string) {
		fs.symlinkSync(target, local(path));
	}
	target(path: string) {
		return fs.readlinkSync(local(path)).replaceAll(windows ? "\\" : "/", "/");
	}
	mode(path: string, mode: number) {
		fs.chmodSync(local(path), mode);
	}
	space(path: string) {
		const s = fs.statfsSync(local(path));
		return { size: s.blocks * s.bsize, free: s.bavail * s.bsize };
	}
	lock(file: number, how: "alone" | "shared" | "none") {
		const before = this.locked.get(file);
		if (how === "none") {
			if (before) fs.rmSync(before, { force: true });
			this.locked.delete(file);
			return true;
		}
		const { id } = this.about(file), name = id.join("-");
		fs.mkdirSync(this.locks, { recursive: true, mode: 0o1777 });
		// First the own one, then the look at the others. So two at the same time never both have it.
		const own = [name, process.pid, file, how].join(".");
		fs.writeFileSync(this.locks + own, "");
		for (const other of fs.readdirSync(this.locks)) {
			const [what, pid, , kind] = other.split(".");
			if (what !== name || other === own || this.locks + other === before) continue;
			if (!lives(Number(pid))) fs.rmSync(this.locks + other, { force: true });
			else if (how === "alone" || kind === "alone") {
				fs.rmSync(this.locks + own, { force: true });
				return false;
			}
		}
		if (before && before !== this.locks + own) fs.rmSync(before, { force: true });
		this.locked.set(file, this.locks + own);
		return true;
	}
}
