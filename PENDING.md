# Open points after 0.15.0

Duoryn 0.15.0 is experimental. This page says what is missing before a version can be called ready for production, and what would help most in everyday work. [Production readiness](docs/production-readiness.md) says what has been tested.

## Before a version for production

| Point | State | Done when |
| --- | --- | --- |
| A full day under load with the newest version | Both servers of 0.6.0, 0.8.0, 0.9.0 and 0.10.0 ran for 24 hours without a problem. The same test of 0.11.1, 0.12.0 and 0.13.0 is running. That of 0.14.0 ended early through a fault of the test itself, and 0.15.0 takes its place right after the release. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows the numbers. | The version that is called ready for production has passed the same day. |
| A review from outside | Only the project itself has attacked TLS, the cryptography, the HTTP server, the clients and the stores, most thoroughly before 0.12.0. The [changelog](CHANGELOG.md) names what it found. | Somebody independent has reviewed `std/tls.duo`, `std/https.duo`, `std/crypto.duo`, `std/quantum.duo`, `scripts/ciphers.s` and the parts of `src/core.duo` that read from the network, and the findings are fixed. |
| Real operation | No service outside of the tests runs on Duoryn yet. | Three services have run for 60 days without a fault of the compiler or the runtime. |

## For everyday work

| Point | Now | Done when |
| --- | --- | --- |
| Linux on ARM64 | The portable edition runs console programs. | The compiler and all its tests run natively on ARM64. |
| Long calculations in a server | As many requests that compute at the same time as there are `workers` hold up all others until they are done. `timeLimit` ends them, and more `workers` help. | A request that computes for long gives its place to others, like one that waits. |
| The end of a server | WebSockets that `passOn` has handed to another server end at once when the server stops. | They have a moment to say goodbye. |
| HTTP/2 and gRPC | Server and clients speak HTTP/1.1. A proxy translates for browsers. | `fetch` and `serveHttp` speak HTTP/2, and a service can answer and call gRPC. |
| More databases and queues | There are clients for PostgreSQL, MySQL, MariaDB and Redis. | Clients for MQTT and Kafka pass the same tests against real and hostile servers. |
| Signatures of certificates | The TLS client accepts RSA, P-256 and P-384. | It accepts Ed25519 and ML-DSA as well, once public authorities use them. |
| A debugger with variables | Failures print the file, the line and the callers. `build --symbols` names functions in `perf` and `gdb`. | `gdb` shows lines and local variables. |
| Packages of others | Imports are files, folders and local packages with a lock. | A package has a version and a checksum, and the lock covers it. |
| Larger records in lists | Records with up to 16 plain fields and enum values with plain content stand in their list itself. Records with texts or lists are objects of their own. | Small texts and lists inside of a record no longer make it an object of its own. |
| Many small texts, gzip | Splitting a text into words and compressing take up to twice as long as the best of C++, Rust and Zig in the [comparison](docs/comparison.md). | They take at most 1.2 times as long. |

## Work beside the language

- The [website](https://www.duoryn.com) shows the features, the comparison and the documentation of the newest release.

Faults and proposals are welcome as [issues](https://github.com/duoryn/duoryn/issues). Please report security problems [privately](SECURITY.md).
