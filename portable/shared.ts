// Shared memory with the addresses of Linux. A page takes memory when somebody writes to it, so a
// program can spread its data over terabytes.
//
// The translated code finds a page in a table in linear memory. An entry has the number of the
// page above 21 bits, then 1 for a page that can only be read as it is, and in the low 20 bits
// the number of its place. The product with a constant tells where to look first, and the entry
// stands there or in one of the next slots, before the first empty one. Three cells at tableAt
// have the place of the table, its size in bytes less 8, and how far to shift the product.
import { FILLS, LOOK, MOVES, SPLIT, argumentBytes, sharedAt, spread } from "./layout";

// Linear memory, as the host hands it out
export type Room = { memory: WebAssembly.Memory; top: number; low(at: number): number; map(bytes: number): number; unmap(at: number, bytes: number): number };

// A file that stands in shared memory, page by page. The same page has one place, however often
// it is there. What the program changes goes to the file at the next flush.
export interface Backing {
	// How many bytes the file has now
	size(): number;
	load(at: number, into: Uint8Array): void;
	save(at: number, from: Uint8Array): void;
	// Whether it lives on a disk, so that its pages can leave the memory
	leaves: boolean;
}
type Mapped = { file: Backing; pages: Map<number, { place: number; at: Set<number> }>; dirty: Set<number> };
type Range = { first: number; end: number; from: number; mapped: Mapped };

const block = 64;
const readOnly = 1n << 20n;
// What stands in the slot of a page that is gone
const gone = 1n;

