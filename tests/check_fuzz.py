#!/usr/bin/env python3
"""Damage real programs at random and compare check with check --all.
Both must agree whether a program is right. The first error must be among all of them, no error may come twice,
and nothing may crash or hang.

    python3 tests/check_fuzz.py --seed 1 --seconds 60
"""
import argparse
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TOKENS = re.compile(r'"""(?:[^\\]|\\.)*?"""|"(?:[^"\\\n]|\\.)*"|//[^\n]*|[A-Za-z_]\w*|\d+(?:\.\d+)?|[-=!<>+*/%]=|&&|\|\||->|=>|\.\.|\S', re.S)
WORDS = """let var if else for in while match return { } ( ) [ ] , . : = == + - -> => Int Text Bytes Float List<Int> 0 1 "x" bytes(2) true None Ok Err Some
    len push foo x ? \""" break continue fn record enum use private _ 1.5 ..""".split() + ["\n"]


def damaged(text, rng):
    """The text with one to five tokens lost, doubled, or replaced by a word or by another token."""
    places = [m.span() for m in TOKENS.finditer(text)]
    changes = []
    for _ in range(rng.choice([1, 1, 2, 3, 5])):
        first, last = rng.choice(places)
        old, other = text[first:last], rng.choice(places)
        changes.append((first, last, rng.choice(["", old + " " + old, rng.choice(WORDS), rng.choice(WORDS), text[other[0]:other[1]]])))
    for first, last, new in sorted(changes, reverse=True): text = text[:first] + new + text[last:]
    return text


def compare(compiler, path):
    """What is wrong with the answers about a program, or None, and the number of errors."""
    one, every = (subprocess.run([compiler, "check", str(path), "--json", *more], capture_output=True, timeout=60) for more in ([], ["--all"]))
    if {one.returncode, every.returncode} - {0, 1} or one.stderr or every.stderr:
        return f"status {one.returncode} and {every.returncode} {one.stderr[:300]} {every.stderr[:300]}", 0
    if one.returncode != every.returncode: return f"check ends with {one.returncode}, --all with {every.returncode}: {one.stdout[:300]}", 0
    if one.returncode == 0: return None, 0

    def place(error): return error["file"], error["line"], error["column"], error["code"]
    first = json.loads(one.stdout)["error"]
    found = [json.loads(line)["error"] for line in every.stdout.splitlines()]
    places = [place(error) for error in found]
    if place(first) not in places: return f"the first error {first} is not among {found[:3]}", 0
    if len(set(places)) != len(places): return f"an error comes twice: {places}", 0
    return None, len(found)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end = random.Random(a.seed), time.monotonic() + a.seconds
    folders = [ROOT / "examples", ROOT / "tests"]
    programs = [path for folder in folders for path in sorted(folder.glob("*.duo")) if path.stat().st_size < 40000]
    count = errors = wrong = 0
    with tempfile.TemporaryDirectory() as place:
        for number, folder in enumerate(folders):
            (Path(place) / str(number)).mkdir()
            for path in folder.glob("*.duo"): (Path(place) / str(number) / path.name).write_bytes(path.read_bytes())
        while time.monotonic() < end and wrong < 5:
            path = rng.choice(programs)
            text = damaged(path.read_text(encoding="utf8"), rng)
            copy = Path(place) / str(folders.index(path.parent)) / path.name
            copy.write_text(text, encoding="utf8")
            try: problem, found = compare(compiler, copy)
            except subprocess.TimeoutExpired: problem, found = "no answer within a minute", 0
            copy.write_bytes(path.read_bytes())
            count += 1
            errors += found
            if problem:
                wrong += 1
                kept = Path(tempfile.gettempdir()) / f"check-{a.seed}-{count}-{path.name}"
                kept.write_text(text, encoding="utf8")
                print("WRONG", kept, problem[:800])
    print(f"check shard {a.seed}: {count} programs, {errors} errors, {wrong} wrong")
    sys.exit(wrong > 0)


if __name__ == "__main__":
    main()
