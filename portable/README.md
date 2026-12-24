# Duoryn portable

Windows users can open PowerShell in the extracted folder and use the following commands.

```powershell
.\duoryn.cmd --version
.\duoryn.cmd run examples\hello.duo
.\duoryn.cmd check examples\shop.duo
.\duoryn.cmd explain examples\future.duo --memory
.\duoryn.cmd build examples\hello.duo -o hello.mjs
.\runtime\node.exe hello.mjs
```

On macOS or Linux, open a terminal in the extracted folder.

```sh
./duoryn --version
./duoryn run examples/hello.duo
./duoryn check examples/shop.duo --json
./duoryn explain examples/future.duo --memory
./duoryn build examples/hello.duo -o hello.mjs
./runtime/node hello.mjs
```

The platform archives include the Node.js runtime and its notices under `runtime/`. Keep that directory beside the launcher. If you already have Node.js 24, the smaller standalone module from GitHub works with `node duoryn.mjs run hello.duo`. The generated application needs only Node.js. Pass program arguments after `--` when using `run`. `check --json` prints the first error for other programs. All errors at once need the native edition. Use a new filename for each build.

This experimental edition translates the Duoryn compiler and program to WebAssembly. It supports one UTF-8 source file up to 256 KiB, the bundled standard modules, console I/O, arguments, memory, the clock and random numbers. Digests, HMAC and PBKDF2 work. Encryption, signatures and TLS need the native edition. Failures name the same file, line and callers as a native program. It has a 256 MiB linear memory ceiling, and calls can nest until 3 MiB of stack are used or the host has no room left. Use trusted programs only. A program can use all available CPU time.

The portable build emits a JavaScript module containing WebAssembly. Native executables, arbitrary module trees, files, sockets, database access, parallel workers and native project tooling require the Linux x86-64 distribution. The included examples cover the portable subset.

The CLI and generated modules run programs in a Node worker with a 32 MiB
native stack limit. The WebAssembly frame area remains bounded. The host
smoke test checks a simple 50,000-call recursion and an interactive prompt
before stdin arrives. Actual recursion depth depends on frame size.
Browser embeddings choose their own stack limits.

## How it is tested

`translate.ts` knows the x86-64 instructions that the compiler and
`src/machine.s` use, and refuses any other. `python3 portable/instructions.py`
runs random instructions with random values on the processor and translated,
and compares registers, vectors, memory and conditions. `bun portable/check.ts`
runs the translated compiler and the programs it makes. `bun portable/compare.ts`
compiles every program of the documents, tests and examples with both editions.
The executables have to be the same byte for byte, and so has everything that
they print. The random testers can run with the portable edition as well. Write
a program `duoryn` that starts `node duoryn.mjs` with its arguments, and name it
in the variable `DUORYN`. The tests on GitHub do this with `flow_fuzz.py`,
`arithmetic_fuzz.py`, `enum_fuzz.py`, `data_fuzz.py`, `parts_fuzz.py` and
`json_fuzz.py`.
