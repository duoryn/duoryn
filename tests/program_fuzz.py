#!/usr/bin/env python3
"""Compare random programs with the same programs in Python.

Three generators take turns: values that move through loops and parts of values, all types that take memory, and all types
and operations together. Every fourth program must also leave no memory behind. A wrong program is made shorter first.
Run: python3 -B tests/program_fuzz.py --seconds 60 --seed 1
"""
import argparse
import json
import os
import re
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import warnings

from programs import mixed, model, moves, owned, shorter
from unused import quiet

ROOT = Path(__file__).resolve().parents[1]
KINDS = [("moves", moves.Moves), ("owned", owned.Owned), ("moves", moves.Moves), ("mixed", mixed.Mixed)]


def late(*_): raise model.Steps()


def expected(text):
    """The lines of a program and where it stops, or None when that takes the model too long."""
    names = {k: v for k, v in vars(model).items() if not k.startswith("__")} | {"OUT": []}
    model.budget[0] = 60000
    signal.alarm(6)
    try:
        exec(compile(text, "program", "exec"), names)
        names["main"]()
    except model.Stop as stop: return names["OUT"], (stop.line, stop.text)
    except (model.Steps, RecursionError, MemoryError): return None
    finally: signal.alarm(0)
    return names["OUT"], None


def wrong(compiler, folder, program, counted):
    """The kind of a mistake and its details, None when there is none, or skip."""
    text, python = mixed.program(program)
    want = expected(python)
    if want is None: return "skip", ""
    lines, stop = want
    source, app = Path(folder, "program.duo"), Path(folder, "program")
    source.write_text(quiet(text), encoding="utf8")
    try:
        built = subprocess.run([compiler, "build", source, "-o", app], capture_output=True, text=True, timeout=60)
        if built.returncode:
            # The first message without its place and names, so that a shorter program shows the same mistake.
            told = built.stdout + built.stderr
            return "compiler " + re.sub(r"^\S+:\d+:\d+ |\b_?[a-z]\d+\b", "", told.split("\n")[0]), told
        done = subprocess.run([compiler, "simulate", source, "--json"] if counted else [app], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired as late: return "too slow", " ".join(map(str, late.cmd))
    got = done.stdout.split("\n")[:-1]
    if stop is None:
        if done.returncode: return f"status {done.returncode}", done.stderr
        if counted:
            left = json.loads(done.stderr.strip().split("\n")[-1])
            left = [left[x] for x in ("live_bytes", "metadata_bytes", "packed_list_bytes")]
            if any(left): return "memory", f"{left} bytes stay"
    elif done.returncode != 1 or not done.stderr.startswith(f"program.duo:{stop[0]}: ") or stop[1] != "?" and stop[1] not in done.stderr:
        return "stop", f"got status {done.returncode} {done.stderr}\nexpected line {stop[0]}: {stop[1]}"
    for i, line in enumerate(lines):
        if i >= len(got) or got[i] != line: return "output", f"line {i + 1}: got {got[i] if i < len(got) else 'nothing'}, expected {line}"
    return None if len(got) == len(lines) else ("output", f"{len(got) - len(lines)} lines too many")


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seconds", type=float, default=60)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--first", type=int, default=0, help="the number of the first program")
    options.add_argument("--shrink", type=float, default=60, help="seconds to make a wrong program shorter")
    options = options.parse_args()
    compiler = os.environ.get("DUORYN", ROOT / "duoryn")
    signal.signal(signal.SIGALRM, late)
    # The programs in Python compare literals.
    warnings.simplefilter("ignore", SyntaxWarning)
    end, count, skipped = time.monotonic() + options.seconds, options.first, 0
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic() < end:
            counted = count % 16 < 4
            program = KINDS[count % 4][1](f"{options.seed}:{count}", not counted).program()
            fault = wrong(compiler, folder, program, counted)
            if fault and fault[0] == "skip": skipped += 1
            elif fault:
                program = shorter.shorter(program, lambda p: (wrong(compiler, folder, p, counted) or [None])[0] == fault[0], options.shrink)
                bad = Path(tempfile.gettempdir(), f"program-{options.seed}-{count}.duo")
                bad.write_text(quiet(mixed.program(program)[0]), encoding="utf8")
                fault = wrong(compiler, folder, program, counted) or fault
                sys.exit(f"{bad}: {fault[0]}: {fault[1][:3000]}\nagain with --seed {options.seed} --first {count}")
            count += 1
    print(f"program shard {options.seed}: {count - options.first} programs, {skipped} too long for the model, 0 wrong")


if __name__ == "__main__": main()
