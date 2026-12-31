// Compile the programs of the documents, tests and examples with both editions of
// the compiler. The executables have to be the same byte for byte, and so has
// everything that they print and the way they end.
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { compile, runWasm } from "./host";
import { translate } from "./translate";

const native = resolve("duoryn");
const compiler = new WebAssembly.Module(translate(readFileSync(native)));
const library = Object.fromEntries(
	readdirSync("std").filter((name) => name.endsWith(".duo")).map((name) => ["/std/" + name, readFileSync("std/" + name, "utf8")]),
);
const programs: [string, string][] = [];
for (const folder of ["tests", "examples"])
	for (const name of readdirSync(folder)) if (name.endsWith(".duo")) programs.push([folder + "/" + name, readFileSync(folder + "/" + name, "utf8")]);
for (const name of readdirSync("docs").filter((name) => name.endsWith(".md")))
	for (const [i, found] of [...readFileSync("docs/" + name, "utf8").matchAll(/^```duoryn\n(.*?)^```/gms)].entries()) programs.push([`docs/${name} ${i + 1}`, found[1]!]);

const folder = mkdtempSync(join(tmpdir(), "portable-"));
let same = 0, run = 0, wrong = 0, arm = 0;
const differs = (name: string, what: string, a: unknown, b: unknown) => {
	wrong++;
	console.log(`${name}: ${what}\n  native   ${JSON.stringify(a).slice(0, 400)}\n  portable ${JSON.stringify(b).slice(0, 400)}`);
};
for (const [name, source] of programs) {
	if (!/^fn main\(/m.test(source)) continue;
	writeFileSync(join(folder, "main.duo"), source);
	const built = spawnSync(native, ["build", "main.duo", "-o", "program"], { cwd: folder });
	const other = compile(compiler, library, source, "run");
	// The portable compiler sees its files in the folder /.
	const said = built.stderr.toString().replaceAll(folder, "");
	if (built.status !== other.exitCode || said !== other.stderr) {
		differs(name, "answer of the compiler", [built.status, said], [other.exitCode, other.stderr]);
		continue;
	}
	if (built.status) continue;
	const image = readFileSync(join(folder, "program"));
	if (!image.equals(other.image)) {
		differs(name, "executable", image.length, other.image.length);
		continue;
	}
	same++;
	if (same % 3 === 0) {
		// The same for the other processor
		const target = ["--target", "arm64"];
		const made = spawnSync(native, ["build", "main.duo", "-o", "program-arm", ...target], { cwd: folder });
		const second = compile(compiler, library, source, "run", "main.duo", target);
		if (made.status || second.exitCode || !readFileSync(join(folder, "program-arm")).equals(second.image)) differs(name, "executable for ARM64", made.stderr.toString(), second.stderr);
		arm++;
	}
	// An example that waits for a minute
	if (/sleepMillis\(\d{5,}\)/.test(source)) continue;
	const second = runWasm(translate(other.image), "one\ntwo\n", ["3", "4"]);
	// What only Linux has: the network, other programs and processes
	if (/needs? Duoryn for Linux|the system does not offer this|cannot start another process/.test(second.stdout + second.stderr)) continue;
	const first = spawnSync("./program", ["3", "4"], { cwd: folder, input: "one\ntwo\n", timeout: 20000 });
	const told = [first.status, first.stdout.toString(), first.stderr.toString()];
	run++;
	if (JSON.stringify(told) !== JSON.stringify([second.exitCode, second.stdout, second.stderr])) differs(name, "output", told, [second.exitCode, second.stdout, second.stderr]);
}
rmSync(folder, { recursive: true });
console.log(`${same} executables are the same and ${arm} for ARM64, ${run} of them ran in both editions, ${wrong} wrong`);
process.exitCode = wrong ? 1 : 0;
