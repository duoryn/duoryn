import { closeSync, existsSync, fchmodSync, ftruncateSync, openSync, readFileSync, writeFileSync, writeSync } from "node:fs";
import { basename } from "node:path";
import { compile, type Reader } from "./host";
import { largest, usual } from "./layout";
import { translate } from "./translate";
import { report, runApplication, runWorker } from "./app";
import { type Api, declarations } from "./types";

const mark = "// Made by duoryn build. A new build replaces this file.\n";

declare const VERSION: string;
declare const COMPILER: string;
declare const LIBRARY: Record<string, string>;
declare const APP_RUNTIME: string;
declare const LIBRARY_RUNTIME: string;

const usage = [
	"Duoryn " + VERSION + " portable (WebAssembly)",
	"duoryn check <file.duo> [--json]",
	"duoryn explain <file.duo> [--memory]",
	"duoryn run <file.duo> [-- arguments...]",
	"duoryn build <file.duo> -o <app.mjs>",
	"duoryn build <file.duo> -o <app>            for Linux on x86-64, with --target arm64 on ARM64",
	"duoryn build <file.duo> --library -o <name.js>",
	"  --max-memory <MiB>  what the .mjs or the library may use, up to 4096. A library has 256 without it.",
	"duoryn doc <file.duo> --json",
	"Run a built application with Node.js 24 or the included runtime.",
	"Programs with their own and the standard modules. Servers and databases require Duoryn for Linux.",
].join("\n");

function main([cmd, file, ...rest]: string[]) {
	if (!cmd || cmd === "--help" || cmd === "-h") return console.log(usage);
	if (cmd === "--version")
		return console.log("duoryn " + VERSION + " (portable, WebAssembly)");
	const build = cmd === "build";
	const library = build && rest.includes("--library");
	if (library) rest.splice(rest.indexOf("--library"), 1);
	// More memory costs a library some hundred MiB of addresses, which not every place has.
	let memory = library ? usual : largest;
	const limit = build ? rest.indexOf("--max-memory") : -1;
	if (limit >= 0) {
		const [, amount = ""] = rest.splice(limit, 2);
		memory = Number(amount) * 1024 * 1024;
		if (!/^\d+$/.test(amount) || memory < 32 * 1024 * 1024 || memory > largest) throw Error("--max-memory needs a number of MiB from 32 to 4096.");
	}
	const at = build && !library && limit < 0 ? rest.indexOf("--target") : -1;
	const target = at < 0 ? [] : rest.splice(at, 2);
	const output = rest[1];
	if (target.length && (!["arm64", "x86-64"].includes(target[1]!) || output?.endsWith(".mjs"))) throw Error("--target needs arm64 or x86-64 and a program for Linux, whose name does not end in .mjs.");
	if (
		!file ||
		!["check", "explain", "run", "build", "doc"].includes(cmd) ||
		(build &&
			(rest.length !== 2 || rest[0] !== "-o" || !output || (library && !/\.m?js$/.test(output)))) ||
		(cmd === "doc" && (rest.length !== 1 || rest[0] !== "--json")) ||
		(cmd === "run" && rest.length && rest[0] !== "--") ||
		(cmd === "explain" &&
			rest.length &&
			(rest.length !== 1 || rest[0] !== "--memory")) ||
		(cmd === "check" && rest.length && (rest.length !== 1 || rest[0] !== "--json"))
	)
		throw Error(usage);
	const source = new TextDecoder("utf-8", { fatal: true }).decode(
		readFileSync(file),
	);
	const compiler = new WebAssembly.Module(Buffer.from(COMPILER, "base64"));
	const mode = library ? "library" : cmd === "check" || cmd === "explain" || cmd === "doc" ? cmd : "run";
	const path = unixPath(file);
	const result = compile(compiler, project, source, mode, path, cmd === "check" ? rest : target);
	if (result.exitCode || !(library || mode === "run")) return report(result);
	if (build && !library && !output!.endsWith(".mjs")) return writeProgram(output!, result.image);
	const wasm = translate(result.image, memory);
	if (!build) return runApplication(wasm, rest.slice(1));
	if (library) {
		const described = compile(compiler, project, source, "doc", path);
		if (described.exitCode) return report(described);
		return writeLibrary(output!, wasm, source.split("\n").length, JSON.parse(described.stdout));
	}
	const bytes = Buffer.from(wasm).toString("base64");
	// Only base64 and a Boolean enter the generated module, never user source.
	const script =
		mark +
		APP_RUNTIME +
		'\nif (!runWorker()) runApplication(Buffer.from("' +
		bytes +
		'","base64"),process.argv.slice(2))\n';
	replace(output!, Buffer.from(script), (earlier) => earlier.toString("utf8", 0, mark.length) === mark);
}

