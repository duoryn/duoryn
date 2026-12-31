// Files in a real browser: the same answers as on Linux, one owner for each name, nothing of
// /dev/shm in the files, and whole files after a page or the browser ended in the middle of a write.
//   bun portable/browser-check.ts PATH/duoryn.mjs PATH/chrome
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { translate } from "./translate";

const [duoryn, chrome] = [resolve(process.argv[2]!), process.argv[3]!];
const folder = mkdtempSync(join(tmpdir(), "browser-"));
const same = (what: string, got: unknown, expected: unknown) => {
	if (JSON.stringify(got) !== JSON.stringify(expected)) throw Error(`${what}\n  got      ${JSON.stringify(got)}\n  expected ${JSON.stringify(expected)}`);
	console.log(what + " passed");
};

// Every step writes a file anew, which takes a rename, and adds a line to an open one.
const store = `private var log = 0
private var size = 0

fn start() -> Result<List<Int>> uses files, workspace {
    log = openFile("/log", true)?
    size = openSize(log)?
    let state = parseInt(readText("/state", 100).getOr("0"))?
    for i in 0..size / 8 { if readAt(log, 8 * i, 8)?.intAt(0) != i + 1 { return Err("line " + intText(i) + " is wrong") } }
    return Ok([state, size / 8, size % 8, listDir("/")?.len])
}

fn step() -> Result<Int> uses files, workspace {
    let n = size / 8 + 1
    writeAt(log, size, bytes(8).putInt(0, n))?
    syncFile(log)?
    size = size + 8
    writeFile("/state", intText(n))?
    return Ok(n)
}

// The first file on the disk and the first one in memory, both also in the shared memory
fn both() -> Result<List<Text>> uses files, workspace {
    let kept = openFile("/kept", true)?
    let passing = openFile("/dev/shm/passing", true)?
    resizeFile(passing, 8192)?
    mapShared(passing, 0, 1048576, 8192)?
    writeAt(kept, 0, "on the disk")?
    resizeFile(kept, 4096)?
    let clean = sharedBytes(1048576, 11) == bytes(11)
    mapShared(kept, 0, 2097152, 4096)?
    setSharedBytes(1048576, "in memory  ")
    syncFile(kept)?
    return Ok([toJson(clean), sharedBytes(1048576, 11).asText(), sharedBytes(2097152, 11).asText(), readAt(kept, 0, 11)?.asText(), readAt(passing, 0, 11)?.asText()])
}

// There are no other processes here. A program sees that and goes on alone.
fn alone() -> List<Text> uses files, workspace {
    return match [1, 2, 3].parallelMap(n => n + sharedInt(0) + fileInfo("/none").getOr([]).len, 1000, 2) {
        Ok(_) { ["impossible"] }
        Err(why) { [why, toJson([1, 2, 3].map(n => n + sharedInt(0)))] }
    }
}

record Paper { text: Text, size: Int }
fn paper(text: Text, size: Int) -> Paper { return Paper { text: text, size: size + 1 } }

fn many(count: Int) -> Result<Int> uses files {
    for i in 0..count { writeFile("/many" + intText(i), "x")? }
    return Ok(count)
}
fn fewer(count: Int) -> Result<Int> uses files {
    for i in 0..count { if fileInfo("/many" + intText(i)).isOk() { deleteFile("/many" + intText(i))? } }
    return Ok(listDir("/")?.len)
}
`;
const worker = `import load, { browserFiles, close } from "/store.mjs";
import { runWasm } from "/host.js";
const module = await WebAssembly.compileStreaming(fetch("/store.wasm"));
let files, library;
const work = {
	async load(name) { files = await browserFiles(name); library = load(module, files); },
	async open(name) { await work.load(name); return library.start(); },
	call: (name, ...values) => library[name](...values),
	async close() { close(library); await files.close(); },
	// Steps until somebody ends this worker. The page hears of each one that is done.
	run() { for (;;) postMessage({ step: library.step() }); },
	async program(name) {
		const own = await browserFiles(name, { spare: 1700 }), said = [];
		const { exitCode, stderr } = runWasm(new Uint8Array(await (await fetch("/files.wasm")).arrayBuffer()), "", ["/all", "memory"], (_, chunk) => said.push(...chunk), own);
		await own.close();
		return [exitCode, new TextDecoder().decode(new Uint8Array(said)) + stderr];
	},
	// All bytes of all files that the browser keeps for this name
	async kept(name) {
		const all = await (await (await navigator.storage.getDirectory()).getDirectoryHandle("duoryn")).getDirectoryHandle(name);
		let text = "";
		for await (const file of all.values()) text += new TextDecoder("latin1").decode(await (await file.getFile()).arrayBuffer());
		return ["a name with", "THE", "this stays in memory", "and so does this", "nor this", "/dev/shm"].map((part) => text.includes(part));
	},
	// 32 MB in both directions, once as plain words and once with quotes and digits
	long() {
		return ["aB3/".repeat(8 << 20), '\\\\"9007199254740993'.repeat(1700000)].map((text) => {
			const paper = library.paper(text, 4);
			return paper.text === text && paper.size === 5;
		});
	},
	async time(count) { const from = performance.now(); for (let i = 0; i < count; i++) library.step(); return (performance.now() - from) / count; },
};
const works = new Map(Object.entries(work));
onmessage = async ({ data: [id, name, ...values] }) => {
	try { postMessage({ id, value: await works.get(name)(...values) ?? null }); } catch (error) { postMessage({ id, error: error.message }); }
};
postMessage({ ready: true });`;
const page = `<!doctype html><script type="module">
let last = 0;
globalThis.steps = 0;
const waits = new Map(), worker = new Worker("/worker.js", { type: "module" });
globalThis.ready = new Promise((done, fail) => {
	worker.onerror = (e) => fail(Error(e.message || "the worker does not start"));
	worker.onmessage = ({ data }) => {
		if (data.ready) done(true);
		else if (data.step) globalThis.steps = data.step;
		else { waits.get(data.id)(data.error === undefined ? data.value : "error: " + data.error); }
	};
});
globalThis.ask = async (...what) => { await ready; const id = ++last; worker.postMessage([id, ...what]); return new Promise((done) => waits.set(id, done)); };
</script>`;

