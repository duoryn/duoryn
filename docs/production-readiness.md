# Production readiness of 0.23.0

Checked on 31 December 2026 with the compiler of the release on Linux x86-64 with 4 KiB pages.

## Decision

**Duoryn 0.23.0 is ready for real trials with internal services and tools. It is not ready for payments, personal data or programs of strangers.** All faults that we know of are fixed, and the tests below find no new ones. What is missing is a review by somebody outside of the project and experience from real operation. Tests cannot replace either.

| Use | With 0.23.0 |
| --- | --- |
| Command-line tools and jobs on Linux, on x86-64 and ARM64 | Yes |
| Internal services behind a proxy, with a backup of their data | Yes, as a trial that somebody watches |
| The target of another compiler, or programs that an assistant writes and a person checks | Yes, for the same kinds of programs |
| Payments, personal data, or a server that is open to the internet without a proxy | Not yet |
| Programs of people that you do not trust | No. The compiler checks permissions, but they are no sandbox. `confine` puts walls around a running program, and nobody outside of the project has reviewed them yet. |
| Native programs for Windows | As a trial: console programs and programs with windows, without servers and databases. They are new in 0.22.0. |
| Programs with windows on Linux | As a trial. They are new in 0.22.0. On Linux input methods work through IBus, tried with a Japanese one, and screen readers through AT-SPI, tried with Orca. On Windows input methods are those of the system, and nobody has tried one yet. Screen readers cannot use the windows there. |
| Native programs for macOS | No. The portable edition runs console programs and libraries for JavaScript there. |

## What has been tested

