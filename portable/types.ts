// The types of a library for TypeScript, from what duoryn doc FILE --json says.
type Field = { name: string; json: string; type: string; optional: boolean };
type Type =
	| { name: string; kind: "record"; fields: Field[] }
	| { name: string; kind: "enum"; tag: string | null; variants: { json: string; fields: Field[] }[] };
export type Api = {
	functions: { name: string; signature: string; parameters: { name: string; type: string }[]; result: string | null; effects: string[] }[];
	types: Type[];
};

const words = "arguments await break case catch class const continue debugger default delete do else enum eval export extends false finally for function if implements import in instanceof interface let new null package private protected public return static super switch this throw true try typeof var void while with yield".split(" ");
const key = (name: string) => (/^[A-Za-z_$][\w$]*$/.test(name) ? name : JSON.stringify(name));
const plain: Record<string, string> = { Int: "number", Float: "number", Bool: "boolean", Text: "string" };

export function declarations(api: Api) {
	const known = new Map(api.types.map((t) => [t.name, t]));
	const fieldsOf = (t: Type) => (t.kind === "record" ? t.fields : t.variants.flatMap((v) => v.fields));
	// The type around another one and what stands inside, such as List and Queue<Int> for List<Queue<Int>>
	const parts = (type: string) => (known.has(type) ? [] : /^(List|Option|Result|Map<Text|Map<Int)[<,] ?(.*)>$/.exec(type)?.slice(1) ?? []);
	const named = (type: string): string => parts(type)[1] === undefined ? type : named(parts(type)[1]!);

	// Who calls a function may leave optional fields out, but a result has them
	// all. So a type with such a field anywhere inside has two forms.
	const loose = new Set<string>();
	for (let before = -1; before !== loose.size; ) {
		before = loose.size;
		for (const t of api.types)
			if (fieldsOf(t).some((f) => f.optional || loose.has(named(f.type)))) loose.add(t.name);
	}
	const taken = new Set(["DuorynError", "BrowserFiles"]);
	const names = new Map<string, string>();
	const nameOf = (type: string, given: boolean) => {
		const id = type + (given && loose.has(type) ? " given" : "");
		let name = names.get(id);
		if (!name) {
			name = type.replace(/\W+$/, "").replace(/\W+/g, "_") + (id === type ? "" : "Input");
			while (taken.has(name)) name += "_";
			taken.add(name);
			names.set(id, name);
		}
		return name;
	};
	// Names of the program first, so that only an added one has to give way.
	for (const t of api.types) nameOf(t.name, false);

	function typeText(type: string, given: boolean): string {
		if (type === "Decimal" && !known.has(type)) return given ? "number | string" : "number";
		if (plain[type]) return plain[type];
		const [outer, inner] = parts(type);
		if (!outer || !inner) return nameOf(type, given);
		const text = typeText(inner, given);
		if (outer === "Result") return text;
		if (outer === "List") return /^[\w$[\]]+$/.test(text) ? text + "[]" : "(" + text + ")[]";
		if (outer === "Option") return text + " | null";
		return "{ [key: " + (outer === "Map<Int" ? "number" : "string") + "]: " + text + " }";
	}
	const fieldText = (f: Field, given: boolean) => key(f.json) + (given && f.optional ? "?" : "") + ": " + typeText(f.type, given);
	function form(t: Type, given: boolean) {
		const name = nameOf(t.name, given);
		if (t.kind === "record") return "export interface " + name + " {\n" + t.fields.map((f) => "\t" + fieldText(f, given) + ";\n").join("") + "}\n";
		const tag = t.tag;
		return "export type " + name + " =" + t.variants.map((v) =>
			"\n\t| " + (tag === null ? JSON.stringify(v.json) : "{ " + [key(tag) + ": " + JSON.stringify(v.json), ...v.fields.map((f) => fieldText(f, given))].join("; ") + " }"),
		).join("") + ";\n";
	}
	const types = api.types.map((t) => form(t, false) + (loose.has(t.name) ? form(t, true) : "")).join("");
	const functions = api.functions.map((f) => {
		const values = f.parameters.map((p) => (words.includes(p.name) ? p.name + "_" : p.name) + ": " + typeText(p.type, true));
		return "\t/** `" + f.signature + "` */\n\t" + key(f.name) + "(" + values.join(", ") + "): " + (f.result === null ? "void" : typeText(f.result, false)) + ";\n";
	}).join("");
	return types + `/** The error that a function returns, or with \`failed\` the reason why it stopped. */
export class DuorynError extends Error {
	readonly failed: boolean;
}
/** Files of a website under a name, for a dedicated worker. */
export interface BrowserFiles {
	/** Closes them, so that another page or worker can have them. Call \`close(library)\` before and wait for the end. */
	close(): Promise<void>;
}
/**
 * Opens them. Only one worker at a time can have a name, any other one gets an error at once.
 * A single call of a function can make as many new files as spare says, usually 64.
 */
export function browserFiles(name: string, options?: { spare?: number }): Promise<BrowserFiles>;
/** Closes the files of a library and gives its locks back. Nobody can call it after that. */
export function close(library: ReturnType<typeof load>): void;
/** The functions of the library, for its .wasm file as a module. In a browser it needs files when it works with them. */
export default function load(module: WebAssembly.Module, files?: BrowserFiles): {
${functions}};
`;
}
