// Translates the machine code of a Duoryn executable to WebAssembly.
//
// The input always comes from the Duoryn compiler: the instructions of its
// encoder and the routines in src/machine.s. The decoder knows those x86-64
// instructions and refuses any other. It follows calls and jumps from the entry
// point, so data between the code is never read as instructions.
//
// Each function becomes one of WebAssembly, with its registers as locals. Those
// that it reads before it writes them are its parameters, and those that a
// caller reads afterwards are its results. Jumps become blocks and loops along
// the tree of dominators. The stack frames stand in linear memory, at the same
// place as on Linux and with return addresses. A message about a failure
// therefore names the same file, line and callers.
//
// Every instruction is read twice: first to find the ways, the registers and the
// flags that somebody needs, and then to write what is left of it.
import { FILLS, LOOK, MOVES, SPLIT, argumentBytes, firstCode, fixedBytes, globalsAt, loaded, sharedAt, spread, topOf, usual, workspaceAt } from "./layout";
import { seals } from "./seals";

type Code = number[];
const u = (n: number) => {
	const bytes = [];
	do {
		const low = n & 127;
		n >>>= 7;
		bytes.push(low | (n ? 128 : 0));
	} while (n);
	return bytes;
};
function signed(n: bigint) {
	const bytes = [];
	for (;;) {
		const b = Number(n & 127n);
		n >>= 7n;
		if (n === (b & 64 ? -1n : 0n)) return [...bytes, b];
		bytes.push(b | 128);
	}
}
const vec = (bytes: Code) => u(bytes.length).concat(bytes);
const section = (id: number, bytes: Code) => [id].concat(vec(bytes));
const text = (name: string) => vec(Array.from(new TextEncoder().encode(name)));
const i32 = (n: number) => [0x41, ...signed(BigInt(n))];
const i64 = (n: bigint | number) => [0x42, ...signed(BigInt.asIntN(64, BigInt(n)))];
const f64 = (n: number) => [0x44, ...new Uint8Array(new Float64Array([n]).buffer)];

const RAX = 0, RCX = 1, RDX = 2, RBX = 3, RSP = 4, RBP = 5, RSI = 6, RDI = 7, XMM = 16;
// More locals: the operands and the result of the last operation that sets the
// flags, its carry, a rest and two Floats
const FA = 32, FB = 33, FR = 34, FC = 35, T = 36, FX = 37, FY = 38;
// An address and the value for it, which can be a vector
const PLACE = 39, VALUE = 40, WIDE = 41;
// Where the call of this function stands in the program. See enter.
const BACK = 42;
const bit = (r: number) => 1 << r;
const setOf = (...registers: number[]) => registers.reduce((all, r) => all | bit(r), 0);
const listed = new Map<number, readonly number[]>();
const registers = (set: number) => {
	let all = listed.get(set);
	if (!all) listed.set(set, (all = Array.from({ length: 32 }, (_, r) => r).filter((r) => set & bit(r))));
	return all;
};
// The parts of a module, each as bytes of its own, because all in one list would take too long
const joined = (parts: Uint8Array[]) => {
	const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
	let at = 0;
	for (const p of parts) {
		all.set(p, at);
		at += p.length;
	}
	return all;
};
const large = (id: number, parts: Code[]) => {
	const count = u(parts.length), size = parts.reduce((n, p) => n + p.length, count.length);
	return [[id, ...u(size), ...count], ...parts].map((p) => Uint8Array.from(p));
};
// The registers in which values pass to a function and back
const PASSED = setOf(RSP, RBP, RCX, RDX, RSI, RDI, 8, 9) | (255 << XMM);
const RESULTS = setOf(RAX, RDX, XMM);
// A function that others call by its address takes one value and gives one back.
const HANDLER = setOf(RSP, RBP, RDI);

type Memory = { base: number; index: number; scale: number; disp: number; fixed: boolean };
type Operand = number | Memory;
// What the flags come from, with the second operand when it is a constant of 64
// bits. A comparison also has the code of its operands.
type Flags = { kind: string; w: number; by?: bigint | undefined; left?: Code | undefined; right?: Code | undefined };
type Step = {
	at: number;
	next: number;
	code: Code;
	before: Flags;
	after: Flags;
	reads: number;
	// Those of them that it reads only to keep their upper half
	upper: number;
	writes: number;
	// It changes nothing but registers and flags.
	pure: boolean;
	// The place in the frame that it reads or writes
	frame?: number | undefined;
	sets?: boolean;
	// The condition that it asks for
	asks?: number;
	target?: number;
	callee?: Fn;
	// It goes to its callee only when the condition holds, and never comes back.
	leaves?: boolean;
	// Nothing follows, because the function returns here or cannot go on.
	end?: boolean;
	returns?: boolean;
	// For the look after shared addresses: the registers whose content it uses, other than for an
	// address, whether it makes such an address, and whether it reads or writes the frame (1) or
	// other memory (2)
	uses: number;
	born: boolean;
	loads: number;
	saves: number;
	// The registers that can hold such an address in front of it
	far: number;
};
// The instructions from a goal of jumps to the next one or to an end
class Run {
	steps: Step[] = [];
	next?: Run | undefined;
	from: Run[] = [];
	order = -1;
	above?: Run | undefined;
	below: Run[] = [];
	loop = false;
	// What is needed at its start: registers that an instruction reads, those that a
	// return passes on, and the flags
	live = 0;
	given = 0;
	flags = false;
	// Those of which it needs the lower half
	low = 0;
	// The registers that can hold an address of shared memory
	far = 0;
	// The same for the places in the frame, with the bits of Fn.slots
	held = 0;
}
class Fn {
	steps = new Map<number, Step>();
	goals: Set<number>;
	runs = new Map<number, Run>();
	order: Run[] = [];
	callers = new Set<Fn>();
	callees = new Set<Fn>();
	// The ways behind calls of this function. Nobody goes there before it returns.
	waiting: [Fn, number][] = [];
	returns = false;
	changes = 0;
	// The registers that it reads, those that it can give back as they came, like a
	// function that returns its parameter, and its results
	needs = 0;
	hands = 0;
	gives = 0;
	// Its number among those that are called by their address
	pointer = 0;
	// Some vector register holds more than a Float.
	packed = false;
	// The registers that it gives back as they were, and the stores that keep them
	kept = 0;
	keeps = new Set<number>();
	// The registers that can hold an address of shared memory at its start and at its end, the
	// places in its frame that can have one, and whether one can wait on the stack
	enters = 0;
	exits = 0;
	slots = new Map<number, number>();
	waits = false;
	constructor(readonly at: number, readonly index: number) {
		this.goals = new Set([at]);
	}
}

const unknown: Flags = { kind: "unknown", w: 8 };
const add = 0x7c, sub = 0x7d, mul = 0x7e, and = 0x83, or = 0x84, xor = 0x85, shl = 0x86, sar = 0x87, shr = 0x88;
const eq = 0x51, ne = 0x52, lt = 0x53, ltu = 0x54, gt = 0x55, gtu = 0x56, le = 0x57, leu = 0x58, ge = 0x59, geu = 0x5a;
const not = 0x45, zero = 0x50, wrap = 0xa7, widen = 0xad, stop = 0x00, empty = 0x40;
const minimum = i64(-(1n << 63n));
const simd = (op: number, ...rest: number[]) => [0xfd, ...u(op), ...rest];
const names = ["add", "or", "adc", "sbb", "and", "sub", "xor", "cmp"];
const trim = (w: number) => (w === 8 ? [] : [...i64((1n << BigInt(8 * w)) - 1n), and]);
const extend = (w: number) => (w === 8 ? [] : [w === 4 ? 0xc4 : w === 2 ? 0xc3 : 0xc2]);
const constant = (n: bigint, w: number) => i64(BigInt.asUintN(8 * w, n));
const loads: Record<number, number> = { 8: 0x29, 4: 0x35, 2: 0x33, 1: 0x31 };
const stores: Record<number, number> = { 8: 0x37, 4: 0x3e, 2: 0x3d, 1: 0x3c };
// How __moveCode of src/machine.s begins behind its parameters, and its size. The module has a
// function in its place.
const copies = [0x48, 0x83, 0xf9, 16, 0x77, 0x5a, 0x83, 0xf9, 8, 0x72, 0x15, 0x48, 0x8b, 0x06, 0x48, 0x8b, 0x54, 0x0e, 0xf8];
const copySize = 0x0314 - 8;
// Functions of the module itself, behind the import
const SYS = 0, HIGH = 1, SWAP = 2, FILL = 3, MISFIT = 4, SEEN = 5, CHANGED = 6, PUT = 7, PUT_WIDE = 8, COPY = 9, MOVE = 10, LIMBS = 11, INVERSE = 12, SWAP_IF = 13, PICK = 14, SEALS = 15;
// The routines of scripts/ciphers.s that stand in the module and not in the host
const inModule = new Map([[14, LIMBS], [15, INVERSE], [16, SWAP_IF], [17, PICK]]), sealed = Object.values(seals), FIRST = SEALS + sealed.length;
Object.keys(seals).forEach((id, i) => inModule.set(Number(id), SEALS + i));

class Image {
	view: DataView;
	functions = new Map<number, Fn>();
	pointers: Fn[] = [];
	// The routines of the module that the program needs
	private used = new Set<number>();
	ways: [Fn, number, Flags][] = [];
	types = new Map<string, number>();
	typeCode: Code = [];
	readonly top: number;
	readonly mask: number;
	constructor(private bytes: Uint8Array, private readonly memory: number) {
		this.top = topOf(bytes.length);
		this.mask = memory > usual ? -1 : 0x0fffffff;
		this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
		if (bytes.length < 300 || this.view.getUint32(0, true) !== 0x464c457f ||
			this.view.getUint32(24, true) !== loaded + firstCode || this.view.getUint32(96, true) !== bytes.length)
			throw Error("Unexpected Duoryn executable format.");
		const end = this.mask === -1 ? globalsAt : this.workspace ? workspaceAt & this.mask : memory;
		if (this.top + fixedBytes > end) throw Error("This program is too large for " + memory / 1024 / 1024 + " MiB of memory, allow it more with --max-memory.");
	}
	get workspace() {
		return this.view.getUint32(48, true) === 1;
	}
	unsupported(at: number): never {
		const bytes = Array.from(this.bytes.slice(at, at + 12), (x) => x.toString(16).padStart(2, "0"));
		throw Error("Unsupported Duoryn instruction at " + at + " (" + bytes.join(" ") + ").");
	}

