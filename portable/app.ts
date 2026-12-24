import { Worker, isMainThread, workerData } from "node:worker_threads";
import { readSync, writeSync } from "node:fs";
import { runWasm } from "./host";

export function report(result: {
	stdout: string;
	stderr: string;
	exitCode: number;
}) {
	if (result.stdout) process.stdout.write(result.stdout);
	if (result.stderr) process.stderr.write(result.stderr);
	process.exitCode = result.exitCode;
}

// Node's normal stack runs out long before the bounded Wasm frame area.
// A worker provisions additional native stack without changing the host's
// V8 flags. Pass the already compiled image, never reload user source.
export function runWorker() {
	if (isMainThread || workerData?.duoryn !== true) return false;
	executeImage(workerData.image, workerData.workspace, workerData.args, workerData.terminals);
	return true;
}

export function runApplication(
	image: Uint8Array<ArrayBuffer>,
	workspace: boolean,
	args: string[],
) {
	const worker = new Worker(new URL(import.meta.url), {
		workerData: {
			duoryn: true, image, workspace, args,
			terminals: [false, !!process.stdout.isTTY, !!process.stderr.isTTY],
		},
		resourceLimits: { stackSizeMb: 32 },
	});
	worker.on("error", (error) => {
		console.error(error.message);
		process.exitCode = 1;
	});
	worker.on("exit", (code) => {
		if (code) process.exitCode = code;
	});
}

// A CLI may block for the next input immediately after writing a prompt.
// Finish each write synchronously, including when redirected to a pipe.
function executeImage(
	image: Uint8Array<ArrayBuffer>,
	workspace: boolean,
	args: string[],
	terminals: boolean[],
) {
	const pause = new Int32Array(new SharedArrayBuffer(4));
	function io(op: () => number) {
		for (;;) {
			try {
				return op();
			} catch (error) {
				if (!(error instanceof Error) || !("code" in error)) throw error;
				if (error.code === "EINTR") continue;
				if (error.code === "EPIPE") process.exit(141);
				if (error.code !== "EAGAIN") throw error;
				Atomics.wait(pause, 0, 0, 5);
			}
		}
	}
	const input = (buf: Uint8Array) => io(() => readSync(0, buf, 0, buf.length, null));
	// Decode only an actual Windows console. Redirected data can be binary.
	const terminal = new Map<number, TextDecoder>();
	const write = (fd: number, chunk: Uint8Array) => {
		const stream = fd === 1 ? process.stdout : process.stderr;
		if (process.platform === "win32" && terminals[fd]) {
			const decoder = terminal.get(fd) ?? new TextDecoder();
			terminal.set(fd, decoder);
			stream.write(decoder.decode(chunk, { stream: true }));
			return;
		}
		for (let at = 0; at < chunk.length; ) {
			const n = io(() => writeSync(fd, chunk, at, chunk.length - at));
			if (!n) throw Error("output write failed");
			at += n;
		}
	};
	const result = runWasm(image, workspace, input, args, write);
	for (const [fd, decoder] of terminal)
		(fd === 1 ? process.stdout : process.stderr).write(decoder.decode());
	report(result);
}
