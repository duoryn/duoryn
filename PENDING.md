# Open points after 0.6.0

Duoryn 0.6.0 is experimental. This page says what is missing before a version can be called ready for production, and what would help most in everyday work. [Production readiness](docs/production-readiness.md) says what has been tested.

## Before a version for production

| Point | State | Done when |
| --- | --- | --- |
| A full day under load | The test of 0.5.1 stopped after 5.5 hours, because one slow WebSocket client lost its connection without a close frame. 0.6.0 repairs this. Its test had no problem in the first 7 hours and goes on. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows the numbers. | Both servers have run for 24 hours without a problem. |
| A review from outside | Only the project itself has tested the TLS client, the cryptography and the HTTP server. | Somebody independent has reviewed `std/tls.duo`, `std/crypto.duo`, `std/quantum.duo`, `scripts/ciphers.s` and the parts of `src/core.duo` that read from the network, and the findings are fixed. |
| Real operation | No service outside of the tests runs on Duoryn yet. | Three services have run for 60 days without a fault of the compiler or the runtime. |
| Power failures and broken disks | Failed and interrupted system calls, killed processes and full disks are tested. | Stores on ext4 and XFS keep every confirmed write when the power is cut at random, and report a disk that fails. |
| Fixed addresses | Programs are always loaded at the same address, which would help an attacker who finds a fault in the runtime. | The compiler writes programs that the system can load anywhere. |
| Versions and support | A new version may still change the language. | A page says what may change between versions and how long an old one gets fixes. |

## For everyday work

| Point | Now | Done when |
| --- | --- | --- |
| Linux on ARM64 | The portable edition runs console programs. | The compiler and all its tests run natively on ARM64. |
| TLS for incoming connections | A proxy such as nginx does it. | `serveHttp` answers `https` requests, after the review from outside. |
| HTTP/2 and gRPC | Server and clients speak HTTP/1.1. A proxy translates for browsers. | `fetch` and `serveHttp` speak HTTP/2, and a service can answer and call gRPC. |
| Servers for other protocols | A program can connect to any TCP server, but `serveHttp` is the only way to accept connections. | A program accepts TCP connections and sends and receives UDP packets, with the same limits and time-outs as the HTTP server. |
| More databases and queues | There are clients for PostgreSQL and Redis. | Clients for MySQL, MQTT and Kafka pass the same tests against real and hostile servers. |
| Large files in object stores | The module `s3` keeps an object in memory as a whole. | Uploads and downloads run in parts of a few MiB. |
| Passwords | PBKDF2 with 600,000 rounds | Argon2id, which needs much memory for every guess |
| Signatures of certificates | The TLS client accepts RSA, P-256 and P-384. | It accepts Ed25519 and ML-DSA as well, once public authorities use them. |
| A debugger with variables | Failures print the file, the line and the callers. `build --symbols` names functions in `perf` and `gdb`. | `gdb` shows lines and local variables. |
| Packages of others | Imports are files, folders and local packages with a lock. | A package has a version and a checksum, and the lock covers it. |
| Lists of records | Each record in a list is an object of its own. Changing a list of records in place and a heap of records take about twice as long as in Rust. | A list holds records with plain fields one behind the other, and both take at most 1.2 times as long. |
| Many small texts, gzip | Splitting a text into words and compressing take up to twice as long as the best of C++, Rust and Zig in the [comparison](docs/comparison.md). | They take at most 1.2 times as long. |
| Parallel work | `parallelMap` takes every list and gives numbers or texts, records only as JSON. | It gives records. |
| Several positions of one error | A message names one place. | An error about two declarations shows both. |

## Work beside the language

- The [website](https://www.duoryn.com) shows the features, the comparison and the documentation of the newest release.

Faults and proposals are welcome as [issues](https://github.com/duoryn/duoryn/issues). Please report security problems [privately](SECURITY.md).
