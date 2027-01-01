# Contributing

Use Linux x86-64 with 4 KiB pages. Start with a failing example or an independent oracle. Include a small regression for each fix.

1. Keep a copy of the known-good compiler outside the files you edit.
2. After changing a standard module, run `python3 scripts/embed_std.py`. The generated source is versioned so normal builds need no Python. After changing `scripts/ciphers.s`, run `python3 scripts/ciphers.py`, which needs GNU binutils.
   A new file of the runtime belongs into the list in `src/runtime.duo`. The compiler at hand still has the old list, so for the first step give it all of them as one file: `python3 scripts/runtime.py build/core.duo`, then `./duoryn bootstrap src/compiler.duo build/core.duo -o duoryn.next`.
3. Follow the [bootstrap instructions](docs/architecture.md). Repeat the build with fresh paths until successive compiler images compare byte for byte. Replace the local seed only after checking the comparison. `python3 scripts/reproduce.py` has to pass with the new seed. When the sources need more than the release in this script knows, name a newer release there.
4. Run `./duoryn verify --production` and `python3 -B tests/application_checks.py`. After a change to the compiler or the runtime also run `python3 -B tests/fuzz.py --seconds 60`, `python3 -B tests/junk_memory.py --seconds 60`, `python3 -B tests/checked_conclusions.py --seconds 60`, `python3 -B tests/few_registers.py --seconds 60`, `bun portable/check.ts` and `python3 -B portable/instructions.py`. After a change to `src/machine.s` run `python3 scripts/machine.py`, and after one to `scripts/bare.s` run `python3 scripts/bare.py`. `python3 -B tests/kernel_checks.py` starts programs for `--target kernel` in an emulator and needs `qemu-system-x86_64`. Run it after a change to `src/core/bare.duo` or to what the runtime asks the system for. Use the independent benchmark repository before proposing a release.
   `python3 -B tests/costs.py` counts the instructions of typical work, from sorting to a request that is passed on, and compares them with `tests/costs.json`. When one changes by more than 3 percent, find out why: `--profile CASE` shows the functions that spend them. If the change is meant, `--record "REASON"` keeps the new number with its reason.
5. Document changes to language behavior, commands, diagnostics or performance. Include the hardware, compiler digest and raw samples for performance claims.

Review dependency snapshots before sharing them. They include imported sources. Keep private credentials and application data out of examples and artifacts.
