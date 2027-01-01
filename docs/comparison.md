# Duoryn, C, C++, Rust and Zig

This page helps you decide whether Duoryn is worth your time. It compares the same small programs in five languages that compile to machine code and need no garbage collector, and says where another language is the better choice.

| Language | Strengths | Often used for |
| --- | --- | --- |
| C | A small language, tiny programs and a compiler for every processor | Operating systems, firmware, drivers, databases |
| C++ | The control of C with classes, templates and a library for nearly everything | Game engines, browsers, trading, graphics |
| Rust | Memory safety that the compiler proves | Parts of operating systems, web infrastructure, command line tools |
| Zig | A modern C without hidden steps, with code that runs while compiling | Embedded systems, building C and C++ for other systems, games |
| Duoryn | Memory safety without lifetimes in the source, visible permissions and builds in 0.02 seconds | Servers, tools and jobs on Linux |

**Duoryn is for programs that should be safe, fast, small and easy to check. Today that means servers, tools and jobs on Linux.** A JSON service written in it answers more requests than one in C++ or Rust and about as many as one in Zig, needs 4.9 MiB of memory for 1,000 waiting clients and is built again in 0.02 seconds. None of fifteen typical mistakes goes on as if nothing was wrong. In Zig four of them do, in Rust seven, in C++ twelve and in C thirteen.

**For now, choose another language** for native programs on macOS, for servers on Windows, for direct access to hardware, for programs that need many libraries of others, and where years of proven operation count.

| What matters most | Choose |
| --- | --- |
| Any processor, direct access to hardware, vector instructions | C, C++, Rust or Zig |
| A large program with many threads, for many years | Rust |
| Existing C or C++ code, or a library for everything | C++ |
| Servers that answer quickly and need little memory, many of them on one machine | Duoryn |
| Programs that an AI assistant writes and a person has to check | Duoryn |

