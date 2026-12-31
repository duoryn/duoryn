// Vary the relative jump displacement across the former false SETcc match.
import { createHash, createHmac, pbkdf2Sync } from "node:crypto";
import { readFileSync, readdirSync } from "node:fs";
import { execute } from "./execute";
import { compile, runWasm } from "./host";
import { translate } from "./translate";

const compiler = new WebAssembly.Module(translate(readFileSync("duoryn")));
for (let n = 1; n <= 170; ++n) {
	const source = `fn main(){
		var x = 0.0 var k = 1
		while x < 3.0 { x += 1.0
		${"k = k * 3 % 1009\n".repeat(n)}
		}
		print(x) print(k)
	}`;
	const result = execute(compiler, {}, { source, input: "", mode: "run" });
	let k = 1;
	for (let i = 0; i < 3 * n; ++i) k = (k * 3) % 1009;
	if (result.exitCode || result.stdout !== `3\n${k}\n`)
		throw Error(`portable mismatch at ${n}: ${result.stderr}`);
}
console.log("170 floating-point loop translations passed");

const vectors = execute(compiler, {}, {
	source: readFileSync("tests/vectors.duo", "utf-8"),
	input: "",
	mode: "run",
});
if (vectors.exitCode) throw Error(vectors.stderr);
console.log("binary32 and binary64 dot products passed");

// One digest over those of all lengths around the borders of a block.
const digests = execute(compiler, {}, {
	source: `use crypto
	fn main() {
		var data = bytes(0)
		var all = bytes(0)
		for i in 0..260 {
			for bits in [256, 384, 512] { all = sha256(all + digest(bits, data) + keyedDigest(bits, data, data)) }
			data = data + bytes(1, i % 256)
		}
		print(hexText(all))
		print(hexText(pbkdf2Sha256("secret".asBytes(), "salt".asBytes(), 1000)))
	}`,
	input: "",
	mode: "run",
});
let all = Buffer.alloc(0);
for (let i = 0; i < 260; i++) {
	const data = Buffer.from(Array.from({ length: i }, (_, n) => n % 256));
	for (const name of ["sha256", "sha384", "sha512"])
		all = createHash("sha256").update(all)
			.update(createHash(name).update(data).digest())
			.update(createHmac(name, data).update(data).digest()).digest();
}
const stretched = pbkdf2Sync("secret", "salt", 1000, 32, "sha256");
if (digests.stdout !== `${all.toString("hex")}\n${stretched.toString("hex")}\n`)
	throw Error("wrong digests: " + digests.stdout + digests.stderr);
console.log("digests of 260 lengths passed");

// Sealed messages of all lengths around the borders of a block, and the module quantum.
const sealing = execute(compiler, {}, {
	source: `use crypto
	use quantum
	fn main() {
		var all = bytes(0)
		var data = bytes(0)
		for i in 0..150 {
			for suite in 1..4 {
				let key = sha256(intText(i + suite).asBytes()).take(if suite == 1 { 16 } else { 32 })
				let nonce = sha256(key).take(12)
				let closed = sealBytes(suite, key, nonce, data.take(i / 3), data)
				assert(openBytes(suite, key, nonce, data.take(i / 3), closed) == Ok(data))
				assert(openBytes(suite, key, nonce, data.take(i / 3) + bytes(1), closed).isErr())
				all = sha256(all + closed)
			}
			data = data + bytes(1, i * 7 % 256) + bytes(1, i)
		}
		print(hexText(all))
		let secret = bytes(64, 5)
		let wrapped = mlkem1024Wrap(mlkem1024Key(secret)?, bytes(32, 9))?
		assert(mlkem1024Open(secret, wrapped.sent)? == wrapped.shared)
		let key = mldsa87Key(bytes(32, 3))?
		let seal = mldsa87Sign(bytes(32, 3), data)?
		assert(mldsa87Signed(key, data, seal) && !mldsa87Signed(key, data + bytes(1), seal))
		print(hexText(sha256(wrapped.sent + wrapped.shared + key + seal)))
	}`,
	input: "",
	mode: "run",
});
// What Duoryn on Linux gives for the same program, whose ciphers the tests compare with other libraries.
if (sealing.stdout !== "fc5844c9e09722a683c655244124a4820829029b06d67cfff16ec4427be97b8c\n292adbb7b81958d6dee2ba3cfcd260854c57dc925b475e3841bccd412b50f1e5\n")
	throw Error("wrong ciphers: " + sealing.stdout + sealing.stderr);
console.log("450 sealed messages, ML-KEM and ML-DSA passed");

