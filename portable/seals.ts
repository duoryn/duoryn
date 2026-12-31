// SHA-2, SHA-3, AES-GCM and ChaCha20-Poly1305 as functions of the module, in the place of routines
// of scripts/ciphers.s. No branch and no place in memory depends on a secret: the S-box of AES and
// the products of GCM come from tables of 16 bytes, which one instruction reads as a whole.
type Code = number[];
type Part = number | Part[];
const u = (n: number) => {
	const out = [];
	for (; n > 127; n = Math.floor(n / 128)) out.push((n % 128) | 128);
	return [...out, n];
};
const signed = (n: bigint) => {
	const out = [];
	for (; n < -64n || n > 63n; n >>= 7n) out.push(Number(n & 127n) | 128);
	return [...out, Number(n & 127n)];
};
const I = 0x7f, L = 0x7e, V = 0x7b;
const get = (i: number) => [0x20, i], put = (i: number, value: Part): Part => [value, 0x21, i];
const int = (n: number) => [0x41, ...signed(BigInt(n | 0))], long = (n: bigint) => [0x42, ...signed(BigInt.asIntN(64, n))];
// The same operation between all of them
const two = (...op: number[]) => (first: Part, ...more: Part[]): Part => [first, more.map((m) => [m, op])];
const sum = two(0x6a), less = two(0x6b), and = two(0x71), or = two(0x72), xor = two(0x73);
const sums = two(0x7c), lesser = two(0x7d), products = two(0x7e), ands = two(0x83), ors = two(0x84), xors = two(0x85);
const v = (op: number) => [0xfd, ...u(op)];
const both = two(...v(78)), either = two(...v(80)), mixed = two(...v(81)), pick = two(...v(14)), words = two(...v(174));
const flat = (part: Part) => [part].flat(Infinity as 1) as Code;

const load = (at: Part, off = 0): Part => [at, v(0), 0, u(off)], store = (at: Part, value: Part, off = 0): Part => [at, value, v(11), 0, u(off)];
const word = (at: Part, off = 0): Part => [at, 0x28, 0, u(off)], putWord = (at: Part, value: Part, off = 0): Part => [at, value, 0x36, 0, u(off)];
const wide = (at: Part, off = 0): Part => [at, 0x29, 0, u(off)], putWide = (at: Part, value: Part, off = 0): Part => [at, value, 0x37, 0, u(off)];
const one = (at: Part, off = 0): Part => [at, 0x2d, 0, u(off)], putOne = (at: Part, value: Part, off = 0): Part => [at, value, 0x3a, 0, u(off)];
const table = (bytes: ArrayLike<number>): Part => [v(12), Array.from(bytes)];
const every = (n: number) => table(new Uint8Array(16).fill(n)), none = every(0);
const shuffle = (a: Part, b: Part, places: number[]): Part => [a, b, v(13), places];
const lane = (value: Part, n: number): Part => [value, v(27), n];
const when = (is: Part, then: Part, others: Part = []): Part => [is, 0x04, 0x40, then, 0x05, others, 0x0b];
// The body runs as long as the condition behind it holds, and at least once.
const again = (body: Part, is: Part): Part => [0x03, 0x40, body, is, 0x0d, 0, 0x0b];
const upTo = (n: number) => Array.from({ length: n }, (_, i) => i);
const reversed = [15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0];
const swapped = [3, 2, 1, 0, 7, 6, 5, 4, 11, 10, 9, 8, 15, 14, 13, 12];

// The numbers of locals, of which each routine takes as many as it needs
type Names = [number, number, number, number, number, number, number, number, number, ...number[]];
// A function whose only parameter is where the arguments stand, the last one first
class Routine {
	private kinds: number[] = [];
	constructor(private readonly mask: number) {}
	local(kind = I) {
		return this.kinds.push(kind);
	}
	locals(n: number, kind = I) {
		return upTo(n).map(() => this.local(kind)) as Names;
	}
	// The place of an argument in memory, and a small number
	place(n: number): Part {
		return this.mask === -1 ? this.number(n) : and(this.number(n), int(this.mask));
	}
	number(n: number): Part {
		return [get(0), 0x29, 3, 8 * n, 0xa7];
	}
	done(...code: Part[]) {
		return flat([u(this.kinds.length), this.kinds.map((k) => [1, k]), code, 0x0b]);
	}
}

// ---- SHA-256 and SHA-512 ----
function root(n: bigint, power: bigint) {
	// The first 64 bits behind the point of a square or cube root
	let low = 0n, high = 1n << 80n;
	while (high - low > 1n) {
		const middle = (low + high) >> 1n;
		if (middle ** power <= n << (64n * power)) low = middle;
		else high = middle;
	}
	return BigInt.asUintN(64, low);
}
const primes: bigint[] = [];
for (let n = 2n; primes.length < 80; n++) if (primes.every((p) => n % p)) primes.push(n);
const starts = primes.slice(0, 16).map((p) => root(p, 2n));
let cubes: bigint[] | undefined;