export class Shared {
	private places = new Map<number, number>();
	private free: number[] = [];
	private table = 0;
	private slots = 0;
	private used = 0;
	private ranges: Range[] = [];
	private files = new Map<Backing, Mapped>();
	private readonly tableAt: number;
	// A page of zeros for all that nobody has written, and room for a value over the end of a page
	private readonly zeros: number;
	private readonly across: number;
	constructor(private readonly room: Room) {
		this.tableAt = room.top + argumentBytes;
		this.zeros = this.tableAt + 4096;
		this.across = this.zeros + 4096;
	}
	private view() {
		return new DataView(this.room.memory.buffer);
	}
	private bytes() {
		return new Uint8Array(this.room.memory.buffer);
	}
	private map(bytes: number) {
		const at = this.room.map(bytes);
		if (at < 0) throw Error("no memory for another page of the shared memory, the limit is " + this.room.memory.buffer.byteLength + " bytes");
		return at;
	}
	// The program calls shareMemory or mapShared.
	begin() {
		if (!this.table) this.rebuild();
	}
	// A table with room for all pages that have a place. Empty pages get their entries again.
	private rebuild() {
		let slots = 4096;
		while (slots < 4 * this.places.size) slots *= 2;
		if (slots !== this.slots) {
			const next = this.map(8 * slots);
			if (this.table) this.room.unmap(this.table, 8 * this.slots);
			this.table = next;
			this.slots = slots;
			const view = this.view();
			view.setUint32(this.tableAt, next, true);
			view.setUint32(this.tableAt + 4, 8 * slots - 8, true);
			view.setBigUint64(this.tableAt + 8, BigInt(64 - Math.log2(slots)), true);
		} else this.bytes().fill(0, this.table, this.table + 8 * slots);
		this.used = 0;
		for (const [page, place] of this.places) this.note(page, place, !!this.range(page) && !this.isDirty(page));
	}
	private slot(page: number) {
		const view = this.view();
		let i = Number(BigInt.asUintN(64, BigInt(page) * spread) >> BigInt(64 - Math.log2(this.slots)));
		for (;; i = (i + 1) % this.slots) {
			const entry = view.getBigUint64(this.table + 8 * i, true);
			if (entry === 0n || Number(entry >> 21n) === page) return { at: this.table + 8 * i, entry };
		}
	}
	private note(page: number, place: number, reads: boolean) {
		if (2 * this.used >= this.slots) this.rebuild();
		const { at, entry } = this.slot(page);
		if (!entry) this.used++;
		const next = (BigInt(page) << 21n) | (reads ? readOnly : 0n) | BigInt(place / 4096);
		this.view().setBigUint64(at, next, true);
		return next;
	}
	private forget(page: number) {
		const { at, entry } = this.slot(page);
		if (entry) this.view().setBigUint64(at, gone, true);
	}
	// A page of zeros in linear memory
	private take(): number {
		if (!this.free.length) {
			let at = this.room.map(block * 4096);
			if (at < 0 && this.evict() >= 16) return this.take();
			if (at < 0) at = this.map(block * 4096);
			for (let i = block - 1; i >= 0; i--) this.free.push(at + 4096 * i);
			return this.free.pop()!;
		}
		const at = this.free.pop()!;
		this.bytes().fill(0, at, at + 4096);
		return at;
	}
	// The place of a page
	private find(page: number, writes: boolean) {
		let place = this.places.get(page);
		const range = this.ranges.length ? this.range(page) : undefined;
		if (range) return this.filePage(range, page, writes);
		if (place !== undefined) return place;
		if (!writes) {
			this.note(page, this.zeros, true);
			return this.zeros;
		}
		place = this.take();
		this.note(page, place, false);
		this.places.set(page, place);
		return place;
	}
	private range(page: number) {
		return this.ranges.find((r) => page >= r.first && page < r.end);
	}
	private isDirty(page: number) {
		const range = this.range(page);
		return !!range?.mapped.dirty.has(page - range.first + range.from);
	}
	private filePage({ first, from, mapped }: Range, page: number, writes: boolean) {
		const n = page - first + from;
		let one = mapped.pages.get(n);
		if (!one) {
			if (n * 4096 >= mapped.file.size()) throw Error("a file in the shared memory has become shorter than the part of it that is used here");
			const place = this.take();
			mapped.file.load(n * 4096, this.bytes().subarray(place, place + 4096));
			mapped.pages.set(n, (one = { place, at: new Set() }));
		}
		if (writes) mapped.dirty.add(n);
		if (!one.at.has(page) || writes) this.note(page, one.place, !mapped.dirty.has(n));
		one.at.add(page);
		this.places.set(page, one.place);
		return one.place;
	}
	private leave(mapped: Mapped, n: number) {
		const one = mapped.pages.get(n)!;
		for (const page of one.at) {
			this.places.delete(page);
			this.forget(page);
		}
		mapped.pages.delete(n);
		this.free.push(one.place);
	}
	// Give back the places of all pages that stand in a file as well.
	private evict() {
		let count = 0;
		for (const [file, mapped] of this.files) {
			if (!file.leaves) continue;
			this.flush(file);
			count += mapped.pages.size;
			for (const n of [...mapped.pages.keys()]) this.leave(mapped, n);
		}
		return count;
	}
	// Whether some part of a file stands in the memory now
	uses(file: Backing) {
		return this.ranges.some((r) => r.mapped.file === file);
	}
	// Put a part of a file at an address.
	put(file: Backing, start: number, a: number, count: number) {
		this.begin();
		this.takeBack(a, count);
		let mapped = this.files.get(file);
		if (!mapped) this.files.set(file, (mapped = { file, pages: new Map(), dirty: new Set() }));
		this.ranges.push({ first: a / 4096, end: (a + count) / 4096, from: start / 4096, mapped });
	}
	// Whatever stands here goes, and the place has zeros again.
	takeBack(a: number, count: number) {
		const first = a / 4096, end = first + count / 4096, touched = this.ranges.filter((r) => r.first < end && r.end > first);
		for (const r of touched) this.flush(r.mapped.file);
		this.drop(a, count, true);
		this.ranges = this.ranges.flatMap((r) => {
			if (!touched.includes(r)) return [r];
			const parts = [{ ...r, end: Math.min(r.end, first) }, { ...r, first: Math.max(r.first, end), from: r.from + Math.max(0, end - r.first) }];
			return parts.filter((p) => p.first < p.end);
		});
		for (const { mapped } of touched) {
			for (const [n, { at }] of [...mapped.pages]) if (!at.size) this.leave(mapped, n);
			if (!this.uses(mapped.file)) this.files.delete(mapped.file);
		}
	}
	// Bring the changes of a file, or of all of them, to where the files are.
	flush(only?: Backing) {
		for (const [file, mapped] of this.files) {
			if (only && file !== only) continue;
			for (const n of [...mapped.dirty].sort((a, b) => a - b)) {
				const { place, at } = mapped.pages.get(n)!, size = Math.min(4096, file.size() - n * 4096);
				if (size > 0) file.save(n * 4096, this.bytes().subarray(place, place + size));
				mapped.dirty.delete(n);
				// The next change has to come by here again.
				for (const page of at) this.note(page, place, true);
			}
		}
	}
	// Somebody reads or writes the file itself. Its pages in memory are what counts.
	overlay(file: Backing, start: number, data: Uint8Array, writes: boolean) {
		const mapped = this.files.get(file);
		if (!mapped) return;
		for (let n = Math.floor(start / 4096); n * 4096 < start + data.length; n++) {
			const one = mapped.pages.get(n);
			if (!one) continue;
			const from = Math.max(start, n * 4096), to = Math.min(start + data.length, (n + 1) * 4096);
			const here = this.bytes().subarray(one.place + from - n * 4096, one.place + to - n * 4096), there = data.subarray(from - start, to - start);
			if (writes) here.set(there);
			else there.set(here);
		}
	}
	// The file ends here now.
	cut(file: Backing, size: number) {
		const mapped = this.files.get(file);
		if (!mapped) return;
		for (const [n, { place }] of [...mapped.pages]) {
			if (n * 4096 >= size) {
				mapped.dirty.delete(n);
				this.leave(mapped, n);
			} else if ((n + 1) * 4096 > size) this.bytes().fill(0, place + size - n * 4096, place + 4096);
		}
	}
	// The parts of a range in linear memory, one for each page
	*parts(a: number, count: number, writes: boolean) {
		for (let at = a; at < a + count; ) {
			const n = Math.min(a + count - at, 4096 - (at % 4096));
			const place = this.find(Math.floor(at / 4096), writes) + (at % 4096);
			yield this.bytes().subarray(place, place + n);
			at += n;
		}
	}
	// Read or write at any address.
	copy(a: number, count: number) {
		if (!isShared(a)) return this.bytes().slice(this.room.low(a), (this.room.low(a)) + count);
		const out = new Uint8Array(count);
		let at = 0;
		for (const part of this.parts(a, count, false)) {
			out.set(part, at);
			at += part.length;
		}
		return out;
	}
	write(a: number, data: Uint8Array) {
		if (!isShared(a)) return this.bytes().set(data, this.room.low(a));
		let at = 0;
		for (const part of this.parts(a, data.length, true)) {
			part.set(data.subarray(at, at + part.length));
			at += part.length;
		}
	}
	// Give whole pages back. Those of a file become zeros there, unless only their place goes.
	drop(a: number, count: number, leaves = false) {
		const first = Math.floor(a / 4096), end = first + count / 4096;
		const one = (page: number) => {
			const place = this.places.get(page), range = this.range(page);
			if (range && !leaves) {
				const at = this.filePage(range, page, true);
				this.bytes().fill(0, at, at + 4096);
				return;
			}
			if (place === undefined) return;
			this.places.delete(page);
			this.forget(page);
			if (range) range.mapped.pages.get(page - range.first + range.from)!.at.delete(page);
			else this.free.push(place);
		};
		if (end - first < this.places.size || (!leaves && this.ranges.some((r) => r.first < end && r.end > first))) for (let page = first; page < end; page++) one(page);
		else for (const page of [...this.places.keys()]) if (page >= first && page < end) one(page);
	}
	// What the translated code asks for, see translate.ts
	call(op: number, a: number, b: bigint, c: number, d: number): bigint {
		if (op === LOOK) return BigInt(this.find(Math.floor(a / 4096), b === 1n) / 4096);
		if (op === SPLIT) {
			let at = this.across;
			for (const part of this.parts(a, Number(b), false)) {
				this.bytes().set(part, at);
				at += part.length;
			}
			return BigInt(this.across);
		}
		if (op === MOVES) {
			// The parts can overlap, so all is read first.
			this.write(a, this.copy(Number(b), c));
			return 0n;
		}
		if (op !== FILLS) throw Error("Unknown operation " + op + " of the shared memory.");
		const word = new Uint8Array(BigUint64Array.of(BigInt.asUintN(64, b)).buffer);
		let at = 0;
		for (const part of this.parts(a, c * d, true)) {
			if (d === 1 || b === 0n) part.fill(word[0]!);
			else for (let i = 0; i < part.length; i++) part[i] = word[(at + i) % 8]!;
			at += part.length;
		}
		return 0n;
	}
}
export const isShared = (a: number) => a >= sharedAt;