	// ---- the instruction and the function at work ----
	at = 0;
	pc = 0;
	before = unknown;
	// The registers that the instruction reads before it writes them, and whether
	// it changes nothing else
	reads = 0;
	upper = 0;
	writes = 0;
	pure = true;
	// The place behind the distance to some data, where the instruction has to end
	behind = 0;
	frame: number | undefined;
	// Whether anybody asks for the flags behind it, and for which registers
	quiet = false;
	wanted = -1;
	f!: Fn;
	parameters = 0;
	places: (number | undefined)[] = [];
	kinds: number[] = [];
	byte() {
		return this.view.getUint8(this.pc++);
	}
	short() {
		return this.view.getInt8(this.pc++);
	}
	word() {
		this.pc += 4;
		return this.view.getInt32(this.pc - 4, true);
	}
	local(r: number) {
		const known = this.places[r];
		if (known !== undefined) return known;
		this.kinds.push(r === WIDE || (r >= XMM && r < FA && this.f.packed) ? 0x7b : (r >= XMM && r < FA) || r === FX || r === FY ? 0x7c : 0x7e);
		return (this.places[r] = this.parameters + this.kinds.length - 1);
	}
	get(r: number) {
		return [0x20, this.local(r)];
	}
	set(r: number) {
		return [0x21, this.local(r)];
	}
	tee(r: number) {
		return [0x22, this.local(r)];
	}
	// Keep a value for the flags, when somebody asks for them.
	keep(r: number) {
		return this.quiet ? [] : this.tee(r);
	}
	from(r: number) {
		if (!(this.writes & bit(r))) this.reads |= bit(r);
		if (!this.addressing) this.uses |= bit(r);
		return this.get(r);
	}
	into(r: number) {
		this.writes |= bit(r);
		return this.set(r);
	}
	step(code: Code, more: Partial<Step> = {}): Step {
		if (this.behind && this.behind !== this.pc) this.unsupported(this.at);
		return { at: this.at, next: this.pc, code, before: this.before, after: this.before, reads: this.reads, upper: this.upper, writes: this.writes, pure: this.pure, frame: this.frame, uses: this.uses, born: this.born, loads: this.loads, saves: this.saves, far: -1, ...more };
	}
	sets(code: Code, after: Flags, more: Partial<Step> = {}) {
		return this.step(code, { after, sets: true, ...more });
	}
	// The program never comes here.
	nothing() {
		this.pure = false;
		return this.step([stop], { end: true });
	}

	// ---- operands ----
	modrm(rex: number): { reg: number; rm: Operand } {
		const m = this.byte(), mod = m >> 6;
		const reg = ((m >> 3) & 7) | (rex & 4 ? 8 : 0);
		if (mod === 3) return { reg, rm: (m & 7) | (rex & 1 ? 8 : 0) };
		const o: Memory = { base: m & 7, index: -1, scale: 0, disp: 0, fixed: false };
		if (o.base === 4) {
			const s = this.byte();
			o.scale = s >> 6;
			o.index = ((s >> 3) & 7) | (rex & 2 ? 8 : 0);
			if (o.index === 4) o.index = -1;
			o.base = s & 7;
			if (o.base === 5 && mod === 0) {
				o.base = -1;
				o.disp = this.word();
			} else if (rex & 1) o.base |= 8;
		} else if (o.base === 5 && mod === 0) {
			// Data behind the code, which never changes
			o.base = -1;
			o.fixed = true;
			o.disp = this.word();
			o.disp += loaded + this.pc;
			this.behind = this.pc;
		} else if (rex & 1) o.base |= 8;
		if (mod === 1) o.disp = this.short();
		if (mod === 2) o.disp = this.word();
		return { reg, rm: o };
	}
	// Whether the program has shared memory, and an operand can be a part of it
	shared = false;
	far(o: Memory) {
		if (!this.shared || o.fixed || o.base === RSP || o.base === RBP) return false;
		return ((o.base >= 0 ? bit(o.base) : 0) | (o.index >= 0 ? bit(o.index) : 0)) & this.now;
	}
	// What the instruction uses for the look after shared addresses, see findFar
	uses = 0;
	born = false;
	loads = 0;
	saves = 0;
	now = -1;
	addressing = false;
	offset = 0;
	kind(o: Memory) {
		return o.base === RSP || o.base === RBP ? 1 : 2;
	}
	// The whole address, and whether it is an ordinary one
	whole(o: Memory): Code {
		const out: Code = [];
		this.addressing = true;
		if (o.base >= 0) out.push(...this.from(o.base));
		if (o.index >= 0) {
			out.push(...this.from(o.index));
			if (o.scale) out.push(...i64(o.scale), shl);
			if (o.base >= 0) out.push(add);
		}
		if (o.disp) out.push(...i64(o.disp), add);
		this.addressing = false;
		return out;
	}
	near(): Code {
		return [...this.get(PLACE), ...i64(44), shr, zero];
	}
	inside(): Code {
		return [...this.get(PLACE), ...inside(this.mask)];
	}
	// Write a value of w bytes, 16 for a vector and 0 for a Float.
	store(o: Memory, w: number, value: Code): Code {
		this.saves = this.kind(o);
		const code = w === 16 ? simd(11) : [w ? stores[w]! : 0x39], op = [...code, 0, 0];
		if (!this.far(o)) return [...this.address(o), ...value, ...code, 0, ...u(this.offset)];
		const held = w === 16 ? WIDE : VALUE, back = w ? [] : [0xbf];
		return [
			...this.whole(o), ...value, ...(w ? [] : [0xbd]), ...this.set(held), ...this.set(PLACE), ...this.near(),
			0x04, empty, ...this.inside(), ...this.get(held), ...back, ...op,
			0x05, ...this.get(PLACE), ...this.get(held), ...(w === 16 ? [0x10, PUT_WIDE] : [...i32(w || 8), 0x10, PUT]), 0x0b,
		];
	}
	// The place in linear memory, for reading w bytes when it can be in shared memory. The
	// instruction that reads or writes there adds the offset. Then the part without it must lie in
	// the same area of the program, which holds for all that Duoryn makes. Otherwise the module
	// ends with an access outside of its memory.
	address(o: Memory, w = 0): Code {
		if (w) this.loads = this.kind(o);
		this.offset = 0;
		if (w && this.far(o))
			return [...this.whole(o), ...this.set(PLACE), ...this.near(), 0x04, 0x7f, ...this.inside(), 0x05, ...this.get(PLACE), ...i32(w), 0x10, SEEN, 0x0b];
		const out: Code = [];
		this.addressing = true;
		if (o.base >= 0) out.push(...this.from(o.base), wrap);
		if (o.index >= 0) {
			out.push(...this.from(o.index), wrap);
			if (o.scale) out.push(...i32(o.scale), 0x74);
			if (o.base >= 0) out.push(0x6a);
		}
		this.addressing = false;
		if (o.base === RBP && o.index < 0) this.frame = o.disp;
		if (!out.length) return i32(o.disp & this.mask);
		if (o.disp > 0 && o.disp < 65536) this.offset = o.disp;
		else if (o.disp) out.push(...i32(o.disp), 0x6a);
		if (o.base !== RSP && o.base !== RBP) out.push(...inside(this.mask).slice(1));
		if (strict.on && this.shared) return [...this.whole(o), ...this.set(PLACE), ...this.near(), 0x45, 0x04, empty, stop, 0x0b, ...out];
		return out;
	}
	low(r: number, rex: number) {
		// Without a REX prefix these numbers mean the second byte of a register.
		if (r > 3 && r < 8 && !rex) this.unsupported(this.at);
		return r;
	}
	// A value of w bytes, extended with zeros
	read(o: Operand, w: number, rex = 1): Code {
		if (typeof o === "number") return [...this.from(w === 1 ? this.low(o, rex) : o), ...trim(w)];
		if (o.fixed && w === 8) return i64(this.view.getBigInt64(o.disp - loaded, true));
		return [...this.address(o, w), loads[w]!, 0, ...u(this.offset)];
	}
	// The code must leave a value whose upper bytes are zero.
	write(o: Operand, w: number, value: Code, rex = 1): Code {
		if (typeof o !== "number") {
			this.pure = false;
			return this.store(o, w, value);
		}
		const r = w === 1 ? this.low(o, rex) : o;
		if (w >= 4) return [...value, ...this.into(r)];
		return [...this.from(r), ...i64(w === 1 ? -256 : -65536), and, ...value, or, ...this.into(r)];
	}
	push(value: Code): Code {
		this.pure = false;
		this.saves = 1;
		const top = [...this.from(RSP), ...i64(8), sub, ...this.tee(RSP), wrap];
		this.writes |= bit(RSP);
		return [...top, ...value, 0x37, 0, 0];
	}
	pop(): Code {
		this.loads = 1;
		return [...this.from(RSP), wrap, 0x29, 0, 0, ...this.set(T), ...this.drop(1), ...this.get(T)];
	}
	drop(words: number): Code {
		return [...this.from(RSP), ...i64(8 * words), add, ...this.into(RSP)];
	}
	// A Float in a vector register or in memory
	float(o: Operand): Code {
		if (typeof o === "number") return [...this.from(XMM + o), ...(this.f.packed ? simd(0x21, 0) : [])];
		if (o.fixed) return [0x44, ...this.bytes.subarray(o.disp - loaded, o.disp - loaded + 8)];
		return [...this.address(o, 8), 0x2b, 0, ...u(this.offset)];
	}
	// Put a Float into the low half of a vector register.
	setFloat(r: number, value: Code): Code {
		if (!this.f.packed) return [...value, ...this.into(XMM + r)];
		this.upper = bit(XMM + r) & ~this.reads;
		return [...this.from(XMM + r), ...value, ...simd(0x22, 0), ...this.into(XMM + r)];
	}
	// All 16 bytes of a vector register, or bytes from memory with zeros behind them
	vector(o: Operand, bytes = 16): Code {
		if (typeof o === "number") return this.from(XMM + o);
		return [...this.address(o, bytes), ...simd(bytes === 16 ? 0 : bytes === 8 ? 0x5d : 0x5c, 0, ...u(this.offset))];
	}

