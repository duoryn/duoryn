// Files in a browser that stay when the page is closed, in the private folder of the website. A
// program asks for a file and needs the answer at once, but a browser opens files only later. So
// some empty files are always open already, and a new one gets one of them. Which file has which
// name stands in a table.
//
// The table is there twice, as names-0 and names-1, with a number that grows and a checksum. One
// copy is always safe on the disk, and only the other one changes, so there is a whole table at
// any moment. A file whose name is gone gets a new use only when the safe table knows about it.
import { type Content, DiskError, type Node, Tree } from "./disk";
import { type Site, site } from "./files";

// What the types for browsers call this, for files in a worker
type Handle = {
	read(into: Uint8Array, how: { at: number }): number;
	write(from: Uint8Array, how: { at: number }): number;
	truncate(size: number): void;
	getSize(): number;
	flush(): void;
	close(): void;
};
type Folder = {
	getDirectoryHandle(name: string, how: { create: boolean }): Promise<Folder>;
	getFileHandle(name: string, how: { create: boolean }): Promise<{ createSyncAccessHandle(): Promise<Handle> }>;
	keys(): AsyncIterable<string>;
};

// The browser has other names for what goes wrong.
const io = <T>(what: () => T) => {
	try {
		return what();
	} catch (error) {
		if (error instanceof DiskError) throw error;
		throw new DiskError((error as Error).name === "QuotaExceededError" ? "ENOSPC" : "EIO");
	}
};

class Slot implements Content {
	constructor(readonly name: string, readonly handle: Handle) {}
	size() {
		return io(() => this.handle.getSize());
	}
	read(at: number, into: Uint8Array) {
		return io(() => this.handle.read(into, { at }));
	}
	write(at: number, from: Uint8Array) {
		return io(() => {
			// The part between the end and here would not be zeros everywhere.
			if (at > this.handle.getSize()) this.handle.truncate(at);
			const count = this.handle.write(from, { at });
			if (!count && from.length) throw new DiskError("ENOSPC");
			return count;
		});
	}
	resize(size: number) {
		io(() => this.handle.truncate(size));
	}
	sync() {
		io(() => this.handle.flush());
	}
}

// A table starts with its mark, its number, its length and its checksum.
const mark = 0x6e797244, head = 24;
const checksum = (data: Uint8Array) => {
	let [a, b] = [0x811c9dc5, 0x9e3779b9];
	for (const byte of data) {
		a = Math.imul(a ^ byte, 0x01000193);
		b = Math.imul(b + byte, 0x85ebca6b) ^ (b >>> 13);
	}
	return [a >>> 0, b >>> 0] as const;
};
type Entry = [name: string, mode: number, changed: string, slot: string | null, inside: Entry[]];

