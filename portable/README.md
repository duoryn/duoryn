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

The platform archives include the Node.js runtime and its notices under `runtime/`. Keep that directory beside the launcher. If you already have Node.js 24, the smaller standalone module from GitHub works with `node duoryn.mjs run hello.duo`. The generated application needs only Node.js. Pass program arguments after `--` when using `run`. `check --json` prints the first error for other programs. All errors at once need the native edition. A new build replaces an earlier one, and never another file.

This experimental edition translates the Duoryn compiler and program to WebAssembly. It supports programs with their own modules and packages, the standard modules, console I/O, arguments, files, shared memory, the clock and random numbers. Digests, HMAC, PBKDF2, authenticated encryption (`encryptBytes`, `sealBytes`) and the module `quantum` work. SHA-256 and AES-256-GCM take some 200 MB a second with Node.js, a sixth to a tenth of the native edition on a processor with instructions for them. Signatures and key agreement with elliptic curves and RSA work too, in about a millisecond for curves and some ten milliseconds for RSA. TLS needs the native edition. Failures name the same file, line and callers as a native program. The compiler and a program can use up to 4 GiB of memory, a library 256 MiB. `--max-memory 1024` behind `build` sets another limit in MiB. Above 256 a library takes some hundred MiB of addresses, though no memory for them, and not every place allows that. Calls can nest until 3 MiB of stack are used or the host has no room left. Use trusted programs only. A program can use all available CPU time.

The name behind `-o` decides what `build` makes:

| Command | Result |
| --- | --- |
| `build hello.duo -o hello.mjs` | A JavaScript module that runs here with Node.js 24 |
| `build hello.duo -o hello` | The program for Linux on x86-64, the same file that Duoryn on Linux makes. Send it to a server or into a container. With `--target arm64` it is for ARM64. |
| `build prices.duo --library -o prices.js` | A [library that JavaScript can call](../docs/language.md#calls-from-javascript), as `prices.js`, `prices.wasm` and `prices.d.ts` |

A program that runs here cannot use sockets, the store or parallel workers. Tests, `fmt` and the other tools for projects need the edition for Linux. The included examples cover what runs here.

## Files

Files work as on Linux, with these differences:

- They are those of the system. On Windows a path such as `C:\work\a.txt` is `/C:/work/a.txt` for the program.
- `syncFile` returns when the system says that the data is on the disk. What a program changes in a part of a file that `mapShared` has put into the shared memory goes to the file at `syncFile`, `closeFile`, `unmapShared` and the end of the program, and before that only this program sees it. On Linux another program sees it at once, and it survives when the program is killed.
- Everything below `/dev/shm` lives in the memory of the program and never reaches the disk. It is gone at the end.
- `lockFile` and `tryLockFile` count between programs of the portable edition for the same user. A native program does not see such a lock.

A library also has [files in a browser](../docs/language.md#files-in-a-browser). There the time of a change that `fileInfo` tells can be an older one after a crash, and there are no owners of files.

## Room for calls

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
runs the translated compiler and the programs it makes. `node portable/projects.mjs duoryn.mjs`
builds programs with several files and a library, and calls its functions. `bun portable/compare.ts`
compiles every program of the documents, tests and examples with both editions.
`bun portable/files-check.ts` runs a program that uses files and shared memory with
both, looks at everything that reaches the disk, and lets a disk fail. It also compares
many signatures, digests and sealed messages of 260 sizes, and cuts the power of a browser's files at any place of a write.
`bun portable/browser-check.ts duoryn.mjs google-chrome` runs the same program in a browser and
closes pages, and the whole browser, while they write.
The executables have to be the same byte for byte, and so has everything that
they print. The random testers can run with the portable edition as well. Write
a program `duoryn` that starts `node duoryn.mjs` with its arguments, and name it
in the variable `DUORYN`. The tests on GitHub do this with `flow_fuzz.py`,
`arithmetic_fuzz.py`, `enum_fuzz.py`, `data_fuzz.py`, `parts_fuzz.py`,
`json_fuzz.py` and `function_fuzz.py`.
