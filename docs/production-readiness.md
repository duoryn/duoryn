# Production readiness of 0.9.0

Checked on 26 December 2026 with the compiler of the release, SHA-256 `f93521b4550bca3d8b87ddceda17a096a3c503290521fc60b3c8a747540a1543`, on Linux x86-64 with 4 KiB pages.

## Decision

**Duoryn 0.9.0 is ready for real trials with internal services and tools. It is not ready for payments, personal data or programs of strangers.** All faults that we know of are fixed, and the tests below find no new ones. What is missing is a review by somebody outside of the project and experience from real operation. Tests cannot replace either.

| Use | With 0.9.0 |
| --- | --- |
| Command-line tools and jobs on Linux x86-64 | Yes |
| Internal services behind a proxy, with a backup of their data | Yes, as a trial that somebody watches |
| The target of another compiler, or programs that an assistant writes and a person checks | Yes, for the same kinds of programs |
| Payments, personal data, or a server that is open to the internet without a proxy | Not yet |
| Programs of people that you do not trust | No. The compiler checks permissions, but they are no sandbox. |
| Native programs for ARM64, macOS or Windows | No. The portable edition runs console programs and libraries for JavaScript there. |

## What has been tested

| Question | How it was tested | What it does not show |
| --- | --- | --- |
| Does the compiler reproduce itself? | Three builds in a row give the same bytes as the file in the repository. The released compiler of an older version makes the same bytes from the sources. GitHub repeats this for every change. | Whether the older compiler [can be trusted](releases.md#check-the-compiler) |
| Does it translate correctly? | 293 application tests, and random testers that compare programs, numbers, texts and stores with models in Python. In the last run more than 12,000 random programs, 34,680 JSON texts, 35,021 patterns, 570,906 numbers and 102,000 results with `Decimal` gave no wrong result. Three changed compilers repeat all of it: one checks each conclusion of the optimizer while the program runs, one has hardly any registers, and one runs on memory full of junk. | Programs unlike those that the testers write |
| Does it refuse what it should? | Fifteen typical mistakes, see [the comparison](comparison.md#what-happens-to-a-mistake). Testers damage real programs at random and compare all commands and the language server with each other. | Wrong formulas, endless loops and lists that grow forever |
| Does a server keep answering? | Two servers of 0.6.0 run under load, one of them with workers that are killed all the time. In the first 17 hours they answered 146 million requests and lost 363,856 workers without a problem. Servers of 0.7.0 and 0.8.0 began the same test on 25 December 2026, on a local socket, on a port and with TLS. The one of 0.7.0 with TLS stopped after 5 hours and 54 minutes, because the tester itself stood still for up to 3.3 seconds and then missed answers, so it counts neither for nor against the server. Each test takes 24 hours, and a fault that they find is repaired in the next version. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows how far they have come. Four servers of 0.9.0 ran for ten minutes each before the release. They answered 1.2 million requests, lost 9,719 workers and confirmed 33,316 writes without a problem. Every answer is checked. Requests are split, damaged, slow or broken off, and workers are killed at random. | A public network, and services with real users |
| Does a store keep what it has confirmed? | 1,237,741 confirmed writes in a server of 0.6.0 of which 193,823 workers were killed, none lost. The cleaning of a store was interrupted or failed at each of 62 system calls, 171 times in all. 7,886 random stores were compared with a model after each of 377,781 steps. | A power failure, and disks that report errors |
| Do jobs run, and run again after a crash? | Processes, whole servers and PostgreSQL were killed at random. A log proves that no job was lost, came back after its end or ran twice at the same time. | Several machines with clocks that differ |
| Is the connection to other servers safe? | Published vectors for every cipher and curve, random inputs compared with Python and OpenSSL, 4,950 altered handshakes and 348,000 altered chains of certificates in one long run, and trials with OpenSSL, nginx and PostgreSQL 18. | Nobody outside of the project has reviewed the TLS client and its machine code. |
| Is the connection of clients to a server safe? | 46,708 altered greetings compared with a model of the rules, each with the right alert, and altered, cut, repeated and exchanged messages and records. 23 planted faults were all noticed. Trials with OpenSSL, curl and Python, and with killed workers under load. | Browsers on real networks. Nobody outside of the project has reviewed it. |
| Is it fast enough? | [The comparison](comparison.md) with C, C++, Rust and Zig on one machine | Other processors, and your program |
| Does the portable edition work? | GitHub runs it on Linux, macOS and Windows, each on x86-64 and ARM64. | Anything but console programs |

The testers are in the folder `tests/` of the repository and run for every change on GitHub, and each night with new random numbers. [Tests under load](server-trials.md#tests-under-load) says how to run them.

## Before you run a service

1. Put a proxy such as nginx in front, for limits on clients, for TLS 1.2 and for HTTP/2. For TLS 1.3 alone the server needs none, see [a server with https](language.md#a-server-with-https), but nobody outside of the project has reviewed this part yet. [Services on Linux](server-trials.md) has files for nginx, systemd and a container.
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
- A worker handles one request at a time in a process of its own. Workers share a store, counters, connections and what `shareMemory` gives them, but no variables.
- TLS 1.2, client certificates and the check for revoked certificates need a gateway, in both directions.
- An answer of PostgreSQL holds at most 64 MiB, one of `fetch` 8 MiB unless the request allows more, and the headers that a handler adds 8 KiB.
- A store holds up to 240 MiB of current data on a local file system. Larger data and several machines need PostgreSQL.
- The memory of a program is what the compiler can prove plus what the program keeps. Shared parts and unpredictable indexes can hold a whole buffer. Set a limit in the operating system as well.
- `peak` limits the memory that the program requests, not its code, its stack and the buffers of the kernel.
- The compiler, its proofs and the runtime have no formal verification.

[Open points](../PENDING.md) lists what is missing and when it is done.