| Question | How it was tested | What it does not show |
| --- | --- | --- |
| Does the compiler reproduce itself? | Three builds in a row give the same bytes as the file in the repository. The released compiler of an older version makes the same bytes from the sources. GitHub repeats this for every change. | Whether the older compiler [can be trusted](releases.md#check-the-compiler) |
| Does it translate correctly? | 469 application tests, and random testers that compare programs, numbers, texts and stores with models in Python. In the last run more than 13,000 random programs, 48,000 JSON texts, 24,441 patterns, 477,906 numbers and 174,000 results with `Decimal` gave no wrong result. Three changed compilers repeat all of it: one checks each conclusion of the optimizer while the program runs, one has hardly any registers, and one runs on memory full of junk. | Programs unlike those that the testers write |
| Does it refuse what it should? | Fifteen typical mistakes, see [the comparison](comparison.md#what-happens-to-a-mistake). Testers damage real programs at random and compare all commands and the language server with each other. | Wrong formulas, endless loops and lists that grow forever |
| Does a server keep answering? | Two servers of 0.6.0 passed 24 hours under load, one of them with workers that were killed all the time. They answered 195 million requests, lost 506,002 workers and confirmed 5.4 million writes without a problem. Both servers of 0.8.0 passed the same day, one of them with TLS and 471,608 killed workers. Of 0.7.0 the server with killed workers passed it, in a build from shortly before the release. Two other servers of 0.7.0 were stopped by mistakes of the tester and count neither for nor against it. Both servers of 0.9.0, 0.10.0, 0.11.1, 0.12.0, 0.13.0, 0.15.0, 0.16.0, 0.17.0 and 0.18.0 passed it as well, in each case one of them with TLS and more than 470,000 killed workers. That of 0.14.0 ended early through a fault of the tester. A fault that the test finds is repaired in the next version. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows how far they have come. Six servers of 0.16.0 ran for ten minutes each before the release. They answered 897,416 requests, lost 13,916 workers and confirmed 22,432 writes without a problem, and no file stayed open. Every answer is checked. Requests are split, damaged, slow or broken off, and workers are killed at random. | A public network, and services with real users |
| Does a store keep what it has confirmed? | 2,704,612 confirmed writes in a server of 0.6.0 of which 506,002 workers were killed, none lost. The cleaning of a store was interrupted or failed at each of 62 system calls, 171 times in all. 7,886 random stores were compared with a model after each of 377,781 steps. The power of virtual disks with ext4, XFS and Btrfs was cut 16,000 times after a random block, and 116,000 times on a model of a disk that promises less, without a loss. Disks that refuse to write or to read lead to errors, and never to a wrong value. | Disks that say that data are safe while they are not |
| Do jobs run, and run again after a crash? | Processes, whole servers and PostgreSQL were killed at random. A log proves that no job was lost, came back after its end or ran twice at the same time. | Several machines with clocks that differ |
| Is the connection to other servers safe? | Published vectors for every cipher and curve, random inputs compared with Python and OpenSSL, 4,950 altered handshakes and 348,000 altered chains of certificates in one long run, and trials with OpenSSL, nginx and PostgreSQL 18. | Nobody outside of the project has reviewed the TLS client and its machine code. |
| Is the connection of clients to a server safe? | 46,708 altered greetings compared with a model of the rules, each with the right alert, and altered, cut, repeated and exchanged messages and records. 23 planted faults were all noticed. Trials with OpenSSL, curl and Python, and with killed workers under load. | Browsers on real networks. Nobody outside of the project has reviewed it. |
| Does it withstand attacks? | Before 0.12.0 we went through a list of known ways to attack servers, TLS, clients, stores, the compiler and the memory of its programs, each with programs that try it: 210,000 altered requests, 65,000 WebSockets, 72,000 chains of certificates, 21,000 random programs against the memory and 40,000 killed workers among others. The [changelog](../CHANGELOG.md) names the faults that came out, all repaired. The new parts of each version since then went through the same before their release. | What nobody has thought of. The list was ours. |
| Is it fast enough? | [The comparison](comparison.md) with C, C++, Rust and Zig on one machine | Other processors, and your program |
| Does it work on ARM64? | GitHub runs the tests on such a processor for every change, all but the one for machine code of x86-64, together with random programs and servers whose workers are killed. The compiler there makes the same bytes as the one on x86-64. | A full day under load, and other processors than that of GitHub |
| Do programs for Windows work? | GitHub runs 21 programs on Windows Server 2025 and Windows 11 for ARM64, and compares what they say with the same ones on Linux. It clicks and types in a window there, and installs and removes a program. Everything in windows is tried with Wine as well. | Other versions of Windows, other screens, and a day of real work |
| Does the portable edition work? | GitHub runs it on Linux, macOS and Windows, each on x86-64 and ARM64. | Servers, databases and parallel workers |

The testers are in the folder `tests/` of the repository and run for every change on GitHub, and each night with new random numbers. [Tests under load](server-trials.md#tests-under-load) says how to run them.

## Before you run a service

1. Put a proxy such as nginx in front, for limits on clients and for TLS 1.2. The module `http2` speaks [HTTP/2](language.md#http2), and it is new, so nobody outside of the project has tried it yet. For TLS 1.3 alone the server needs none, see [a server with https](language.md#a-server-with-https), but nobody outside of the project has reviewed this part yet. [Services on Linux](server-trials.md) has files for nginx, systemd and a container.
2. Give the service a user of its own, a folder of its own, and limits for memory and processes.
3. Copy its store regularly with `duoryn db backup`, and check the copy with `duoryn db verify`. Keep a copy on another machine.
4. Answer a health check, publish `metricsText()` on a path that only the collector can reach, and write a log line for each request.
5. Keep the compiler that built the program, and its SHA-256, together with the program.
6. Handlers must tolerate a repeated request. A worker can die after its work and before its answer.
7. Give each request to a database or to another service a shorter time limit than the handler has. The handler can then still answer, and the database is told to stop.
8. Watch `http_pool_answers_total{status}` and `http_clients_cut_total{reason}` in `metricsText()`. They count what the server itself has refused and which clients it has cut off. The reasons are on standard error.
9. Run `duoryn test` and `duoryn lint` before each delivery.

## Limits

- Native programs need Linux on x86-64 or ARM64 with 4 KiB pages, and on ARM64 addresses of 48 bits.
- A worker handles one request at a time in a process of its own. Workers share a store, counters, connections and what `shareMemory` gives them, but no variables.
- Client certificates and the check for revoked certificates need a gateway, in both directions, and so does TLS 1.2 for clients of a server.
- An answer of PostgreSQL holds at most 64 MiB, one of MySQL as well unless `maxBytes` allows more, one of `fetch` 8 MiB unless the request allows more, and the headers that a handler adds 32 KiB.
- A store holds up to 240 MiB of current data on a local file system. Larger data and several machines need PostgreSQL.
- The memory of a program is what the compiler can prove plus what the program keeps. Shared parts and unpredictable indexes can hold a whole buffer. Set a limit in the operating system as well.
- `peak` limits the memory that the program requests, not its code, its stack and the buffers of the kernel.
- The compiler, its proofs and the runtime have no formal verification.

[Open points](../PENDING.md) lists what is missing and when it is done.
