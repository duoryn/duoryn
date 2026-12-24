# Security

Duoryn is experimental. Run trusted code and compiler seeds only. Effect declarations describe allowed operations and do not isolate processes. Keep the native playground local. Run services as a dedicated, unprivileged user with a read-only installation, explicit writable directories, process and memory limits, and a restricted network policy.

Send reports privately to a maintainer using the repository's private security reporting channel when available. If it is unavailable, open a public issue requesting a private contact without including sensitive details. Include the compiler digest, operating system, expected behavior, observed result and a minimal example with synthetic data in the private report.

Every file of a release has an attestation of GitHub. [Verify the workflow and the expected commit](docs/releases.md#verify-the-release-identity) as well as the checksum. A checksum alone cannot tell who built a file.

Nobody outside of the project has reviewed the TLS client, the cryptography and the HTTP server yet. Native programs use fixed addresses. Put a proxy in front of a service and isolate it with the means of the operating system. The [production page](docs/production-readiness.md) says what has been tested. Only the newest version gets security fixes.