class BrowserDisk extends Tree {
	private free: Slot[] = [];
	private waiting: Slot[] = [];
	private all: Slot[] = [];
	private number = 0;
	// The copy that changes, and whether the safe one knows everything
	private copy: 0 | 1 = 0;
	private safe = true;
	private made = 0;
	private filling: Promise<void> | undefined;
	private closed = false;
	// Before that nothing may change, because a table that nobody can read could still be repaired.
	private started = false;
	private estimate = { size: 0, free: 0 };
	private tables: Handle[] = [];
	// spare: how many empty files stand ready. After each call new ones come for those in use.
	constructor(private readonly folder: Folder, private readonly spare: number) {
		super();
	}
	private async handle(name: string) {
		const file = await this.folder.getFileHandle(name, { create: true });
		// The lock of a page that has just ended can be free a moment before its files are.
		for (let left = 250; ; left--)
			try {
				return await file.createSyncAccessHandle();
			} catch (error) {
				if (!left || (error as Error).name !== "NoModificationAllowedError") throw error;
				await new Promise((done) => setTimeout(done, 20));
			}
	}
	async start() {
		const names = new Set<string>();
		for await (const name of this.folder.keys()) names.add(name);
		for (const i of [0, 1]) this.tables.push(await this.handle("names-" + i));
		const slots = [...names].filter((name) => /^\d+$/.test(name));
		const found = this.tables.map((table, i) => ({ i, ...this.load(table) })).filter((t) => t.entries).sort((a, b) => b.number - a.number)[0];
		if (!found && slots.length) throw Error("the table with the names of the files is damaged");
		for (const name of slots) this.all.push(new Slot(name, await this.handle(name)));
		this.made = Math.max(-1, ...slots.map(Number)) + 1;
		if (found) {
			this.number = found.number;
			this.copy = found.i ? 0 : 1;
			const known = new Map(this.all.map((slot) => [slot.name, slot]));
			const fill = (folder: Node, entries: Entry[]) => {
				for (const [name, mode, changed, slot, inside] of entries) {
					// What writeFile had begun when the page before this one ended. Nobody else has these files now.
					if (/^\.duoryn-1-\d+$/.test(name)) continue;
					const content = slot === null ? undefined : known.get(slot);
					if (slot !== null && !content) throw Error("the file " + name + " has lost its bytes");
					known.delete(slot ?? "");
					const node = this.node(content ? "file" : "folder", mode, content);
					node.changed = BigInt(changed);
					folder.names.set(name, node);
					fill(node, inside);
				}
			};
			fill(this.top, found.entries!);
			// The table that was found may not be safe yet, so nothing that it does not name is empty before that.
			this.tables[found.i]!.flush();
			for (const slot of known.values()) this.empty(slot);
		} else {
			this.safe = false;
			this.syncNames();
		}
		this.started = true;
		await this.refill();
	}
	private load(table: Handle): { number: number; entries?: Entry[] } {
		const size = table.getSize(), data = new Uint8Array(size), view = new DataView(data.buffer);
		table.read(data, { at: 0 });
		if (size < head || view.getUint32(0, true) !== mark) return { number: 0 };
		const body = data.subarray(head, head + view.getUint32(12, true)), number = Number(view.getBigUint64(4, true));
		view.setBigUint64(16, 0n, true);
		const [a, b] = checksum(data.subarray(0, head + body.length)), sums = new DataView(new ArrayBuffer(8));
		table.read(new Uint8Array(sums.buffer), { at: 16 });
		if (body.length !== view.getUint32(12, true) || sums.getUint32(0, true) !== a || sums.getUint32(4, true) !== b) return { number: 0 };
		return { number, entries: JSON.parse(new TextDecoder().decode(body)) as Entry[] };
	}
	protected override renamed() {
		this.safe = false;
		const entries = (folder: Node): Entry[] =>
			[...folder.names].map(([name, n]) => [name, n.mode, String(n.changed), n.content ? (n.content as Slot).name : null, entries(n)]);
		const body = new TextEncoder().encode(JSON.stringify(entries(this.top))), data = new Uint8Array(head + body.length), view = new DataView(data.buffer);
		view.setUint32(0, mark, true);
		view.setBigUint64(4, BigInt(++this.number), true);
		view.setUint32(12, body.length, true);
		data.set(body, head);
		const [a, b] = checksum(data);
		view.setUint32(16, a, true);
		view.setUint32(20, b, true);
		io(() => {
			const table = this.tables[this.copy]!;
			if (table.write(data, { at: 0 }) !== data.length) throw new DiskError("ENOSPC");
		});
	}
	protected override syncNames() {
		if (this.safe) return;
		this.renamed();
		io(() => this.tables[this.copy]!.flush());
		this.copy = this.copy ? 0 : 1;
		this.safe = true;
		for (const slot of this.waiting.splice(0)) this.empty(slot);
	}
	private empty(slot: Slot) {
		if (slot.size()) slot.resize(0);
		this.free.push(slot);
	}
	protected make() {
		if (!this.free.length && this.waiting.length) this.syncNames();
		const slot = this.free.pop();
		// More than that many new files in one call
		if (!slot) throw new DiskError("ENFILE");
		return slot;
	}
	protected drop(content: Content) {
		this.waiting.push(content as Slot);
	}
	protected room() {
		return this.estimate;
	}
	// Between two calls the browser can open more files and say how much room there is.
	refill() {
		if (this.closed) return;
		return (this.filling ??= this.fill().finally(() => (this.filling = undefined)));
	}
	private async fill() {
		const names = Array.from({ length: Math.max(0, this.spare - this.free.length) }, () => String(this.made++));
		// All of them have to be over before somebody can close the files.
		const done = await Promise.allSettled(names.map(async (name) => {
			const slot = new Slot(name, await this.handle(name));
			this.all.push(slot);
			this.free.push(slot);
		}));
		for (const one of done) if (one.status === "rejected") throw one.reason;
		const { quota = 0, usage = 0 } = await navigator.storage.estimate();
		this.estimate = { size: quota, free: Math.max(0, quota - usage) };
	}
	async end() {
		if (this.closed) return;
		this.closed = true;
		await this.filling?.catch(() => {});
		try {
			if (this.started) {
				// Also for the times of the last changes, which do not make a new table by themselves
				this.safe = false;
				this.syncNames();
			}
		} finally {
			for (const { handle } of this.all.splice(0)) handle.close();
			for (const table of this.tables.splice(0)) table.close();
		}
	}
}

export type BrowserFiles = Site & { close(): Promise<void> };

// The files of this website under a name. They belong to one worker at a time, and anybody else
// gets an error at once. A single call can make as many new files as spare says.
export async function browserFiles(name: string, { spare = 64 } = {}): Promise<BrowserFiles> {
	if (!/^[\w.-]{1,100}$/.test(name)) throw Error("a name for files has up to 100 letters, digits, dots, - and _, found " + JSON.stringify(name));
	if (!("FileSystemFileHandle" in globalThis) || !("createSyncAccessHandle" in (globalThis as any).FileSystemFileHandle.prototype))
		throw Error("files need a dedicated worker of a page with https in a browser of today");
	let free = () => {}, freed: Promise<unknown> | undefined;
	const held = await new Promise<boolean>((answer, fail) => {
		freed = navigator.locks.request("duoryn files " + name, { ifAvailable: true }, (lock) => {
			answer(!!lock);
			return lock ? new Promise<void>((done) => (free = done)) : undefined;
		});
		freed.catch(fail);
	});
	if (!held) throw Error("another page or worker uses the files " + name);
	let disk: BrowserDisk | undefined;
	try {
		const root = (await navigator.storage.getDirectory()) as unknown as Folder;
		disk = new BrowserDisk(await (await root.getDirectoryHandle("duoryn", { create: true })).getDirectoryHandle(name, { create: true }), spare);
		await disk.start();
	} catch (error) {
		try {
			await disk?.end();
		} finally {
			free();
			await freed;
		}
		throw Error("cannot open the files " + name + ": " + (error as Error).message);
	}
	const own = disk;
	return {
		...site(own),
		// Without a new file the next call that needs one gets an error, so nothing is lost here.
		rest: () => void own.refill()?.catch(() => {}),
		async close() {
			try {
				await own.end();
			} finally {
				free();
				await freed;
			}
		},
	};
}
