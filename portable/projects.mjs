// Builds a program with several files and a library with the portable edition,
// and calls the functions of the library:
//   node portable/projects.mjs PATH/duoryn.mjs
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const duoryn = resolve(process.argv[2]);
const folder = mkdtempSync(join(tmpdir(), "library-"));
function same(found, expected, what) {
	const [a, b] = [JSON.stringify(found), JSON.stringify(expected)];
	if (a !== b) throw Error(`${what}: expected ${b}, found ${a}`);
}
function build(name, source, status = 0) {
	writeFileSync(join(folder, name + ".duo"), source);
	const done = spawnSync(process.execPath, [duoryn, "build", name + ".duo", "--library", "-o", name + ".mjs"], { cwd: folder, encoding: "utf8" });
	same(done.status, status, name + " " + done.stdout + done.stderr);
	return done.stderr;
}
const source = `use crypto
use decimal

record Order { cents: List<Int>, percent: Int = 19, note: Option<Text> }
record Total { net: Int, tax: Int as "vat", note: Option<Text> }
enum Shape as "kind" { Circle(r: Float) as "circle" Dot }
enum Level { Low as "low" High }

fn total(order: Order) -> Result<Total> {
    var net = 0
    for c in order.cents { net += c }
    if net < 0 { return Err("less than\\n nothing") }
    return Ok(Total { net: net, tax: net * order.percent / 100, note: order.note })
}

fn area(shapes: Map<Text, Shape>, level: Level) -> Float {
    if level == Level.High { return -1.5 }
    var sum = 0.0
    for s in shapes.values() { match s { Circle(r) { sum += r * r * 3.0 } Dot {} } }
    return sum
}

fn at(items: List<Int>, i: Int) -> Int { return items[i] }
fn sum(a: Int, b: Int) -> Int { return a + b }
fn say(word: Text) { print("hello " + word) print("=[1]") }
fn same(value: Text) -> Text { return value }
fn whole(value: Float) -> Float { return value }
fn gross(prices: List<Decimal>, tax: Decimal) -> Decimal { return prices.sum(p => p) * (1 + tax) }
fn maybe(value: Option<Int>) -> Option<Int> { return value }
fn digest(value: Text) -> Text { return hexText(sha256(value)) }
fn deep(n: Int) -> Int { if n == 0 { return 0 } return 1 + deep(n - 1) }
fn many(n: Int) -> Int { let all = bytes(n, 1) return all.len }
fn now() -> Int uses clock { return unixMillis() }
fn letter(value: Text) -> Result<Text> uses files { return Ok(readText(value)?) }
private fn hidden() {}
`;

function duo(...words) {
	const done = spawnSync(process.execPath, [duoryn, ...words], { cwd: folder, encoding: "utf8" });
	return [done.status, done.stdout, done.stderr];
}
function put(name, text) {
	const path = join(folder, name);
	mkdirSync(join(path, ".."), { recursive: true });
	writeFileSync(path, text);
}