	// ---- flags ----
	condition(cc: number): Code {
		const f = this.before, test = cc & 14, w = f.w;
		const left = () => f.left ?? this.get(FA), right = () => f.right ?? this.get(FB), result = () => f.left ?? this.get(FR);
		// The comparison for a condition or the one for its opposite
		const pick = (yes: number, no: number) => (cc & 1 ? no : yes);
		const negate = (code: Code) => (cc & 1 ? [...code, not] : code);
		const sign = (value: Code, size: number) => [...value, ...extend(size), ...i64(0), pick(lt, ge)];
		const overflow = (x: Code, y: Code) => sign([...x, ...y, and], w);
		if (f.kind === "sub") {
			const pair = [...left(), ...right()];
			if (test === 0) {
				if (f.by !== undefined) return [...pair, sub, ...left(), f.by < 0n ? pick(lt, ge) : pick(gt, le)];
				return overflow([...pair, xor], [...left(), ...pair, sub, xor]);
			}
			if (test === 2) return [...pair, pick(ltu, geu)];
			if (test === 4) return [...pair, pick(eq, ne)];
			if (test === 6) return [...pair, pick(leu, gtu)];
			if (test === 8) return sign([...pair, sub], w);
			if (test > 10) return [...left(), ...extend(w), ...right(), ...extend(w), test === 12 ? pick(lt, ge) : pick(le, gt)];
		} else if (f.kind === "add") {
			const sum = this.get(FR);
			if (test === 0) {
				if (f.by !== undefined) return [...sum, ...this.get(FA), f.by < 0n ? pick(gt, le) : pick(lt, ge)];
				return overflow([...this.get(FA), ...sum, xor], [...this.get(FB), ...sum, xor]);
			}
			if (test === 2) return [...sum, ...this.get(FA), pick(ltu, geu)];
			if (test === 4) return negate([...sum, zero]);
		} else if (f.kind === "adc") {
			// With a carry that came in, an equal result has one going out as well.
			const pair = [...this.get(FR), ...this.get(FA)];
			if (test === 2) return [...pair, pick(leu, gtu), ...pair, pick(ltu, geu), ...this.get(FC), wrap, 0x1b];
		} else if (f.kind === "count") {
			if (test === 4) return negate([...this.get(FR), zero]);
			if (test === 8) return sign(this.get(FR), w);
		} else if (f.kind === "logic") {
			if (test === 0 || test === 2) return i32(cc & 1);
			if (test === 4 || test === 6) return negate([...result(), zero]);
			if (test === 8 || test === 12) return sign(result(), w);
			if (test === 14) return [...result(), ...extend(w), ...i64(0), pick(le, gt)];
		} else if (f.kind === "imul") {
			// The product of two numbers of 32 bits always fits, and that with a constant
			// for all numbers of a range.
			const pair = [...this.get(FA), ...this.get(FB)], half = i64(1n << 31n), end = 1n << 63n;
			if (test === 0 && f.by !== undefined && f.by > 0n)
				return [...this.get(FA), ...i64(end / f.by), add, ...i64(end / f.by + (end - 1n) / f.by), pick(gtu, leu)];
			if (test === 0)
				return negate([...this.get(FA), ...half, add, ...this.get(FB), ...half, add, or, ...i64(32), shr, zero, 0x04, 0x7f, ...i32(0),
					0x05, ...pair, ...this.get(FR), 0x10, MISFIT, 0x0b]);
		} else if (f.kind === "float") {
			// Every comparison with a value that is not a number sets all three flags.
			const x = f.left ?? this.get(FX), y = f.right ?? this.get(FY), fails = cc & 1 ? [] : [not];
			if (test === 2) return [...x, ...y, 0x66, ...fails];
			if (test === 4) return [...x, ...y, 0x63, ...x, ...y, 0x64, 0x72, ...fails];
			if (test === 6) return [...x, ...y, 0x64, ...fails];
			if (test === 10) return negate([...x, ...x, 0x62, ...y, ...y, 0x62, 0x72]);
		}
		throw Error("Unsupported condition " + cc + " after " + f.kind + " at " + this.at + ".");
	}
	// An instruction that does nothing but setting the flags for two operands
	compares(kind: string, w: number, left: Code, right: Code = []) {
		const [a, b] = kind === "float" ? [FX, FY] : kind === "sub" ? [FA, FB] : [FR];
		return this.sets([...left, ...this.set(a!), ...right, ...(b ? this.set(b) : [])], { kind, w, left, right });
	}
	// One of the eight basic operations
	basic(name: string, w: number, to: Operand, second: Code | bigint, rex: number): Step {
		const left = this.read(to, w, rex), by = typeof second === "bigint" && w === 8 ? second : undefined;
		const right = typeof second === "bigint" ? constant(second, w) : second;
		if (name === "cmp") return this.compares("sub", w, left, right);
		if (name === "and" || name === "or" || name === "xor")
			return this.sets(this.write(to, w, [...left, ...right, name === "and" ? and : name === "or" ? or : xor, ...this.keep(FR)], rex), { kind: "logic", w });
		if (name === "sbb") this.unsupported(this.at);
		const carries = name === "adc", op = name === "sub" ? sub : add;
		const value = [
			...(carries ? [...this.condition(2), widen, ...this.set(FC)] : []), ...left, ...this.keep(FA), ...right, ...this.keep(FB), op,
			...(carries ? [...this.get(FC), add] : []), ...trim(w), ...this.keep(FR),
		];
		return this.sets(this.write(to, w, value, rex), { kind: name, w, by }, carries ? { asks: 2 } : {});
	}
	// Nobody asks for the flags behind a shift.
	shift(op: number, w: number, rm: Operand, n: Code): Step {
		const value = this.read(rm, w);
		if (op === 1 && w === 8) return this.sets(this.write(rm, w, [...value, ...n, 0x8a]), unknown);
		if (op !== 4 && op !== 5 && op !== 7) this.unsupported(this.at);
		return this.sets(this.write(rm, w, [...value, ...(op === 7 ? extend(w) : []), ...n, op === 4 ? shl : op === 5 ? shr : sar, ...trim(w)]), unknown);
	}
	product(reg: number, w: number, left: Code, second: Code | bigint): Step {
		const by = typeof second === "bigint" ? second : undefined, right = typeof second === "bigint" ? i64(second) : second;
		if (w !== 8) return this.sets(this.write(reg, w, [...left, ...right, mul, ...trim(w)]), unknown);
		return this.sets([...left, ...this.keep(FA), ...right, ...this.keep(FB), mul, ...this.keep(FR), ...this.into(reg)], { kind: "imul", w, by });
	}

	// ---- calls ----
	// Between functions a vector register is a Float.
	pass(set: number): Code {
		return registers(set).flatMap((r) => [...this.get(r), ...(r >= XMM && this.f.packed ? simd(0x21, 0) : [])]);
	}
	// The arguments of a call. A function with a stack also gets the return address and puts it
	// there itself, for the list of callers. So each call takes less code.
	enter(set: number, back: number): Code {
		return [...this.pass(set), ...(set & bit(RSP) ? i64(loaded + back) : [])];
	}
	take(set: number): Code {
		return registers(set).slice().reverse().flatMap((r) => [...(r >= XMM && this.f.packed ? simd(0x14) : []), ...this.set(r)]);
	}
	fn(at: number) {
		let f = this.functions.get(at);
		if (!f) {
			f = new Fn(at, FIRST + this.functions.size);
			this.functions.set(at, f);
			this.ways.push([f, at, unknown]);
		}
		return f;
	}
	// The address of a function is its place in the table of the module.
	pointer(at: number) {
		const f = this.fn(at);
		if (!f.pointer) {
			f.pointer = this.pointers.push(f);
			f.needs = HANDLER;
			f.gives = bit(RAX);
		}
		return f.pointer;
	}
	type(needs: number, gives: number) {
		const kinds = (set: number) => registers(set).map((r) => (r >= XMM ? 0x7c : 0x7e));
		return this.shape([...kinds(needs), ...(needs & bit(RSP) ? [0x7e] : [])], kinds(gives));
	}
	shape(from: number[], to: number[]) {
		const code = [0x60, ...vec(from), ...vec(to)], key = code.join();
		if (!this.types.has(key)) {
			this.types.set(key, this.types.size);
			this.typeCode.push(...code);
		}
		return this.types.get(key)!;
	}

