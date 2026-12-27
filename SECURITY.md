# Security

## Report a problem

Write to us with the [private form of this repository](https://github.com/duoryn/duoryn/security/advisories/new). Only the maintainers see it. It is the right place for the compiler, the runtime, the standard library, the portable edition, the extension for VS Code, the packages of a release and the website. Do not open a public issue, and do not try anything on servers that belong to others.

Say which version you use (`./duoryn --version` and `sha256sum duoryn`), the operating system, what you expected and what happened, with a small example. Use made-up data and no real keys.

When a report is right, the fix comes with a new version and a line in the [changelog](CHANGELOG.md). If somebody could do harm with the fault, we also publish an advisory, whose title begins with the version that repairs it. Both name you if you like.

## Versions with fixes

| Version | Fixes |
| --- | --- |
| The newest release | Yes |
| All others | No. Please update. |

[Versions and support](docs/versions.md) says what an update may change.

## What you can rely on, and what not

Duoryn is experimental. Nobody outside of the project has reviewed TLS, the cryptography and the HTTP server yet. The [production page](docs/production-readiness.md) says what has been tested.

- **Run only programs that you trust.** The permissions behind `uses` tell what a function does. They are checked by the compiler and do not lock up a process.
- **Isolate a service with the means of the operating system.** Give it a user of its own, a read-only installation, the folders that it may write, limits for memory and processes, and a proxy in front. The [examples](examples/deploy) show a unit for systemd and a proxy.
- **The extension for VS Code** starts the compiler of your user settings or your `PATH`, never one from the open folder. In a folder that you do not trust, it only reads files.
- **The playground on the website** runs programs in your own browser and sends them nowhere. The website can also run programs on your own computer during its development. Do not open that server to others.

## What the language promises

A program without the permissions `workspace`, `executable` and `process` reads and writes only its own values. An index outside of a list, a number that is too large, a deep recursion and memory that runs out end it with a message. This rests on tests with random programs and with special compilers that check their own conclusions, not on a proof.

The head of a function names what it and everything it calls can reach. These are the limits:

- A permission is a statement about the source, not a fence around the process. `files` means every file that the user of the process can reach. Whoever has `process` or `executable` can start code that no head describes.
- Memory, processors and time need no permission. Every function can run forever, fill the memory up to the limit of the system, end the program with `exitProgram`, and use all processors with `parallelMap`. With `net` or `connect` it can also wait, and so measure time without `clock`.
- `duoryn run`, `test` and `simulate` start the program with all rights of the user. `simulate` counts memory and is no sandbox. A program of the portable edition reaches only the console, its arguments, the clock, random numbers and 256 MiB of memory.
- The compiler has limits for the size of a program, but none for its own time. Give it a time limit and little memory when the source comes from strangers. It reads the modules that a source names, also through links and with `../` outside of the folder.

The code, the stack and the heap of a program get other places by chance in every run. Only the words of the runtime and the memory of `shareMemory` stand at fixed addresses. No page is writable and executable, and the stack is not executable. That makes a fault in the compiler or the runtime harder to use. The workers of a server share the memory with the state of all connections, so such a fault in one worker could reach the others.

## Check what you downloaded

Every file of a release has an attestation of GitHub. [Verify the workflow and the expected commit](docs/releases.md#verify-the-release-identity) as well as the checksum. A checksum alone cannot tell who built a file. You can also [build the packages yourself](docs/releases.md#build-the-same-packages-yourself) and compare them, and [build the compiler with an older one](docs/releases.md#check-the-compiler).