// (state, data, count of blocks). Every round stands there by itself, so its values only change
// their names and never their places.
function sha(mask: number, large: boolean) {
	const r = new Routine(mask), kind = large ? L : I, size = large ? 8 : 4, rounds = large ? 80 : 64;
	const [state, data, count] = r.locals(3), block = r.local(V);
	const h = r.locals(8, kind), s = r.locals(8, kind), w = r.locals(16, kind), t = r.local(kind), pairs = r.locals(2, kind);
	const [plus, with_, mix] = large ? [sums, ands, xors] : [sum, and, xor];
	const turn = (x: Part, n: number): Part => (large ? [x, long(BigInt(n)), 0x8a] : [x, int(n), 0x78]);
	const shift = (x: Part, n: number): Part => (large ? [x, long(BigInt(n)), 0x88] : [x, int(n), 0x76]);
	const turned = (x: number, [a, b, c]: number[]) => mix(turn(get(x), a!), turn(get(x), b!), turn(get(x), c!));
	const small = (x: number, [a, b, c]: number[]) => mix(turn(get(x), a!), turn(get(x), b!), shift(get(x), c!));
	const [sa, se, w1, w2] = large ? [[28, 34, 39], [14, 18, 41], [1, 8, 7], [19, 61, 6]] : [[2, 13, 22], [6, 11, 25], [7, 18, 3], [17, 19, 10]];
	const read = large ? wide : word, write = large ? putWide : putWord;
	cubes ??= primes.map((p) => root(p, 3n));
	const all: Part[] = [], each = 16 / size;
	for (let i = 0; i < 16; i += each) {
		const order = large ? [7, 6, 5, 4, 3, 2, 1, 0, 15, 14, 13, 12, 11, 10, 9, 8] : swapped;
		all.push(put(block, shuffle(load(get(data), i * size), none, order)), upTo(each).map((k) => put(w[i + k]!, [get(block), v(large ? 29 : 27), k])));
	}
	let [a, b, c, d, e, f, g, k] = s, [last, now] = pairs;
	all.push(put(last, mix(get(b), get(c))));
	for (let i = 0; i < rounds; i++) {
		const x = w[i % 16]!;
		if (i > 15) all.push(put(x, plus(get(x), small(w[(i + 1) % 16]!, w1!), get(w[(i + 9) % 16]!), small(w[(i + 14) % 16]!, w2!))));
		all.push(
			put(t, plus(get(k), turned(e, se!), mix(with_(mix(get(f), get(g)), get(e)), get(g)), large ? long(cubes[i]!) : int(Number(cubes[i]! >> 32n)), get(x))),
			put(d, plus(get(d), get(t))),
			// The majority of three bits, with what the round before knows of two of them
			put(now, mix(get(a), get(b))),
			put(k, plus(get(t), turned(a, sa!), mix(with_(get(now), get(last)), get(b)))),
		);
		[a, b, c, d, e, f, g, k, last, now] = [k, a, b, c, d, e, f, g, now, last];
	}
	return r.done(
		put(count, r.number(0)), when(get(count), [], 0x0f), put(data, r.place(1)), put(state, r.place(2)),
		h.map((x, i) => put(x, read(get(state), i * size))),
		again([
			s.map((x, i) => put(x, get(h[i]!))), all, h.map((x, i) => put(x, plus(get(x), get(s[i]!)))),
			put(data, sum(get(data), int(16 * size))), put(count, less(get(count), int(1))),
		], get(count)),
		h.map((x, i) => write(get(state), get(x), i * size)),
	);
}

// (bits, out)
function shaStart(mask: number) {
	const r = new Routine(mask), out = r.local(), is = (bits: number): Part => [r.number(1), int(bits), 0x46];
	const first = (from: number) => starts.slice(from, from + 8).map((x, i) => putWide(get(out), long(x), 8 * i));
	return r.done(put(out, r.place(0)), when(is(256), starts.slice(0, 8).map((x, i) => putWord(get(out), int(Number(x >> 32n)), 4 * i)), when(is(384), first(8), first(0))));
}
// (from, to, count, size) turns the bytes of words around.
function shaWords(mask: number) {
	const r = new Routine(mask), [from, to, count, size] = r.locals(4), block = r.local(V);
	const turned = (x: Part, n: number): Part => [[put(block, x), shuffle(get(block), none, [7, 6, 5, 4, 3, 2, 1, 0, 15, 14, 13, 12, 11, 10, 9, 8])], v(29), n];
	return r.done(
		put(size, r.number(0)), put(count, r.number(1)), put(to, r.place(2)), put(from, r.place(3)),
		when(get(count), again([
			when([get(size), int(8), 0x46], putWide(get(to), turned([wide(get(from)), v(18)], 0)), putWord(get(to), lane(shuffle([word(get(from)), v(17)], none, swapped), 0))),
			put(from, sum(get(from), get(size))), put(to, sum(get(to), get(size))), put(count, less(get(count), int(1))),
		], get(count))),
	);
}

