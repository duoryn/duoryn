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
// What stays from one call to the next: variables, cells, an open file and a part of it in shared memory
const keeping = `var count = 0
var names: Map<Text, Int> = emptyMap()
private var file = 0

fn start(path: Text) -> Result<Bool> uses files, workspace {
    if !tryLockFile(path + ".lock", true)? { return Err("somebody else has it") }
    file = openFile(path, true)?
    if openSize(file)? < 8192 { resizeFile(file, 8192)? }
    return mapShared(file, 0, 1048576, 8192)
}

fn add(name: Text) -> List<Int> uses workspace {
    count = count + 1
    var all = exchange(names, emptyMap())
    all[name] = count
    names = all
    workSet(5, workGet(5) + 10)
    return [count, names.len, workGet(5), sharedAdd(1048576, 1)]
}

fn keep() -> Result<Bool> uses files, workspace { return syncFile(file) }
fn fail(i: Int) -> Int uses workspace { setSharedInt(1048576 + 4096, 99) return [1][i] }
fn leave() uses workspace, console { exitProgram(0) }
fn told(name: Text) -> Text uses env { return environment(name).getOr("none") }
fn letter(path: Text) -> Result<Text> uses files { return readText(path, 1000) }

record Pair { a: Int, b: Int }
record Row { name: Text, parts: List<Text> }
private fn why<T>(result: Result<T>) -> Text { return match result { Ok(_) { "done" } Err(reason) { reason } } }

// Results of every form, with a large value around the function
fn alone(count: Int) -> List<Text> uses files, workspace {
    let around = "x".repeat(5000000)
    let items = filledList(count, "item")
    return [
        why(items.parallelMap(item => item.len + around.len + workGet(5))),
        why(items.parallelMap(item => item + around, 600000, items.len)),
        why(items.parallelMap(item => bytes(around.len), 1000)),
        why(items.parallelMap(item => [item.len, sharedInt(1048576)], 1000, 1)),
        why(items.parallelMap(item => Pair { a: item.len, b: around.len }, 1000, 3)),
        why(items.parallelMap(item => Row { name: item, parts: [around] }, 1000, 100)),
    ]
}
`;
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
record Paper { text: Text, size: Int }
fn large(n: Int) -> Text { return "aB3/".repeat(n / 4) }
fn paper(text: Text, size: Int) -> Paper { return Paper { text: text, size: size + 1 } }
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
	same(duo("build", "large.duo", "-o", "large-arm", "--target", "arm64"), [0, "large-arm\n", ""], "a program for ARM64");
	same([18, 19].map((at) => readFileSync(join(folder, "large-arm"))[at]), [183, 0], "the processor of the program for ARM64");
	for (const wrong of [["-o", "large-arm", "--target", "arm"], ["--target", "arm64", "-o", "arm.mjs"], ["-o", "large-arm", "--target"]]) same(duo("build", "large.duo", ...wrong)[0], 1, "a wrong target " + wrong.join(" "));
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
	for (let i = 0; i < 2; i++) same(duo("build", "large.duo", "-o", "large.mjs"), [0, "large.mjs\n", ""], "a second build of a module");
	same(spawnSync(process.execPath, [join(folder, "large.mjs")], { encoding: "utf8" }).stdout, 10 * 3 * 44850 + "\n", "a module");
	put("notes.mjs", "// mine\n");
	same(duo("build", "large.duo", "-o", "notes.mjs"), [1, "", "another file has this name, choose a new one with -o: notes.mjs\n"], "a module of somebody else");
	// More than 256 MiB, and a limit that somebody has chosen
	put("much.duo", "fn main() {\n    var all = emptyList<Bytes>()\n    for i in 0..12 { all.push(bytes(64000000, i)) }\n    var sum = 0\n    for one in all { sum += one[63999999] }\n    print(sum)\n}\n");
	same(duo("run", "much.duo"), [0, "66\n", ""], "768 MB");
	same(duo("build", "much.duo", "--max-memory", "300", "-o", "much.mjs"), [0, "much.mjs\n", ""], "a limit");
	const stopped = spawnSync(process.execPath, [join(folder, "much.mjs")], { encoding: "utf8" });
	same([stopped.status, stopped.stdout, /^much\.duo:3: .*memory/.test(stopped.stderr)], [1, "", true], "a limit, " + stopped.stderr);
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
	same(Object.keys(prices), ["total", "area", "at", "sum", "say", "same", "whole", "gross", "maybe", "digest", "deep", "many", "now", "large", "paper"], "functions");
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
	// Texts of many megabytes in both directions, and an Int behind one that is still looked at
	const long = "aB3/".repeat(8 << 20), marks = '\\"9007199254740993\\\\"'.repeat(300000);
	same(prices.large(long.length) === long, true, "a long text as the result");
	for (const text of [long, marks, "\\".repeat(3000001)]) {
		const paper = prices.paper(text, 4);
		same([prices.same(text) === text, paper.text === text, paper.size], [true, true, 5], "a long text of " + text.length);
		try {
			prices.paper(text, 2 ** 53);
			throw Error("an Int behind a long text was rounded");
		} catch (error) {
			if (!(error instanceof RangeError) || !error.message.startsWith("the Int 9007199254740993 does not fit")) throw error;
		}
	}
	fails(() => prices.total({ cents: [-1] }), "less than\n nothing", false);
	fails(() => prices.total({ cents: 3 }), "order: expected a list at /cents, found another number", false);
	// The values behind a wrong one do not count as the next call.
	for (let i = 0; i < 3; i++) fails(() => prices.sum(1.5, i), "a: expected Int at the top level, found another number", false);
	same(prices.sum(1, 2), 3, "a call after a wrong value");
	fails(() => prices.at([1, 2], 5), "prices.duo:23: list index 5 outside range, the list has 2 items", true);
	same(prices.at([7], 0), 7, "a call after a failure");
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

	build("keeping", keeping);
	const keeper = await import(pathToFileURL(join(folder, "keeping.mjs")).href);
	const kept = await WebAssembly.compile(readFileSync(join(folder, "keeping.wasm")));
	const data = join(folder, "data").replaceAll("\\", "/").replace(/^[A-Za-z]:/, "/$&");
	const stops = (work, message) => {
		try {
			work();
		} catch (error) {
			if (error instanceof keeper.DuorynError && error.message.includes(message)) return;
			throw error;
		}
		throw Error("no error: " + message);
	};
	const first = keeper.default(kept), second = keeper.default(kept);
	same(first.start(data), true, "a library that opens a file");
	for (let i = 1; i <= 3; i++) same(first.add("name" + (i % 2)), [i, Math.min(i, 2), 10 * i, i], "what a library keeps");
	stops(() => second.start(data), "somebody else has it");
	same(first.keep(), true, "syncFile");
	same(readFileSync(join(folder, "data")).readInt32LE(0), 3, "the number in the file");
	for (const count of [1, 16, 100000]) same(first.alone(count), Array(6).fill("parallelMap cannot start another process"), "a program without other processes");
	same(first.alone(0), Array(6).fill("done"), "nothing to do needs no process");
	stops(() => first.fail(1), "list index 1 outside range");
	stops(() => first.add("x"), "this library has ended, load it again: keeping.duo:");
	same(second.start(data), true, "the lock is free after a failure");
	same(second.add("x"), [1, 1, 10, 4], "another load goes on with the file");
	keeper.close(second);
	stops(() => second.add("x"), "somebody has closed it");
	same(readFileSync(join(folder, "data")).readInt32LE(0), 4, "the number after close");
	const third = keeper.default(kept);
	same(third.start(data), true, "the lock is free after close");
	stops(() => third.leave(), "the function leave has ended the program");
	stops(() => third.keep(), "this library has ended");
	const fourth = keeper.default(kept);
	writeFileSync(join(folder, "letter"), "dear reader");
	same(fourth.letter(data.replace(/data$/, "letter")), "dear reader", "a file");
	process.env.DUORYN_TEST = "from ü outside";
	const fifth = keeper.default(kept);
	same([fifth.told("DUORYN_TEST"), fifth.told("DUORYN_NONE")], ["from ü outside", "none"], "environment");
	if (process.platform === "linux") same(fifth.letter("/proc/self/stat").startsWith(process.pid + " ("), true, "a file that tells no size");
	keeper.close(fifth);
	stops(() => fourth.letter(data + ".none"), "no such file");
	keeper.close(fourth);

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
