// Bundle the tagged compiler, standard library and the same instruction translator
// used by the playground. Only builds need Bun. The generated module uses Node.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { largest } from "./layout";
import { translate } from "./translate";

const [source, version, output] = process.argv.slice(2);
if (!source || !version || !output)
	throw Error("Expected source tree, version and output directory");
// The command may use all the memory that WebAssembly can have, and a page only little.
const image = readFileSync(join(source, "duoryn"));
const wasm = translate(image), roomy = translate(image, largest);
await Promise.all([wasm, roomy].map((module) => WebAssembly.compile(module)));
const library = Object.fromEntries(
	readdirSync(join(source, "std")).filter((name) => name.endsWith(".duo")).sort().map((name) => {
		const file = "std/" + name;
		return ["/" + file, readFileSync(join(source, file), "utf8")];
	}),
);

async function bundle(file: string, values: Record<string, unknown> = {}) {
	const result = await Bun.build({
		entrypoints: [join(import.meta.dir, file)],
		target: "node",
		format: "esm",
		minify: { whitespace: true, syntax: true, identifiers: false },
		define: Object.fromEntries(
			Object.entries(values).map(([key, v]) => [key, JSON.stringify(v)]),
		),
	});
	if (!result.success || result.outputs.length !== 1)
		throw Error(result.logs.join("\n"));
	return result.outputs[0].text();
}

const runtime = await bundle("app.ts");
// The module of a library has exports of its own at its end.
const calls = (await bundle("library.ts")).replace(/export\s*\{[^}]*\};?\s*$/, "");
if (/^import |\bexport\b/m.test(calls)) throw Error("The runtime of a library has to stand alone.");
const cli = await bundle("main.ts", {
	COMPILER: Buffer.from(roomy).toString("base64"),
	VERSION: version,
	LIBRARY: library,
	APP_RUNTIME: runtime,
	LIBRARY_RUNTIME: calls,
});
writeFileSync(join(output, "duoryn.mjs"), cli);
writeFileSync(join(output, "compiler.wasm"), wasm);