// ---- SHA-3 ----
// The numbers of the rounds follow from a shift register, and the turns from a walk through the state.
function keccak(mask: number, room: number) {
	const r = new Routine(mask), [state, i] = r.locals(2), s = r.locals(25, L), c = r.locals(5, L), [a, b] = r.locals(2, L);
	const turn = (x: Part, n: number): Part => [x, long(BigInt(n)), 0x89], numbers: bigint[] = [];
	for (let round = 0, x = 1; round < 24; round++) {
		numbers.push(0n);
		for (let j = 0; j < 7; j++) {
			if (x & 1) numbers[round]! ^= 1n << BigInt((1 << j) - 1);
			x = (x << 1) ^ (x >> 7 ? 0x171 : 0);
		}
	}
	const walk: Part[] = [put(a, get(s[1]!))];
	for (let k = 0, x = 1, y = 0; k < 24; k++) {
		[x, y] = [y, (2 * x + 3 * y) % 5];
		const to = s[x + 5 * y]!;
		walk.push(put(b, get(to)), put(to, turn(get(a), (((k + 1) * (k + 2)) / 2) % 64)), put(a, get(b)));
	}
	return r.done(
		numbers.map((x, k) => putWide(int(room), long(x), 8 * k)), put(state, r.place(0)), s.map((x, k) => put(x, wide(get(state), 8 * k))),
		again([
			c.map((x, k) => put(x, xors(...(upTo(5).map((y) => get(s[k + 5 * y]!)) as [Part])))),
			s.map((x, k) => put(x, xors(get(x), get(c[(k + 4) % 5]!), turn(get(c[(k + 1) % 5]!), 1)))),
			walk,
			upTo(5).map((y) => [c.map((x, k) => put(x, get(s[k + 5 * y]!))), c.map((x, k) => put(s[k + 5 * y]!, xors(get(x), ands(xors(get(c[(k + 1) % 5]!), long(-1n)), get(c[(k + 2) % 5]!)))))]),
			put(s[0]!, xors(get(s[0]!), wide(sum(int(room), get(i))))), put(i, sum(get(i), int(8))),
		], [get(i), int(192), 0x47]),
		s.map((x, k) => putWide(get(state), get(x), 8 * k)),
	);
}

// ---- Argon2 ----
// (to, a, b, work, keep)
function argon(mask: number) {
	const r = new Routine(mask), [to, a, b, work, i] = r.locals(5), x = r.locals(8, V), [t, kept] = r.locals(2, V), step = r.local(), next = r.local(), at = r.local();
	const plus = two(...v(206)), turned = (n: number) => upTo(16).map((k) => (k & 8) + ((k + n / 8) & 7));
	// Only the low halves of the words are multiplied.
	const low = (y: number) => shuffle(get(y), get(y), [0, 1, 2, 3, 8, 9, 10, 11, 0, 1, 2, 3, 8, 9, 10, 11]);
	const grow = (p: number, q: number) => [put(t, [low(p), low(q), v(222)]), put(p, plus(get(p), get(q), get(t), get(t)))];
	const turn = (p: number, q: number, n: number) => [put(p, mixed(get(p), get(q))), put(p, shuffle(get(p), get(p), turned(n)))];
	const quarter = (a: number, b: number, c: number, d: number) => [
		grow(a, b), turn(d, a, 32), grow(c, d), turn(b, c, 24), grow(a, b), turn(d, a, 16), grow(c, d),
		put(b, mixed(get(b), get(c))), put(b, either(plus(get(b), get(b)), [get(b), int(63), v(205)])),
	];
	const cross = (p: number, q: number) => {
		const places = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23];
		return [put(t, get(p)), put(p, shuffle(get(p), get(q), places)), put(q, shuffle(get(q), get(t), places))];
	};
	const [a0, a1, b0, b1, c0, c1, d0, d1] = x as Names;
	const blocks = (body: Part) => [put(i, int(0)), again([body, put(i, sum(get(i), int(16)))], less(int(1024), get(i)))];
	const part = (from: number) => sum(get(from), get(i)), places = (body: (k: number) => Part) => [put(at, sum(get(work), get(i))), x.map((_, k) => [body(k), put(at, sum(get(at), get(step)))])];
	const half = (words: number, size: number): Part => [
		put(step, int(words)), put(next, int(size)), put(i, int(0)),
		again([
			places((k) => put(x[k]!, load(get(at)))),
			quarter(a0, b0, c0, d0), quarter(a1, b1, c1, d1), cross(b0, b1), cross(d1, d0),
			quarter(a0, b0, c1, d1), quarter(a1, b1, c0, d0), cross(b1, b0), cross(d0, d1),
			// Crossing back has left two pairs in each other's place.
			places((k) => store(get(at), get([a0, a1, b1, b0, c0, c1, d1, d0][k]!))),
			put(i, sum(get(i), get(next))),
		], [get(i), int(8 * size), 0x47]),
	];
	return r.done(
		put(kept, [[long(0n), r.number(0), 0xad, 0x7d], v(18)]), put(work, r.place(1)), put(b, r.place(2)), put(a, r.place(3)), put(to, r.place(4)),
		blocks([put(t, mixed(load(part(a)), load(part(b)))), store(part(work), get(t)), store(part(to), mixed(get(t), both(load(part(to)), get(kept))))]),
		half(16, 128), half(128, 16),
		blocks(store(part(to), mixed(load(part(to)), load(part(work))))),
	);
}
// (leaf, out). The only features are those for AES, because the routines for it are here.
function features(mask: number) {
	const r = new Routine(mask);
	return r.done(store(r.place(0), none), when([r.number(1), int(1), 0x46], putWord(r.place(0), int(0x02080202), 8)));
}

