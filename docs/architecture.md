# The Duoryn compiler

The Duoryn compiler is self-hosted. It reads source, checks types and contracts, generates machine instructions and writes a complete executable. The operating system provides the loader and system calls. A normal build requires no external compiler, assembler, linker, shared library or language VM.

## Source map

| Source | Responsibility |
| --- | --- |
| [compiler.duo](../src/compiler.duo) | Command line and compilation passes |
| [packages.duo](../src/packages.duo) and [standard.duo](../src/standard.duo) | Local manifest operations and embedded library source |
| [modules.duo](../src/modules.duo) and [scanner.duo](../src/scanner.duo) | Source files, spans, identifiers and tokens |
| [names.duo](../src/names.duo) | Module paths, and the declaration that each name means in its file |
| [headers.duo](../src/headers.duo) | Declarations, forward references, types and permissions |
| [demand.duo](../src/demand.duo) | Typed memory operations, argument ownership and local retention limits |
| [moves.duo](../src/moves.duo) | Which read of a variable is its last one on every way through a function, so that the value moves on without a copy |
| [reads.duo](../src/reads.duo) | Reads of a part of a variable, comparisons of texts and stores of single bytes, without counting owners |
| [given.duo](../src/given.duo) | Functions as arguments: what stands behind `=>`, the variables that it takes along, and the versions of the functions that get it |
| [stored.duo](../src/stored.duo) | Functions as values: their memory, their numbers, and the hidden function for each type that calls the right one |
| [inline.duo](../src/inline.duo) | Small functions in the place of their calls |
| [cache.duo](../src/cache.duo) | Embedding and restoring relocatable runtime code |
| [parser.duo](../src/parser.duo) and [locals.duo](../src/locals.duo) | Typed expressions, control flow, retention checks and consumer lifetimes |
| [calls.duo](../src/calls.duo) | The call of a function or of an operation, from its parenthesis to its result |
| [workers.duo](../src/workers.duo) | Operations such as `serveHttp` and `parallelMap`, which get a function because another process calls it |
| [constants.duo](../src/constants.duo) | Constants at the top level and patterns that a program prepares once |
| [unused.duo](../src/unused.duo) | Lines and names that nothing uses |
| [usage.duo](../src/usage.duo) | The version, all commands with their words, and the help |
| [places.duo](../src/places.duo) | Updates of variables, fields and elements in place |
| [maps.duo](../src/maps.duo) | Types and calls of maps, list and text operations |
| [each.duo](../src/each.duo) | Operations that go through a list with an expression, such as `items.map(item => item.name)` |
| [enums.duo](../src/enums.duo) | Enums, and `match` for enums, Int and Text |
| [schema.duo](../src/schema.duo) | Descriptions of types for `toJson` and `fromJson` |
| [machine.s](../src/machine.s) and [machine.duo](../src/machine.duo) | Hand-written routines for copying, comparing, hashing, sorting, decimal conversion and the allocator |
| [hints.duo](../src/hints.duo) | Advice in error messages for names and forms of other languages |
| [guide.duo](../src/guide.duo) and [manual.duo](../src/manual.duo) | `duoryn guide`, with the page for AI assistants and the [reference](reference.md) as embedded texts |
| [numbers.duo](../src/numbers.duo) | Operations of Int and Float such as `min`, `sqrt` and rounding |
| [generics.duo](../src/generics.duo) | Type parameters: a version of a generic function for each choice of types, and a type of its own for each use of a record or an enum such as `Queue<Int>` |
| [aggregates.duo](../src/aggregates.duo) | Records, lists and float lowering |
| [choices.duo](../src/choices.duo) | `if` and `match` as statements and as values, and parts that leave |
| [assertions.duo](../src/assertions.duo) | `assert`, and the values in its message |
| [builtins.duo](../src/builtins.duo) | Which operation of the language a call means, for its name and the types of its arguments |
| [bytes.duo](../src/bytes.duo), [memory.duo](../src/memory.duo), [files.duo](../src/files.duo), [network.duo](../src/network.duo) and [system.duo](../src/system.duo) | These operations by topic: Bytes and Text, shared memory, files and stores, servers and connections, and what a program gets from the system. Each one says which types it takes, which effect it needs and which function of the runtime does it |
| [arithmetic.duo](../src/arithmetic.duo) | Checked operators |
| [exact.duo](../src/exact.duo) | Numbers in the source and operators for the type `Decimal` of the module `decimal` |
| [rows.duo](../src/rows.duo) | Lists that hold the plain words of their records and enum values themselves |
| [equality.duo](../src/equality.duo) | Comparison of lists, maps, records, options and other values with parts |
| [native.duo](../src/native.duo) and [linker.duo](../src/linker.duo) | Instruction encoding, ELF headers, call resolution, effect propagation and removal of unreachable code |
| [optimizer.duo](../src/optimizer.duo) | The stages of the optimizer, for each function that a program needs |
| [owners.duo](../src/owners.duo) | What happens to the owners of a value, as questions about their number |
| [objects.duo](../src/objects.duo) | Records, Options and Results that need no memory: their words become variables |
| [lending.duo](../src/lending.duo) | Arguments that a function only looks at: their callers release them, and mostly nobody counts anything |
| [values.duo](../src/values.duo) | The simple code of a function as values and blocks, and what they mean |
| [reuse.duo](../src/reuse.duo) | Values that are known already, reads of memory that has not changed, checks that can not fail |
| [ways.duo](../src/ways.duo) | Questions whose answer is known on a way, and small choices without a jump |
| [divide.duo](../src/divide.duo) | Division by constants with products and shifts |
| [improve.duo](../src/improve.duo) | Values that nobody needs, loops, addresses and operands in memory |
| [assign.duo](../src/assign.duo) | Which register or word of the frame each value lives in |
| [encode.duo](../src/encode.duo) | The finished machine code of a function |
| [waiting.duo](../src/waiting.duo) | `?`, and values that wait on the stack while a part of their expression can leave the function or the loop |
| [check.duo](../src/check.duo) | All errors of a program at once, for `check --all` and the language server |
| [editor.duo](../src/editor.duo) and [answers.duo](../src/answers.duo) | The language server, and what the compiler knows about one place of a program |
| [maintenance.duo](../src/maintenance.duo) | Commands for stores, local installation, rollback and dependency snapshots |
| [disk.duo](../src/disk.duo) | The source files of a project, and replacing a file without a moment in which it is missing |
| [runtime.duo](../src/runtime.duo) and [core](../src/core) | The order of the files of the private runtime, and these files: one for each topic, such as memory, the store or the server. Each begins with a line that says what it holds. [globals.duo](../src/core/globals.duo) names the words of the global area and says which file owns them |
| [commands.duo](../src/commands.duo) | Formatting, documentation, diagnostics, project scaffolding and contract comparison |
| [verify.duo](../src/verify.duo) | Reproducibility and end-to-end release checks |