	// ---- instructions ----
	instruction(at: number, before: Flags): Step {
		this.pc = this.at = at;
		this.before = before;
		this.reads = this.upper = this.writes = this.behind = this.uses = this.loads = this.saves = 0;
		this.born = false;
		this.pure = true;
		this.frame = undefined;
		if (this.bytes[at] === 0x48 && this.bytes[at + 1] === 0x83 && copies.every((b, i) => this.bytes[at + i] === b)) {
			this.pc = at + copySize;
			this.pure = false;
			const all = [RDI, RSI, RCX].map((r) => this.from(r));
			if (this.shared && this.now & setOf(RDI, RSI)) return this.sets([...all.flat(), 0x10, MOVE], unknown);
			return this.sets([...all.flatMap((code, i) => [...code, ...(i < 2 ? inside(this.mask) : [wrap])]), 0x10, COPY], unknown);
		}
		let wide = false, repeat = 0, marked = false, b = this.byte();
		for (; ; b = this.byte()) {
			if (b === 0x66) wide = true;
			else if (b === 0xf2 || b === 0xf3) repeat = b;
			else if (b === 0x2e) marked = true;
			else if (b !== 0xf0 && b !== 0x36 && b !== 0x3e) break;
		}
		let rex = 0;
		if ((b & 0xf0) === 0x40) {
			rex = b;
			b = this.byte();
		}
		const w = rex & 8 ? 8 : wide ? 2 : 4;
		const number = (size: number) => BigInt(size === 1 ? this.short() : this.word());
		if (b === 0x0f) return this.extended(wide, repeat, rex);
		// Two bytes are only stored.
		if (wide && b !== 0x89 && b !== 0x90) this.unsupported(at);
		// Registers of 32 bytes. This processor has none, see CPUID.
		if (b === 0xc4 || b === 0xc5) return this.nothing();
		if (b < 0x40 && (b & 7) < 6) {
			const name = names[b >> 3]!, size = b & 1 ? w : 1;
			if ((b & 7) > 3) return this.basic(name, size, RAX, number(size), rex);
			const { reg, rm } = this.modrm(rex);
			// The usual way to write zero
			if (name === "xor" && rm === reg && size > 2) return this.sets([...i64(0), ...this.keep(FR), ...this.into(reg)], { kind: "logic", w: size });
			return this.basic(name, size, b & 2 ? reg : rm, this.read(b & 2 ? rm : reg, size, rex), rex);
		}
		if (b >= 0x50 && b < 0x58) return this.step(this.push(this.from((b & 7) | (rex & 1 ? 8 : 0))));
		if (b >= 0x58 && b < 0x60) return this.step([...this.pop(), ...this.into((b & 7) | (rex & 1 ? 8 : 0))]);
		if (b === 0x68 || b === 0x6a) return this.step(this.push(i64(number(b === 0x68 ? 4 : 1))));
		if (b === 0x69 || b === 0x6b) {
			const { reg, rm } = this.modrm(rex);
			return this.product(reg, w, this.read(rm, w), number(b === 0x69 ? 4 : 1));
		}
		if (b >= 0x70 && b < 0x80) return this.jump(b & 15, this.short());
		if (b === 0x80 || b === 0x81 || b === 0x83) {
			const size = b === 0x80 ? 1 : w, { reg, rm } = this.modrm(rex);
			return this.basic(names[reg & 7]!, size, rm, number(b === 0x81 ? 4 : 1), rex);
		}
		if (b === 0x85) {
			const { reg, rm } = this.modrm(rex), value = this.read(rm, w);
			return this.compares("logic", w, rm === reg ? value : [...value, ...this.read(reg, w), and]);
		}
		if (b === 0x87) {
			const { reg, rm } = this.modrm(rex);
			return this.step([...this.read(rm, w), ...this.set(T), ...this.write(rm, w, this.read(reg, w)), ...this.write(reg, w, this.get(T))]);
		}
		if (b === 0x88 || b === 0x89) {
			const size = b === 0x88 ? 1 : w, { reg, rm } = this.modrm(rex);
			return this.step(this.write(rm, size, this.read(reg, size, rex), rex));
		}
		if (b === 0x8b) {
			const { reg, rm } = this.modrm(rex);
			return this.step(this.write(reg, w, this.read(rm, w)));
		}
		if (b === 0x8d) {
			const { reg, rm } = this.modrm(rex);
			if (typeof rm === "number") this.unsupported(at);
			// The compiler marks the address of a function with a prefix.
			if (marked) return this.step([...i64(this.pointer(rm.disp - loaded)), ...this.into(reg)]);
			const out: Code = [];
			if (rm.base >= 0) out.push(...this.from(rm.base));
			if (rm.index >= 0) {
				out.push(...this.from(rm.index));
				if (rm.scale) out.push(...i64(rm.scale), shl);
				if (rm.base >= 0) out.push(add);
			}
			if (!out.length) out.push(...i64(rm.disp));
			else if (rm.disp) out.push(...i64(rm.disp), add);
			return this.step(this.write(reg, w, [...out, ...trim(w)]));
		}
		if (b === 0x90) return this.step([]);
		if (b === 0x98 && w === 8) return this.step([...this.from(RAX), ...extend(4), ...this.into(RAX)]);
		if (b === 0x99 && w === 8) return this.step([...this.from(RAX), ...i64(63), sar, ...this.into(RDX)]);
		if ((b === 0xaa || b === 0xab) && repeat === 0xf3 && (b === 0xaa || w === 8)) {
			this.pure = false;
			const place = this.address({ base: RDI, index: -1, scale: 0, disp: 0, fixed: false });
			const near = b === 0xaa
				? [...place, ...this.read(RAX, 1), wrap, ...this.from(RCX), wrap, 0xfc, 11, 0]
				: [...place, ...this.from(RAX), ...this.from(RCX), wrap, 0x10, FILL];
			const fill = !this.shared || !(this.now & bit(RDI)) ? near : [
				...this.from(RDI), ...this.set(PLACE), ...this.near(), 0x04, empty, ...near, 0x05,
				...i64(FILLS), ...this.get(PLACE), ...this.from(RAX), ...this.from(RCX), ...i64(b === 0xaa ? 1 : 8), ...i64(0), ...i64(0), 0x10, SYS, 0x1a, 0x0b,
			];
			const end = [...this.from(RDI), ...this.from(RCX), ...(b === 0xaa ? [] : [...i64(3), shl]), add, ...this.into(RDI)];
			return this.step([...fill, ...end, ...i64(0), ...this.into(RCX)]);
		}
		if (b === 0xa8 || b === 0xa9) {
			const size = b === 0xa8 ? 1 : w;
			return this.compares("logic", size, [...this.read(RAX, size), ...constant(number(size), size), and]);
		}
		if (b >= 0xb8 && b < 0xc0) {
			if (w === 8) this.pc += 8;
			const n = w === 8 ? this.view.getBigInt64(this.pc - 8, true) : this.word() >>> 0;
			if (n === BigInt(sharedAt)) this.shared = this.born = true;
			return this.step([...i64(n), ...this.into((b & 7) | (rex & 1 ? 8 : 0))]);
		}
		if (b === 0xc1 || b === 0xd1) {
			const { reg, rm } = this.modrm(rex);
			return this.shift(reg & 7, w, rm, i64(b === 0xc1 ? this.byte() : 1));
		}
		if (b === 0xd3) {
			const { reg, rm } = this.modrm(rex);
			return this.shift(reg & 7, w, rm, [...this.from(RCX), ...i64(8 * w - 1), and]);
		}
		if (b === 0xc3) return this.step([...this.pass(this.f.gives), 0x0f], { end: true, returns: true });
		if (b === 0xc6 || b === 0xc7) {
			const size = b === 0xc6 ? 1 : w, { rm } = this.modrm(rex);
			return this.step(this.write(rm, size, constant(number(size), size), rex));
		}
		if (b === 0xc9) {
			const caller = [...this.from(RBP), wrap, 0x29, 0, 0];
			return this.step([...this.from(RBP), ...i64(8), add, ...this.into(RSP), ...caller, ...this.into(RBP)]);
		}
		if (b === 0xe8) {
			this.pure = false;
			const to = this.word() + this.pc, callee = this.fn(to);
			return this.sets([...this.enter(callee.needs | callee.hands, this.pc), 0x10, ...u(callee.index), ...this.take(callee.gives)], unknown, { callee });
		}
		if (b === 0xe9 || b === 0xeb) {
			const way = b === 0xe9 ? this.word() : this.short();
			return this.step([], { target: this.pc + way, end: true });
		}
		if (b === 0xf6 || b === 0xf7) {
			const size = b === 0xf6 ? 1 : w, { reg, rm } = this.modrm(rex), op = reg & 7, value = this.read(rm, size, rex);
			if (op === 0) return this.compares("logic", size, [...value, ...constant(number(size), size), and]);
			if (size !== 8) this.unsupported(at);
			if (op === 2) return this.step(this.write(rm, w, [...value, ...i64(-1), xor]));
			if (op === 3) return this.sets(this.write(rm, w, [...i64(0), ...this.keep(FA), ...value, ...this.keep(FB), sub]), { kind: "sub", w });
			// RDX and RAX get two results. Often only one of them is needed.
			const both = (high: Code, low: Code) => {
				const code = this.wanted & bit(RDX) ? [...high, ...this.set(T)] : [];
				if (this.wanted & bit(RAX)) code.push(...low, ...this.set(RAX));
				if (this.wanted & bit(RDX)) code.push(...this.get(T), ...this.set(RDX));
				this.writes |= setOf(RAX, RDX);
				return code;
			};
			const a = this.get(FA), c = this.from(RAX), start = [...value, ...this.set(FA)];
			if (op === 4) return this.sets([...start, ...both([...a, ...c, 0x10, HIGH], [...a, ...c, mul])], unknown);
			if (op === 5) {
				// The high word of a product with signs
				const high = [...a, ...c, 0x10, HIGH, ...a, ...i64(63), sar, ...c, and, sub, ...c, ...i64(63), sar, ...a, and, sub];
				return this.sets([...start, ...both(high, [...a, ...c, mul])], unknown);
			}
			// RDX only holds the sign of RAX.
			if (op === 7) return this.sets([...start, ...both([...c, ...a, 0x81], [...c, ...a, 0x7f])], unknown);
		}
		if (b === 0xff) {
			const { reg, rm } = this.modrm(rex), op = reg & 7;
			// It goes on with another stack, see __ownStacks. There is only one here.
			if (op === 4) return this.nothing();
			// INC and DEC. Somebody asks at most for zero and the sign.
			if (op < 2) return this.sets(this.write(rm, w, [...this.read(rm, w), ...i64(1), op ? sub : add, ...trim(w), ...this.keep(FR)]), { kind: "count", w });
			if (op === 2) {
				this.pure = false;
				const target = [...this.read(rm, 8), wrap];
				registers(HANDLER).forEach((r) => this.from(r));
				return this.sets([...this.enter(HANDLER, this.pc), ...target, 0x11, ...u(this.type(HANDLER, bit(RAX))), 0, ...this.into(RAX)], unknown);
			}
		}
		return this.unsupported(at);
	}
	jump(cc: number, way: number): Step {
		const target = this.pc + way;
		// Without room on the stack, a function goes to another one that reports it.
		if (this.at > firstCode + 8 && this.view.getUint32(this.at - 8, true) === 0x25243b48) {
			const callee = this.fn(target);
			this.pure = false;
			return this.step([...this.condition(cc), 0x04, empty, ...this.get(RSP), ...i64(8), add, ...this.set(RSP), ...this.pass(callee.needs | callee.hands), ...this.get(BACK), 0x10, ...u(callee.index), stop, 0x0b], { asks: cc, callee, leaves: true });
		}
		return this.step(this.condition(cc), { asks: cc, target });
	}
	// Instructions behind the byte 0f
	extended(wide: boolean, repeat: number, rex: number): Step {
		const b = this.byte(), w = rex & 8 ? 8 : 4;
		if (b === 0x05) {
			// UD2 follows when the program ends here. Then the other registers hold anything.
			const all = this.view.getUint16(this.pc + 3, true) === 0x0b0f ? [RAX, RDI] : [RAX, RDI, RSI, RDX, 10, 8, 9];
			this.pure = false;
			const code = [...all.flatMap((r) => this.from(r)), ...Array(7 - all.length).fill(i64(0)).flat(), 0x10, SYS, ...this.into(RAX)];
			// The runtime only compares an address that the system gives back.
			this.uses = 0;
			return this.sets(code, unknown);
		}
		if (b === 0x0b) return this.nothing();
		if (b >= 0x80 && b < 0x90) return this.jump(b & 15, this.word());
		if (b >= 0xc8 && b < 0xd0 && w === 8) {
			const r = (b & 7) | (rex & 1 ? 8 : 0);
			return this.step([...this.from(r), 0x10, SWAP, ...this.into(r)]);
		}
		// This processor has none of the optional features.
		if (b === 0xa2) return this.step([RAX, RBX, RCX, RDX].flatMap((r) => [...i64(0), ...this.into(r)]));
		if (b === 0x01) return this.nothing();
		const { reg, rm } = this.modrm(rex), same = typeof rm === "number";
		if (b === 0x18) return this.step([]);
		if (b === 0x1f) {
			// Machine code of scripts/ciphers.s stands behind a NOP with its length, its
			// number and its count of arguments. A function takes its place. Any other NOP
			// leaves room in front of a loop.
			const mark = (rm as Memory).disp;
			if (!mark) return this.step([]);
			this.pure = false;
			this.pc += mark & 0xffff;
			const own = inModule.get((mark >> 16) & 255);
			// The program asks for the features first, so it never comes to any other routine.
			if (own) this.used.add(own);
			const call = own ? [...this.from(RSP), wrap, 0x10, own] : [stop, ...i64(0)];
			return this.sets([...call, ...(!own || own === INVERSE || sealed[own - SEALS]?.gives ? this.into(RAX) : []), ...this.drop(mark >>> 24)], unknown);
		}
		if (b >= 0x40 && b < 0x50) return this.step(this.write(reg, w, [...this.read(rm, w), ...this.read(reg, w), ...this.condition(b & 15), 0x1b]), { asks: b & 15 });
		if (b >= 0x90 && b < 0xa0) {
			// Mostly the same register gets the byte extended with zeros.
			const holds = [...this.condition(b & 15), widen], r = rm as number, more = this.bytes[this.pc]!, at = (more & 0xf0) === 0x40 ? this.pc + 1 : this.pc;
			if (same && this.view.getUint16(at, true) === 0xb60f && this.bytes[at + 2] === (0xc0 | ((r & 7) * 9)) && (at > this.pc ? more & 5 : 0) === (r > 7 ? 5 : 0)) {
				this.pc = at + 3;
				return this.step([...holds, ...this.into(r)], { asks: b & 15 });
			}
			return this.step(this.write(rm, 1, holds, rex), { asks: b & 15 });
		}
		if (b === 0xa4 && w === 8) {
			const n = this.byte() & 63;
			return this.sets(this.write(rm, w, [...this.read(rm, w), ...i64(n), shl, ...this.from(reg), ...i64(64 - n), shr, or]), unknown);
		}
		if (b === 0xab || (b === 0xba && (reg & 7) === 5)) {
			// Set a bit. Nobody asks what it was.
			const place = b === 0xab ? [...this.from(reg), ...i64(8 * w - 1), and] : i64(this.byte() & (8 * w - 1));
			return this.sets(this.write(rm, w, [...this.read(rm, w), ...i64(1), ...place, shl, or]), unknown);
		}
		if (b === 0xaf) return this.product(reg, w, this.from(reg), this.read(rm, w));
		if (b === 0xb1) {
			// Nobody shares the memory, so the comparison needs no lock.
			const pair = [...this.read(RAX, w), ...this.set(FA), ...this.read(rm, w), ...this.set(FB), ...this.get(FA), ...this.get(FB), eq];
			return this.sets([...pair, 0x04, empty, ...this.write(rm, w, this.read(reg, w)), 0x05, ...this.get(FB), ...this.into(RAX), 0x0b], { kind: "sub", w });
		}
		if (b === 0xb6) return this.step(this.write(reg, w, this.read(rm, 1, rex)));
		if (b === 0xbc || b === 0xbd) {
			// The first or last bit that is set. The result for zero is undefined, or 64 behind TZCNT.
			const value = this.read(rm, w), result = b === 0xbc ? [...value, 0x7a] : [...i64(63), ...value, 0x79, sub];
			return this.sets(this.write(reg, w, result), unknown);
		}

		const whole = (code: Code) => {
			this.f.packed = true;
			return this.step([...code, ...this.into(XMM + reg)]);
		};
		if (b === 0x28 && same) return this.step([...this.from(XMM + rm), ...this.into(XMM + reg)]);
		if (b === 0x10 && repeat === 0xf2 && !same) {
			return this.step([...(this.f.packed ? this.vector(rm, 8) : this.float(rm)), ...this.into(XMM + reg)]);
		}
		if (b === 0x11 && repeat === 0xf2 && !same) {
			this.pure = false;
			return this.step(this.store(rm, 0, this.float(reg)));
		}
		if ((b === 0x57 || b === 0xef) && rm === reg) return this.step([...i64(0), ...(this.f.packed ? simd(0x12) : [0xbf]), ...this.into(XMM + reg)]);
		if (wide && b === 0x6e && w === 8 && !this.f.packed) return this.step([...this.read(rm, 8), 0xbf, ...this.into(XMM + reg)]);
		if (wide && b === 0x7e && w === 8 && !this.f.packed) return this.step(this.write(rm, 8, [...this.from(XMM + reg), 0xbd]));
		const scalar: Record<number, number> = { 0x58: 0xa0, 0x59: 0xa2, 0x5c: 0xa1, 0x5e: 0xa3 };
		if (repeat === 0xf2 && scalar[b]) return this.step(this.setFloat(reg, [...this.float(reg), ...this.float(rm), scalar[b]!]));
		if (repeat === 0xf2 && b === 0x51) return this.step(this.setFloat(reg, [...this.float(rm), 0x9f]));
		if (repeat === 0xf2 && b === 0x2a) return this.step(this.setFloat(reg, [...this.read(rm, w), ...extend(w), 0xb9]));
		if (repeat === 0xf2 && b === 0x2c && w === 8) {
			// Everything outside of 64 bits gives the smallest number.
			const value = this.get(FX), inside = [...value, ...f64(-(2 ** 63)), 0x66, ...value, ...f64(2 ** 63), 0x63, 0x71];
			return this.step([...this.float(rm), ...this.tee(FX), 0xfc, 6, ...minimum, ...inside, 0x1b, ...this.into(reg)]);
		}
		if (wide && b === 0x2e) return this.compares("float", 8, this.float(reg), this.float(rm));

		if ((wide && b === 0x10) || ((wide || repeat === 0xf3) && b === 0x6f)) return whole(this.vector(rm));
		if (!same && ((wide && b === 0x11) || ((wide || repeat === 0xf3) && b === 0x7f))) {
			this.f.packed = true;
			this.pure = false;
			return this.step(this.store(rm, 16, this.vector(reg)));
		}
		if (b === 0x5a && !same && !wide && repeat !== 0xf2) {
			const pair = [...this.vector(rm, repeat ? 4 : 8), ...simd(0x5f)];
			if (!repeat) return whole(pair);
			this.f.packed = true;
			return this.step(this.setFloat(reg, [...pair, ...simd(0x21, 0)]));
		}
		if (!wide) this.unsupported(this.at);
		if (b === 0x6e) return whole([...simd(12, ...Array(16).fill(0)), ...this.read(rm, w), ...simd(0x1e, 0)]);
		if (b === 0x7e) {
			this.f.packed = true;
			return this.step(this.write(rm, w, [...this.vector(reg), ...simd(0x1d, 0), ...trim(w)]));
		}
		const shuffle = (lanes: number[]) => whole([...this.vector(reg), ...this.vector(rm), ...simd(13, ...lanes)]);
		const interleave = (size: number, from: number) => {
			const lanes: number[] = [];
			for (let i = 0; i < 8 / size; i++) for (const side of [0, 16]) for (let k = 0; k < size; k++) lanes.push(side + from + i * size + k);
			return shuffle(lanes);
		};
		if (b === 0x14 || b === 0x6c) return interleave(8, 0);
		if (b === 0x15) return interleave(8, 8);
		if (b === 0x60 || b === 0x61) return interleave(b - 0x5f, 0);
		if (b === 0x70) {
			const order = this.byte(), lanes: number[] = [];
			for (let i = 0; i < 4; i++) for (let k = 0; k < 4; k++) lanes.push(4 * ((order >> (2 * i)) & 3) + k);
			return whole([...this.vector(rm), ...this.vector(rm), ...simd(13, ...lanes)]);
		}
		const packed: Record<number, number> = { 0x58: 0xf0, 0x59: 0xf2, 0x64: 0x27, 0x74: 0x23, 0xda: 0x77, 0xdb: 0x4e, 0xeb: 0x50, 0xef: 0x51, 0xf5: 0xba, 0xfc: 0x6e, 0xfe: 0xae };
		if (packed[b]) return whole([...this.vector(reg), ...this.vector(rm), ...simd(packed[b]!)]);
		if (b === 0xd7 && same) {
			this.f.packed = true;
			return this.step([...this.vector(rm), ...simd(0x64), widen, ...this.into(reg)]);
		}
		return this.unsupported(this.at);
	}