All numbers were measured on 31 December 2026 in a virtual machine with 16 processors of an AMD EPYC 7763: Duoryn 0.21.0, GCC 15.2 for C and C++, Rust 1.93.1 and Zig 0.17.1. The programs, the script and the raw results are in the [benchmark repository](https://github.com/duoryn/benchmarks).

## What happens to a mistake

Each program contains one mistake that people and assistants make. The C and C++ programs were built with all usual warnings and the Rust programs as a release. The Zig programs were built with `ReleaseSafe`, which keeps Zig's checks. `ReleaseFast` leaves them out.

| Mistake | Duoryn | C | C++ | Rust | Zig |
| --- | --- | --- | --- | --- | --- |
| A position outside of a list | stops | **goes on** | **goes on** | stops | stops |
| A sum too large for 64 bits | stops | **goes on** | **goes on** | **goes on** | stops |
| 300 stored in a byte | stops | **goes on** | **goes on** | **goes on** | stops |
| Memory used after it was given back | cannot happen | **goes on** | **goes on** | not built | **goes on** |
| The name of a user that does not exist | not built | crash | **goes on** | not built | not built |
| A new state that one place forgets | not built | **goes on**, warning | **goes on**, warning | not built | not built |
| A new field that one place forgets | not built | **goes on** | **goes on**, warning | not built | not built |
| A failed operation that nobody looks at | not built | **goes on** | stops | **goes on**, warning | not built |
| A change to a copy that also changes the original | cannot happen | **goes on** | does not happen | not built | **goes on** |
| Two threads that change one number | cannot happen | **goes on** | **goes on** | not built | **goes on** |
| A helper that quietly reads a file | not built | **goes on** | **goes on** | **goes on** | **goes on** |
| A function that calls itself forever | not built | crash, warning | crash, warning | stops, warning | stops |
| A second variable that hides the first | not built | **goes on** | **goes on** | **goes on** | not built |
| A comparison in place of an assignment | not built | **goes on**, warning | **goes on**, warning | **goes on**, warning | not built |
| A result that is calculated and never used | not built | **goes on**, warning | **goes on**, warning | **goes on**, warning | not built |

*Not built* means that the compiler refuses the program. *Stops* means that the program ends with a message before it uses a wrong value. Duoryn always names the file and the line, and in a server only the request ends. *Crash* means that the program ends without a word. *Goes on* means that it continues as if nothing was wrong.

The function in the test calls itself on every path, which the Duoryn compiler sees. One that calls itself too often for another reason stops with a message. The copy in the test is a list that can grow. C++ copies its elements, while C and Zig copy only the pointer to them.

We chose the list, so it favors what Duoryn was made for. Rust can also stop at an overflow with a build option. Zig passes the access to files and network on as a parameter, which makes a hidden access unusual, but nothing enforces it. Sanitizers, linters and hardened libraries find more in all of them. In Duoryn these checks are always on. A wrong formula, an endless loop or a list that grows forever go unnoticed in all five.

## How the five work inside

| | Duoryn | C | C++ | Rust | Zig |
| --- | --- | --- | --- | --- | --- |
| Memory | The compiler releases a value after its last use and counts owners where it cannot know that | By hand, with `malloc` and `free` | An object releases what it owns at the end of its block. References can stay longer | One owner for each value, and lifetimes in the source prove that nothing outlives it | By hand through an allocator, often with `defer` |
| Values | Every variable holds its own value. Copies share their memory until one of them changes | Pointers to anything | Copies, and references or pointers to anything | Moved or borrowed, with one writer or many readers | Copies, and slices or pointers to anything |
| Several requests at once | Processes behind one port. They share a store, counters and a part of the memory for numbers and bytes | Threads or processes, as the program does it | Threads that share all memory | Tasks on threads, and the compiler checks what they share | Threads that share all memory |
| A mistake in a request | Ends this request with the status 500 and a line in the log. A new process takes over | Can end the server, or damage it without a sign | An exception ends the request. A bad pointer can end the server, or damage it without a sign | A panic ends the task | A check that fails ends the server with a message |
| An expected failure | A `Result`, which does not compile when nothing looks at it | A return code | An exception or a return code | A `Result`, with a warning when nothing looks at it | An error, which does not compile when nothing looks at it |
| What a function may do | Stands in its declaration, such as `uses files`, and is checked through all calls | Not visible | Not visible | Not visible | Often visible, because the parameter `io` gives access to files and network |
| Machine code | A generator of its own with an optimizer over whole functions | GCC or LLVM with decades of optimizations | GCC or LLVM with decades of optimizations | LLVM | LLVM for releases, a generator of its own for tests |
| What you install | One file of 4.3 MB | A compiler, a linker, headers and libraries | A compiler, a linker, headers and libraries | rustc, Cargo, LLVM and a linker, more than 200 MB | One folder of about 410 MB, which also builds for other systems |
| The finished program | One file that calls the kernel directly | One file and usually the C library of the system | One file and the shared libraries it uses | One file and usually the C library of the system | One file that calls the kernel directly, or uses the C library if one of its libraries asks for it |

Each of these choices has a price:

- **Memory without a collector and without lifetimes.** The memory of a service stays small and nothing pauses it. In return a record with a text, a list or another record in it is an object of its own in a list, and the program counts owners when such objects move. Records with nothing but numbers, `Bool` values and enums without values stand in the list itself, and so do enums with such values.
- **Processes in place of threads.** No request can damage the memory of another one, and usual programs need no locks. In return a cache in variables exists once for each worker, and whatever requests share goes through the store, a counter, shared memory or a database.
- **A generator of its own.** One small file builds a program in 0.02 seconds, on a machine without any other tool. In return it uses no vector instructions for loops of your own, and there is native code for Linux only, on x86-64 and ARM64.

## What comes with the toolchain

*Library* means that you choose, load and update a library of somebody else.

| | Duoryn | C and C++ | Rust | Zig |
| --- | --- | --- | --- | --- |
| HTTP server | yes | library | library | yes |
| WebSocket | yes | library | library | in the server |
| WebSocket client | yes | library | library | library |
| HTTP client | yes, with TLS 1.2 and 1.3 | library | library | yes, with TLS 1.2 and 1.3 |
| TLS for incoming connections | yes, TLS 1.3 | library | library | library |
| HTTP/2 and gRPC, server and client | yes | library | library | library |
| JSON to and from records | yes | library | library | yes |
| PostgreSQL, MySQL, Redis, Kafka, MQTT, mail and S3 stores | yes | library | library | library |
| Signatures and keys against quantum computers | ML-KEM and ML-DSA | library | library | ML-KEM and ML-DSA |
| A store in one file | yes | library | library | library |
| Background jobs and schedules | yes | library | library | library |
| Metrics for Prometheus | yes | library | library | library |
| Regular expressions in linear time | yes | library | library | library |
| Formatter and tests | yes | separate programs | yes | yes |
| Language server | in the same file | a separate program | a separate program | a separate program |
| Debugger with variables | `gdb` | yes | yes | yes |
| Native programs for Linux on ARM64 | yes, from any system | yes | yes | yes, from any system |
| Native programs for macOS and Windows | for Windows from Linux, without servers | yes | yes | yes, from any system |
| Libraries of others | hardly any | the largest collection | a large collection | a small collection, and all of C |

## Speed of small programs

Median of nine runs on one processor, in milliseconds. *Checked* means that the program also stops at an overflow, as Duoryn always does. Zig's checked programs also stop at a wrong position, which Duoryn and Rust always do. They use an allocator that looks for mistakes, which costs time in `trees`.

| Program | Duoryn | C, `-O2` | C++, `-O2` | Rust | Zig | Rust, checked | Zig, checked |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fib`, calls | 84 | 74 | 75 | 110 | 131 | 220 | 219 |
| `sieve`, bytes | 65 | 67 | 69 | 85 | 69 | 79 | 76 |
| `collatz`, whole numbers | 221 | 168 | 178 | 143 | 146 | 221 | 223 |
| `mandel`, decimals | 48 | 47 | 48 | 48 | 47 | 48 | 48 |
| `trees`, many small objects | 37 | 83 | 95 | 98 | 51 | 98 | 249 |
| `nbody`, decimals in records | 155 | 156 | 154 | 105 | 98 | 104 | 99 |
| `spectral`, decimals in lists | 245 | 247 | 248 | 248 | 246 | 254 | 254 |
| `fannkuch`, whole numbers in lists | 225 | 223 | 223 | 248 | 276 | 242 | 389 |

Over all eight (geometric mean) Duoryn takes 0.95 times as long as C, 0.92 times as long as C++, 0.91 times as long as Rust and 0.98 times as long as Zig. Compared with the checked programs, which find as many mistakes, it takes 0.79 times as long as Rust and 0.67 times as long as Zig. It is quick where a program builds many small objects. It is slower where a program changes decimals in records, 1.5 times as long as Rust in `nbody`, and in `collatz`, where each sum is checked.

## Everyday work

What programs do all the time, written the same way in Duoryn and Rust. Median in milliseconds on one processor, sorted by the last column.

| Work | Duoryn | Rust | Duoryn / Rust |
| --- | ---: | ---: | ---: |
| Sorting 100,000 texts | 9.4 | 24.4 | 0.39 |
| A function that calls itself | 1.6 | 3.5 | 0.45 |
| Trees of enum values | 10.2 | 22.0 | 0.46 |
| Going through a map in its order | 13.2 | 26.3 | 0.50 |
| Sorting 100,000 records by a number | 9.4 | 13.5 | 0.70 |
| A grid with its neighbours | 13.8 | 18.5 | 0.75 |
| Sums for each name | 14.5 | 17.6 | 0.83 |
| A text of 900,000 parts | 6.1 | 7.2 | 0.85 |
| Searching in a long text | 6.0 | 6.7 | 0.89 |
| Decimal numbers to text and back | 12.3 | 13.8 | 0.89 |
| Small records that functions return | 7.1 | 7.9 | 0.90 |
| Counting numbers in a map | 11.7 | 13.0 | 0.90 |
| Taking a formula apart and working it out | 3.8 | 4.1 | 0.92 |
| Counting words in a map | 14.4 | 15.4 | 0.93 |
| Insert and remove in the middle of a list | 1.1 | 1.1 | 1.00 |
| Characters of a text with accents | 4.8 | 4.8 | 1.00 |
| Replacing in a long text | 8.4 | 8.1 | 1.04 |
| Finding a text in a list | 3.4 | 3.2 | 1.06 |
| Writing a file and reading its lines | 15.0 | 13.5 | 1.11 |
| Shortest way with a heap of records | 2.7 | 2.4 | 1.12 |
| A list of two million numbers | 3.2 | 2.8 | 1.14 |
| Product of two matrices, lists in a list | 5.9 | 5.0 | 1.17 |
| Upper and lower case | 6.6 | 5.5 | 1.21 |
| Filter, map and sum | 12.2 | 9.4 | 1.30 |
| A million single bytes | 7.9 | 6.0 | 1.32 |
| A list of records, changed in place | 1.1 | 0.8 | 1.39 |
| A function that returns an Option | 8.4 | 5.9 | 1.43 |
| Lines and columns of a table | 12.9 | 8.8 | 1.47 |

Over all of them (geometric mean) Duoryn takes 0.92 times as long as Rust. It is quicker at sorting, trees, maps in their order and calls. It is slower where a text is split into many small ones, as in a table with lines and columns, where a function returns an `Option`, and at single bytes and records of a list that are changed in place.

The same for a list of records with texts in them, such as the people of an address book:

| A list of 100,000 records with texts | Duoryn | Rust | Duoryn / Rust |
| --- | ---: | ---: | ---: |
| A list of those that fit | 0.2 | 1.7 | 0.14 |
| A list of the names | 0.3 | 2.0 | 0.16 |
| A list sorted by a number | 1.9 | 9.2 | 0.21 |
| Changing a text in all | 0.6 | 1.4 | 0.41 |
| A copy with one field changed in all | 3.4 | 4.4 | 0.78 |
| Building the list | 6.1 | 6.8 | 0.90 |
| Going through all, with a comparison of texts | 0.3 | 0.3 | 0.95 |
| Changing a number in all | 0.3 | 0.2 | 1.30 |
| 200,000 at random places | 1.5 | 0.8 | 1.75 |

Here Duoryn takes 0.52 times as long as Rust (geometric mean). A list of those that fit or of the names shares the texts with the first list, where the Rust program copies them. One that only refers to them would not need these copies, and the compiler would ask for lifetimes instead. Duoryn is slower at random places of the list and where a number changes in all records.

## Work of a typical service

Median in milliseconds on one processor. C++ uses glaze, OpenSSL and zlib, Rust serde_json, sha2 and flate2, Zig its standard library.

| Work | Duoryn | C++ | Rust | Zig |
| --- | ---: | ---: | ---: | ---: |
| Write 10,000 records as JSON | 0.9 | 1.2 | 1.1 | 2.3 |
| Read 10,000 records from JSON | 2.8 | 2.2 | 2.8 | 5.6 |
| Count 200,000 words in a map | 6.7 | 7.8 | 6.5 | 4.6 |
| Sort 200,000 numbers | 2.8 | 12.7 | 3.2 | 13.3 |
| Sort 10,000 records by name | 0.5 | 3.0 | 1.6 | 7.9 |
| SHA-256 of 1 MiB | 0.7 | 0.7 | 0.7 | 4.4 |
| Compress 0.9 MiB of JSON with gzip | 11.7 | 10.3 | 15.3 | 11.9 |

The compressed results have 111,908 bytes in Duoryn, 121,751 in C++, 120,068 in Rust and 125,427 in Zig. Duoryn is the quickest at sorting and at writing JSON. To count words it takes 1.5 times as long as Zig, and to compress 1.1 times as long as C++, with the smallest result of all. Zig's SHA-256 is slow here because all programs have to run on every x86-64 processor. Its library uses the instructions for SHA-256 only when a program is built for a processor that has them.

## The same small web service

`GET /search?q=hello` answers with a JSON object of four fields. The server has four processors, the load generator eight others. 64 clients ask again as soon as they have their answer. Latency is in microseconds.

| Server | Requests/s, connections stay open | p50 / p99 / p99.9 | Requests/s, new connection each time | p50 / p99 / p99.9 |
| --- | ---: | ---: | ---: | ---: |
| Duoryn | 225,791 | 284 / 309 / 386 | 84,546 | 729 / 881 / 958 |
| C++, Drogon | 210,673 | 290 / 776 / 822 | 45,664 | 610 / 4,746 / 5,015 |
| Rust, axum | 186,593 | 342 / 590 / 677 | 57,549 | 978 / 2,462 / 3,994 |
| Zig, httpz | 220,688 | 289 / 591 / 844 | 43,111 | 1,368 / 3,461 / 4,950 |
| C, nginx | 238,194 | 277 / 361 / 422 | 85,028 | 616 / 1,883 / 2,268 |

Each server has four workers and otherwise the defaults of its library. Only httpz gets four threads for the handlers, because it was slower with its default of 32. nginx sends the answer from its configuration, so it shows what HTTP alone costs in C. A worker of Duoryn has its own memory and waits for no other worker, which keeps the slowest answers close to the usual ones: 999 of 1,000 arrive within 0.39 ms.

Memory counts the data of the processes and what the kernel holds for them, without cached files.

| Server | Start in ms | MiB after 15,000 requests | MiB with 1,000 waiting clients | Processor time in 6 idle seconds |
| --- | ---: | ---: | ---: | ---: |
| Duoryn | 2 | 0.7 | 4.9 | 0 ms |
| C++, Drogon | 15 | 1.8 | 13.5 | 3 ms |
| Rust, axum | 4 | 0.5 | 17.9 | 0 ms |
| Zig, httpz | 6 | 8.3 | 21.4 | 0 ms |
| C, nginx | 14 | 9.4 | 13.7 | 0 ms |

## From a change to a finished program

One text in the service changes, then it is checked or built again.

| | Duoryn | C++ | Rust | Zig |
| --- | ---: | ---: | ---: | ---: |
| Errors only | 0.02 s | 5.5 s | 0.19 s | 0.67 s |
| Program for tests | 0.02 s | 6.4 s | 1.4 s | 0.85 s |
| Finished program | 0.02 s | 7.1 s | 1.8 s | 20.2 s |
| Size of the program | 0.21 MB | 0.15 MB | 0.87 MB | 0.58 MB |

Duoryn has one kind of build, so its finished program is also the one for tests. The Rust service of this page uses link-time optimization across all crates, which takes 21.9 s. C++ spends most of the time on the templates of its libraries. The sizes leave out debug information. The C++ program also loads 25 MB of shared libraries.

## What Duoryn does not have

- **Other systems.** Native programs run on Linux, on x86-64 and ARM64. Elsewhere the [portable edition](../portable/README.md) runs console programs and libraries for JavaScript.
- **Libraries of others.** The standard library has an HTTP server and client, HTTP/2 and gRPC, TLS 1.3 in both directions and TLS 1.2 for clients, PostgreSQL, MySQL, Redis, Kafka, MQTT, mail, object stores, JSON, CSV, background jobs, schedules, metrics, compression and cryptography. You would write everything else yourself or reach it over the network.
- **Threads with shared memory.** A server runs several processes. Data that requests share belongs in a store, a database or the shared memory, which only holds numbers and bytes.
- **Direct access to hardware and C libraries.** Duoryn has no pointers and no way to call C, so it cannot replace C, C++, Rust or Zig in firmware, drivers or games.
- **A review from outside and years of operation.** Do not use it for payments or personal data before that. The [production review](production-readiness.md) lists what is open.

## Duoryn as the target of another compiler

A compiler for another language can write Duoryn source. These properties help:

- One file builds everything, offline and in milliseconds. The same source always gives the same bytes.
- `duoryn check program.duo --all --json` gives every error with a code, the file, the line and the column.
- The result is one file of 0.1 to 0.3 MB without dependencies.
- Permissions and memory limits hold for generated code as well.

These differences need care. Refuse what does not fit while translating, and name the place in the original source. A silent difference is worse than a missing feature.

- Values are copied. Two names never share an object that changes.
- `Int` has 64 bits and stops at an overflow. For a language with one kind of number use `Float`.
- `Text` is UTF-8 and `len` counts bytes. `chars()` gives characters.
- There are no exceptions. An expected failure is a `Result`, and any other failure ends the request or the program.
- A variable that nothing reads does not compile. Start generated names with an underscore, then the compiler does not mind.

## Repeat the measurements

You need Linux, GCC with the C++ libraries, Rust with Cargo, and Zig 0.17. nginx is optional. The [description of the programs](https://github.com/duoryn/benchmarks#readme) says what to install.

```sh
git clone https://github.com/duoryn/benchmarks.git
cd benchmarks
DUORYN=/path/to/duoryn python3 -B run.py mistakes speed areas people work build server memory
```
