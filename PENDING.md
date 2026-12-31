# Open points after 0.21.0

Duoryn 0.21.0 is experimental. This page says what is missing before a version can be called ready for production, and what would help most in everyday work. [Production readiness](docs/production-readiness.md) says what has been tested.

## Before a version for production

| Point | State | Done when |
| --- | --- | --- |
| A full day under load with the newest version | Both servers of 0.6.0, 0.8.0, 0.9.0, 0.10.0, 0.11.1, 0.12.0, 0.13.0, 0.15.0, 0.16.0, 0.17.0 and 0.18.0 ran for 24 hours without a problem. That of 0.14.0 ended early through a fault of the test itself. [The website](https://www.duoryn.com/docs/production#a-day-under-load) shows the numbers. | The version that is called ready for production has passed the same day. |
| A review from outside | Only the project itself has attacked TLS, the cryptography, the HTTP server, the clients and the stores, most thoroughly before 0.12.0. The [changelog](CHANGELOG.md) names what it found. | Somebody independent has reviewed `std/tls.duo`, `std/https.duo`, `std/crypto.duo`, `std/quantum.duo`, `scripts/ciphers.s` and the parts of `src/core` that read from the network, and the findings are fixed. |
| Real operation | No service outside of the tests runs on Duoryn yet. | Three services have run for 60 days without a fault of the compiler or the runtime. |

## For everyday work

| Point | Now | Done when |
| --- | --- | --- |
| Linux on ARM64 | The portable edition runs console programs. | The compiler and all its tests run natively on ARM64. |
| Counting words | Counting 200,000 words in a map takes about 1.5 times as long as in Zig, as long as in Rust and less than in C++. | It takes at most 1.2 times as long as the best of them. |

## Work beside the language

- The [website](https://www.duoryn.com) shows the features, the comparison and the documentation of the newest release.

Faults and proposals are welcome as [issues](https://github.com/duoryn/duoryn/issues). Please report security problems [privately](SECURITY.md).