// ---- AES ----
const times = (a: number, b: number) => {
	let all = 0;
	for (; b; b >>= 1, a = (a << 1) ^ (a >> 7 ? 0x11b : 0)) if (b & 1) all ^= a;
	return all;
};
const power = (a: number, n: number): number => (n ? times(n & 1 ? a : 1, power(times(a, a), n >> 1)) : 1);
const inverted = (a: number) => power(a, 254);
// A byte is k + i*t with i and k from the 16 numbers of the smaller field, where t*t = a*t + a. Its
// inverse needs only inverses of such small numbers: with j = i + k they come together in
// p = 1/(1/(1/i + a/k) + j) and q = 1/(1/(1/j + a/k) + i), and the inverse is a sum of multiples
// of p and q. Every 1/x is a table of 16 bytes, where 128 stands for 1/0 and gives 0 as an index.
function boxes() {
	const small = upTo(256).filter((x) => power(x, 16) === x), basis: number[] = [], numbers = [0];
	for (const x of small) if (!numbers.includes(x)) basis.push(x), numbers.push(...numbers.map((y) => y ^ x));
	const code = (x: number) => numbers.indexOf(x);
	let a = 0, t = 0;
	for (const x of small) for (let y = 0; y < 256 && !t; y++) if (x && !small.includes(y) && !(times(y, y) ^ times(x, y) ^ x)) [a, t] = [x, y];
	const inside = new Uint8Array(256);
	for (let i = 0; i < 16; i++) for (let k = 0; k < 16; k++) inside[numbers[k]! ^ times(numbers[i]!, t)] = (i << 4) | k;
	const spread = (x: number) => [0, 1, 2, 3, 4].reduce((all, n) => all ^ (x << n) ^ (x >> (8 - n)), 0) & 255;
	const ways = [1 ^ times(t, times(1 ^ inverted(a), inverted(a))), times(t, inverted(times(a, a)))];
	const out = (then: (x: number) => number) => ways.map((way) => upTo(16).map((x) => (x ? then(spread(times(inverted(numbers[x]!), way))) : 0)));
	return {
		low: upTo(16).map((x) => inside[x]!), high: upTo(16).map((x) => inside[x << 4]!),
		inverse: upTo(16).map((x) => (x ? code(inverted(numbers[x]!)) : 128)), over: upTo(16).map((x) => (x ? code(times(a, inverted(numbers[x]!))) : 128)),
		once: out((x) => inside[x]!), twice: out((x) => inside[times(x, 2)]!), plain: out((x) => x),
	};
}
let known: ReturnType<typeof boxes> | undefined;
class Aes extends Routine {
	private readonly tables: Part[] = [];
	private readonly x = this.locals(5, V);
	private readonly box = (known ??= boxes());
	readonly low = this.table(this.box.low);
	readonly high = this.table(this.box.high);
	private readonly inverse = this.table(this.box.inverse);
	private readonly over = this.table(this.box.over);
	private readonly half = this.table(Array(16).fill(15));
	// Each byte divided by 16. There is no quick shift of bytes.
	private above(from: number): Part {
		return both([get(from), int(4), v(205)], get(this.half));
	}
	// Constants stand in locals, so nobody loads them in every round.
	table(bytes: number[]) {
		const at = this.local(V);
		this.tables.push(put(at, table(bytes)));
		return at;
	}
	pair(bytes: number[][]) {
		return bytes.map((b) => this.table(b)) as [number, number, ...number[]];
	}
	get begin(): Part {
		return this.tables;
	}
	// The other way to write a byte
	inside(from: number): Part {
		return mixed(pick(get(this.low), both(get(from), get(this.half))), pick(get(this.high), this.above(from)));
	}
	// What the S-box needs of a state inside, and then a sum of two tables
	invert(from: number): Part {
		const [k, i, j, p, q] = this.x, one = (x: Part) => pick(get(this.inverse), x);
		return [
			put(k, both(get(from), get(this.half))), put(i, this.above(from)), put(j, mixed(get(i), get(k))), put(k, pick(get(this.over), get(k))),
			put(p, mixed(one(mixed(one(get(i)), get(k))), get(j))), put(q, mixed(one(mixed(one(get(j)), get(k))), get(i))),
		];
	}
	box_([first, second]: [number, number, ...number[]]): Part {
		return mixed(pick(get(first), get(this.x[3]!)), pick(get(second), get(this.x[4]!)));
	}
}
// The rows move by their number, and then each byte comes from the one that is n rows below.
const moved = (n: number) => upTo(16).map((i) => { const r = (i + n) & 3; return ((4 * ((i >> 2) + r)) & 12) + r; });
const added = 0x63;

