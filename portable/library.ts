// What stands in the module of a library in front of its own part. It works in
// browsers, workers and on servers, because it only needs a WebAssembly.Module.
import { prepare } from "./host";

export class DuorynError extends Error {
	override name = "DuorynError";
	// failed is true when the function did not return an error but stopped, for
	// example because of an index outside of a list.
	constructor(message: string, readonly failed: boolean) {
		super(message);
	}
}

// An instance that has needed more memory than this gives it back.
const kept = 64 * 1024 * 1024;

const digits = (text: string) => text.replace(/e.*/i, "").replace(/\D/g, "").replace(/^0+|0+$/g, "");

// JavaScript would round an Int from 2^53 on without a word, and a Decimal with more
// than about 16 digits. A Float always arrives as it is.
function exact(text: string) {
	if (!/\d[\d.]{15}/.test(text)) return;
	for (const [found] of text.matchAll(/"(?:[^"\\]|\\.)*"|-?\d[\d.eE+-]*/g))
		if (/^-?\d{16,}$/.test(found) && BigInt(Number(found)) !== BigInt(found))
			throw new RangeError("the Int " + found + " does not fit into a number of JavaScript, let the function return it as a Text");
		else if (/^-?\d+\.\d+$/.test(found) && digits(found).length > 15 && digits(String(Number(found))) !== digits(found))
			throw new RangeError("the Decimal " + found + " does not fit into a number of JavaScript, let the function return its decimalText()");
}

// lines is the length of the source. What the compiler has added stands behind it.
export function open(module: WebAssembly.Module, workspace: boolean, lines: number, functions: Record<string, number>) {
	let living: ReturnType<typeof prepare> | undefined;
	let printed: { fd: number; bytes: Uint8Array }[] = [];
	const text = (fd: number) => {
		const parts = printed.filter((p) => p.fd === fd).map((p) => p.bytes);
		const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
		let at = 0;
		for (const p of parts) {
			all.set(p, at);
			at += p.length;
		}
		return new TextDecoder().decode(all);
	};
	const call = (name: string, values: unknown[]) => {
		const input = [name, ...values.map((v) => JSON.stringify(v) ?? "null"), ""].join("\n");
		printed = [];
		living ??= prepare(module, ["library"], "", undefined, workspace, (fd, chunk) => printed.push({ fd, bytes: chunk.slice() }));
		const instance = living;
		// Whatever goes wrong from here on, the next call starts afresh.
		living = undefined;
		const { exitCode, stderr } = instance.again(input);
		const said = text(1), wrong = text(2) + stderr;
		printed = [];
		if (exitCode) {
			if (said) console.log(said.replace(/\n$/, ""));
			throw new DuorynError(wrong.split("\n").filter((l) => !(Number(/^  called from .*:(\d+)$/.exec(l)?.[1]) > lines)).join("\n").trimEnd(), true);
		}
		if (instance.size() <= kept) living = instance;
		if (wrong) console.error(wrong.replace(/\n$/, ""));
		const end = said.lastIndexOf("\n", said.length - 2);
		if (end > 0) console.log(said.slice(0, end).replace(/\n$/, ""));
		const answer = said.slice(end + 2);
		if (said[end + 1] === "!") throw new DuorynError(JSON.parse(answer), false);
		exact(answer);
		return JSON.parse(answer);
	};
	return Object.fromEntries(
		Object.entries(functions).map(([name, count]) => [
			name,
			(...values: unknown[]) => call(name, Array.from({ length: count }, (_, i) => values[i])),
		]),
	);
}