	// ---- ways ----
	// Follow all ways from the entry point.
	explore() {
		const first = this.fn(firstCode);
		first.needs = setOf(RSP, RBP);
		for (let way = this.ways.pop(); way; way = this.ways.pop()) {
			const f = way[0];
			let at = way[1], flags = way[2];
			this.f = f;
			while (!f.steps.has(at)) {
				const s = this.instruction(at, flags);
				flags = s.after.left ? { ...s.after, left: undefined, right: undefined } : s.after;
				f.steps.set(at, { ...s, code: [], after: flags });
				if (s.target !== undefined) {
					f.goals.add(s.target);
					this.ways.push([f, s.target, flags]);
				}
				if (s.callee) {
					f.callees.add(s.callee);
					s.callee.callers.add(f);
				}
				if (s.returns && !f.returns) {
					f.returns = true;
					for (const [caller, next] of f.waiting) this.ways.push([caller, next, unknown]);
				}
				if (this.ends(s)) {
					if (!s.end) s.callee!.waiting.push([f, s.next]);
					break;
				}
				at = s.next;
			}
		}
		// With whole vector registers more instructions keep an upper half.
		for (const f of this.functions.values()) {
			this.f = f;
			if (f.packed) for (const s of f.steps.values()) {
				const { reads, upper } = this.instruction(s.at, s.before);
				Object.assign(s, { reads, upper });
			}
		}
	}
	ends(s: Step) {
		return s.end || (s.callee !== undefined && !s.leaves && !s.callee.returns);
	}
	// Put the runs of a function into an order in which every jump leads forwards,
	// except those to the start of a loop. Find the run through which all ways to
	// each one lead.
	arrange(f: Fn) {
		for (const at of f.goals) f.runs.set(at, new Run());
		for (const [at, run] of f.runs) {
			for (let s = f.steps.get(at)!; ; s = f.steps.get(s.next)!) {
				run.steps.push(s);
				if (this.ends(s)) break;
				run.next = f.runs.get(s.next);
				if (run.next) break;
			}
		}
		const goals = (run: Run) => [run.next, ...run.steps.map((s) => f.runs.get(s.target ?? -1)).reverse()].filter((to) => to !== undefined);
		const first = f.runs.get(f.at)!, path = [{ run: first, left: goals(first) }];
		first.order = 0;
		while (path.length) {
			const { run, left } = path[path.length - 1]!, to = left.pop();
			if (!to) {
				f.order.push(run);
				path.pop();
				continue;
			}
			to.from.push(run);
			if (to.order === 0) continue;
			to.order = 0;
			path.push({ run: to, left: goals(to) });
		}
		f.order.reverse().forEach((run, i) => (run.order = i));
		for (let again = true; again; ) {
			again = false;
			for (const run of f.order.slice(1)) {
				let above: Run | undefined;
				for (let p of run.from) {
					if (p !== first && !p.above) continue;
					above ??= p;
					while (above !== p) {
						while (above.order > p.order) above = above.above!;
						while (p.order > above.order) p = p.above!;
					}
				}
				if (run.above !== above) again = true;
				run.above = above;
			}
		}
		for (const run of f.order) {
			run.above?.below.push(run);
			for (const p of run.from) {
				if (p.order < run.order) continue;
				let up = p;
				while (up.order > run.order) up = up.above!;
				if (up !== run) throw Error("Unsupported Duoryn code: a loop with two entries in the function at " + f.at + ".");
				run.loop = true;
			}
		}
	}
	// A function that gives registers back stores them in the first words of its
	// frame and loads them in front of each return. As locals nobody changes them for
	// the caller, so both can go. Everything is checked, because a result can stand in
	// the first word of a frame as well.
	forget(f: Fn) {
		// MOV RBP, RSP and room for the frame come first.
		const starts = (s: Step) => (this.view.getUint32(s.at, true) & 0xffffff) === 0xe58948;
		const first = f.order.find((run) => run.steps.some(starts));
		if (!first) return;
		const from = first.steps.findIndex(starts), stores = new Map<number, [Step, number]>(), loads = new Set<Step>();
		for (const s of first.steps.slice(from + 2)) {
			const r = this.moved(s, false);
			if (r === undefined || s.frame !== -8 * (stores.size + 1)) break;
			stores.set(s.frame, [s, r]);
		}
		for (const run of f.order) {
			const end = run.steps.findIndex((s) => this.bytes[s.at] === 0xc9), back = new Map<number, number>();
			if (end < 0) continue;
			for (let i = end - 1; i >= 0; i--) {
				const s = run.steps[i]!, r = this.moved(s, true);
				if (r === undefined) break;
				if (stores.get(s.frame!)?.[1] !== r) continue;
				back.set(s.frame!, r);
				loads.add(s);
			}
			for (const place of stores.keys()) if (!back.has(place)) stores.delete(place);
		}
		// Nothing else may touch these words, or the registers on a way without a frame.
		for (const run of f.order) {
			let up: Run | undefined = run;
			while (up && up !== first) up = up.above;
			for (const [i, s] of run.steps.entries()) {
				if (s.frame !== undefined && !loads.has(s) && stores.get(s.frame)?.[0] !== s) stores.delete(s.frame);
				if (!up || (run === first && i < from)) for (const [place, [, r]] of stores) if (s.writes & bit(r)) stores.delete(place);
			}
		}
		for (const [s, r] of stores.values()) {
			f.keeps.add(s.at);
			f.kept |= bit(r);
		}
	}
	// The register that an instruction stores in the frame or loads from there
	moved(s: Step, back: boolean) {
		let p = s.at;
		const float = this.bytes[p] === 0xf2, rex = this.bytes[float ? p + 1 : p]! >> 4 === 4;
		p += Number(float) + Number(rex);
		const code = float ? this.view.getUint16(p, true) === (back ? 0x100f : 0x110f) : rex && this.bytes[p] === (back ? 0x8b : 0x89);
		if (!code || s.frame === undefined) return;
		const set = back ? s.writes : s.reads & ~bit(RBP);
		return 31 - Math.clz32(set);
	}
	// Go through a run from its end and tell for each step which registers and flags
	// are needed behind it.
	backwards(f: Fn, run: Run, visit: (s: Step, live: number, given: number, flags: boolean) => void) {
		let live = run.next?.live ?? 0, low = run.next?.low ?? 0, given = run.next?.given ?? 0, flags = run.next?.flags ?? false;
		for (let i = run.steps.length - 1; i >= 0; i--) {
			const s = run.steps[i]!, goal = f.runs.get(s.target ?? -1);
			if (s.returns) given = f.gives;
			if (goal) {
				live |= goal.live;
				low |= goal.low;
				given |= goal.given;
				flags ||= goal.flags;
			}
			visit(s, live, given, flags);
			if (this.idle(f, s, live | given, flags)) continue;
			const lost = s.writes | (s.callee && !s.leaves ? s.callee.changes & RESULTS : 0);
			live = (live & ~lost) | s.reads | (s.callee?.needs ?? 0);
			low = (low & ~lost) | (s.reads & ~s.upper) | (s.callee?.needs ?? 0);
			given = (given & ~lost) | (s.callee?.hands ?? 0);
			if (s.sets) flags = false;
			if (s.asks !== undefined) flags = true;
		}
		return { live, low, given, flags };
	}
	// Whether nobody needs what a step does
	idle(f: Fn, s: Step, live: number, flags: boolean) {
		if (f.keeps.has(s.at)) return true;
		return s.pure && !s.callee && !s.end && s.target === undefined && !(s.writes & live) && !(s.sets && flags);
	}
	// Find out which registers pass between the functions.
	settle() {
		const all = [...this.functions.values()].reverse();
		for (const f of all) {
			this.arrange(f);
			this.forget(f);
			for (const s of f.steps.values()) f.changes |= s.writes & ~f.kept;
		}
		for (let again = true; again; ) {
			again = false;
			for (const f of all) for (const { returns, changes } of f.callees) {
				const more = changes & ~f.kept & ~f.changes;
				if (!returns || !more) continue;
				f.changes |= more;
				again = true;
			}
		}
		const left = new Set(all);
		for (const f of left) {
			left.delete(f);
			for (let again = true; again; ) {
				again = false;
				for (let i = f.order.length - 1; i >= 0; i--) {
					const run = f.order[i]!;
					const { live, low, given, flags } = this.backwards(f, run, ({ callee, leaves }, live, given) => {
						if (!callee || leaves) return;
						// A function that others call by its address has only one result.
						const gives = callee.gives | ((callee.pointer ? live : live | given) & callee.changes & RESULTS);
						if (gives === callee.gives) return;
						callee.gives = gives;
						left.add(callee);
					});
					if (live === run.live && low === run.low && given === run.given && flags === run.flags) continue;
					Object.assign(run, { live, low, given, flags });
					again = true;
				}
			}
			// The caller of a function by its address passes only one value. Any other
			// result that such a function does not set holds nothing.
			if (f.at === firstCode) continue;
			// Functions pass only the lower half of a vector register. Nobody can need the upper one of
			// a register that has no value yet.
			const { low, given } = f.order[0]!, needs = f.needs | (low & PASSED), hands = f.pointer ? 0 : given & PASSED & ~needs;
			if (needs === f.needs && hands === f.hands) continue;
			f.needs = needs;
			f.hands = hands;
			for (const caller of f.callers) left.add(caller);
		}
		for (const f of this.pointers)
			if (f.needs !== HANDLER || f.gives !== bit(RAX)) throw Error("Unsupported Duoryn code: the function at " + f.at + " takes more than a value.");
	}