try {
	put("app/main.duo", "use part/one\nuse goods\nuse crypto\nfn main() { print(one() + price()) print(hexText(sha256(\"abc\")).slice(0, 4)) }\n");
	put("app/part/one.duo", "use ../two\nfn one() -> Int { return two() }\n");
	put("app/two.duo", "fn two() -> Int { return 2 }\n");
	put("goods/src/lib.duo", "fn price() -> Int { return 40 }\n");
	put("app/duoryn.toml", '[dependencies]\ngoods = "../goods"\n');
	same(duo("run", join("app", "main.duo")), [0, "42\nba78\n", ""], "several files");
	same(duo("run", join(folder, "app", "main.duo")), [0, "42\nba78\n", ""], "a path from the root");
	put("app/two.duo", "fn two() -> Int { return x }\n");
	const [status, , message] = duo("check", join("app", "main.duo"));
	same([status, /two\.duo:1:26  E\d+  .*x/.test(message)], [1, true], "an error in another file, " + message);
	put("lost.duo", "use nowhere\nfn main() {}\n");
	same(/^lost\.duo:1:5  E110  /.test(duo("check", "lost.duo")[2]), true, "a missing module");
	same(duo("check", "none.duo").slice(0, 2), [1, ""], "a missing file");
	// About 900 KiB of source in ten files
	const names = Array.from({ length: 10 }, (_, i) => "part" + i);
	for (const name of names) put(name + ".duo", Array.from({ length: 300 }, (_, i) => `// ${"A long remark about what comes next. ".repeat(5)}\nfn ${name}step${i}(n: Int) -> Int {\n    var sum = n\n    for k in 0..3 { sum += k * ${i} }\n    return sum\n}\n`).join(""));
	put("large.duo", names.map((name) => "use " + name + "\n").join("") + "fn main() {\n    var sum = 0\n" + names.map((name) => Array.from({ length: 300 }, (_, i) => `    sum = ${name}step${i}(sum)\n`).join("")).join("") + "    print(sum)\n}\n");
	same(duo("run", "large.duo"), [0, 10 * 3 * 44850 + "\n", ""], "a large program");
	for (let i = 0; i < 2; i++) same(duo("build", "large.duo", "-o", "large"), [0, "large\n", ""], "a program for Linux");
	if (process.platform === "linux" && process.arch === "x64") same(spawnSync(join(folder, "large"), { encoding: "utf8" }).stdout, 10 * 3 * 44850 + "\n", "the program for Linux");
	same(duo("build", "large.duo", "-o", "large.duo")[0], 1, "the source instead of a program");
	// A shorter program leaves nothing of the longer one, and a file of somebody else stays as it is.
	const fresh = readFileSync(join(folder, "large"));
	writeFileSync(join(folder, "again"), Buffer.concat([Buffer.alloc(5000, 7), fresh]));
	same(duo("build", "large.duo", "-o", "again"), [0, "again\n", ""], "a new program over an old one");
	same(readFileSync(join(folder, "again")).equals(fresh), true, "the bytes of the new program");
	for (const text of ["", "notes of somebody"]) {
		writeFileSync(join(folder, "notes"), text);
		same(duo("build", "large.duo", "-o", "notes")[0], 1, "a file of somebody else");
		same(readFileSync(join(folder, "notes"), "utf8"), text, "the file of somebody else");
	}
	console.log("programs with several files passed");

	build("prices", source);
	build("prices", source); // a second build replaces the first one
	const { default: load, DuorynError } = await import(pathToFileURL(join(folder, "prices.mjs")).href);
	const module = await WebAssembly.compile(readFileSync(join(folder, "prices.wasm")));
	const prices = load(module);
	const fails = (work, message, failed) => {
		try {
			work();
		} catch (error) {
			if (!(error instanceof DuorynError) || error.failed !== failed || error.message !== message) throw Error("another error: " + error.message, { cause: error });
			return;
		}
		throw Error("no error: " + message);
	};
	same(Object.keys(prices), ["total", "area", "at", "sum", "say", "same", "whole", "gross", "maybe", "digest", "deep", "many", "now", "letter"], "functions");
	same(prices.total({ cents: [100, 200] }), { net: 300, vat: 57, note: null }, "default values");
	same(prices.total({ cents: [100], percent: 7, note: "ü\n\u2028\"" }), { net: 100, vat: 7, note: "ü\n\u2028\"" }, "all values");
	same(prices.area({ a: { kind: "circle", r: 2 }, b: { kind: "Dot" } }, "low"), 12, "enums");
	same([prices.maybe(null), prices.maybe(), prices.maybe(5)], [null, null, 5], "options");
	for (const text of ["", "\n=1\n!x", "\0\u007f", "😀".repeat(50000), '"9007199254740993"']) same(prices.same(text), text, "text");
	for (const n of [0.1, 1e300, 9100000000000000, -5e-324, 2 ** 60]) same(prices.whole(n), n, "Float");
	same(prices.at([Number.MAX_SAFE_INTEGER, -(2 ** 60)], 0), Number.MAX_SAFE_INTEGER, "Int");
	try {
		prices.sum(2 ** 53, 1);
		throw Error("an Int was rounded");
	} catch (error) {
		if (!(error instanceof RangeError) || !error.message.startsWith("the Int 9007199254740993 does not fit")) throw error;
	}
	same([prices.gross([0.1, 0.2], 0), prices.gross(["19.99", 5], "0.19"), prices.gross([1e-7], 0)], [0.3, 29.7381, 1e-7], "Decimal");
	try {
		prices.gross(["1234567.01234567891"], 0);
		throw Error("a Decimal was rounded");
	} catch (error) {
		if (!(error instanceof RangeError) || !error.message.startsWith("the Decimal 1234567.01234567891 does not fit")) throw error;
	}
	fails(() => prices.total({ cents: [-1] }), "less than\n nothing", false);
	fails(() => prices.total({ cents: 3 }), "order: expected a list at /cents, found another number", false);
	// The values behind a wrong one do not count as the next call.
	for (let i = 0; i < 3; i++) fails(() => prices.sum(1.5, i), "a: expected Int at the top level, found another number", false);
	same(prices.sum(1, 2), 3, "a call after a wrong value");
	fails(() => prices.at([1, 2], 5), "prices.duo:23: list index 5 outside range, the list has 2 items", true);
	same(prices.at([7], 0), 7, "a call after a failure");
	fails(() => prices.letter("/etc/passwd"), "Work with files needs Duoryn for Linux x86-64. A portable program can use the console, arguments, input, memory, the clock and random numbers.", true);
	same(prices.digest("abc").slice(0, 16), "ba7816bf8f01cfea", "a module of the language");
	same(prices.deep(1000), 1000, "calls inside calls");
	same(Math.abs(prices.now() - Date.now()) < 5000, true, "clock");
	try {
		prices.deep(1e8);
		throw Error("no end of the stack");
	} catch (error) {
		if (!error.failed) throw error;
	}
	same(prices.many(100_000_000), 100_000_000, "much memory");
	const said = [], log = console.log;
	console.log = (text) => said.push(text);
	try {
		same(prices.say("x"), null, "no result");
	} finally {
		console.log = log;
	}
	same(said, ["hello x\n=[1]"], "what a function prints");
	// Two loads share nothing.
	const other = load(module);
	fails(() => other.at([], 0), "prices.duo:23: list index 0 outside range, the list has 0 items", true);
	const from = performance.now();
	for (let i = 0; i < 20000; i++) if (prices.at([i, i + 1], 1) !== i + 1) throw Error("call " + i);
	const each = (performance.now() - from) / 20000;
	if (each > 1) throw Error("a call takes " + each + " ms");

	const wrong = (code, message) => {
		const said = build("wrong", code, 1);
		if (!said.includes(message)) throw Error("expected " + message + ", found " + said);
	};
	wrong("fn main() {}\nfn f() {}\n", "wrong.duo:1:4  E113  a library has no fn main()");
	wrong("private fn f() {}\n", "E113  this library has no function that others can call");
	wrong("fn f(a: Int, b: Bytes) {}\n", "wrong.duo:1:4  E206  the parameter b of f is Bytes, which has no JSON form");
	wrong("fn f<T>(a: T) {}\n", "wrong.duo:1:4  E206  f has a type parameter");
	wrong("fn f() { x }\n", "wrong.duo:1:10  ");
	writeFileSync(join(folder, "own.mjs"), "// mine\n");
	const refused = build("own", "fn f() {}\n", 1);
	same([refused.includes("own.mjs is there already"), readFileSync(join(folder, "own.mjs"), "utf8")], [true, "// mine\n"], "a file of somebody else");
	console.log("libraries passed, " + (each * 1000).toFixed(1) + " microseconds a call");
} finally {
	rmSync(folder, { recursive: true });
}
