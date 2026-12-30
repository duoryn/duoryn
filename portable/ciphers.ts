// The parts of scripts/ciphers.s that a portable program can reach. It finds no
// processor features for digests here, so they take their plain path. The translator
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

// ---- AES and GCM, ChaCha20 and Poly1305, SHA-3. No branch and no place in memory depends on a secret. ----

// 32 bytes stand in eight words: word b has bit b of each of them. So one step works on two blocks at once, and
// there is no table that a secret could be looked up in.
type Slices = Int32Array;
function multiply(a: Slices, b: Slices, out: Slices) {
	const a0 = a[0]!, a1 = a[1]!, a2 = a[2]!, a3 = a[3]!, a4 = a[4]!, a5 = a[5]!, a6 = a[6]!, a7 = a[7]!;
	const b0 = b[0]!, b1 = b[1]!, b2 = b[2]!, b3 = b[3]!, b4 = b[4]!, b5 = b[5]!, b6 = b[6]!, b7 = b[7]!;
	// The products from bit 8 on fold back as the polynomial x^8 + x^4 + x^3 + x + 1 says.
	const c14 = (a7 & b7), c13 = (a6 & b7) ^ (a7 & b6), c12 = (a5 & b7) ^ (a6 & b6) ^ (a7 & b5);
	const c11 = (a4 & b7) ^ (a5 & b6) ^ (a6 & b5) ^ (a7 & b4);
	const c10 = (a3 & b7) ^ (a4 & b6) ^ (a5 & b5) ^ (a6 & b4) ^ (a7 & b3) ^ c14;
	const c9 = (a2 & b7) ^ (a3 & b6) ^ (a4 & b5) ^ (a5 & b4) ^ (a6 & b3) ^ (a7 & b2) ^ c13 ^ c14;
	const c8 = (a1 & b7) ^ (a2 & b6) ^ (a3 & b5) ^ (a4 & b4) ^ (a5 & b3) ^ (a6 & b2) ^ (a7 & b1) ^ c12 ^ c13;
	out[0] = (a0 & b0) ^ c8;
	out[1] = (a0 & b1) ^ (a1 & b0) ^ c8 ^ c9;
	out[2] = (a0 & b2) ^ (a1 & b1) ^ (a2 & b0) ^ c9 ^ c10;
	out[3] = (a0 & b3) ^ (a1 & b2) ^ (a2 & b1) ^ (a3 & b0) ^ c8 ^ c10 ^ c11;
	out[4] = (a0 & b4) ^ (a1 & b3) ^ (a2 & b2) ^ (a3 & b1) ^ (a4 & b0) ^ c8 ^ c9 ^ c11 ^ c12;
	out[5] = (a0 & b5) ^ (a1 & b4) ^ (a2 & b3) ^ (a3 & b2) ^ (a4 & b1) ^ (a5 & b0) ^ c9 ^ c10 ^ c12 ^ c13;
	out[6] = (a0 & b6) ^ (a1 & b5) ^ (a2 & b4) ^ (a3 & b3) ^ (a4 & b2) ^ (a5 & b1) ^ (a6 & b0) ^ c10 ^ c11 ^ c13 ^ c14;
	out[7] = (a0 & b7) ^ (a1 & b6) ^ (a2 & b5) ^ (a3 & b4) ^ (a4 & b3) ^ (a5 & b2) ^ (a6 & b1) ^ (a7 & b0) ^ c11 ^ c12 ^ c14;
}
function square(a: Slices, out: Slices, times = 1) {
	let from = a;
	for (; times > 0; times--, from = out) {
		const a0 = from[0]!, a1 = from[1]!, a2 = from[2]!, a3 = from[3]!, a4 = from[4]!, a5 = from[5]!, a6 = from[6]!, a7 = from[7]!;
		out[0] = a0 ^ a4 ^ a6;
		out[1] = a4 ^ a6 ^ a7;
		out[2] = a1 ^ a5;
		out[3] = a4 ^ a5 ^ a6 ^ a7;
		out[4] = a2 ^ a4 ^ a7;
		out[5] = a5 ^ a6;
		out[6] = a3 ^ a5;
		out[7] = a6 ^ a7;
	}
}
const [t1, t2, t3, t4] = [0, 1, 2, 3].map(() => new Int32Array(8)) as [Slices, Slices, Slices, Slices];
// The S-box: the inverse, which is the 254th power, and then sums of its bits.
function substitute(x: Slices) {
	square(x, t1);
	multiply(t1, x, t2);
	square(t2, t3, 2);
	multiply(t3, t2, t4);
	square(t4, t4, 4);
	multiply(t4, t3, t4);
	multiply(t4, t1, t4);
	for (let i = 0; i < 8; i++)
		x[i] = t4[i]! ^ t4[(i + 4) & 7]! ^ t4[(i + 5) & 7]! ^ t4[(i + 6) & 7]! ^ t4[(i + 7) & 7]! ^ -((0x63 >> i) & 1);
}
function shiftRows(w: Slices) {
	for (let i = 0; i < 8; i++) {
		const x = w[i]!;
		let out = x & 0x11111111;
		for (let r = 1; r < 4; r++) {
			const row = x & (0x11111111 << r), low = ((1 << (16 - 4 * r)) - 1) * 0x10001;
			out |= ((row >>> (4 * r)) & low) | ((row << (16 - 4 * r)) & ~low);
		}
		w[i] = out;
	}
}
const next = (x: number) => ((x >>> 1) & 0x77777777) | ((x & 0x11111111) << 3);
function mixColumns(w: Slices) {
	for (let i = 0; i < 8; i++) t1[i] = w[i]! ^ next(w[i]!);
	const top = t1[7]!;
	for (let i = 0; i < 8; i++) {
		const twice = (i ? t1[i - 1]! : 0) ^ ((0x1b >> i) & 1 ? top : 0);
		w[i] = twice ^ next(w[i]!) ^ next(next(t1[i]!));
	}
}
function slice(bytes: Uint8Array, at: number, w: Slices) {
	w.fill(0);
	for (let i = 0; i < 32; i++) for (let b = 0; b < 8; b++) w[b]! |= ((bytes[at + i]! >> b) & 1) << i;
}
function unslice(w: Slices, bytes: Uint8Array) {
	for (let i = 0; i < 32; i++) {
		let one = 0;
		for (let b = 0; b < 8; b++) one |= ((w[b]! >>> i) & 1) << b;
		bytes[i] = one;
	}
}
const four = new Uint8Array(32), work = new Int32Array(8);
function substituted(word: number) {
	new DataView(four.buffer).setInt32(0, word, true);
	slice(four, 0, work);
	substitute(work);
	unslice(work, four);
	return new DataView(four.buffer).getInt32(0, true);
}
function aesKeys(view: DataView, key: number, size: number, out: number) {
	const n = size / 4, rounds = n + 6, w: number[] = [];
	for (let i = 0, c = 1; i < 4 * (rounds + 1); i++) {
		let one = i < n ? view.getInt32(key + 4 * i, true) : w[i - 1]!;
		if (i >= n && i % n === 0) {
			one = substituted((one >>> 8) | (one << 24)) ^ c;
			c = (c << 1) ^ (c >> 7 ? 0x11b : 0);
		} else if (n > 6 && i > n && i % n === 4) one = substituted(one);
		if (i >= n) one ^= w[i - n]!;
		w.push(one);
		view.setInt32(out + 4 * i, one, true);
	}
	return rounds;
}
function aesCounter(view: DataView, keys: number, rounds: number, counter: number, from: number, to: number, n: number) {
	const memory = new Uint8Array(view.buffer), blocks = new Uint8Array(32), two = new DataView(blocks.buffer);
	const sliced = Array.from({ length: rounds + 1 }, (_, i) => {
		const key = memory.slice(keys + 16 * i, keys + 16 * i + 16), w = new Int32Array(8);
		blocks.set(key);
		blocks.set(key, 16);
		slice(blocks, 0, w);
		return w;
	});
	const w = new Int32Array(8), start = memory.slice(counter, counter + 12);
	let count = view.getUint32(counter + 12);
	for (let done = 0; done < n; done += 32) {
		blocks.set(start);
		blocks.set(start, 16);
		two.setUint32(12, count);
		two.setUint32(28, count + 1);
		slice(blocks, 0, w);
		for (let i = 0; i < 8; i++) w[i]! ^= sliced[0]![i]!;
		for (let r = 1; r <= rounds; r++) {
			substitute(w);
			shiftRows(w);
			if (r < rounds) mixColumns(w);
			for (let i = 0; i < 8; i++) w[i]! ^= sliced[r]![i]!;
		}
		unslice(w, blocks);
		const size = Math.min(32, n - done);
		for (let i = 0; i < size; i++) memory[to + done + i] = memory[from + done + i]! ^ blocks[i]!;
		count = (count + (size > 16 ? 2 : 1)) >>> 0;
	}
	view.setUint32(counter + 12, count);
}
// The table holds only the key. What follows from it is made again for each call.
function ghash(view: DataView, table: number, sum: number, data: number, n: number) {
	const powers = new Int32Array(512), last = new Uint8Array(16);
	let a = view.getInt32(table), b = view.getInt32(table + 4), c = view.getInt32(table + 8), d = view.getInt32(table + 12);
	for (let i = 0; i < 512; i += 4) {
		powers.set([a, b, c, d], i);
		const low = -(d & 1);
		d = (d >>> 1) | (c << 31);
		c = (c >>> 1) | (b << 31);
		b = (b >>> 1) | (a << 31);
		a = (a >>> 1) ^ (low & 0xe1000000);
	}
	const x = [0, 4, 8, 12].map((i) => view.getInt32(sum + i));
	for (let at = 0; at < n; at += 16) {
		let from = view, place = data + at;
		if (n - at < 16) {
			last.set(new Uint8Array(view.buffer, place, n - at));
			from = new DataView(last.buffer);
			place = 0;
		}
		a = b = c = d = 0;
		for (let k = 0; k < 4; k++) {
			const word = x[k]! ^ from.getInt32(place + 4 * k);
			for (let i = 0; i < 32; i++) {
				const is = (word << i) >> 31, p = 128 * k + 4 * i;
				a ^= is & powers[p]!;
				b ^= is & powers[p + 1]!;
				c ^= is & powers[p + 2]!;
				d ^= is & powers[p + 3]!;
			}
		}
		x[0] = a;
		x[1] = b;
		x[2] = c;
		x[3] = d;
	}
	for (let i = 0; i < 4; i++) view.setInt32(sum + 4 * i, x[i]!);
}

