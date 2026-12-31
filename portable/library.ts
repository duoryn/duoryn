// What stands in the module of a library in front of its own part. It works in
// browsers, workers and on servers, because it only needs a WebAssembly.Module.
import { prepare } from "./host";
import type { Site } from "./files";
import { ownSite } from "./nodedisk";

export { browserFiles } from "./browserdisk";

export class DuorynError extends Error {
	override name = "DuorynError";
	// failed is true when the function did not return an error but stopped, for
	// example because of an index outside of a list.
	constructor(message: string, readonly failed: boolean) {
		super(message);
	}
}

const ends = new WeakMap<object, () => void>();
// Close the files of a library and give its locks back. It cannot be called any more.
export const close = (library: object) => ends.get(library)?.();

const digits = (text: string) => text.replace(/e.*/i, "").replace(/\D/g, "").replace(/^0+|0+$/g, "");

// JavaScript would round an Int from 2^53 on without a word, and a Decimal with more
// than about 16 digits. A Float always arrives as it is.
function exact(text: string) {
	// A Text alone has no number.
	if (text[0] === '"' || !/\d[\d.]{15}/.test(text)) return;
	for (let at = 0; at < text.length; ) {
		const quote = text.indexOf('"', at), stop = quote < 0 ? text.length : quote;
		numbers(text.slice(at, stop));
		// A text can have many megabytes, which are too many for a regular expression. It ends at a quote
		// behind an even number of backslashes.
		for (let last = stop, slashes = 1; slashes % 2; at = last + 1) {
			last = text.indexOf('"', last + 1);
			if (last < 0) last = text.length;
			for (slashes = 0; text[last - 1 - slashes] === "\\"; ) slashes++;
		}
	}
}

function numbers(text: string) {
	for (const [found] of text.matchAll(/-?\d[\d.eE+-]*/g))
		if (/^-?\d{16,}$/.test(found) && BigInt(Number(found)) !== BigInt(found))
			throw new RangeError("the Int " + found + " does not fit into a number of JavaScript, let the function return it as a Text");
		else if (/^-?\d+\.\d+$/.test(found) && digits(found).length > 15 && digits(String(Number(found))) !== digits(found))
			throw new RangeError("the Decimal " + found + " does not fit into a number of JavaScript, let the function return its decimalText()");
}

// lines is the length of the source. What the compiler has added stands behind it. keeps says
// that a function can keep something for the next call, in variables, cells or open files, and
// system that one needs the files or the environment of the system.
export function open(module: WebAssembly.Module, lines: number, keeps: boolean, system: boolean, functions: Record<string, number>, files?: Site) {
	let living: ReturnType<typeof prepare> | undefined;
	// Why nobody can call this library any more
	let ended = "";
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
		if (ended) throw new DuorynError("this library has ended, load it again: " + ended, true);
		living ??= prepare(module, ["library"], "", undefined, (fd, chunk) => printed.push({ fd, bytes: chunk.slice() }), system ? files ?? ownSite() : undefined);
		const instance = living;
		const { exitCode, stderr } = instance.again(input);
		const said = text(1), wrong = text(2) + stderr;
		printed = [];
		files?.rest?.();
		const end = said.lastIndexOf("\n", said.length - 2);
		if (exitCode || !/[=!]/.test(said[end + 1] ?? "")) {
			// What it kept is half done. Without anything to keep, the next call just starts afresh.
			living = undefined;
			if (said) console.log(said.replace(/\n$/, ""));
			let why = wrong.split("\n").filter((l) => !(Number(/^  called from .*:(\d+)$/.exec(l)?.[1]) > lines)).join("\n").trimEnd() || "the function " + name + " has ended the program";
			try {
				instance.end();
			} catch (error) {
				why += "\nthe last changes of a file in shared memory are lost: " + (error as Error).message;
			}
			if (keeps) ended = why;
			throw new DuorynError(why, true);
		}
		if (wrong) console.error(wrong.replace(/\n$/, ""));
		if (end > 0) console.log(said.slice(0, end).replace(/\n$/, ""));
		const answer = said.slice(end + 2);
		if (said[end + 1] === "!") throw new DuorynError(JSON.parse(answer), false);
		exact(answer);
		return JSON.parse(answer);
	};
	const library = Object.fromEntries(
		Object.entries(functions).map(([name, count]) => [
			name,
			(...values: unknown[]) => call(name, Array.from({ length: count }, (_, i) => values[i])),
		]),
	);
	ends.set(library, () => {
		ended ||= "somebody has closed it";
		const instance = living;
		living = undefined;
		instance?.end();
	});
	return library;
}
