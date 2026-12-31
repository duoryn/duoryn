// What a page or a server does with a source: check it, or translate and run it. Finished programs
// and libraries do not need this, nor the translator behind it.
import { type Mode, type SourceFiles, compile, runWasm } from "./host";
import { translate } from "./translate";

export type Result = {
	stdout: string;
	stderr: string;
	exitCode: number;
	reason: string;
	elapsed: number;
};
export type Request = { source: string; input: string; mode: Mode };
const sourceLimit = 256 * 1024;

export function execute(
	compiler: WebAssembly.Module,
	lib: SourceFiles,
	request: Request,
): Result {
	const start = performance.now();
	const { source, input, mode } = request;
	if (input.length > 8192 || new TextEncoder().encode(input).length > 8192)
		throw Error("Input exceeds 8 KiB.");
	if (new TextEncoder().encode(source).length > sourceLimit) throw Error("Source exceeds 256 KiB.");
	let result = compile(compiler, lib, source, mode);
	if (mode === "run" && !result.exitCode) {
		result = runWasm(translate(result.image), input);
	}
	const { stdout, stderr, exitCode } = result;
	return {
		stdout,
		stderr,
		exitCode,
		reason: "",
		elapsed: Math.round(performance.now() - start),
	};
}