// The compiler knows paths with / alone. C:\\work stands there as /C:/work.
const unixPath = (path: string) => (process.platform === "win32" ? path.replaceAll("\\", "/").replace(/^[A-Za-z]:\//, "/$&") : path);

const project: Reader = {
	cwd: unixPath(process.cwd()),
	read(path) {
		if (Object.hasOwn(LIBRARY, path)) return Buffer.from(LIBRARY[path]!);
		try {
			return readFileSync(process.platform === "win32" ? path.replace(/^\/(?=[A-Za-z]:)/, "") : path);
		} catch (error) {
			const code = (error as NodeJS.ErrnoException).code;
			if (code === "EISDIR") return null;
			// Windows does not say that it has found a folder.
			if (code === "EPERM" && existsSync(path.replace(/^\/(?=[A-Za-z]:)/, ""))) return null;
			if (code === "ENOENT" || code === "ENOTDIR") return undefined;
			throw error;
		}
	},
};

// The same file that Duoryn on Linux makes
function writeProgram(output: string, image: Uint8Array) {
	if (/\.(exe|js|cmd)$/i.test(output)) throw Error("Expected a name ending in .mjs for a program that runs here, or another one for a program for Linux.");
	replace(output, image, (earlier) => earlier.toString("latin1").endsWith("\nDuoryn ELF v1\n"), 0o755);
}

// Only an earlier build is replaced. The file stays open from the look at it until its end, so nobody can exchange it in between.
function replace(output: string, content: Uint8Array, isBuild: (earlier: Buffer) => boolean, mode?: number) {
	let file: number;
	let earlier = false;
	try {
		file = openSync(output, "wx", mode);
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
		file = openSync(output, "r+");
		earlier = true;
	}
	try {
		if (earlier && !isBuild(readFileSync(file))) throw Error("another file has this name, choose a new one with -o: " + output);
		ftruncateSync(file);
		for (let at = 0; at < content.length; ) at += writeSync(file, content, at, content.length - at, at);
		if (mode !== undefined) fchmodSync(file, mode);
	} finally {
		closeSync(file);
	}
	console.log(output);
}

// Three files: the program, the module that calls it and its types.
function writeLibrary(output: string, wasm: Uint8Array, lines: number, api: Api) {
	const name = output.replace(/\.m?js$/, "");
	const files = [output, name + ".wasm", output.endsWith(".mjs") ? name + ".d.mts" : name + ".d.ts"] as const;
	if (!existsSync(output) || !readFileSync(output, "utf8").startsWith(mark))
		for (const file of files) if (existsSync(file)) throw Error(file + " is there already and no library of an earlier build.");
	const uses = (...effects: string[]) => api.functions.some((f) => f.effects.some((e) => effects.includes(e)));
	const keeps = uses("workspace", "files"), system = uses("files", "env");
	const functions = Object.fromEntries(api.functions.map((f) => [f.name, f.parameters.length]));
	writeFileSync(files[0], mark + LIBRARY_RUNTIME + "\nexport { DuorynError, browserFiles, close };\n// module is " + basename(files[1]) + "\nexport default function load(module, files) {\n\treturn open(module, " + lines + ", " + keeps + ", " + system + ", " + JSON.stringify(functions) + ", files);\n}\n");
	writeFileSync(files[1], wasm);
	writeFileSync(files[2], mark + declarations(api));
	console.log(files.join("\n"));
}

try {
	if (!runWorker()) main(process.argv.slice(2));
} catch (err) {
	console.error(err instanceof Error ? err.message : String(err));
	process.exitCode = 1;
}