function chacha(view: DataView, state: number, from: number, to: number, n: number) {
	const memory = new Uint8Array(view.buffer), w = new Int32Array(16), x = new Int32Array(16), key = new DataView(x.buffer);
	for (let i = 0; i < 16; i++) w[i] = view.getInt32(state + 4 * i, true);
	const left = (v: number, by: number) => (v << by) | (v >>> (32 - by));
	const quarter = (a: number, b: number, c: number, d: number) => {
		x[a]! += x[b]!;
		x[d] = left(x[d]! ^ x[a]!, 16);
		x[c]! += x[d]!;
		x[b] = left(x[b]! ^ x[c]!, 12);
		x[a]! += x[b]!;
		x[d] = left(x[d]! ^ x[a]!, 8);
		x[c]! += x[d]!;
		x[b] = left(x[b]! ^ x[c]!, 7);
	};
	for (let done = 0; done < n; done += 64) {
		x.set(w);
		for (let i = 0; i < 10; i++) {
			for (let j = 0; j < 4; j++) quarter(j, 4 + j, 8 + j, 12 + j);
			for (let j = 0; j < 4; j++) quarter(j, 4 + ((j + 1) & 3), 8 + ((j + 2) & 3), 12 + ((j + 3) & 3));
		}
		for (let i = 0; i < 16; i++) x[i]! += w[i]!;
		w[12]!++;
		const size = Math.min(64, n - done);
		for (let i = 0; i < size; i++) memory[to + done + i] = memory[from + done + i]! ^ key.getUint8(i);
	}
	view.setInt32(state + 48, w[12]!, true);
}