// A few words of the protocol with which a program drives this browser
class Browser {
	private last = 0;
	private waits = new Map<number, (answer: any) => void>();
	private constructor(readonly process: ChildProcess, private readonly socket: WebSocket) {
		socket.onmessage = ({ data }) => {
			const answer = JSON.parse(String(data));
			this.waits.get(answer.id)?.(answer);
		};
	}
	static async start() {
		const process = spawn(chrome, ["--headless=new", "--no-sandbox", "--no-first-run", "--remote-debugging-port=0", "--user-data-dir=" + join(folder, "profile"), "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
		const address = await new Promise<string>((done, fail) => {
			let said = "";
			process.stderr!.on("data", (part) => {
				said += part;
				const found = /listening on (ws:\S+)/.exec(said);
				if (found) done(found[1]!);
			});
			process.on("exit", () => fail(Error("the browser does not start: " + said)));
		});
		const socket = new WebSocket(address);
		await new Promise((done, fail) => ((socket.onopen = done), (socket.onerror = fail)));
		return new Browser(process, socket);
	}
	async send(method: string, params: object = {}, sessionId?: string) {
		const id = ++this.last;
		const answer = await new Promise<any>((done) => {
			this.waits.set(id, done);
			this.socket.send(JSON.stringify({ id, method, params, sessionId }));
		});
		if (answer.error) throw Error(method + ": " + answer.error.message);
		return answer.result;
	}
	async page() {
		const { targetId } = await this.send("Target.createTarget", { url: server.url.href });
		const { sessionId } = await this.send("Target.attachToTarget", { targetId, flatten: true });
		const tell = async (expression: string) => {
			const { result, exceptionDetails } = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId);
			if (exceptionDetails) throw Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
			return result.value;
		};
		while (!(await tell("typeof ask === 'function' && document.readyState === 'complete'"))) await Bun.sleep(10);
		return {
			tell,
			ask: (...what: unknown[]) => tell(`ask(...${JSON.stringify(what)})`),
			close: () => this.send("Target.closeTarget", { targetId }),
		};
	}
	async kill() {
		const ended = new Promise((done) => this.process.on("exit", done));
		this.process.kill("SIGKILL");
		await ended;
	}
}

const build = (name: string, source: string, ...how: string[]) => {
	writeFileSync(join(folder, name + ".duo"), source);
	const done = spawnSync(how.length ? process.execPath : resolve("duoryn"), [...(how.length ? [duoryn] : []), "build", name + ".duo", ...(how.length ? how : ["-o", name])], { cwd: folder, encoding: "utf8" });
	if (done.status) throw Error(done.stdout + done.stderr);
};
build("store", store, "--library", "-o", "store.mjs");
build("files", readFileSync("tests/files.duo", "utf8"));
const native = join(folder, "native");
const expected = spawnSync("sh", ["-c", `mkdir "${native}" && exec "${join(folder, "files")}" "${native}" memory`], { encoding: "utf8" });
const host = await Bun.build({ entrypoints: ["portable/host.ts"], target: "browser" });
const answers: Record<string, [string, string | Uint8Array]> = {
	"/": ["text/html", page],
	"/worker.js": ["text/javascript", worker],
	"/host.js": ["text/javascript", await host.outputs[0]!.text()],
	"/store.mjs": ["text/javascript", readFileSync(join(folder, "store.mjs"), "utf8")],
	"/store.wasm": ["application/wasm", readFileSync(join(folder, "store.wasm"))],
	"/files.wasm": ["application/wasm", translate(readFileSync(join(folder, "files")))],
};
const server = Bun.serve({
	hostname: "127.0.0.1", port: 0,
	fetch: ({ url }) => {
		const found = answers[new URL(url).pathname];
		return found ? new Response(found[1] as string, { headers: { "content-type": found[0] } }) : new Response("", { status: 404 });
	},
});

let browser = await Browser.start();
try {
	const first = await browser.page();
	same("files, folders and shared memory in a browser", await first.ask("program", "all"), [expected.status, expected.stdout.replaceAll(native, "/all") + expected.stderr]);
	same("what the browser keeps of them", await first.ask("kept", "all"), [true, true, false, false, false, false]);

	same("a new folder", await first.ask("open", "store"), [0, 0, 0, 1]);
	const third = await browser.page();
	await third.ask("load", "both");
	same("a file on the disk and one in memory", await third.ask("call", "both"), ["true", "in memory  ", "on the disk", "on the disk", "in memory  "]);
	same("a program without other processes", await third.ask("call", "alone"), ["parallelMap cannot start another process", "[1,2,3]"]);
	await third.close();
	const second = await browser.page(), from = performance.now();
	same("a folder that is busy", await second.ask("open", "store"), "error: another page or worker uses the files store");
	if (performance.now() - from > 1000) throw Error("the answer took " + (performance.now() - from) + " ms");
	same("another name", await second.ask("open", "other"), [0, 0, 0, 1]);
	same("too many new files", String(await second.ask("call", "many", 100)).replace(/\d+$/, ""), "error: too many open files: /many");
	same("room for others again", [await second.ask("call", "fewer", 100), await second.ask("call", "many", 30), await second.ask("call", "fewer", 30)], [1, 30, 1]);
	console.log(`a step with two files that are safe on the disk takes ${(await second.ask("time", 100)).toFixed(2)} ms`);
	await second.ask("close");
	same("texts of 32 MB in both directions", await first.ask("long"), [true, true]);
	same("what is there after closing", await first.ask("call", "step"), 1);
	await first.ask("close");
	same("the folder is free after closing", await second.ask("open", "store"), [1, 1, 0, 2]);
	await second.close();

	// The page ends, or the whole browser, while its worker writes.
	let told = 1, extra = 0;
	for (let i = 0; i < 12; i++) {
		const one = await browser.page();
		let found = await one.ask("open", "store");
		// The lock of a page that has just ended can take a moment to go.
		for (let n = 0; n < 100 && String(found).startsWith("error: another page"); n++) {
			await Bun.sleep(20);
			found = await one.ask("open", "store");
		}
		// Nothing is left of a new file that was about to take the place of the old one.
		const [state, lines, rest, names] = found;
		if (!(state >= told && lines >= state && lines <= state + 1 && rest === 0 && names === (i ? 2 : names))) throw Error(`round ${i}: ${told} steps were done, found ${JSON.stringify(found)}`);
		if (lines > told) extra++;
		await one.tell("void ask('run').then((why) => (globalThis.steps = why))");
		const goal = lines + 5 + Math.floor(Math.random() * 40);
		while (!((told = await one.tell("steps")) >= goal)) {
			if (typeof told !== "number") throw Error(`round ${i}, the worker ended: ${told}`);
			await Bun.sleep(1);
		}
		if (i % 3 === 2) {
			await browser.kill();
			browser = await Browser.start();
		} else await one.close();
	}
	console.log(`12 pages that ended in the middle of a write passed, ${told} steps, ${extra} times more was done than told`);
} finally {
	await browser.kill();
	server.stop(true);
	rmSync(folder, { recursive: true, force: true });
}