	// Find out which registers can hold an address of shared memory. It starts from a constant and
	// goes through registers, frames and calls. Only what uses such a register for an address
	// looks into the table, so all other code is as quick as without shared memory.
	findFar() {
		const whole = 0xffff & ~setOf(RSP, RBP);
		// The functions to look at again, because something that they depend on has changed
		const left = new Set(this.functions.values()), byAddresses = new Set<Fn>();
		const more = (f: Fn, what: "enters" | "exits", set: number) => {
			if (!(set & ~f[what])) return;
			f[what] |= set;
			for (const other of what === "enters" ? [f] : [...f.callers, ...(f.pointer ? byAddresses : [])]) left.add(other);
		};
		for (const f of left) {
			left.delete(f);
			for (let again = true; again; ) {
				again = false;
				f.order[0]!.far |= f.enters;
				const above = [...f.callers].some((c) => c.waits);
				for (const run of f.order) {
					let now = run.far, held = run.held;
					const goes = (to?: Run) => {
						if (!to || !((now & ~to.far) | (held & ~to.held))) return;
						to.far |= now;
						to.held |= held;
						again = true;
					};
					for (const s of run.steps) {
						s.far = now;
						goes(f.runs.get(s.target ?? -1));
						if (s.returns) more(f, "exits", now & f.gives);
						if (f.keeps.has(s.at)) continue;
						if (s.callee) {
							// What it only hands back is no value for it.
							more(s.callee, "enters", now & s.callee.needs);
							const lost = s.callee.changes & ~s.callee.kept;
							if (s.leaves) more(f, "exits", s.callee.exits & f.gives);
							else now = (now & ~lost) | (s.callee.exits & s.callee.gives & lost);
							continue;
						}
						const moves = !!(s.uses & now), byAddress = this.bytes[s.at] === 0xff || (this.bytes[s.at]! >> 4 === 4 && this.bytes[s.at + 1] === 0xff);
						if (moves && s.saves === 1 && s.frame === undefined && !f.waits) {
							f.waits = again = true;
							for (const callee of f.callees) left.add(callee);
						}
						if (byAddress) byAddresses.add(f);
						// What goes to any other place is a number of the program, because the runtime
						// keeps no such address there. The tests make sure of it, see strict.
						if (byAddress) for (const p of this.pointers) more(p, "enters", now & HANDLER);
						const from = s.loads === 1 && (s.frame === undefined ? f.waits : s.frame > 8 ? above : !!(held & (f.slots.get(s.frame) ?? 0)));
						const has = moves || s.born || from || (byAddress && this.pointers.some((p) => p.exits & bit(RAX)));
						if (s.saves === 1 && s.frame !== undefined) {
							// All places after the first 31 have the last bit in common, so nothing clears it.
							if (has && !f.slots.has(s.frame)) f.slots.set(s.frame, 1 << Math.min(31, f.slots.size));
							const one = f.slots.get(s.frame) ?? 0;
							held = has ? held | one : held & ~(one & 0x7fffffff);
						}
						now = ((now & ~s.writes) | (has ? s.writes : 0)) & whole;
					}
					goes(run.next);
				}
			}
		}
	}

	// ---- writing ----
	body(f: Fn): Code {
		const passed = registers(f.needs | f.hands), out: Code = [];
		this.f = f;
		this.places = [];
		this.kinds = [];
		// The start of the program has no caller.
		const called = f.at !== firstCode && passed.includes(RSP);
		if (called) this.places[BACK] = passed.length;
		this.parameters = passed.length + (called ? 1 : 0);
		passed.forEach((r, i) => {
			if (r < XMM || !f.packed) this.places[r] = i;
			else out.push(0x20, i, ...simd(0x14), ...this.set(r));
		});
		if (called) out.push(...this.get(RSP), ...i64(8), sub, ...this.tee(RSP), wrap, ...this.get(BACK), 0x37, 0, 0);
		// The runs whose place can be the goal of a jump, from the outermost block or
		// loop to the innermost, and what is left to do: a run, or the end of a block
		const labels: Run[] = [], tasks: (Run | undefined)[] = [f.order[0]];
		while (tasks.length) {
			const run = tasks.pop();
			if (!run) {
				out.push(0x0b);
				labels.pop();
				continue;
			}
			if (run.loop) {
				out.push(0x03, empty);
				labels.push(run);
				tasks.push(undefined);
			}
			for (const to of run.below.slice().reverse()) {
				out.push(0x02, empty);
				labels.push(to);
				tasks.push(to, undefined);
			}
			this.rest(f, run, out, (to, how) => {
				const at = labels.lastIndexOf(to);
				// The block of the goal may end right here.
				if (how === 0x0d || at < labels.length - 1 || to.order <= run.order) out.push(how, ...u(labels.length - 1 - at));
			});
		}
		const kinds: number[][] = [];
		for (const kind of this.kinds) {
			const last = kinds[kinds.length - 1];
			if (last?.[1] === kind) last[0]!++;
			else kinds.push([1, kind]);
		}
		return vec([...u(kinds.length), ...kinds.flat()].concat(out, [stop, 0x0b]));
	}
	// Write what somebody needs of a run.
	rest(f: Fn, run: Run, out: Code, jump: (to: Run, how: number) => void) {
		const needed: { live: number; flags: boolean }[] = [];
		this.backwards(f, run, (_, live, given, flags) => needed.push({ live: live | given, flags }));
		needed.reverse();
		// The local that the last instruction has set, and a comparison that goes
		// straight into the condition behind it
		let last = -1, compared: Flags | undefined;
		for (const [i, s] of run.steps.entries()) {
			const { live, flags } = needed[i]!, goal = f.runs.get(s.target ?? -1);
			if (goal?.flags && !same(goal.steps[0]!.before, s.after)) throw Error("Unsupported Duoryn code: a condition at " + goal.steps[0]!.at + " has two origins.");
			const before = compared ?? s.before, next = run.steps[i + 1];
			compared = undefined;
			if (this.idle(f, s, live, flags)) continue;
			this.quiet = !flags;
			this.wanted = live;
			this.now = s.far;
			const now = this.instruction(s.at, before);
			if (s.sets && now.after.left && next?.asks !== undefined && (next.sets || !needed[i + 1]!.flags) && once(now.after, next.asks)) {
				compared = now.after;
				continue;
			}
			const { code } = now, known = last >= 0 && code[0] === 0x20 && code[1] === last;
			if (known) out[out.length - 2] = 0x22;
			for (let k = known ? 2 : 0; k < code.length; k++) out.push(code[k]!);
			last = code.length > 1 && code[code.length - 2] === 0x21 ? code[code.length - 1]! : -1;
			if (goal) {
				jump(goal, s.end ? 0x0c : 0x0d);
				last = -1;
			}
		}
		const end = run.steps[run.steps.length - 1]!;
		if (!run.next) return;
		if (run.next.flags && !same(run.next.steps[0]!.before, end.after)) throw Error("Unsupported Duoryn code: a condition at " + end.next + " has two origins.");
		jump(run.next, 0x0c);
	}