## Bootstrap

A source distribution includes the native compiler executable as its seed. A machine with no Duoryn executable needs one compatible seed to begin.

```sh
./duoryn bootstrap src/compiler.duo src/core -o duoryn.next
./duoryn.next build src/compiler.duo -o duoryn.check
cmp duoryn.next duoryn.check
```

A compiler knows which files the runtime had when it was built. When `src/runtime.duo` names other ones by now, for example after you have taken over a newer state of the sources, the first step needs all of them in one file:

```sh
python3 scripts/runtime.py build/core.duo
./duoryn bootstrap src/compiler.duo build/core.duo -o duoryn.next
```

Use output paths in an existing directory. Rebuilding a marked executable stages an atomic replacement. The `bootstrap` command reads trusted core source explicitly, from the folder or from one file with all of it. The following build uses the core embedded in the new compiler. On a release build the resulting files match byte for byte, including the installed `duoryn`. If a change affects the emitted machine code, iterate the build with the latest compiler and compare consecutive outputs.

For the full verification, run `./duoryn verify` from the distribution root. It compares a rebuilt image with `./duoryn`, executes examples in separate processes and runs the standard library and runtime tests. For three rebuilds and an additional 100,000 deterministic checks of slices, snapshots, mutations, list access and release counters, run `./duoryn verify --production`. Long-running tests and measurements run independently. Reproducibility demonstrates consistency for these inputs. Correctness also depends on independent tests and review of the compiler and runtime. `python3 scripts/reproduce.py` builds the compiler with an [older release](releases.md#check-the-compiler), so that the file in the repository does not have to speak for itself.

## Compilation passes

1. The scanner interns names and preserves file locations. The header pass resolves declarations and parameter types before bodies are checked.
2. The first pass over the functions resolves types and versions of generic functions. For each variable it notes where it is read and changed, and the blocks around these places: the parts of an `if` or a `match`, the bodies of loops, and how each of them ends. Then a walk from the last use of every variable to its first one finds out for each read whether any way from there needs the value again.
   What stands behind `=>` in an argument is a function without a name. This pass compiles it in the middle of the function around it, because the type of its result can settle a type parameter of the called function. The variables around it that it reads become further parameters, and the called function gets a version that hands them on. A variable that it changes is given away with its owner and comes back in a word with a fixed place, so there is no pointer to a variable and no object for a function.
3. The second pass writes simple machine code with these answers. The last read of a variable hands its value on, any other one adds an owner. Every expression leaves its value in RAX, every variable has a word in the frame, and every operation is checked. This code never runs.
4. The linker finds the functions that a program can reach, propagates permissions through their calls and rejects those that are missing.
5. The optimizer reads the simple code of each reachable function back into values and blocks and writes its finished code.
6. The linker places the functions, their constants and texts, and fills in the calls. The same image can be written as a file or launched from memory.

The private runtime goes through the same passes when the compiler builds itself with `bootstrap`. The compiler contains the finished code of the runtime, and what the optimizer has found out about each of its functions. A normal build takes this image instead of compiling the runtime again.

### The optimizer

A value is what one instruction computes, and it never changes. A variable that changes is another value after each change. The stages run in this order, once for each function, and called functions come first where that is possible:

| Stage | What it does |
| --- | --- |
| Values | Reads the simple code. A function whose finished code has at most about 100 bytes stands in the place of its calls, also inside other such bodies and up to twice in itself. A function that is an argument, or takes one, does so up to about 1,000 bytes when it has only one call. The variables that it changes then go on as values, without the words in memory. Functions of the runtime only stand in others of the runtime. Of longer functions the callers take in the first question when one of its answers returns at once. |
| Objects | Records, Options, Results and values of enums that never leave the function become variables. They need no memory, and no owners are counted. |
| Owners | An argument that a function only looks at is lent: its caller releases it. Counting up and down again between two places falls away when another owner holds the value all the time. What remains becomes ordinary questions about the number of owners. |
| Reuse | Leaves out what is known: a value worked out before, a word of memory that has not changed since, a check that cannot fail because of an earlier question or a loop, an overflow that the operands exclude. Divisions by constants become products and shifts. |
| Ways | A question whose answer depends only on the way that leads to it is passed by. Small choices need no jump. |
| Places | Sums and products become part of addresses and operands. Work that only a rare way needs moves there. Then every value gets a register or a word of the frame, by the ranges in which it lives. |
| Code | Writes the instructions with the shortest jumps. Failures and other rare ways stand behind the rest of the function. |

The optimizer reports nothing and refuses nothing. A failure inside a body that stands in the place of its call still names its own line and each line that called it. Three special builds of the compiler test the optimizer itself: one checks each of its conclusions while the program runs, one has hardly any registers, and one runs with memory full of junk, see [CONTRIBUTING.md](../CONTRIBUTING.md).

See [the memory guide](memory.md) for the cases in which a value moves on without a copy.

## Native execution

The first six arguments travel in RDI, RSI, RDX, RCX, R8 and R9, Floats in XMM0 to XMM7, and all others on the stack. A result comes back in RAX, a Float in XMM0, an Option or a Result in RAX and RDX without memory for it. A function gives back RBX, RBP and R12 to R15 as they were. For every other register the caller knows whether the called function changes it, so a value can stay there across the call. Functions that others call by their address take one value in RDI and answer in RAX. A function without calls has no frame. Functions with calls ask first whether there is room on the stack.

Arithmetic keeps the rounding and the order of the source. A sum, a difference or a product of Ints that needs more than 64 bits ends the program, as does a division by zero or an index outside of its range. Such a check goes only when the optimizer proves that it cannot fail.

The routines in `src/machine.s` stand directly in the functions that use them. Each takes its parameters from the stack in the simple code and from registers in the finished one. After a change run `python3 scripts/machine.py`, which needs the GNU assembler, writes `src/machine.duo` with the registers that each routine changes, and refuses a routine that changes one it must keep. `python3 scripts/machine.py --check` tells whether both files belong together. A build of Duoryn itself needs no assembler.

Each executable is an ELF file with a read-only executable segment and a non-executable stack. The system puts it at another random address in every run, and the code reaches its texts, tables and functions by their distance. The start of a program takes the memory for the words of the runtime at the fixed address 0x10000000 and notes there where the program stands. The emitted program includes only functions reachable from its entry point. The compiler embeds the runtime source and its relocatable machine code. The compiler embeds standard modules from `src/standard.duo`. Regenerate this file with `python3 scripts/embed_std.py` after editing `std/`. The verifier checks that the sources match. Native executables need no Duoryn installation.

`run` and `test` use a temporary anonymous executable file and replace the compiler process with the application. Environments that prohibit executable anonymous files can use `build` and launch the named program. `simulate` runs instrumented native code and writes payload statistics to standard error. It executes real I/O and uses the same parallel worker implementation as `run`.

## Programs for ARM64

`src/arm64.duo` makes a program for ARM64 out of the finished machine code for x86-64, instruction by instruction. So all the work of the optimizer counts for both, the finished runtime in the compiler serves for both, and there is only one generator to test. It walks through the code once, from the start of the program along all jumps and calls, and finds out what is code, what is data, and which flags somebody asks for later. Then it writes the new code. Each of the 16 registers and each vector register has a fixed partner. The stack of the program is in X20, because the real stack pointer of ARM64 only moves in steps of 16 bytes. That one belongs to the system, which writes there when a signal comes.

x86-64 shows the writes of a processor to all others in their order, and ARM64 does not. The functions of the runtime that work on memory of several processes, and those of a program that read or write shared numbers, therefore get a barrier behind each read and in front of each write. Everything else works on the memory of its own process and needs none.

Linux on ARM64 numbers its functions differently and leaves some old ones out. A small routine at the end of the program translates the number, and `src/core/arm64.duo` does what needs more than that, such as events of 16 bytes instead of 12. AES, GHASH and CRC-32C use the instructions of the processor if it has them.

An instruction that the translator does not know ends the build with E415. On GitHub a real ARM64 processor runs the tests for every change, and the compiler there has to make its own bytes again.

## The portable edition

Windows and macOS run the same compiler in WebAssembly, and so does the playground on the website. `portable/translate.ts` translates the finished machine code of a program, function by function. It follows all ways through a function from its start, finds out which registers go in and come out of each function, and turns the registers into local variables. Conditions are worked out from the operands where a jump asks for them, so no flags are kept. The addresses stay the same, moved into one linear memory. `portable/host.ts` answers the system calls for memory, texts on the terminal, the clock and random numbers. `portable/files.ts` answers those for files, with a small interface to the disk of the host, and `portable/shared.ts` keeps the pages of the shared memory. Only an instruction whose address can be one of the shared memory looks for its page, and the translator finds these on its own. The host names every other one as something that needs Linux.

`build --library` writes a part of its own behind the text of the file. This part is Duoryn source as well: a `main` that reads the name of a function and one line of JSON for each parameter, and answers with one line. The same program therefore runs on Linux and as WebAssembly. `portable/library.ts` keeps an instance alive between two calls and starts `main` again for each one, which takes microseconds instead of milliseconds. So variables, cells and open files are still there. After a failure nobody has released what the program had, so the instance ends. When the library keeps something, it says so at every later call, otherwise the next call gets a new instance.

The translator refuses any instruction that the compiler does not use. Both editions make the same executable from the same source, byte for byte. [Its page](../portable/README.md) tells how this is tested.

## Offline deployment and rollback

Run `./duoryn install ROOT [SLOT]` from a distribution containing the executable named `duoryn`. Pick a new directory for the first installation. Later installs require the marker written by the first install. Each slot contains the compiler and the standard library modules. The default slot is the release number. A fresh slot name is required on every install. Use only a trusted installation directory owned by you.

After writing the files the installer checks the compiler bytes and marks the slot complete. A relative `current` link selects the compiler. Updates atomically replace that link. Use `./duoryn rollback ROOT SLOT` to point back to a completed slot. Programs already running keep their existing image. This operation leaves application files and databases alone. If installation stops, inspect the incomplete slot before choosing a new name. A leftover `.duoryn-new` staging link blocks replacement until reviewed.

## Limits and deployment

- Target Linux on x86-64 or ARM64 with 4 KiB pages. The compiler uses fixed workspace regions with bounds checks, listed in [tables.duo](../src/tables.duo). They take memory only as far as a program fills them. The source of a program and all its modules can have 16 MiB. Further limits are 8,000,000 tokens, 100,000 functions, 5,000 versions of one generic function, 100,000 composite types, 1,700,000 record fields across a compilation, 64 MB of native output, 16 parameters and 1,024 simultaneous locals per function. On a system without overcommitted memory and in the portable edition the compiler has 128 MiB for everything. The source then can have 2 MB, with 525,000 tokens, 18,000 different names, 4,600 functions, 8,000 composite types, 24,000 record fields and 2.5 MB of native output.
- A buffer request can allocate at most 1 GiB. Range reads require seekable inputs. Regular reads support bounded streams. Compiled functions check stack headroom. Iterative aggregate cleanup avoids recursive destruction. The compiler and runtime are experimental and have no formal safety proof.
- The listener defaults to loopback. An explicit `listenOn` accepts a numeric IPv4 or IPv6 address, `"::"` for both kinds, or the path of a local socket. The server speaks HTTP/1.1 and HTTP/1.0 with connections that stay open, pipelining, streams and WebSocket. It accepts up to 16 KiB of headers and 1 MiB of fixed-length or chunked body. [Other limits](language.md#limits-of-a-server) are up to the program. Use origin-form requests. Trailers remain unsupported. The module `https` adds TLS 1.3 to a server. See [the server](#the-server).
- Each process handles one request at a time. Waiting clients occupy no worker, and while a handler waits or computes for long, another process stands in for it. Processes have separate heaps. Shared application state needs a store, shared counters or another service. The example uses four workers.
- Treat data and request bytes as untrusted input. Use recoverable operations for conversions, validate list indexes and cap file reads. The release assumes trusted program and runtime sources. It has no general sandbox for executing arbitrary user code.

### The server

`serveHttp(handler, workers[, seconds[, messageHandler]])` starts 1 to 65,536 worker processes. They share one descriptor table and up to 16 readiness queues, one for about four workers. When all workers of a queue are busy, free ones of the others take what waits there, so any free worker can continue with any connection. A connection waits in the queue while its client is slow. Its unfinished input or output then lies in an anonymous memory file. All of them together hold at most 64 MiB, or four times the limit for bodies or messages when that is more, or what `bufferLimit(bytes)` says. Above that the client with the most bytes loses its connection. A request that has not arrived completely gets a 503 first. Only bytes that have come in count, not the length that a request announces.

Every connection needs a descriptor, and a slow one a second for its memory file. When they run short, the connection that has been idle for the longest time is closed. If none has been idle for a second, the slowest client goes: the one that has been silent, or whose handshake or request has been coming in, for the longest time, with a 503 if it began a request, or the one that has not taken 64 KiB of its answer for the longest time, in the middle of it. Of many that came at the same moment the newest goes last. Connections take at most seven eighths of the descriptors, and together with their memory files a sixteenth stays free for the files of handlers. An upload has a second more for each 64 KiB that have come in. WebSockets take at most about three quarters of the descriptors, and `openSocket` gives false above that. One that `passOn` joins with another server takes two of them. While there is room, a client that takes a long answer slowly keeps its place as long as it takes 4 KiB in the time of `slowLimit`, 10 seconds without it. Set the limit high enough for the clients that you expect, with `LimitNOFILE` in systemd or `ulimit -n`.

A handler that begins to wait says so in its record and adds itself to a shared sum. If fewer than `workers` processes are left that can compute, it wakes the supervisor with SIGURG, which starts more from its own memory, where no request has ever been. The supervisor counts the records itself, at each such call and at every tick, so a process that dies between the two writes causes no lasting mistake. `waitLimit(requests)` limits the processes, 1,024 beside the workers by default. When the system starts no more, the server says so, goes on with those that it has and asks again after a second. What was too many during three seconds leaves by itself while it has no client. One waiting process takes about 135 KiB, of which 95 KiB are page tables, stack and records of the kernel.

A visitor that `joinConnection` has joined with another server waits in the same queue as all others, so it holds no process. Both connections have one owner. The worker that gets an event for one of them takes both, moves up to 2 MiB and asks the queue only for what has changed. If another worker has them at that moment, it leaves a mark, and the owner looks at the marks of both once more after it has given them back. What one side does not take waits in a memory file, 64 KiB at most, and meanwhile nothing is read from the other one. When a worker dies while it moves something, nobody knows how much has arrived, so both connections end.

With `addressLimit` the server counts the connections of each address in two rows of 65,536 counters at the end of the pool. An address has one place in each row, found with a random number of the process, and the smaller of both counts, so two addresses disturb each other only when they meet in both. A word for each descriptor says where it counts, so whoever closes it takes it out once, also for a worker that has died. Requests and wrong passwords of a client are not counted. A proxy does that, for example nginx with `limit_req`, and a program can count failed logins in its store.

A body from `fileBytes` or `staticFile` needs no space at all. The kernel sends it from the file with `sendfile`, 2 MiB in one turn, so one large download does not keep a worker from the others.

A connection does not end while the client still has to take a part of its last answer or its last message. A plain close would throw this part away as soon as the client sends another byte. So the server says that nothing more follows, throws away what still comes in and closes when the client has everything. One that has everything and goes on sending has the time of `slowLimit` from the answer on, because many clients read only after they have sent a whole body. While the server stops, a client has to take 4 KiB in 2.5 seconds, and at the end of `stopLimit` all connections end.

The server tells what it has done. Its own answers with 400, 408, 413, 431, 500, 503 and 504 are counted, and so are clients that were cut off because they took nothing, because too much waited or because they did not answer a ping. `serverState()` returns these numbers and `metricsText()` publishes them. When clients are cut off or refused for lack of space, a line on standard error names the reason and the limit, at most every five seconds.

A supervisor process runs no application code. It counts time in half-second ticks, ends overdue connections, answers 504 for a handler past its deadline and 500 for a worker that died, starts replacements and closes what they had open. A process can end at any step, also between two changes that belong together. It therefore writes down in the shared table what it is about to do, and the supervisor completes that step or finds out that nothing has happened. No total is guessed or corrected later. A handler has 30 seconds unless `seconds` says otherwise, from 1 through 86,400.

`runEvery` adds a process for each job. The supervisor starts it again after a failure and keeps the time of its next run, so a job that always fails runs once a second at most. A job has no deadline while the server runs, unless it sets one with `timeLimit`, a timer of the system that ends the process with SIGALRM.

A function that waits for a name sleeps on a number in the memory that all processes of the pool share. `wake` marks one that sleeps, raises its number and wakes it with a futex. When all are busy, it raises the numbers of all that wait for the name, and each of them runs once more. The number that a run has seen first decides whether its process may sleep, so a call in the last moment of a run is not lost. A process that takes over from a dead one keeps its names.

| Limit | Value |
| --- | --- |
| First byte and complete headers | 10 seconds or `slowLimit`, and 16 KiB or `headerLimit` |
| Complete request | 60 seconds or `uploadLimit`, and one more for each 64 KiB |
| Idle connection | 75 seconds, or `idleLimit` |
| Response or message of which the client takes less than 4 KiB | 10 seconds, or `slowLimit` |
| Client that has its last answer and still sends | 10 seconds, or `slowLimit` |
| Headers that the handler adds to an answer | 32 KiB |
| WebSocket message, incoming and outgoing | 1 MiB or `messageLimit`, and what `bufferLimit` allows |
| Waiting messages of a WebSocket client, above which nothing more is read from it | 1 MiB |
| WebSocket ping, and answer to it | after 30 seconds or `pingLimit`, within 10 seconds or `slowLimit`. A slow client first takes what was sent before the ping, at least 4 KiB in that time |
| Shutdown after SIGTERM or SIGINT | 10 seconds, or `stopLimit` |
| Side of a joined connection that takes less than 4 KiB of what waits for it | 30 seconds, or three times `slowLimit` |
| Connection joined with another server, after SIGTERM or SIGINT | 3 seconds without a byte |
| Open descriptors | the hard limit of the process, at most 65,536, or what `connectionLimit` needs |

The pool answers 413 to a body above 1 MiB, or above the number of bytes in `bodyLimit(bytes)`. After `bodyLimit(bytes, true)` the handler answers instead: it gets such a request without the body, `bodyTooLarge()` is true, and the connection ends after the answer.

For a body in parts (`bodyInParts`) the worker calls the handler behind the headers and leaves the rest in the socket, where the kernel holds back a client that is faster than the handler. No memory file is needed, so `bufferLimit` counts nothing. What a client has sent behind the body begins the next request.

With `useHttp2(processes)`, functions of `runEvery` that never end speak HTTP/2 (`std/http2.duo`, `std/hpack.duo`). The worker that takes in a client only finds out what it speaks: from the choice in the TLS handshake, or without TLS from its first three bytes, which stay in the socket. Then it hands the client over (`src/core/inside.duo`). The record in the table of connections becomes one like those to other servers, with the same keys, and its number goes through a pair of local sockets to the first translator that takes it. For each request the translator opens a connection inside of the server, one end for itself and the other one a client of the pool like any other, and writes the request there as HTTP/1.1. So requests over HTTP/2 meet the same queues, limits and time limits, and a worker that dies ends only its own request. These connections serve one request after the other. The table remembers for which visitor, and `requestAddress` and `requestSecure` look there. A translator sends a client only as much as the windows of HTTP/2 allow, and leaves the rest with the worker, where `sendPart` waits. In the other direction it opens the window again only when the worker has taken the bytes. When a client gives up a request, its place stays taken until the worker has noticed, so starting and giving up requests brings no more work than waiting for them.

A handler that calls `startStream(status, type)` sends its response in parts with `sendPart`. The returned response supplies the last part. `clientGone()` tells a long handler that nobody waits any more. `sendPart` waits until the client has taken enough of the parts before, so a slow reader of a stream counts as waiting. The kernel takes the first 2 to 4 MB of a stream without a wait. When as many processes run as `waitLimit` allows, requests wait for a worker and more than half of the processes wait for readers of streams, the slowest reader goes, if it has not taken 64 KiB within two seconds: `sendPart` returns false. Set `waitLimit` to the number of streams that shall be open at once. `openSocket(request, tag)` turns a request into a WebSocket. Its messages go to `messageHandler`, and any worker can send to it.

`sendSocket` never waits for a slow client. What the kernel does not take at once goes into an outbox, a memory file of this client, and the queue reports when there is room again. Whichever worker is free then sends the next part. Messages of several senders keep whole and in the order in which they were sent. Only a function that answers a message waits, and only for the client of this message, once it has sent it more than 1 MiB. `socketBacklog(id)` tells how much waits, so a program can leave out what is out of date. A close message goes out behind all that waits. When a worker dies in the middle of a message, the client gets the code 1011.

Outgoing connections use the same table. A kept connection waits under its name, and the next handler in any worker can borrow it. The limit counts all workers together, and a handler that finds every connection in use sleeps until one comes back. The supervisor closes what a dead worker held and what nobody has borrowed for a minute.

`fetchAll` serves all its requests from one process. Each is a small state that a step brings forward without waiting: ask the name server, open the connection, greet, send, receive. One `poll` then waits for all of them. With HTTP/2 one such state carries many requests (`std/http2line.duo`), and the numbers beside a kept connection say where the next user goes on. Neither side keeps a table of headers, so nothing else has to be remembered. `fetch` takes the same steps for one request. A sealed record that the network takes only in part stays in memory until the rest of it can leave.

gRPC is a layer above both (`std/grpc.duo`, `std/protobuf.duo`): a request in parts from `std/client.duo` (`openFetch`), and on the server a body in parts with trailers behind the answer. `duoryn proto` (`src/proto.duo`) is a reader for `.proto` files of its own that writes ordinary source text, which then goes through the formatter. The compiler knows nothing about messages.

The module `tls` performs the handshake and checks certificates. The runtime then encrypts and decrypts the records, and `sendData` and `receiveData` keep working with plain data. Suite, keys and record numbers lie in shared memory beside the table, so a kept connection can move to another worker. A sender stores the next record number before the bytes leave, and nobody continues a connection whose worker died. No number is therefore used twice with one key. The client replaces its key after four million records and follows when the server changes its own. The kernel could take over this work, but its module `tls` is often missing and an unprivileged program cannot load it.

### TLS for clients of the server

Safe code in the module `https` answers a greeting: it reads the message, agrees on the keys, chooses the certificate and signs. The runtime calls it like a handler, with the same limit of time, and does the rest: records, their limits, the last message of the client, and the change of keys. The handshake is phase 8 of a connection, before the first request. A worker does one step of it and is free again.

Suite, record numbers and keys of a connection lie in the shared table, so any worker goes on with any connection. Whatever waits for a slow client in a memory file is encrypted already. A record number is stored before its bytes leave, and a worker that dies in the middle of a record ends the connection, so no number is used twice and no client reads half a record as a whole one. The start of a record that has not arrived completely lies in a memory file of its own and counts as waiting bytes. Only whole records leave the socket. What is left of an opened record, such as the next request behind an upload, is used in the same step or dropped with its connection.

Files go through the worker, which encrypts 64 KiB at a time. The kernel could do this with its module `tls`, but that is often missing, an unprivileged program cannot load it, and in our measurements it was hardly faster.

| Limit | Value |
| --- | --- |
| Whole handshake | 10 seconds |
| Greeting of a client | 16 KiB, 64 extensions, 16 key shares |
| Records of a handshake, and records without data in a row | 64 |
| Unfinished handshakes | a quarter of the places for connections, then the oldest ends |
| Certificates of one chain | 32 KiB |
| Records with one key | 4,194,304, then the server changes its own |

The keys of a connection are wiped when it ends. When a worker dies, the supervisor does it. The secrets that the module hands over are wiped as well. The private keys of the certificates stay in the memory of the supervisor and all workers. Results in between, such as the temporary key for one handshake, stay in freed memory of the worker until something else takes their place. Whoever can read the memory of a worker can read what its clients send anyway.

The machine code for digests, ciphers and big numbers comes from `scripts/ciphers.s`. `python3 scripts/ciphers.py` assembles it into `src/ciphers.duo`, and `--check` compares both. A program looks for the instructions for AES, carry-less products, SHA and wide products when it first needs them. Without them it takes a slower way, and ChaCha20-Poly1305 instead of AES. Operations on secret keys run the same instructions on the same addresses for every value. Used secrets are not wiped from the heap of a worker, apart from the record keys.

The processes of a pool share one descriptor table, so the end of a worker closes nothing by itself. A word in the shared memory says for each number to which worker the file belongs, and the supervisor closes all files of a worker that has ended. A worker killed in the middle of opening, passing on or closing a file, or a pipe to a program that it has started, leaves one that belongs to nobody. The supervisor looks three times, and in between it waits until every process has finished what it was doing. A file without an owner whose word is still the same is closed. The supervisor also deletes the unfinished file of a worker that ends within `writeFile`.

### Jobs in a store

The module `jobs` keeps each job as one entry with its JSON text. The key says all that is needed to find the next one:

| Key | Entry |
| --- | --- |
| `jobs/due/"mail"/TIME/ID` | A waiting job, under the time from which it may run |
| `jobs/due/"mail"/TIME/ID/ATTEMPT` | A running job, under the end of its lease |
| `jobs/key/"mail"/KEY` | The id of the waiting or running job with this key |
| `jobs/failed/"mail"/9999999999999 - TIME/ID` | A dead letter |
| `jobs/slot/"mail"/["CRON","ZONE","KEY"]` | The last time of a schedule that has become a job |

A time has 13 digits of milliseconds, so the first key of the list is the next job, and the entry of a job whose process has died becomes due by itself. Every step replaces one entry by another with `dbChange`, under the condition that nobody has changed it since it was read. Of several processes one succeeds, and the others look again. A lease ends five seconds after the time limit of the process that holds it, so two attempts never run side by side on one machine. The entry also holds this end on the clock that nobody can set. When somebody sets the clock of the computer forward, the process that finds the entry moves it to the rest of its lease instead of starting the job again.

`scheduleJob` looks for the last time of the schedule after the stored one. It writes this time and the new job in one commit, under the condition that the stored time has not changed and that no other job has the key, so one of several processes adds the job. While an earlier job of the schedule holds the key, the stored time stays, and the next call after its end finds what has come up meanwhile.

### Jobs in PostgreSQL

The module `pgjobs` keeps a job in one row. One statement takes the next one: it looks for the first row of the queue that is due, locks it with `for update skip locked`, so that several processes pass each other without waiting, and writes the end of the lease and the number of the attempt. Every report names the job and its attempt in its condition, so it changes nothing after somebody else has taken over. The index over name, state and time leads to the next job however many wait. All times are those of the database. A process counts its own time limit from the moment before it sends the statement, so it always ends before its lease. The last time of a schedule is a row with the state `slot`, and one statement moves it on and inserts the job.

## Stores

`dbPut`, `dbGet` and the other operations of a [store](reference.md#the-store) keep texts by their keys in one file. Each process keeps an index of the file in memory, so finding a key takes well under a microsecond, whatever the size.

### The file

| Place | Content |
| --- | --- |
| 0 and 4096 | Two commit pages, each with the tag `DUORYNDB`, a commit number, the size of the committed data, a random name of the store and a checksum |
| From 8192 | The tag again, then one entry after the other: the lengths of the key and the value, a word that repeats both lengths, the key, the value and a checksum of everything in front of it |

A write takes an exclusive lock on the file, appends its entries, syncs the file, writes the next commit number and the new size into the older of the two pages and syncs again. Only then does the operation return. Whatever stands behind the committed size counts for nothing, so a process that dies in the middle of a write leaves the old state. `dbBatch` and `dbChange` append all their entries before the one commit, so either all of them count or none. A deletion is an entry as well.

Readers take a shared lock. They need both pages to be whole and to have consecutive numbers. Everybody who waits for the lock stands in a queue, so readers cannot keep a writer waiting. A process gives up after ten seconds in which nobody has changed the store, or after 30 seconds in all.

When the disk cannot read a part of the store, the operation is an error and writes nothing. A sync that fails can leave either state on the disk. The error says so. Read the key again before you repeat a change that must not happen twice.

### Cleaning

An overwritten value stays in the file until the store is cleaned. A write cleans it first when old values take more space than current ones and the file has reached 1 MiB, or when it would not fit into the 256 MiB of a file otherwise. It copies the current entries unchanged to `.duoryn-tidy-NAME` in the same folder, syncs the copy and renames it over the store. An interruption at any point leaves either the old or the new file, both complete.

- Everybody else waits meanwhile. The cleaning process syncs every 8 MiB and renews the change time of the store, so the others see that work goes on. With 180 MiB of current data it took between one and two seconds in memory and about nine seconds on a disk limited to 30 MB/s.
- The old file stays, and writes go on, when the store has a second hard link, is a mount point, or when the folder accepts no new file. The same holds when the file would change its owner. Extended attributes and access lists are not copied.
- Current data may take 240 MiB. The rest of the file serves changes and deletions, so a full store can still be worked with and emptied.

### Checking, copying and saving

| Command | Effect |
| --- | --- |
| `duoryn db verify STORE` | Reads every committed entry with its checksum |
| `duoryn db backup STORE NEW_FILE` | Writes the current data into a new store. The program can go on meanwhile. `dbBackup(path)` does the same inside a program. |
| `duoryn db recover STORE NEW_FILE` | Saves what is left of a damaged store in a new one and lists what is missing. `dbRecover(path)` does the same inside a program. |

A program checks the entries that it reads. Only `verify` and `backup` look at all of them, so a damaged entry that nobody reads can stay unnoticed. After an error `the store is damaged` stop the program, keep the damaged file and use the newest backup. `recover` serves for the changes since then: it leaves out what has a wrong checksum. A key there may have an older value than before, and a deleted one may be back. Changes that belong together may be saved only in part.

Use stores on a local file system, and never change the file by other means while a program uses it. The tests interrupt writes, cleaning and system calls at every point. They also cut the power of virtual disks with ext4, XFS and Btrfs after any block, and let disks refuse to write or to read, see [the testers](server-trials.md#tests-under-load). A disk that says that data are safe while they are not can still lose confirmed changes.