// Ten parts of 13 bits each. Their products and sums stay far below 2^53.
const parts = (view: DataView, at: number, top: number) => {
	const half = (i: number) => (i < 8 ? view.getUint16(at + 2 * i, true) : i === 8 ? top : 0);
	return Array.from({ length: 10 }, (_, i) => {
		const bit = 13 * i, k = bit >> 4, off = bit & 15;
		return ((half(k) | (half(k + 1) << 16)) >>> off) & 8191;
	});
};
const join = (view: DataView, at: number, h: number[]) => {
	let held = 0, bits = 0, k = 0;
	for (const one of [...h, 0, 0]) {
		held |= one << bits;
		bits += 13;
		if (bits >= 16) {
			if (k < 8) view.setUint16(at + 2 * k++, held & 65535, true);
			else return held & 65535;
			held >>>= 16;
			bits -= 16;
		}
	}
	return 0;
};
function poly(view: DataView, state: number, data: number, n: number) {
	const r = parts(view, state + 24, 0);
	let h = parts(view, state, view.getUint16(state + 16, true));
	for (let at = data; at + 16 <= data + n; at += 16) {
		const m = parts(view, at, 1), d = new Array<number>(10).fill(0);
		for (let i = 0; i < 10; i++) h[i]! += m[i]!;
		for (let i = 0; i < 10; i++)
			for (let j = 0; j < 10; j++) d[(i + j) % 10]! += h[i]! * r[j]! * (i + j > 9 ? 5 : 1);
		let carry = 0;
		for (let round = 0; round < 2; round++) {
			for (let i = 0; i < 10; i++) {
				const all = d[i]! + carry;
				carry = Math.floor(all / 8192);
				d[i] = all - carry * 8192;
			}
			carry *= 5;
		}
		d[0]! += carry;
		d[1]! += d[0]! >> 13;
		d[0]! &= 8191;
		h = d;
	}
	// The second part can have a 14th bit now.
	for (let i = 1; i < 9; i++) {
		h[i + 1]! += h[i]! >> 13;
		h[i]! &= 8191;
	}
	view.setBigUint64(state + 16, BigInt(join(view, state, h)), true);
}
function polyEnd(view: DataView, state: number, out: number) {
	const h = parts(view, state, view.getUint16(state + 16, true));
	// All ones when h + 5 reaches 2^130.
	const g = [...h];
	let carry = 5;
	for (let i = 0; i < 10; i++) {
		carry += g[i]!;
		g[i] = carry & 8191;
		carry >>= 13;
	}
	const is = -carry;
	join(view, out, h.map((one, i) => (one & ~is) | (g[i]! & is)));
	carry = 0;
	for (let i = 0; i < 16; i += 2) {
		carry += view.getUint16(out + i, true) + view.getUint16(state + 40 + i, true);
		view.setUint16(out + i, carry & 65535, true);
		carry >>= 16;
	}
}

