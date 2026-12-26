#!/usr/bin/env python3
"""Compare random steps on six buffers and a file with the same steps in Python.

Large buffers share their pages with their copies and parts until one of them changes, and a view of a file leaves the
bytes there until something reads them. So a step can go wrong in another buffer than its own, and all six are compared.
The sizes and positions lie near the limits between the ways to store bytes. A wrong run is made shorter first.
Run: python3 -B tests/buffer_fuzz.py --seconds 60 --seed 1
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = """use crypto

record Step { what: Text, i: Int = 0, j: Int = 0, k: Int = 0, a: Int = 0, b: Int = 0, c: Int = 0 }

const FILE = "bytes"

fn changed(data: Bytes, s: Step) -> Bytes {
    var x = data
    for n in 0..s.k { x[(s.a + n * s.b) % x.len] = (s.c + n) % 256 }
    return x
}

// A copy and the original change in turn.
fn both(start: Bytes, s: Step) -> List<Bytes> {
    var x = start
    var y = x
    for n in 0..s.c {
        x[(s.a + n * s.b) % x.len] = n % 256
        y[(s.b + n * s.a) % y.len] = n * 7 % 256
    }
    return [x, y]
}

fn turned(x: Bytes, at: Int) -> Bytes { return x.slice(at) + x.slice(0, at) }

fn run(steps: List<Step>) -> Result<Bool> uses console, files {
    var all = [bytes(0), bytes(0), bytes(0), bytes(0), bytes(0), bytes(0)]
    for s in steps {
        match s.what {
            "new" { all[s.i] = bytes(s.a, s.b) }
            "random" { all[s.i] = readRange("random", s.a, s.b)? }
            "copy" { all[s.i] = all[s.j] }
            "slice" { all[s.i] = all[s.j].slice(s.a, s.b) }
            "take" { all[s.i] = all[s.j].take(s.a) }
            "join" { all[s.i] = all[s.j] + all[s.k] }
            "add" { all[s.i] += all[s.j] }
            "grow" { for n in 0..s.k { all[s.i] += bytes(s.a, (s.c + n) % 256) } }
            "put" { all[s.i][s.a] = s.b }
            "puts" { for n in 0..s.k { all[s.i][(s.a + n * s.b) % all[s.i].len] = (s.c + n) % 256 } }
            "changed" { all[s.i] = changed(all[s.j], s) }
            "both" {
                let two = both(all[s.i], s)
                all[s.i] = two[0]
                all[s.j] = two[1]
            }
            "turned" { all[s.i] = turned(all[s.j], s.a) }
            "tryPut" { all[s.i] = all[s.j].tryPut(s.a, s.b)? }
            "write" { writeFile(FILE, all[s.i])? }
            "append" { appendFile(FILE, all[s.i])? }
            "read" { all[s.i] = readFile(FILE)? }
            "view" { all[s.i] = fileBytes(FILE)? }
            "part" { all[s.i] = fileBytes(FILE, s.a, s.b)? }
            "range" { all[s.i] = readRange(FILE, s.a, s.b)? }
            "into" { all[s.i] = readRangeInto(FILE, s.a, all[s.j])? }
            "part in" { all[s.i].put(s.a, all[s.j].slice(s.b, s.c)) }
            "number in" { if s.k == 8 { all[s.i].putInt(s.a, s.b) } else { all[s.i].putNumber(s.a, s.k, s.b) } }
            "number" { print(if s.k == 8 { all[s.i].intAt(s.a) } else { all[s.i].numberAt(s.a, s.k) }) }
            "order" { print(all[s.i] < all[s.j]) print(all[s.i].slice(s.a) > all[s.i].slice(s.b)) }
            "one" { print(all[s.i][s.a]) }
            "find" { print(all[s.i].indexOf(all[s.j].slice(s.a, s.b), s.c)) }
            "same" { print(all[s.i] == all[s.j]) }
            "all" { for x in all { print(intText(x.len) + " " + hexText(sha256(x))) } }
            else { return Err("no step has the name " + s.what) }
        }
    }
    return Ok(true)
}

fn work(line: Text) -> Result<Bool> uses console, files { return run(fromJson<List<Step>>(line)?) }

