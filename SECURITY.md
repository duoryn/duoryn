# Security

## Report a problem

Write to us with the [private form of this repository](https://github.com/duoryn/duoryn/security/advisories/new). Only the maintainers see it. It is the right place for the compiler, the runtime, the standard library, the portable edition, the extension for VS Code, the packages of a release and the website. Do not open a public issue, and do not try anything on servers that belong to others.

Say which version you use (`./duoryn --version` and `sha256sum duoryn`), the operating system, what you expected and what happened, with a small example. Use made-up data and no real keys.

When a report is right, the fix comes with a new version, a line in the [changelog](CHANGELOG.md) and a public advisory, which names you if you like.

## Versions with fixes

| Version | Fixes |
| --- | --- |
| The newest release | Yes |
| All others | No. Please update. |

## What you can rely on, and what not

Duoryn is experimental. Nobody outside of the project has reviewed the TLS client, the cryptography and the HTTP server yet. The [production page](docs/production-readiness.md) says what has been tested.

- **Run only programs that you trust.** The permissions behind `uses` tell what a function does. They are checked by the compiler and do not lock up a process.
- **Isolate a service with the means of the operating system.** Give it a user of its own, a read-only installation, the folders that it may write, limits for memory and processes, and a proxy in front. The [examples](examples/deploy) show a unit for systemd and a proxy. Native programs always use the same addresses, which helps an attacker who finds a fault.
- **The extension for VS Code** starts the compiler of your user settings or your `PATH`, never one from the open folder. In a folder that you do not trust, it only reads files.
- **The playground on the website** runs programs in your own browser and sends them nowhere. The website can also run programs on your own computer during its development. Do not open that server to others.

## Check what you downloaded

Every file of a release has an attestation of GitHub. [Verify the workflow and the expected commit](docs/releases.md#verify-the-release-identity) as well as the checksum. A checksum alone cannot tell who built a file. You can also [build the packages yourself](docs/releases.md#build-the-same-packages-yourself) and compare them, and [build the compiler with an older one](docs/releases.md#check-the-compiler).