// (key, size, out) gives the number of rounds.
function aesKeys(mask: number) {
	const r = new Aes(mask), [from, n, out, i, c, x, end, rest] = r.locals(8), held = r.local(V);
	const plain = r.pair(known!.plain);
	const substitute = put(x, xor([put(held, [get(x), v(17)]), put(held, r.inside(held)), r.invert(held), lane(r.box_(plain), 0)], int(0x63636363)));
	const at = (k: Part) => sum(get(out), [k, int(2), 0x74]);
	return r.done(
		r.begin, put(out, r.place(0)), put(n, [r.number(1), int(2), 0x76]), put(from, r.place(2)), put(c, int(1)), put(end, sum([get(n), int(2), 0x74], int(28))),
		put(i, int(0)), again([putWord(at(get(i)), word(sum(get(from), [get(i), int(2), 0x74]))), put(i, sum(get(i), int(1)))], [get(i), get(n), 0x49]),
		put(x, word(at(less(get(i), int(1))))),
		again([
			put(rest, [get(i), get(n), 0x70]),
			when([get(rest), 0x45], [put(x, [get(x), int(8), 0x78]), substitute, put(x, xor(get(x), get(c))), put(c, xor([get(c), int(1), 0x74], [[get(c), int(7), 0x76], int(0x11b), 0x6c]))],
				when(and([get(n), int(6), 0x4b], [get(rest), int(4), 0x46]), substitute)),
			put(x, xor(get(x), word(at(less(get(i), get(n)))))), putWord(at(get(i)), get(x)), put(i, sum(get(i), int(1))),
		], [get(i), get(end), 0x49]),
		sum(get(n), int(6)), 0xad,
	);
}
// (keys, rounds, counter, from, to, n). Four blocks take their rounds side by side, because each
// step waits for the one before it and the processor has room for more.
function aesCounter(mask: number, room: number) {
	const r = new Aes(mask), [keys, rounds, counter, from, to, n, i, count, last] = r.locals(9);
	const [start, s, d, key] = r.locals(4, V), side = r.locals(4, V);
	const [once, twice, plain] = [r.pair(known!.once), r.pair(known!.twice), r.pair(known!.plain)];
	const ways = r.pair([0, 1, 2, 3].map(moved)), move = (x: Part, n: number) => pick(x, get(ways[n]!));
	const big = (x: Part) => lane(shuffle([x, v(17)], none, swapped), 0);
	const stream = (blocks: number) => {
		const all = side.slice(0, blocks);
		return [
			all.map((a, k) => [put(a, [get(start), xor(big(sum(get(count), int(k))), get(keys)), v(28), 3]), put(a, r.inside(a))]), put(i, int(16)),
			again([
				put(key, load(sum(int(room), get(i)))),
				all.map((a) => [
					r.invert(a), put(s, r.box_(once)), put(d, r.box_(twice)),
					put(a, mixed(get(key), move(get(d), 0), move(mixed(get(s), get(d)), 1), move(get(s), 2), move(get(s), 3))),
				]),
				put(i, sum(get(i), int(16))),
			], [get(i), get(rounds), 0x47]),
			put(key, mixed(load(get(last)), every(added))),
			all.map((a) => [r.invert(a), put(s, r.box_(plain)), put(a, mixed(move(get(s), 0), get(key)))]), put(count, sum(get(count), int(blocks))),
		];
	};
	const whole = (blocks: number) => {
		const all = side.slice(0, blocks), size = int(16 * blocks);
		// The output can lie before the input, so all of the input is read first.
		return [
			all.map((a, k) => put(a, mixed(get(a), load(get(from), 16 * k)))), all.map((a, k) => store(get(to), get(a), 16 * k)),
			put(from, sum(get(from), size)), put(to, sum(get(to), size)), put(n, less(get(n), size)),
		];
	};
	const one_ = side[0];
	return r.done(
		put(n, r.number(0)), when(get(n), [], 0x0f), r.begin,
		put(to, r.place(1)), put(from, r.place(2)), put(counter, r.place(3)), put(rounds, [r.number(4), int(4), 0x74]), put(keys, r.place(5)),
		// The keys as the rounds need them, with the constant of the S-box
		put(i, int(16)),
		again([put(s, mixed(load(sum(get(keys), get(i))), every(added))), store(sum(int(room), get(i)), r.inside(s)), put(i, sum(get(i), int(16)))], [get(i), get(rounds), 0x49]),
		put(last, sum(get(keys), get(rounds))),
		put(start, mixed(load(get(counter)), load(get(keys)))), put(count, big(word(get(counter), 12))), put(keys, word(get(keys), 12)),
		when([get(n), int(64), 0x4f], again([stream(4), whole(4)], [get(n), int(64), 0x4f])),
		when(get(n), again([
			stream(1),
			when([get(n), int(16), 0x49], [
				store(int(room), get(one_)), put(i, int(0)),
				again([putOne(sum(get(to), get(i)), xor(one(sum(get(from), get(i))), one(sum(int(room), get(i))))), put(i, sum(get(i), int(1)))], [get(i), get(n), 0x49]),
				put(n, int(0)),
			], whole(1)),
		], get(n))),
		putWord(get(counter), big(get(count)), 12),
		// Nothing of a secret stays.
		int(room), int(0), int(256), 0xfc, 11, 0,
	);
}

