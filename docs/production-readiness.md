# Production readiness of 0.6.0

Checked on 25 December 2026 with the compiler of the release, SHA-256 `36711312b7532f4a3791cf9cb1c3ed8254e3694524ffe9c2638dd9461ce22dcc`, on Linux x86-64 with 4 KiB pages.

## Decision

**Duoryn 0.6.0 is ready for real trials with internal services and tools. It is not ready for payments, personal data or programs of strangers.** All faults that we know of are fixed, and the tests below find no new ones. What is missing is a review by somebody outside of the project and experience from real operation. Tests cannot replace either.

| Use | With 0.6.0 |
| --- | --- |
| Command-line tools and jobs on Linux x86-64 | Yes |
| Internal services behind a proxy, with a backup of their data | Yes, as a trial that somebody watches |
| The target of another compiler, or programs that an assistant writes and a person checks | Yes, for the same kinds of programs |
| Payments, personal data, or a server that is open to the internet without a proxy | Not yet |
| Programs of people that you do not trust | No. The compiler checks permissions, but they are no sandbox. |
| Native programs for ARM64, macOS or Windows | No. The portable edition runs console programs there. |

## What has been tested

| Question | How it was tested | What it does not show |
| --- | --- | --- |
| Does the compiler reproduce itself? | Three builds in a row give the same bytes as the file in the repository. The released compiler of an older version makes the same bytes from the sources. GitHub repeats this for every change. | Whether the older compiler [can be trusted](releases.md#check-the-compiler) |
| Does it translate correctly? | 225 application tests, and twenty-one random testers that compare programs, numbers, texts and stores with models in Python. In the last run 14,756 random programs, 52,920 JSON texts, 45,512 patterns and 1.2 million numbers gave no wrong result. Three changed compilers repeat all of it: one checks each conclusion of the optimizer while the program runs, one has hardly any registers, and one runs on memory full of junk. | Programs unlike those that the testers write |
| Does it refuse what it should? | Fifteen typical mistakes, see [the comparison](comparison.md#what-happens-to-a-mistake). Testers damage real programs at random and compare all commands and the language server with each other. | Wrong formulas, endless loops and lists that grow forever |
| Does a server keep answering? | Two servers with the compiler of this release run under load, one of them with workers that are killed all the time. In the first 7 hours they answered 74.5 million requests and lost 158,434 workers without a problem. This test goes on until it has run for 24 hours, and a fault that it finds is repaired in the next version. In 0.5.1 it found one after 5.5 hours, which this release repairs. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows how far it has come. Every answer is checked. Requests are split, damaged, slow or broken off, and workers are killed at random. | A public network, and services with real users |
| Does a store keep what it has confirmed? | 1,037,625 confirmed writes in a server of which 158,434 workers were killed, none lost. The cleaning of a store was interrupted or failed at each of 62 system calls, 171 times in all. 7,886 random stores were compared with a model after each of 377,781 steps. | A power failure, and disks that report errors |
| Do jobs run, and run again after a crash? | Processes, whole servers and PostgreSQL were killed at random. A log proves that no job was lost, came back after its end or ran twice at the same time. | Several machines with clocks that differ |
| Is the connection to other servers safe? | Published vectors for every cipher and curve, random inputs compared with Python and OpenSSL, 4,950 altered handshakes and 348,000 altered chains of certificates in the last run, and trials with OpenSSL, nginx and PostgreSQL 18. | Nobody outside of the project has reviewed the TLS client and its machine code. |
| Is it fast enough? | [The comparison](comparison.md) with C, C++, Rust and Zig on one machine | Other processors, and your program |
| Does the portable edition work? | GitHub runs it on Linux, macOS and Windows, each on x86-64 and ARM64. | Anything but console programs |

The testers are in the folder `tests/` of the repository and run for every change on GitHub, and each night with new random numbers. [Tests under load](server-trials.md#tests-under-load) says how to run them.

## Before you run a service

1. Put a proxy such as nginx in front, for TLS and for limits on clients. [Services on Linux](server-trials.md) has files for nginx, systemd and a container.
2. Give the service a user of its own, a folder of its own, and limits for memory and processes.
3. Copy its store regularly with `duoryn db backup`, and check the copy with `duoryn db verify`. Keep a copy on another machine.
4. Answer a health check, publish `metricsText()` on a path that only the collector can reach, and write a log line for each request.
5. Keep the compiler that built the program, and its SHA-256, together with the program.
6. Handlers must tolerate a repeated request. A worker can die after its work and before its answer.
7. Give each request to a database or to another service a shorter time limit than the handler has. The handler can then still answer, and the database is told to stop.
8. Watch `http_pool_answers_total{status}` and `http_clients_cut_total{reason}` in `metricsText()`. They count what the server itself has refused and which clients it has cut off. The reasons are on standard error.
9. Run `duoryn test` and `duoryn lint` before each delivery.

## Limits

- Native programs need Linux on x86-64 with 4 KiB pages. They are loaded at fixed addresses.
- A worker handles one request at a time in a process of its own. Workers share a store, counters and connections, but no memory.
- Incoming TLS, TLS 1.2, client certificates and the check for revoked certificates need a gateway.
- An answer of PostgreSQL holds at most 64 MiB, one of `fetch` 8 MiB unless the request allows more, and the headers that a handler adds 8 KiB.
- A store holds up to 240 MiB of current data on a local file system. Larger data and several machines need PostgreSQL.
- The memory of a program is what the compiler can prove plus what the program keeps. Shared parts and unpredictable indexes can hold a whole buffer. Set a limit in the operating system as well.
- `peak` limits the memory that the program requests, not its code, its stack and the buffers of the kernel.
- The compiler, its proofs and the runtime have no formal verification.

[Open points](../PENDING.md) lists what is missing and when it is done.