// The numbers of SHA-3 follow from a shift register, and the turns from a walk through the state.
const rounds = new Int32Array(48), turns = new Int32Array(24), way = new Int32Array(24);
for (let i = 0, r = 1; i < 24; i++) {
	for (let j = 0; j < 7; j++) {
		if (r & 1) rounds[2 * i + (j === 6 ? 1 : 0)]! |= 1 << ((1 << j) - 1);
		r = (r << 1) ^ (r >> 7 ? 0x171 : 0);
	}
}
for (let i = 0, x = 1, y = 0; i < 24; i++) {
	way[i] = x + 5 * y;
	turns[i] = (((i + 1) * (i + 2)) / 2) % 64;
	[x, y] = [y, (2 * x + 3 * y) % 5];
}
const lanes = new Int32Array(50), sums = new Int32Array(10);
function keccak(view: DataView, state: number) {
	const s = lanes, c = sums;
	for (let i = 0; i < 50; i++) s[i] = view.getInt32(state + 4 * i, true);
	for (let round = 0; round < 24; round++) {
		for (let i = 0; i < 10; i++) c[i] = s[i]! ^ s[i + 10]! ^ s[i + 20]! ^ s[i + 30]! ^ s[i + 40]!;
		for (let x = 0; x < 10; x += 2) {
			const a = (x + 2) % 10, b = (x + 8) % 10;
			const low = c[b]! ^ ((c[a]! << 1) | (c[a + 1]! >>> 31)), high = c[b + 1]! ^ ((c[a + 1]! << 1) | (c[a]! >>> 31));
			for (let i = x; i < 50; i += 10) {
				s[i]! ^= low;
				s[i + 1]! ^= high;
			}
		}
		let low = s[2]!, high = s[3]!;
		for (let i = 0; i < 24; i++) {
			const to = 2 * way[(i + 1) % 24]!, by = turns[i]!;
			if (by & 32) [low, high] = [high, low];
			const n = by & 31, l = n ? (low << n) | (high >>> (32 - n)) : low, h = n ? (high << n) | (low >>> (32 - n)) : high;
			low = s[to]!;
			high = s[to + 1]!;
			s[to] = l;
			s[to + 1] = h;
		}
		for (let y = 0; y < 50; y += 10) {
			for (let i = 0; i < 10; i++) c[i] = s[y + i]!;
			for (let i = 0; i < 10; i++) s[y + i]! ^= ~c[(i + 2) % 10]! & c[(i + 4) % 10]!;
		}
		s[0]! ^= rounds[2 * round]!;
		s[1]! ^= rounds[2 * round + 1]!;
	}
	for (let i = 0; i < 50; i++) view.setInt32(state + 4 * i, s[i]!, true);
	s.fill(0);
}