const library = execute(compiler, {}, {
	source: readFileSync("tests/library.duo", "utf-8"),
	input: "",
	mode: "run",
});
if (library.exitCode) throw Error(library.stderr);
console.log("strings, maps, sets and generic sorting passed");

// The line of a failure, also with records that have default values.
const failed = execute(compiler, {}, {
	source: `record Limits { name: Text, tags: List<Text> = ["a", "b"], size: Int = 7 }

fn pick(items: List<Int>, i: Int) -> Int {
	return items[i]
}

fn main() {
	let limits = Limits { name: "x" }
	print(limits.name + limits.tags[1])
	print(pick([1, 2, 3], limits.size))
}`,
	input: "",
	mode: "run",
});
if (failed.exitCode !== 1 || failed.stdout !== "xb\n" || !failed.stderr.includes(":4: list index 7 outside range, the list has 3 items\n  called from ") || !failed.stderr.includes(":10"))
	throw Error("wrong place of a failure: " + failed.stdout + failed.stderr);
console.log("the place of a failure passed");

// The compiler has room for a long function here as well.
const steps = Array.from({ length: 600 }, (_, i) => `	items = items.push(items.len + ${i})\n	texts = texts.push("line " + intText(items[${i}]))\n`).join("");
const long = execute(compiler, {}, { source: `fn main() {\n	var items = [1]\n	var texts = ["first"]\n${steps}	print(texts[600])\n}`, input: "", mode: "run" });
if (long.exitCode || long.stdout !== "line 1197\n") throw Error("a long function: " + long.stdout + long.stderr);
console.log("a function of 1,200 lines passed");

// Time goes on while a program waits, and many arguments arrive.
const waits = compile(compiler, {}, `fn main() uses clock, random, args, console {
	let from = monotonicNanos()
	let day = unixMillis()
	sleepMillis(30)
	let took = (monotonicNanos() - from) / 1000000
	assert(took >= 30 && took < 5000 && unixMillis() - day >= 29, intText(took))
	assert(randomBytes(16).getOr("") != randomBytes(16).getOr(""))
	var sum = 0
	for i in 0..argCount() { sum += parseInt(arg(i)).getOr(-1) }
	print(intText(argCount()) + " " + intText(sum))
}`, "run");
if (waits.exitCode) throw Error(waits.stderr);
const waited = runWasm(translate(waits.image), "", Array.from({ length: 2000 }, (_, i) => String(i)));
if (waited.exitCode || waited.stdout !== "2000 1999000\n") throw Error("clock or arguments: " + waited.stdout + waited.stderr);
console.log("the clock, random numbers and 2,000 arguments passed");

// What only Linux has is an error that the program can handle.
const std = Object.fromEntries(readdirSync("std").map((name) => ["/std/" + name, readFileSync("std/" + name, "utf8")]));
const alone = execute(compiler, std, {
	source: `use process
	use client
	fn double(n: Int) -> Int { return 2 * n }
	fn main() uses connect, process, console, files, clock, random {
		match fetch(FetchRequest { url: "http://127.0.0.1/" }) { Ok(_) { print("connected") } Err(why) { print(why) } }
		match runCommand(command("/bin/true", [])) { Ok(_) { print("ran") } Err(why) { print(why) } }
		match [1, 2].parallelMap(double, 1000) { Ok(all) { print(all.len) } Err(why) { print(why) } }
	}`,
	input: "",
	mode: "run",
});
if (alone.stdout !== "cannot connect: 127.0.0.1\ncannot start /bin/true: the system does not offer this\nparallelMap cannot start another process\n" || alone.stderr)
	throw Error("what is missing: " + alone.stdout + alone.stderr);
console.log("errors for what only Linux has passed");

// The tail of a dot product keeps the upper half of a register that nobody has set. That is no
// argument, so a function around it can still be called by its address.
const products = execute(compiler, std, {
	source: `fn weigh(n: Int) -> Int {
		var data = bytes(4 * n)
		for i in 0..n { data[4 * i + 2] = 128  data[4 * i + 3] = 63 }
		return dot32(data, data).toInt() + dot8(data, data)
	}
	fn main() uses console, process {
		var sum = 0
		for n in 0..40 { sum += weigh(n) }
		print(sum)
		match [1, 2].parallelMap(weigh, 1000) { Ok(all) { print(all.len) } Err(why) { print(why) } }
	}`,
	input: "",
	mode: "run",
});
if (products.stdout !== 780 + 780 * (128 * 128 + 63 * 63) + "\nparallelMap cannot start another process\n" || products.stderr)
	throw Error("dot products behind an address: " + products.stdout + products.stderr);
console.log("dot products behind an address passed");
