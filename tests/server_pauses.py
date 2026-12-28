#!/usr/bin/env python3
"""Run server_stress.py with servers whose processes often stop between two steps.

The processes of a server share a table and their descriptors, mostly without
locks. A wrong order of two steps shows only when a process is held up or dies
exactly between them. On a quiet machine that takes days. This program builds
a compiler whose runtime can pause before every exchange, store and system call
of the server. Each server takes a few of these places and pauses there again
and again, while the test sends its requests and kills workers.

    python3 -B tests/server_pauses.py --seconds 60
    python3 -B tests/server_pauses.py --seconds 60 --at 17,204,311
    python3 -B tests/server_pauses.py --seconds 60 --joined
"""
import argparse
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import runtime

ROOT = Path(__file__).resolve().parents[1]
DUO = ROOT / "duoryn"
# The functions that share something with other processes.
SHARED = r"fn (__(?:http|tls|client|socket|joined|outbox|link|close|open|accept|program|endProgram|putEnd|follow|memoryFile|copyFile|ownFile|leaveFile|fileBelongs|atomicAdd|sendFile|saveAt|wake|counter)\w*)\("
SHARE = 48
PAUSES = """
// The last argument of the server has a 1 for each place that is slow.
fn __late(place: Int) {
    if __word(268438912) == 0 { return }
    let start = __word(268435456)
    if __byte(__word(start + 8 * __word(start)) + place) != 49 { return }
    let now = __nanos()
    if now % 13 != 0 || now < __word(268500680) { return }
    // Half of the time every process goes on, or a loop over all connections takes minutes.
    __store(268500664, 0)
    __store(268500672, now / 13 % 60000000)
    __store(268500680, now + 2 * __word(268500672))
    __sys(35, 268500664, 0, 0, 0, 0, 0)
}
fn __lateCas(place: Int, p: Int, old: Int, new: Int) -> Bool { __late(place) return __cas(p, old, new) }
fn __lateStore(place: Int, p: Int, value: Int) { __late(place) __store(p, value) }
fn __lateSys(place: Int, n: Int, a: Int, b: Int, c: Int, d: Int, e: Int, f: Int) -> Int { __late(place) return __sys(n, a, b, c, d, e, f) }
// Behind the shared table, 1 KiB for each descriptor holds the number of notes,
// the port of the client and the last 63 functions that worked on it: the line,
// phase, last frame and process in one word, the port and the time in another.
fn __trace(fd: Int, e: Int, line: Int) {
    let table = __word(268438912)
    if table == 0 { return }
    let start = __tableSize(__word(table + 40)) - 1024 * __word(table + 40)
    __store(268500696, start)
    let ring = table + start + 1024 * fd
    if e == 0 {
        __store(268500704, 0)
        __store(268500720, 16)
        __sys(52, fd, 268500704, 268500720, 0, 0, 0)
        __store(ring + 8, 256 * __byte(268500706) + __byte(268500707))
    }
    __atomicAdd(ring, 1)
    let note = ring + 16 + 16 * (__word(ring) % 63)
    let record = __recordAt(table, fd)
    __store(note, line + 1048576 * (__word(record + 24) + 16 * (__word(record + 88) % 4) + 64 * __word(268438928)))
    __store(note + 8, __word(ring + 8) + 65536 * (__nanos() / 1000))
}
"""


def slow(source):
    """The runtime with calls that can pause, and the place of each one."""
    places, name = [], ""

    def later(match):
        places.append(f"{name}:{number}")
        return f"__late{match[1].capitalize()}({len(places) - 1}, "
    lines = source.split("\n")
    for number, line in enumerate(lines, 1):
        if line.startswith("fn "):
            name = found[1] if (found := re.match(SHARED, line)) else ""
        if name:
            # Call 56 starts a child on the stack of its parent, so no function may return around it.
            lines[number - 1] = re.sub(r"\b__(cas|store|sys)\((?!56,)", later, line)
        if re.match(r"fn __(http|tls|client|socket|joined)\w*\(fd: Int, e: Int.*\{$", line):
            lines[number - 1] += f" __trace(fd, e, {number})"
        if line.startswith("fn __httpAdmit("):
            lines[number - 1] += f" __trace(fd, 0, {number})"
        if line.startswith("fn __tableSize("):
            lines[number - 1] = line.replace("return ", "return 1024 * capacity + ")
    return "\n".join(lines) + PAUSES, places


def named(output):
    """The report of a failure with the names of functions in place of their lines."""
    lines = runtime.source().split("\n")
    return re.sub(r"line (\d+)", lambda m: lines[int(m[1]) - 1].split("(")[0].removeprefix("fn "), output)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=60, help="how long to start new servers")
    parser.add_argument("--each", type=float, default=6, help="how long each server gets requests")
    parser.add_argument("--seed", type=int, default=random.SystemRandom().randrange(10**6))
    parser.add_argument("--servers", type=int, default=12, help="how many run side by side")
    parser.add_argument("--at", help="numbers of slow places for every server, as a failure prints them")
    parser.add_argument("--joined", action="store_true", help="WebSockets behind passOn, with joined_fuzz.py")
    options = parser.parse_args()
    end, seed, failed, slept = time.monotonic() + options.seconds, options.seed, 0, set()
    with tempfile.TemporaryDirectory(prefix="duoryn-pauses-") as folder:
        core, compiler = Path(folder) / "core.duo", Path(folder) / "duoryn"
        text, places = slow(runtime.source())
        core.write_text(text, encoding="utf-8")
        subprocess.run([DUO, "bootstrap", ROOT / "src/compiler.duo", core, "-o", compiler], check=True, stdout=subprocess.DEVNULL)
        while time.monotonic() < end and not failed:
            runs = []
            for i in range(options.servers):
                chosen = random.Random(seed).sample(range(len(places)), len(places) // SHARE)
                if options.joined:
                    own = [i for i, place in enumerate(places) if place.startswith("__joined")]
                    chosen = sorted({*chosen[::2], *random.Random(seed).sample(own, len(own) // 6)})
                if options.at:
                    chosen = [int(word) for word in options.at.split(",")]
                slept.update(chosen)
                command = [sys.executable, "-B", ROOT / "tests" / ("joined_fuzz.py" if options.joined else "server_stress.py"), "--compiler", compiler, "--seconds", str(options.each), "--seed", str(seed),
                           "--pauses", "".join("01"[i in chosen] for i in range(len(places)))] + ["--kill"] * (i % 4 > 0) + ["--tls"] * (i % 2)
                runs.append((seed, chosen, subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)))
                seed += 1
            for number, chosen, run in runs:
                output = run.communicate()[0]
                if run.returncode:
                    failed += 1
                    print(f"seed {number}, slow at {', '.join(places[i] for i in chosen)}\n--at {','.join(map(str, chosen))}\n{named(output)[-9000:]}")
    print(f"{seed - options.seed} servers from seed {options.seed}, slow at {len(slept)} of {len(places)} places, {failed} failed")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