// ---- GCM ----
// (h, table). The table holds only the key, and __ghash makes the rest.
const ghashKey = (mask: number) => {
	const r = new Routine(mask);
	return r.done(store(r.place(0), load(r.place(1))));
};
// (table, sum, data, n). The first bit of a block belongs to x^0. With its bytes in reverse order a
// block is a number whose highest bit comes first, so a product with x moves it to the right. For
// each byte of the key there are two tables: that byte of all products of the key with four bits.
// So 16 steps, each a byte further, make the product with a block.
function ghash(mask: number, room: number) {
	const r = new Routine(mask), [key, at, data, n, i] = r.locals(5), [a, b] = r.locals(2, L);
	const [x, low, high, top, bottom, half, order] = r.locals(7, V);
	const bit = (k: number) => table(upTo(16).map((x) => ((x >> k) & 1 ? 255 : 0)));
	const further = upTo(16).map((k) => k + 1), right = (p: Part, k: number): Part => [p, int(k), v(205)], left = (p: Part, k: number): Part => [p, int(k), v(203)];
	const rows = room + 128;
	const row = (i: number, first: number) => mixed(none, ...[0, 1, 2, 3].map((k) => both([int(room + 16 * (first + k) + i), v(7), 0, 0], bit(3 - k))));
	const straight = (p: Part) => pick(p, get(order));
	// low has the bits from x^0 on and high those from x^128 on.
	const block = [
		put(top, both(right(get(x), 4), get(half))), put(bottom, both(get(x), get(half))),
		upTo(16).reverse().map((i) => {
			const here = mixed(pick(load(int(rows), 32 * i), get(top)), pick(load(int(rows), 32 * i + 16), get(bottom)));
			return i === 15 ? [put(low, here), put(high, none)] : [put(high, shuffle(get(high), get(low), further)), put(low, mixed(shuffle(get(low), none, further), here))];
		}),
		// x^128 = 1 + x + x^2 + x^7. What goes beyond x^128 once more is added to high before.
		put(top, shuffle(none, get(high), [0, 1, 2, 3, 4, 5, 6, 7, 16, 17, 18, 19, 20, 21, 22, 23])),
		put(high, mixed(get(high), left(get(top), 63), left(get(top), 62), left(get(top), 57))),
		put(top, shuffle(get(high), none, upTo(16).map((k) => k + 8))),
		put(x, mixed(get(low), get(high), ...[1, 2, 7].flatMap((k) => [right(get(high), k), left(get(top), 64 - k)]))),
	];
	return r.done(
		put(n, r.number(0)), when(get(n), [], 0x0f), put(data, r.place(1)), put(at, r.place(2)), put(key, r.place(3)), put(half, every(15)), put(order, table(reversed)),
		put(x, straight(load(get(key)))), put(a, [get(x), v(29), 1]), put(b, [get(x), v(29), 0]),
		upTo(8).map((k) => [
			store(int(room), straight([[get(b), v(18)], get(a), v(30), 1]), 16 * k),
			put(i, [get(b), 0xa7]), put(b, ors([get(b), long(1n), 0x88], [get(a), long(63n), 0x86])),
			put(a, xors([get(a), long(1n), 0x88], ands(lesser(long(0n), [and(get(i), int(1)), 0xad]), long(0xe1n << 56n)))),
		]),
		upTo(16).map((i) => [store(int(rows), row(i, 0), 32 * i), store(int(rows), row(i, 4), 32 * i + 16)]),
		put(x, straight(load(get(at)))),
		again([
			when([get(n), int(16), 0x49], [
				// The last bytes, with zeros behind them
				store(int(room), none), int(room), get(data), get(n), 0xfc, 10, 0, 0, put(data, int(room)), put(n, int(16)),
			]),
			put(x, mixed(get(x), straight(load(get(data))))), block, put(data, sum(get(data), int(16))), put(n, less(get(n), int(16))),
		], get(n)),
		store(get(at), straight(get(x))),
		int(room), int(0), int(128 + 512), 0xfc, 11, 0,
	);
}
// (a, b, n) gives 0 when both have the same bytes.
function differs(mask: number) {
	const r = new Routine(mask), [a, b, n, all] = r.locals(4);
	return r.done(
		put(n, r.number(0)), put(b, r.place(1)), put(a, r.place(2)),
		when(get(n), again([
			put(n, less(get(n), int(1))), put(all, or(get(all), xor(one(sum(get(a), get(n))), one(sum(get(b), get(n)))))),
		], get(n))),
		get(all), 0xad,
	);
}