export function cipher(id: number, view: DataView, at: number, mask: number) {
	const word = (i: number) => Number(view.getBigInt64(at + 8 * i, true));
	const place = (i: number) => word(i) & mask;
	if (id === 1) {
		// The only features are those for AES, because the routines for it are here.
		view.setBigInt64(place(0), 0n, true);
		view.setBigInt64(place(0) + 8, word(1) === 1 ? 0x02080202n : 0n, true);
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
	} else if (id === 7) return aesKeys(view, place(2), word(1), place(0));
	else if (id === 8) aesCounter(view, place(5), word(4), place(3), place(2), place(1), word(0));
	else if (id === 9) for (let i = 0; i < 16; i++) view.setUint8(place(0) + i, view.getUint8(place(1) + i));
	else if (id === 10) ghash(view, place(3), place(2), place(1), word(0));
	else if (id === 11) chacha(view, place(3), place(2), place(1), word(0));
	else if (id === 12) poly(view, place(2), place(1), word(0));
	else if (id === 13) polyEnd(view, place(1), place(0));
	else if (id === 18) {
		let all = 0;
		for (let i = 0; i < word(0); i++) all |= view.getUint8(place(2) + i) ^ view.getUint8(place(1) + i);
		return all;
	} else if (id === 20) keccak(view, place(0));
	else
		throw Error(
			"Signatures and key agreement with elliptic curves and RSA need Duoryn for Linux x86-64. A portable program has digests, authenticated encryption and the module quantum.",
		);
	return 0;
}