fn main() uses console, input, files {
    while true {
        let before = memoryLive()
        match readLine().getOr(None) {
            Some(line) { match work(line) { Ok(_) { print("done") } Err(reason) { print(reason) } } }
            None { return }
        }
        print(memoryLive() - before)
    }
}
"""
SIZES = [0, 1, 7, 8, 9, 23, 24, 25, 2015, 2016, 2017, 4095, 4096, 4097, 8192, 12287, 20480, 65536, 262143, 262144, 262145, 300001, 786432, 1048577]
MOST = 1500000
RANDOM = random.Random(1).randbytes(2 * MOST)
STEPS = {"new": 1, "random": 2, "copy": 2, "slice": 3, "take": 1, "join": 2, "add": 1, "grow": 2, "put": 3, "puts": 2, "changed": 1, "both": 1, "turned": 1, "tryPut": 1, "write": 1,
         "append": 1, "read": 1, "view": 1, "part": 1, "range": 1, "into": 1, "one": 1, "find": 1, "same": 1, "part in": 2, "number in": 3, "number": 3, "order": 1}
ALL = {"what": "all"}


class Model:
    """The six buffers and the file in Python, and what the program must print."""

    def __init__(self): self.all, self.file, self.out = [b""] * 6, None, []

    def do(self, s):
        what, i, j, k, a, b, c = (s.get(x, 0) for x in ("what", "i", "j", "k", "a", "b", "c"))
        x, y, new = self.all[i], self.all[j], None
        # A shorter run can have steps that are not possible any more.
        if what in ("slice", "find", "turned") and max(a, b) > len(y) or what == "find" and c > len(x): raise IndexError
        if what in ("number", "number in") and a + k > len(x) or what == "order" and max(a, b) > len(x): raise IndexError
        if what == "part in" and (c > len(y) or a + c - b > len(x)): raise IndexError
        if what in ("append", "read", "view", "part", "range", "into") and (self.file is None or a > len(self.file)): raise IndexError
        if what == "new": new = bytes([b]) * a
        elif what == "random": new = RANDOM[a:a + b]
        elif what == "copy": new = y
        elif what == "slice": new = y[a:b]
        elif what == "take": new = y[:a]
        elif what == "join": new = y + self.all[k]
        elif what == "add": new = x + y
        elif what == "grow": new = x + b"".join(bytes([(c + n) % 256]) * a for n in range(k))
        elif what == "put": new = put(x, [a], [b])
        elif what in ("puts", "changed"):
            x = x if what == "puts" else y
            new = put(x, ((a + n * b) % len(x) for n in range(k)), ((c + n) % 256 for n in range(k)))
        elif what == "both":
            new = put(x, ((a + n * b) % len(x) for n in range(c)), (n % 256 for n in range(c)))
            self.all[i], self.all[j] = new, put(x, ((b + n * a) % len(x) for n in range(c)), (n * 7 % 256 for n in range(c)))
            return
        elif what == "turned": new = y[a:] + y[:a]
        elif what == "tryPut":
            if a == len(y):
                self.out.append(f"byte index {a} outside range, the buffer has {len(y)} byte" + "s" * (len(y) != 1))
                return "stop"
            new = put(y, [a], [b])
        elif what == "write": self.file = x
        elif what == "append": self.file += x
        elif what in ("read", "view"): new = self.file
        elif what in ("part", "range"): new = self.file[a:a + b]
        elif what == "into": new = self.file[a:a + len(y)]
        elif what == "part in": new = x[:a] + y[b:c] + x[a + c - b:]
        elif what == "number in": new = x[:a] + b.to_bytes(k, "little", signed=k == 8) + x[a + k:]
        elif what == "number": self.out.append(str(int.from_bytes(x[a:a + k], "little", signed=k == 8)))
        elif what == "order": self.out += ["true" if x < y else "false", "true" if x[a:] > x[b:] else "false"]
        elif what == "one": self.out.append(str(x[a]))
        elif what == "find":
            at = x.find(y[a:b], c)
            self.out.append(str(len(x) if at < 0 else at))
        elif what == "same": self.out.append("true" if x == y else "false")
        else: self.out += [f"{len(x)} {hashlib.sha256(x).hexdigest()}" for x in self.all]
        if new is not None: self.all[i] = new

    def step(self, r):
        """A random step that is possible with these buffers, or None."""
        i, j, k = (r.randrange(6) for _ in range(3))
        what = r.choices(list(STEPS), list(STEPS.values()))[0]
        s, x, y, a, b, c = {"what": what, "i": i, "j": j}, self.all[i], self.all[j], None, None, None
        if what == "new": a, b = r.choice(SIZES), r.randrange(256)
        elif what == "random": a, b = r.randrange(MOST), r.choice(SIZES)
        elif what in ("slice", "find"):
            a, b = sorted((near(r, len(y)), near(r, len(y))))
            if what == "find": b, c = min(b, a + r.choice([0, 1, 5, 40, 5000])), near(r, len(x))
        elif what in ("take", "turned"): a = near(r, len(y))
        elif what == "join":
            s["k"] = k
            if len(y) + len(self.all[k]) > MOST: return
        elif what == "add" and len(x) + len(y) > MOST: return
        elif what == "grow":
            # Up to a bit below or above one of the limits
            a, c, goal = r.randrange(1, 71), r.randrange(256), r.choice([2016, 2016, 4096, 8192]) + r.randrange(-70, 71)
            s["k"] = max(1, min(400, (goal - len(x)) // a))
            if len(x) + a * s["k"] > MOST: return
        elif what in ("put", "one"):
            if not x: return
            a, b = min(near(r, len(x)), len(x) - 1), r.randrange(256)
        elif what == "part in":
            b, c = sorted((near(r, len(y)), near(r, len(y))))
            c = min(c, b + r.choice([0, 1, 8, 100, 4096, 70000]), b + len(x))
            a = min(near(r, len(x)), len(x) - (c - b))
        elif what in ("number in", "number"):
            s["k"] = size = r.choice([1, 2, 3, 4, 5, 6, 7, 8, 8, 8])
            if len(x) < size: return
            a = min(max(0, near(r, len(x)) - r.randrange(size)), len(x) - size)
            if what == "number in": b = r.choice([r.getrandbits(8 * size - 1), -1 - r.getrandbits(63) if size == 8 else 2 ** (8 * size) - 1])
        elif what == "order": a, b = near(r, len(x)), near(r, len(x))
        elif what in ("puts", "changed", "both"):
            if not (y if what == "changed" else x): return
            a, b, c, s["k"] = r.randrange(1 << 20), r.choice([1, 4095, 4096, 4097, 8192, 65537]), r.randrange(1, 200), r.randrange(1, 200)
        elif what == "tryPut": a, b = near(r, len(y)), r.randrange(256)
        elif what in ("append", "read", "view", "part", "range", "into"):
            if self.file is None or what == "append" and len(self.file) + len(x) > MOST: return
            a = near(r, len(self.file))
            b = near(r, len(self.file) - a)
        return s | {name: v for name, v in (("a", a), ("b", b), ("c", c)) if v is not None}


def put(x, places, values):
    x = bytearray(x)
    for at, v in zip(places, values): x[at] = v
    return bytes(x)


def near(r, n):
    """A position from 0 to n, often at the start of a page or beside it."""
    kind = r.random()
    if kind < .15: return 0
    if kind < .3: return n
    if kind < .7: return max(0, min(n, r.randrange(n // 4096 + 2) * 4096 + r.choice([-1, 0, 0, 0, 1])))
    return r.randint(0, n)


def expected(steps):
    model = Model()
    for s in steps:
        if model.do(s) == "stop": return model.out + ["0"]
    return model.out + ["done", "0"]


class Program:
    def __init__(self, compiler, folder):
        self.app, self.folder = folder / "buffers", folder
        (folder / "buffers.duo").write_text(PROGRAM)
        (folder / "random").write_bytes(RANDOM)
        subprocess.run([compiler, "build", folder / "buffers.duo", "-o", self.app], check=True, stdout=subprocess.DEVNULL)

    def fault(self, runs):
        """The number of the first wrong run and what is wrong, or None."""
        Path(self.folder, "bytes").write_bytes(b"")
        done = subprocess.run([self.app], input="".join(json.dumps(steps) + "\n" for steps in runs), capture_output=True, text=True, cwd=self.folder, timeout=120)
        got = done.stdout.split("\n")[:-1]
        for number, steps in enumerate(runs):
            want = expected(steps)
            if got[:len(want)] != want:
                at = next((i for i, line in enumerate(want) if i >= len(got) or got[i] != line))
                return number, f"line {at + 1}: got {got[at] if at < len(got) else 'nothing'}, expected {want[at]}\n{done.stderr[:500]}"
            del got[:len(want)]


def shorter(program, steps, end):
    """Leave out steps as long as the run stays wrong. A step that is not possible any more does not count."""
    size = max(len(steps) // 2, 1)
    while size and time.monotonic() < end:
        at = 0
        while at < len(steps):
            less = steps[:at] + steps[at + size:]
            try: same = program.fault([less])
            except (IndexError, ZeroDivisionError): same = None
            if same: steps = less
            else: at += size
        size //= 2
    return steps


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seconds", type=float, default=60)
    options.add_argument("--seed", type=int, default=1)
    options = options.parse_args()
    r, end, count, total = random.Random(options.seed), time.monotonic() + options.seconds, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        program = Program(Path(os.environ.get("DUORYN", ROOT / "duoryn")).resolve(), Path(folder))
        while time.monotonic() < end:
            runs = []
            for _ in range(20):
                model, steps = Model(), []
                for _ in range(r.choice([5, 15, 40])):
                    s = model.step(r)
                    if s is None: continue
                    steps.append(s)
                    if model.do(s) == "stop": break
                    if r.random() < .15: steps.append(ALL)
                runs.append(steps + [ALL])
                total += len(steps) + 1
            wrong = program.fault(runs)
            if wrong:
                steps = shorter(program, runs[wrong[0]], time.monotonic() + 60)
                again = program.fault([steps])
                sys.exit("wrong steps:\n" + "\n".join(map(json.dumps, steps)) + "\n" + (again or wrong)[1])
            count += len(runs)
    print(f"buffer shard {options.seed}: {count} runs with {total} steps, 0 wrong")


if __name__ == "__main__": main()
