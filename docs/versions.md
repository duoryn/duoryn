# Versions and support

What you can rely on when a new version comes, until there is a version 1.0.

| | What may change | What stays |
| --- | --- | --- |
| **Last number**, such as 0.12.0 to 0.12.1 | Faults are repaired. | Every program that was right still builds and does the same. |
| **Middle number**, such as 0.12 to 0.13 | New features. A program can need a change when something turns out to be unsafe or misleading. | The [changelog](../CHANGELOG.md) names each such change and what to write instead. The compiler says it at the line as well. |

## Which version gets repairs

Only the newest one, also for security. There are no older lines beside it. So plan an update of the compiler as a normal piece of work, best with every release: build again, run `duoryn test`, and look at the changelog. A program that is built keeps working as it is. It contains its runtime and needs nothing from the compiler.

A repair of a security fault reaches a program only when you **build it again**. The [advisories](https://github.com/duoryn/duoryn/security/advisories) say whom a fault concerns.

## Your data

Stores of `dbPut` and `dbBatch` have had the same format since 0.5.0. Every version since then reads the stores of the others, in both directions, and a test holds it to that. When the format has to change one day, the new version will still read the old one, and the changelog will say so.

Texts from `toJson` are ordinary JSON. Tokens, password hashes and signatures follow public standards or have their method in front, so that a new version can still check old ones.

## How a version comes about

1. All tests pass on Linux, macOS and Windows, on x86-64 and ARM64.
2. Random testers, servers under load with killed workers and three changed compilers repeat the work with new random numbers.
3. A server of the new version runs under load for 24 hours. This goes on beside the release, and the [website](https://www.duoryn.com/docs/production#a-day-under-load) shows the result. A fault that it finds is repaired in the next version.

To stay on one version for some time, `duoryn install ROOT NAME` keeps several side by side, and `duoryn rollback ROOT NAME` goes back.

## Version 1.0

It comes when the [open points before production](../PENDING.md#before-a-version-for-production) are closed. From then on, a program that builds with 1.0 will build with every 1.x.