	module() {
		this.explore();
		this.settle();
		if (this.shared) this.findFar();
		const word = 0x7e, half = 0x7f;
		const shapes = [
			this.shape(Array(7).fill(word), [word]), this.shape([word, word], [word]), this.shape([word], [word]), this.shape([half, word, half], []),
			this.shape([word, word, word], [half]), this.shape([word, half], [half]), this.shape([word], [half]), this.shape([word, word, half], []), this.shape([word, 0x7b], []),
			this.shape([half, half, half], []), this.shape([word, word, word], []), this.shape([half], []),
			this.shape([half], [word]), this.shape([half], []), this.shape([half], []), ...sealed.map((s) => this.shape([half], s.gives ? [word] : [])),
		];
		const all = [...this.functions.values()], bodies = [high, swap, fill, misfit, ...looking(this.top + argumentBytes), put64, putWide, copy, move(this.mask), limbs(this.mask, this.top + argumentBytes + 64), inverse, swapIf(this.mask), pick(this.mask),
			...sealed.map((s, i) => (this.used.has(SEALS + i) ? s.code(this.mask, this.top + argumentBytes + 1024) : [0, stop, 0x0b]))].map(vec);
		for (const f of all) {
			shapes.push(f.at === firstCode ? this.shape([word, word], registers(f.gives).map(() => word)) : this.type(f.needs | f.hands, f.gives));
			bodies.push(this.body(f));
		}
		// What the start of the program calls last is its own main. A library runs it again for
		// the next call, and everything that it has kept is still there. It takes no values, so
		// a register that it only saves can have any.
		const own = this.functions.get(firstCode)!.order.flatMap((run) => run.steps).filter((s) => s.callee).pop()!.callee!;
		shapes.push(this.shape([word, word], []));
		bodies.push(vec([0, ...registers(own.needs | own.hands).flatMap((r) => (r === RSP ? [...get(0), ...i64(8), add] : r === RBP ? get(1) : r < XMM ? i64(0) : f64(0))),
			...((own.needs | own.hands) & bit(RSP) ? i64(0) : []), 0x10, ...u(own.index), ...registers(own.gives).map(() => 0x1a), 0x0b]));
		const imports = [1, ...text("env"), ...text("sys"), 0, shapes[0]!];
		const constant = (n: number) => [half, 0, ...i32(n), 0x0b];
		const table = this.pointers.length ? [1, 0, ...i32(1), 0x0b, ...u(this.pointers.length), ...this.pointers.flatMap((f) => u(f.index))] : [0];
		const data = this.data(all);
		return joined([Uint8Array.from([0, 97, 115, 109, 1, 0, 0, 0].concat(
			section(1, u(this.types.size).concat(this.typeCode)),
			section(2, imports),
			section(3, u(bodies.length).concat(shapes.slice(1).flatMap(u))),
			section(4, [1, 0x70, 0, ...u(this.pointers.length + 1)]),
			section(5, [1, 1, ...u(Math.ceil((this.top + fixedBytes) / 65536)), ...u(this.memory / 65536)]),
			section(6, [3, ...constant(this.top), ...constant(this.mask), ...constant(this.workspace ? 1 : 0)]),
			section(7, [6, ...text("memory"), 2, 0, ...text("top"), 3, 0, ...text("mask"), 3, 1, ...text("workspace"), 3, 2, ...text("main"), 0, ...u(FIRST), ...text("again"), 0, ...u(bodies.length)]),
			section(9, table),
		)), ...large(10, bodies), ...large(11, data)]);
	}
	// All of the image except for the instructions
	data(all: Fn[]) {
		const code = new Uint8Array(this.bytes.length), parts: Code[] = [];
		for (const f of all) for (const s of f.steps.values()) code.fill(1, s.at, s.next);
		for (let at = 0; at < code.length; ) {
			// A few instructions between two parts cost less than another part.
			let end = at, last = at;
			while (end < code.length && end - last < 12) if (!code[end++]) last = end;
			if (last > at) parts.push([0, ...i32(loaded + at), 0x0b, ...u(last - at), ...this.bytes.subarray(at, last)]);
			at = Math.max(last, end);
			while (code[at]) at++;
		}
		return parts;
	}
}
// Tests let the program end when an address is one of shared memory where none was expected.
export const strict = { on: false };
const same = (a: Flags, b: Flags) => a.kind === b.kind && a.w === b.w && a.by === b.by;
// Whether a condition reads each operand of a comparison only once
const once = (f: Flags, cc: number) => (f.kind === "sub" ? cc > 1 : f.kind === "logic" || (cc & 14) === 2 || (cc & 14) === 6);
// The place in linear memory of an address that is not one of shared memory
const inside = (mask: number) => [wrap, ...(mask === -1 ? [] : [...i32(mask), 0x71])];
const get = (i: number) => [0x20, i], put = (i: number) => [0x21, i];
// The high word of an unsigned 128-bit product, from four products of halves
const half = i64(0xffffffff), up = [...i64(32), shr];
const high = [
	1, 2, 0x7e,
	...get(0), ...half, and, ...get(1), ...half, and, mul, ...up,
	...get(0), ...up, ...get(1), ...half, and, mul, add, ...put(2),
	...get(0), ...half, and, ...get(1), ...up, mul, ...get(2), ...half, and, add, ...put(3),
	...get(0), ...up, ...get(1), ...up, mul, ...get(2), ...up, add, ...get(3), ...up, add,
	0x0b,
];
// The eight bytes of a word in reverse order
const swap = [
	0,
	...get(0), ...simd(0x12), ...get(0), ...simd(0x12), ...simd(13, 7, 6, 5, 4, 3, 2, 1, 0, 7, 6, 5, 4, 3, 2, 1, 0), ...simd(0x1d, 0),
	0x0b,
];
// Fill a number of words at a place.
const fill = [
	0,
	0x02, empty, 0x03, empty, ...get(2), not, 0x0d, 1,
	...get(0), ...get(1), 0x37, 0, 0, ...get(0), ...i32(8), 0x6a, ...put(0), ...get(2), ...i32(1), 0x6b, ...put(2), 0x0c, 0, 0x0b, 0x0b,
	0x0b,
];
// Whether the third number is not the product of the first two. Dividing it tells.
const misfit = [
	0,
	...get(1), zero, 0x04, 0x7f, ...i32(0), 0x05, ...get(1), ...i64(-1), eq, 0x04, 0x7f, ...get(0), ...minimum, eq, 0x05,
	...get(2), ...get(1), 0x7f, ...get(0), ne, 0x0b, 0x0b,
	0x0b,
];
// The place in linear memory of an address of the shared memory, see shared.ts for the table. The
// host has to see to a page that is not there.
const crosses = (w: Code) => [...get(0), ...i64(4095), and, wrap, ...w, 0x6a, ...i32(4096), 0x4a];
const host = (op: number, ...args: Code[]) => [...i64(op), ...args.flat(), ...Array(6 - args.length).fill(i64(0)).flat(), 0x10, SYS];
const found = (tableAt: number, e: number, writes: number) => {
	const cell = (n: number, kind = 0x28) => [...i32(0), kind, 0, ...u(tableAt + n)];
	const slot = e + 1, bits = 21 - writes;
	// For writing, the bit above the place has to be 0 as well.
	const page = [...get(0), ...i64(12), shr, ...(writes ? [...i64(1), shl] : [])];
	return [
		...get(0), ...i64(12), shr, ...i64(spread), mul, ...cell(8, 0x29), shr, wrap, ...i32(3), 0x74, ...put(slot),
		0x02, empty, 0x03, empty,
		...cell(0), ...get(slot), 0x6a, 0x29, 0, 0, 0x22, e, ...i64(bits), shr, ...page, eq, 0x0d, 1,
		...get(e), zero, 0x04, empty, ...host(LOOK, get(0), i64(writes)), ...put(e), 0x0c, 2, 0x0b,
		...get(slot), ...i32(8), 0x6a, ...cell(4), 0x71, ...put(slot), 0x0c, 0, 0x0b, 0x0b,
		...get(e), wrap, ...i32(12), 0x74, ...get(0), wrap, ...i32(4095), 0x71, 0x72,
	];
};
const looking = (tableAt: number) => [
	[2, 1, 0x7e, 1, 0x7f, ...crosses(get(1)), 0x04, empty, ...host(SPLIT, get(0), [...get(1), widen]), wrap, 0x0f, 0x0b, ...found(tableAt, 2, 0), 0x0b],
	[2, 1, 0x7e, 1, 0x7f, ...found(tableAt, 1, 1), 0x0b],
];
const eight = [...get(2), ...i32(8), 0x46];
const put64 = [
	0,
	...eight, ...crosses(get(2)), 0x45, 0x71, 0x04, empty, ...get(0), 0x10, CHANGED, ...get(1), 0x37, 0, 0, 0x0f, 0x0b,
	0x03, empty, ...get(0), 0x10, CHANGED, ...get(1), 0x3c, 0, 0,
	...get(0), ...i64(1), add, ...put(0), ...get(1), ...i64(8), shr, ...put(1), ...get(2), ...i32(1), 0x6b, 0x22, 2, 0x0d, 0, 0x0b,
	0x0b,
];
// Copy a block of memory that may overlap its new place. Everything is read before the first byte
// is written: the first bytes and the last ones, which can have some in common.
const start = i32(0), last = (n: number) => [...get(2), ...i32(n), 0x6b];
const pieces = (load: Code, store: Code, places: Code[]) =>
	[...places.flatMap((p) => [...get(0), ...p, 0x6a, ...get(1), ...p, 0x6a, ...load]), ...places.flatMap(() => store)];
