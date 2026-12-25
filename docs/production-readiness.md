# Production readiness of 0.8.0

Checked on 26 December 2026 with the compiler of the release, SHA-256 `27ef8775e8171123a9d0122980842ef1a3a73e633f0baed1269f6c570a788cd7`, on Linux x86-64 with 4 KiB pages.

## Decision

**Duoryn 0.8.0 is ready for real trials with internal services and tools. It is not ready for payments, personal data or programs of strangers.** All faults that we know of are fixed, and the tests below find no new ones. What is missing is a review by somebody outside of the project and experience from real operation. Tests cannot replace either.

| Use | With 0.8.0 |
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
| Does it translate correctly? | 257 application tests, and random testers that compare programs, numbers, texts and stores with models in Python. In the last run more than 25,000 random programs, 40,680 JSON texts, 29,602 patterns and 675,906 numbers gave no wrong result. Three changed compilers repeat all of it: one checks each conclusion of the optimizer while the program runs, one has hardly any registers, and one runs on memory full of junk. | Programs unlike those that the testers write |
| Does it refuse what it should? | Fifteen typical mistakes, see [the comparison](comparison.md#what-happens-to-a-mistake). Testers damage real programs at random and compare all commands and the language server with each other. | Wrong formulas, endless loops and lists that grow forever |
| Does a server keep answering? | Two servers of 0.6.0 run under load, one of them with workers that are killed all the time. In the first 9 hours they answered 89 million requests and lost 193,823 workers without a problem. Two servers of 0.7.0 began the same test on 25 December 2026, one with TLS and one on a local socket. Their compiler differs from the released one only in the permissions of built programs and in how a server takes its port. The one with TLS began again after an hour, because the tester had thrown away an answer that it had received. Both tests take 24 hours, and a fault that they find is repaired in the next version. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows how far they have come. 0.8.0 itself answered 1.45 million requests in four runs of ten minutes, over ports, TLS and a local socket, while 10,271 workers were killed, and lost none of 40,371 confirmed writes. Every answer is checked. Requests are split, damaged, slow or broken off, and workers are killed at random. | A public network, and services with real users |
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
- A worker handles one request at a time in a process of its own. Workers share a store, counters and connections, but no memory.
- TLS 1.2, client certificates and the check for revoked certificates need a gateway, in both directions.
- An answer of PostgreSQL holds at most 64 MiB, one of `fetch` 8 MiB unless the request allows more, and the headers that a handler adds 8 KiB.
- A store holds up to 240 MiB of current data on a local file system. Larger data and several machines need PostgreSQL.
- The memory of a program is what the compiler can prove plus what the program keeps. Shared parts and unpredictable indexes can hold a whole buffer. Set a limit in the operating system as well.
- `peak` limits the memory that the program requests, not its code, its stack and the buffers of the kernel.
- The compiler, its proofs and the runtime have no formal verification.

[Open points](../PENDING.md) lists what is missing and when it is done.