// ---- ChaCha20 and Poly1305 ----
// (state, from, to, n). Each vector is a row of the state.
function chacha(mask: number, room: number) {
	const r = new Routine(mask), [state, from, to, n, i] = r.locals(5), w = r.locals(4, V), x = r.locals(4, V);
	const [a, b, c, d] = x;
	const by = (p: number, q: number, turn: (x: Part) => Part) => put(p, turn(mixed(get(p), get(q))));
	const bytes = (n: number) => (y: Part) => shuffle(y, none, upTo(16).map((k) => (k & 12) + ((k + 4 - n) & 3)));
	const held = r.local(V), bits = (n: number) => (y: Part) => [put(held, y), either([get(held), int(n), v(171)], [get(held), int(32 - n), v(173)])];
	const quarter = [put(a, words(get(a), get(b))), by(d, a, bytes(2)), put(c, words(get(c), get(d))), by(b, c, bits(12)), put(a, words(get(a), get(b))), by(d, a, bytes(1)), put(c, words(get(c), get(d))), by(b, c, bits(7))];
	const turn = (p: number, n: number) => put(p, shuffle(get(p), none, upTo(16).map((k) => (k + 4 * n) & 15)));
	return r.done(
		put(n, r.number(0)), when(get(n), [], 0x0f), put(to, r.place(1)), put(from, r.place(2)), put(state, r.place(3)), w.map((p, k) => put(p, load(get(state), 16 * k))),
		again([
			x.map((p, k) => put(p, get(w[k]!))), put(i, int(10)),
			again([quarter, turn(b, 1), turn(c, 2), turn(d, 3), quarter, turn(b, 3), turn(c, 2), turn(d, 1), put(i, less(get(i), int(1)))], get(i)),
			x.map((p, k) => put(p, words(get(p), get(w[k]!)))), put(w[3]!, words(get(w[3]!), table([1, ...Array(15).fill(0)]))),
			when([get(n), int(64), 0x49], [
				x.map((p, k) => store(int(room), get(p), 16 * k)), put(i, int(0)),
				again([putOne(sum(get(to), get(i)), xor(one(sum(get(from), get(i))), one(sum(int(room), get(i))))), put(i, sum(get(i), int(1)))], [get(i), get(n), 0x49]),
				put(n, int(0)),
			], [
				x.map((p, k) => put(p, mixed(get(p), load(get(from), 16 * k)))), x.map((p, k) => store(get(to), get(p), 16 * k)),
				put(from, sum(get(from), int(64))), put(to, sum(get(to), int(64))), put(n, less(get(n), int(64))),
			]),
		], get(n)),
		store(get(state), get(w[3]!), 48), int(room), int(0), int(64), 0xfc, 11, 0,
	);
}
const low26 = long(0x3ffffffn), low32 = long(0xffffffffn);
const right = (x: Part, n: number): Part => [x, long(BigInt(n)), 0x88], left = (x: Part, n: number): Part => [x, long(BigInt(n)), 0x86];
// Five parts of 26 bits from two words and what stands above them
const parted = (a: number, b: number, above: Part): Part[] => [
	ands(get(a), low26), ands(right(get(a), 26), low26), ands(ors(right(get(a), 52), left(get(b), 12)), low26), ands(right(get(b), 14), low26), ors(right(get(b), 40), left(above, 24)),
];
const together = (h: number[]): [Part, Part] => [
	ors(get(h[0]!), left(get(h[1]!), 26), left(get(h[2]!), 52)), ors(right(get(h[2]!), 12), left(get(h[3]!), 14), left(get(h[4]!), 40)),
];
// What a part has above its 26 bits goes to the next one, and from the last one five times to the first.
const carried = (h: number[], from: number, to: number) => {
	const more = right(get(h[from]!), 26);
	return [put(h[to]!, sums(get(h[to]!), to ? more : products(more, long(5n)))), put(h[from]!, ands(get(h[from]!), low26))];
};
// (state, data, n) for whole blocks: the sum stands at 0 and the key at 24.
function poly(mask: number) {
	const r = new Routine(mask), [state, data, n] = r.locals(3), [a, b] = r.locals(2, L), h = r.locals(5, L), k = r.locals(5, L), d = r.locals(5, L);
	return r.done(
		put(n, r.number(0)), put(data, r.place(1)), put(state, r.place(2)), when([get(n), int(16), 0x49], 0x0f),
		put(a, wide(get(state), 24)), put(b, wide(get(state), 32)), parted(a, b, long(0n)).map((p, i) => put(k[i]!, p)),
		put(a, wide(get(state))), put(b, wide(get(state), 8)), parted(a, b, wide(get(state), 16)).map((p, i) => put(h[i]!, p)),
		again([
			put(a, wide(get(data))), put(b, wide(get(data), 8)), parted(a, b, long(1n)).map((p, i) => put(h[i]!, sums(get(h[i]!), p))),
			d.map((to, i) => put(to, sums(long(0n), ...h.map((x, j) => products(get(x), get(k[(i - j + 5) % 5]!), ...(j > i ? [long(5n)] : [])))))),
			d.map((from, i) => put(h[i]!, get(from))),
			carried(h, 0, 1), carried(h, 1, 2), carried(h, 2, 3), carried(h, 3, 4), carried(h, 4, 0), carried(h, 0, 1),
			put(data, sum(get(data), int(16))), put(n, less(get(n), int(16))),
		], [get(n), int(16), 0x4f]),
		carried(h, 1, 2), carried(h, 2, 3), carried(h, 3, 4),
		together(h).map((p, i) => putWide(get(state), p, 8 * i)), putWide(get(state), right(get(h[4]!), 24), 16),
	);
}
// (state, out) adds the second half of the key at 40.
function polyEnd(mask: number) {
	const r = new Routine(mask), [state, out] = r.locals(2), [a, b, c, is] = r.locals(4, L), h = r.locals(5, L), g = r.locals(5, L);
	const halves = (x: number): [Part, Part] => [ands(get(x), low32), right(get(x), 32)];
	const [a0, a1] = halves(a), [b0, b1] = halves(b), key = (i: number): Part => [get(state), 0x35, 0, 40 + 4 * i];
	return r.done(
		put(out, r.place(0)), put(state, r.place(1)),
		put(a, wide(get(state))), put(b, wide(get(state), 8)), parted(a, b, wide(get(state), 16)).map((p, i) => put(h[i]!, p)),
		carried(h, 4, 0), carried(h, 0, 1), carried(h, 1, 2), carried(h, 2, 3), carried(h, 3, 4),
		// All ones when the sum and 5 reach 2^130, which takes the modulus away
		put(c, long(5n)), g.map((to, i) => [put(c, sums(get(c), get(h[i]!))), put(to, ands(get(c), low26)), put(c, right(get(c), 26))]), put(is, lesser(long(0n), get(c))),
		h.map((x, i) => put(x, xors(get(x), ands(xors(get(x), get(g[i]!)), get(is))))),
		together(h).map((p, i) => put([a, b][i]!, p)), put(c, long(0n)),
		[a0, a1, b0, b1].map((p, i) => [put(c, sums(get(c), p, key(i))), [get(out), get(c), 0x3e, 0, 4 * i], put(c, right(get(c), 32))]),
	);
}

// By their numbers in scripts/ciphers.s, and whether they give a number back. The room has 1 KiB.
export const seals: Record<number, { gives: boolean; code(mask: number, room: number): Code }> = {
	1: { gives: false, code: features },
	3: { gives: false, code: (mask) => sha(mask, false) },
	4: { gives: false, code: (mask) => sha(mask, true) },
	5: { gives: false, code: shaStart },
	6: { gives: false, code: shaWords },
	7: { gives: true, code: aesKeys },
	8: { gives: false, code: aesCounter },
	9: { gives: false, code: ghashKey },
	10: { gives: false, code: ghash },
	11: { gives: false, code: chacha },
	12: { gives: false, code: poly },
	13: { gives: false, code: polyEnd },
	18: { gives: true, code: differs },
	// No letters read, so the general way reads them all.
	19: { gives: true, code: () => flat([0, long(0n), 0x0b]) },
	20: { gives: false, code: keccak },
	22: { gives: false, code: argon },
};
