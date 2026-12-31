# GitHub release builds

The [release workflow](https://github.com/duoryn/duoryn/actions/workflows/release.yml) in this repository builds and tests all packages. The website uses the playground package of a release and links to GitHub for everything else. It never builds the packages itself.

## What a release contains

| File | Content |
| --- | --- |
| `duoryn-VERSION-linux-x86_64.tar.gz` and `-linux-arm64.tar.gz` | The native compiler for each processor with sources, standard library, documents, tests and examples |
| `duoryn-VERSION-PLATFORM.tar.gz` or `.zip` | The portable edition for macOS and Windows, with its own Node.js |
| `duoryn-VERSION-portable.mjs` | The portable edition as one module for Node.js 24 |
| `duoryn-VERSION.vsix` | The extension for VS Code |
| `duoryn-VERSION-playground.tar.gz` | The files with which the website runs the compiler in a browser |
| `SHA256SUMS`, and a file `.sha256` beside each package | The checksums |

The tag names the source of the compiler. Workflow and packaging come from the revision of `main` on which the workflow runs, and a public release needs the same revision for both. The packages contain no scripts that run during an installation. The four Node.js runtimes come from nodejs.org and must match the checksums in `scripts/release.py`. Bun, which makes the portable edition, must match the checksum in the workflow.

The workflow then loads the finished packages on Windows x64 and ARM64, macOS on Intel and Apple silicon, and Linux on x86-64 and ARM64. There it runs every example, asks for input before it is there, writes binary data, passes arguments with blanks, builds and starts programs and checks errors. On Linux the compiler from the package also verifies itself.

## Rehearsal

Every push to `main` that changes the compiler, the portable edition or the packaging builds and tests all packages without a tag. This run can only read the repository. It creates no release and signs nothing, and its packages disappear after three days.

## Publish a version

1. Look at [nodejs.org](https://nodejs.org/en/about/previous-releases) for a newer security release of Node.js 24 and change its version and checksums in `scripts/release.py`.
2. Set the version in `src/usage.duo`, rebuild the compiler and bring the [changelog](../CHANGELOG.md), the [open points](../PENDING.md) and the [production page](production-readiness.md) up to date.
3. Push to `main` and wait until the checks and the rehearsal have passed for this revision.
4. Tag exactly this revision with `vMAJOR.MINOR.PATCH` or `vMAJOR.MINOR.PATCH-rc.N` and push the tag. A tag never moves. When something is wrong, the next version gets the fix.
5. Run **Build GitHub release** on `main` with the tag and with the option for a draft. The draft comes into being only after every system has passed.
6. Read the notes, the list of files, the version and the checksums in the draft. Then publish it by hand. The workflow never publishes and never replaces a public release.
7. Give the website the new version, the checksum of the compiler and the reviewed `SHA256SUMS`, together with new examples and measurements. Its own tests load the public files once more.

## Verify the release identity

Every file of a release has a [GitHub attestation](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations). It proves which workflow built the file from which revision. The job that signs cannot write releases. It checks its own signatures before another job may create the draft. Both only accept the packages that the first job has built.

A checksum shows that a download is complete. To check who built it, use the [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify) in version 2.68 or newer. Some distributions have an older one without these options. `EXPECTED_COMMIT` is the commit of the tag, which `git ls-remote https://github.com/duoryn/duoryn 'refs/tags/v0.21.0*'` prints, in the line with `^{}` if there is one:

```sh
gh attestation verify duoryn-0.21.0-linux-x86_64.tar.gz --repo duoryn/duoryn \
  --signer-workflow duoryn/duoryn/.github/workflows/release.yml \
  --source-ref refs/heads/main --source-digest "$EXPECTED_COMMIT" \
  --deny-self-hosted-runners
```

macOS and Windows do not know these signatures. Their own checks, notarization and Authenticode, are missing, so both systems can warn about the programs of the portable edition.

## Build the same packages yourself

The same revision gives the same packages, byte for byte. You need Linux x86-64, Git, Python, curl, GNU tar and gzip, and Bun 1.5.0:

```sh
git clone https://github.com/duoryn/duoryn.git
cd duoryn
git checkout v0.21.0
python3 -B scripts/release.py v0.21.0 ../packages
curl -fsSL https://github.com/duoryn/duoryn/releases/download/v0.21.0/SHA256SUMS | diff - ../packages/SHA256SUMS
```

`diff` prints nothing when all of them are the same. Another version of zlib or gzip can pack the same files into other bytes. Then compare the contents.

## Check the compiler

The repository contains the finished compiler `duoryn`, because it takes a Duoryn compiler to build one. Nobody can read this file, and `./duoryn verify` asks the compiler about itself, so a changed one could say anything. Therefore an older release builds the compiler from the sources, and the result has to be the file in the repository, byte for byte:

```sh
python3 scripts/reproduce.py
```

This loads the compiler of the release that the script names, checks its checksum and takes a few seconds. GitHub does the same for every change and before it builds the packages of a release. The sources of the compiler are the part that people review.

The check proves that the compiler comes from its sources, if the older release does. It cannot show a fault that is in the older release already and that passes itself on. Only a second compiler for Duoryn, written by others, could show that, and there is none.