const upTo = (least: number, then: Code, others: Code) => [...get(2), ...i32(least), 0x4f, 0x04, empty, ...then, 0x05, ...others, 0x0b];
const wideLoad = simd(0, 0, 0), wideStore = simd(11, 0, 0);
const copy = [
	0,
	...upTo(65, [...get(0), ...get(1), ...get(2), 0xfc, 10, 0, 0],
		upTo(33, pieces(wideLoad, wideStore, [start, i32(16), last(16), last(32)]),
			upTo(16, pieces(wideLoad, wideStore, [start, last(16)]),
				upTo(8, pieces([0x29, 0, 0], [0x37, 0, 0], [start, last(8)]),
					upTo(4, pieces([0x28, 0, 0], [0x36, 0, 0], [start, last(4)]),
						upTo(2, pieces([0x2f, 0, 0], [0x3b, 0, 0], [start, last(2)]),
							upTo(1, pieces([0x2d, 0, 0], [0x3a, 0, 0], [start]), []))))))),
	0x0b,
];
// The same when one of the places can be in shared memory
const over = (p: number) => [...get(p), ...i64(4095), and, ...get(2), add, ...i64(4096), gtu, ...get(p), ...i64(44), shr, zero, 0x45, 0x71];
const placed = (p: number, mask: number, look: Code) => [...get(p), ...i64(44), shr, zero, 0x04, 0x7f, ...get(p), ...inside(mask), 0x05, ...get(p), ...look, 0x0b];
const move = (mask: number) => [
	0,
	...get(2), zero, 0x04, empty, 0x0f, 0x0b,
	...over(0), ...over(1), 0x72, 0x04, empty, ...host(MOVES, get(0), get(1), get(2)), 0x1a, 0x0f, 0x0b,
	// The look for the second place can move the first one, but then there is room for it again.
	...placed(1, mask, [...i32(1), 0x10, SEEN]), 0x1a,
	...placed(0, mask, [0x10, CHANGED]), ...placed(1, mask, [...i32(1), 0x10, SEEN]), ...get(2), wrap, 0x10, COPY,
	0x0b,
];
const putWide = [
	0,
	...crosses(i32(16)), 0x04, empty,
	...get(0), ...get(1), ...simd(0x1d, 0), ...i32(8), 0x10, PUT, ...get(0), ...i64(8), add, ...get(1), ...simd(0x1d, 1), ...i32(8), 0x10, PUT,
	0x05, ...get(0), 0x10, CHANGED, ...get(1), ...simd(11, 0, 0), 0x0b,
	0x0b,
];
// The arithmetic of curves and RSA, what __limbs of scripts/ciphers.s does, with the same steps for
// all numbers of the same size. Here a number has parts of 32 bits, because WebAssembly has no
// product of 128 bits. The factor of a product stays the same.
const limbs = (mask: number, room: number) => {
	const count = 1, steps = 2, values = 3, field = 4, size = 5, out = 6, x = 7, y = 8, i = 9, j = 10, sign = 11, p = 12, b = 13, c = 14, d = 15, q = 16, v = 17;
	const t = i32(room), low = [...i64(0xffffffff), and], high = [...i64(32), shr], borrow = [...i64(63), shr];
	const load = (at: Code) => [...at, 0x35, 2, 0], at = (from: Code, k = j) => [...from, ...get(k), 0x6a];
	const store = (place: Code, value: Code) => [...place, ...value, 0x3e, 2, 0];
	const set = (to: number, value: Code) => [...value, ...put(to)];
	const each = (k: number, from: number, body: Code) => [...set(k, i32(from)), 0x03, empty, ...body, ...get(k), ...i32(4), 0x6a, 0x22, k, ...get(size), 0x49, 0x0d, 0, 0x0b];
	const end = [...t, ...get(size), 0x6a];
	const register = (n: number) => [...get(values), ...get(steps), 0x2d, 0, n, ...i32(65), 0x6b, ...get(size), 0x6c, 0x6a];
	const times = (a: Code, by: number, ...more: Code[]) => [...a, ...get(by), mul, ...more.flatMap((m) => [...m, add])];
	// Take the modulus away, unless the result would be negative.
	const reduce = [
		...set(c, i64(0)), ...each(j, 0, set(c, [...load(at(t)), ...load(at(get(p))), sub, ...get(c), sub, ...borrow])),
		...set(q, [...load(end), ...get(c), sub, ...borrow, ...i64(1), sub]), ...set(c, i64(0)),
		...each(j, 0, [...set(v, [...load(at(t)), ...load(at(get(p))), ...get(q), and, sub, ...get(c), sub]), ...store(at(get(out)), get(v)), ...set(c, [...get(v), ...borrow])]),
	];
	const product = [
		...t, ...i32(0), ...get(size), ...i32(4), 0x6a, 0xfc, 11, 0,
		...each(i, 0, [
			...set(b, load(at(get(x), i))), ...set(v, times(load(get(y)), b, load(t))),
			...set(q, [...get(v), ...get(field), 0x29, 3, 8, mul, ...low]), ...set(c, [...get(v), ...high]),
			...set(d, [...times(load(get(p)), q, [...get(v), ...low]), ...high]),
			...each(j, 4, [
				...set(v, times(load(at(get(y))), b, load(at(t)), get(c))), ...set(c, [...get(v), ...high]),
				...set(v, times(load(at(get(p))), q, [...get(v), ...low], get(d))), ...store([...at(t), ...i32(4), 0x6b], get(v)), ...set(d, [...get(v), ...high]),
			]),
			...set(v, [...load(end), ...get(c), add, ...get(d), add]), ...store([...end, ...i32(4), 0x6b], get(v)), ...store(end, [...get(v), ...high]),
		]),
		...reduce,
	];
	const sum = [
		...set(c, i64(0)),
		...each(j, 0, [...set(v, [...load(at(get(x))), ...load(at(get(y))), add, ...get(c), add]), ...store(at(t), get(v)), ...set(c, [...get(v), ...high])]),
		...store(end, get(c)), ...reduce,
	];
	const difference = [
		...set(c, i64(0)),
		...each(j, 0, [...set(v, [...load(at(get(x))), ...load(at(get(y))), sub, ...get(c), sub]), ...store(at(t), get(v)), ...set(c, [...get(v), ...borrow])]),
		...set(q, [...i64(0), ...get(c), sub]), ...set(c, i64(0)),
		...each(j, 0, [...set(v, [...load(at(t)), ...load(at(get(p))), ...get(q), and, add, ...get(c), add]), ...store(at(get(out)), get(v)), ...set(c, [...get(v), ...high])]),
	];
	return [
		2, 12, 0x7f, 5, 0x7e,
		...set(field, [...argument(0), ...inside(mask)]), ...set(values, [...argument(1), ...inside(mask)]), ...set(count, [...argument(2), wrap]), ...set(steps, [...argument(3), ...inside(mask)]),
		...get(count), 0x45, 0x04, empty, 0x0f, 0x0b,
		// The room is a page that the table of shared memory leaves free.
		...set(size, [...get(field), 0x28, 2, 0, ...i32(8), 0x6c]), ...get(size), ...i32(4000), 0x4b, 0x04, empty, stop, 0x0b,
		...set(p, [...get(field), ...i32(16), 0x6a]),
		0x03, empty,
		...set(out, register(0)), ...set(x, register(1)), ...set(y, register(3)), ...set(sign, [...get(steps), 0x2d, 0, 2]),
		...get(sign), ...i32(42), 0x46, 0x04, empty, ...product, 0x05, ...get(sign), ...i32(43), 0x46, 0x04, empty, ...sum, 0x05, ...difference, 0x0b, 0x0b,
		...set(steps, [...get(steps), ...i32(5), 0x6a]), ...get(count), ...i32(1), 0x6b, 0x22, count, 0x0d, 0, 0x0b,
		// Nothing of a secret stays.
		...t, ...i32(0), ...get(size), ...i32(4), 0x6a, 0xfc, 11, 0,
		0x0b,
	];
};
// -1/n modulo 2^64 for an odd number n. Each round doubles the correct bits.
const inverse = [
	1, 2, 0x7e,
	...get(0), 0x29, 3, 0, 0x22, 1, ...put(2),
	...Array(5).fill([...get(2), ...i64(2), ...get(2), ...get(1), mul, sub, mul, ...put(2)]).flat(),
	...i64(0), ...get(2), sub, 0x0b,
];
const argument = (n: number, mask?: number) => [...get(0), 0x29, 3, 8 * n, ...(mask === undefined ? [] : inside(mask))];
// Exchange two numbers when the bit is 1, with the same steps either way.
const swapIf = (mask: number) => {
	const words = 1, a = 2, b = 3, all = 4, x = 5, y = 6, both = 7, step = (p: number) => [...get(p), ...i32(8), 0x6a, ...put(p)];
	return [
		2, 3, 0x7f, 4, 0x7e,
		...argument(0), wrap, ...put(words), ...argument(1, mask), ...put(b), ...argument(2, mask), ...put(a), ...i64(0), ...argument(3), sub, ...put(all),
		0x03, empty,
		...get(a), 0x29, 3, 0, 0x22, x, ...get(b), 0x29, 3, 0, 0x22, y, xor, ...get(all), and, ...put(both),
		...get(a), ...get(x), ...get(both), xor, 0x37, 3, 0, ...get(b), ...get(y), ...get(both), xor, 0x37, 3, 0,
		...step(a), ...step(b), ...get(words), ...i32(1), 0x6b, 0x22, words, 0x0d, 0, 0x0b,
		0x0b,
	];
};
// Copy one entry of a table and read all of them.
const pick = (mask: number) => {
	const out = 1, size = 2, count = 3, table = 4, i = 5, j = 6, index = 7, all = 8;
	const place = [...get(out), ...get(j), 0x6a], next = [...get(j), ...i32(8), 0x6a, 0x22, j, ...get(size), 0x49, 0x0d, 0, 0x0b];
	return [
		2, 6, 0x7f, 2, 0x7e,
		...argument(0, mask), ...put(out), ...argument(1), wrap, ...i32(3), 0x74, ...put(size), ...argument(2), ...put(index), ...argument(3), wrap, ...put(count), ...argument(4, mask), ...put(table),
		...get(out), ...i32(0), ...get(size), 0xfc, 11, 0,
		0x03, empty,
		// All ones for the wanted entry
		...i64(0), ...get(i), widen, ...get(index), eq, widen, sub, ...put(all), ...i32(0), ...put(j),
		0x03, empty, ...place, ...place, 0x29, 3, 0, ...get(table), ...get(j), 0x6a, 0x29, 3, 0, ...get(all), and, or, 0x37, 3, 0, ...next,
		...get(table), ...get(size), 0x6a, ...put(table), ...get(i), ...i32(1), 0x6a, 0x22, i, ...get(count), 0x49, 0x0d, 0, 0x0b,
		0x0b,
	];
};
// memory is how many bytes the program can have, up to 4 GiB.
export function translate(image: Uint8Array, memory = usual) {
	return new Image(image, memory).module();
}
