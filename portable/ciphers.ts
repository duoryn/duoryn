// The parts of scripts/ciphers.s that a portable program can reach. It finds no
// processor features here, so digests take their plain path. The translator
// passes the place of a primitive in that file and where its arguments are,
// the last one first.
function root(n: bigint, power: bigint) {
	// The first 64 bits behind the point of a square or cube root.
	let low = 0n,
		high = 1n << 80n;
	while (high - low > 1n) {
		const middle = (low + high) >> 1n;
		if (middle ** power <= n << (64n * power)) low = middle;
		else high = middle;
	}
	return BigInt.asUintN(64, low);
}
const primes: bigint[] = [];
for (let n = 2n; primes.length < 80; n++)
	if (primes.every((p) => n % p)) primes.push(n);
const starts = primes.slice(0, 16).map((p) => root(p, 2n));
const wide = primes.map((p) => root(p, 3n));
// SHA-256 takes the first half of the same constants.
const narrow = Int32Array.from(wide.slice(0, 64), (k) => Number(k >> 32n));

const turn = (x: number, n: number) => (x >>> n) | (x << (32 - n));
function sha256(view: DataView, state: number, data: number, count: number) {
	const w = new Int32Array(64),
		h = new Int32Array(8);
	for (let i = 0; i < 8; i++) h[i] = view.getInt32(state + 4 * i, true);
	for (; count > 0; count--, data += 64) {
		for (let i = 0; i < 16; i++) w[i] = view.getInt32(data + 4 * i);
		for (let i = 16; i < 64; i++) {
			const x = w[i - 15]!,
				y = w[i - 2]!;
			w[i] =
				w[i - 16]! + w[i - 7]! +
				(turn(x, 7) ^ turn(x, 18) ^ (x >>> 3)) +
				(turn(y, 17) ^ turn(y, 19) ^ (y >>> 10));
		}
		let a = h[0]!, b = h[1]!, c = h[2]!, d = h[3]!;
		let e = h[4]!, f = h[5]!, g = h[6]!, k = h[7]!;
		for (let i = 0; i < 64; i++) {
			const one =
				k + (turn(e, 6) ^ turn(e, 11) ^ turn(e, 25)) +
				((e & f) ^ (~e & g)) + narrow[i]! + w[i]!;
			const two =
				(turn(a, 2) ^ turn(a, 13) ^ turn(a, 22)) +
				((a & b) ^ (a & c) ^ (b & c));
			k = g;
			g = f;
			f = e;
			e = (d + one) | 0;
			d = c;
			c = b;
			b = a;
			a = (one + two) | 0;
		}
		for (const [i, v] of [a, b, c, d, e, f, g, k].entries()) h[i] = h[i]! + v;
	}
	for (let i = 0; i < 8; i++) view.setInt32(state + 4 * i, h[i]!, true);
}

const whole = (x: bigint) => BigInt.asUintN(64, x);
const spin = (x: bigint, n: bigint) => (x >> n) | whole(x << (64n - n));
function sha512(view: DataView, state: number, data: number, count: number) {
	const h: bigint[] = [];
	for (let i = 0; i < 8; i++) h.push(view.getBigUint64(state + 8 * i, true));
	for (; count > 0; count--, data += 128) {
		const w: bigint[] = [];
		for (let i = 0; i < 16; i++) w.push(view.getBigUint64(data + 8 * i));
		for (let i = 16; i < 80; i++) {
			const x = w[i - 15]!,
				y = w[i - 2]!;
			w.push(whole(
				w[i - 16]! + w[i - 7]! +
				(spin(x, 1n) ^ spin(x, 8n) ^ (x >> 7n)) +
				(spin(y, 19n) ^ spin(y, 61n) ^ (y >> 6n)),
			));
		}
		const s = [...h];
		for (let i = 0; i < 80; i++) {
			const [a, b, c, d, e, f, g, k] = s as [
				bigint, bigint, bigint, bigint, bigint, bigint, bigint, bigint,
			];
			const one =
				k + (spin(e, 14n) ^ spin(e, 18n) ^ spin(e, 41n)) +
				((e & f) ^ (whole(~e) & g)) + wide[i]! + w[i]!;
			const two =
				(spin(a, 28n) ^ spin(a, 34n) ^ spin(a, 39n)) +
				((a & b) ^ (a & c) ^ (b & c));
			s.pop();
			s.unshift(whole(one + two));
			s[4] = whole(d + one);
		}
		for (let i = 0; i < 8; i++) h[i] = whole(h[i]! + s[i]!);
	}
	for (let i = 0; i < 8; i++) view.setBigUint64(state + 8 * i, h[i]!, true);
}

export function cipher(id: number, view: DataView, at: number, mask: number) {
	const word = (i: number) => Number(view.getBigInt64(at + 8 * i, true));
	const place = (i: number) => word(i) & mask;
	if (id === 1) {
		view.setBigInt64(place(0), 0n, true);
		view.setBigInt64(place(0) + 8, 0n, true);
	} else if (id === 3) sha256(view, place(2), place(1), word(0));
	else if (id === 4) sha512(view, place(2), place(1), word(0));
	else if (id === 5) {
		const bits = word(1);
		for (let i = 0; i < 8; i++) {
			if (bits === 256)
				view.setInt32(place(0) + 4 * i, Number(starts[i]! >> 32n), true);
			else view.setBigUint64(place(0) + 8 * i, starts[bits === 384 ? 8 + i : i]!, true);
		}
	} else if (id === 6) {
		const size = word(0),
			from = new Uint8Array(view.buffer).slice(place(3), place(3) + size * word(1));
		for (let i = 0; i < from.length; i++)
			view.setUint8(place(2) + i, from[(i - (i % size)) + size - 1 - (i % size)]!);
	} else
		throw Error(
			"Ciphers and signatures need Duoryn for Linux x86-64. A portable program can compute digests.",
		);
	return 0;
}
