import { readFileSync, statSync, writeFileSync } from "node:fs";
import { compile, program, sourceLimit } from "./host";
import { report, runApplication, runWorker } from "./app";

declare const VERSION: string;
declare const COMPILER: string;
declare const LIBRARY: Record<string, string>;
declare const APP_RUNTIME: string;

const usage = [
	"Duoryn " + VERSION + " portable (WebAssembly)",
	"duoryn check <file.duo> [--json]",
	"duoryn explain <file.duo> [--memory]",
	"duoryn run <file.duo> [-- arguments...]",
	"duoryn build <file.duo> -o <app.mjs>",
	"Run a built application with Node.js 24 or the included runtime.",
	"Single-file programs with bundled standard modules. Native services require Linux x86-64.",
].join("\n");

function main([cmd, file, ...rest]: string[]) {
	if (!cmd || cmd === "--help" || cmd === "-h") return console.log(usage);
	if (cmd === "--version")
		return console.log("duoryn " + VERSION + " (portable, WebAssembly)");
	const build = cmd === "build";
	const output = rest[1];
	if (
		!file ||
		!["check", "explain", "run", "build"].includes(cmd) ||
		(build &&
			(rest.length !== 2 || rest[0] !== "-o" || !output?.endsWith(".mjs"))) ||
		(cmd === "run" && rest.length && rest[0] !== "--") ||
		(cmd === "explain" &&
			rest.length &&
			(rest.length !== 1 || rest[0] !== "--memory")) ||
		(cmd === "check" && rest.length && (rest.length !== 1 || rest[0] !== "--json"))
	)
		throw Error(usage);
	const info = statSync(file);
	if (!info.isFile() || info.size > sourceLimit)
		throw Error("Expected a source file of at most 256 KiB.");
	const source = new TextDecoder("utf-8", { fatal: true }).decode(
		readFileSync(file),
	);
	const compiler = new WebAssembly.Module(Buffer.from(COMPILER, "base64"));
	const mode = cmd === "check" || cmd === "explain" ? cmd : "run";
	const result = compile(compiler, LIBRARY, source, mode, file.replaceAll("\\", "/"), rest);
	if (result.exitCode || mode !== "run") return report(result);
	const { wasm, workspace } = program(result.image);
	if (!build) return runApplication(wasm, workspace, rest.slice(1));
	const bytes = Buffer.from(wasm).toString("base64");
	// Only base64 and a Boolean enter the generated module, never user source.
	const script =
		APP_RUNTIME +
		'\nif (!runWorker()) runApplication(Buffer.from("' +
		bytes +
		'","base64"),' +
		workspace +
		",process.argv.slice(2))\n";
	writeFileSync(output, script, { flag: "wx" });
	console.log(output);
}

try {
	if (!runWorker()) main(process.argv.slice(2));
} catch (err) {
	console.error(err instanceof Error ? err.message : String(err));
	process.exitCode = 1;
}
