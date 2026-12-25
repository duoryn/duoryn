#!/usr/bin/env python3
"""Random functions that read and change lists, buffers and texts at places that they calculate, also from numbers near
the limits of an Int. Tests in front of them, loops that count up, down and in steps, and earlier reads let the optimizer
leave checks out. Python works out each result, or the failure with its message: a check must be left out only where it
could not fail. A program must never end in another way.

    python3 tests/bounds_fuzz.py --seed 1 --seconds 60
"""
import argparse, os, pathlib, random, subprocess, tempfile, time
from unused import quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
BIG = 2 ** 63
SMALL = [0, 0, 1, 1, 2, 3, 4, 7, 8, 9, 16, 31, 63, 64, 100, 255, 256]
FAR = [BIG - 1, BIG - 2, BIG - 8, 2 ** 62, 2 ** 62 - 1, 2 ** 61, 2 ** 61 + 1, 2 ** 60, 2 ** 60 + 1, 2 ** 58, 2 ** 48, 2 ** 32, 2 ** 32 + 1, 2 ** 31, 2 ** 31 - 1, 2 ** 30]
OPS = ["<", "<=", ">", ">=", "==", "!="]


class Stop(Exception): """The program fails with this message."""
class Skip(Exception): """Too many steps."""


def ck(n):
    if -BIG <= n < BIG: return n
    raise Stop("integer overflow, the result needs more than 64 bits")


def div(a, b):
    if b == 0: raise Stop("division by zero")
    return ck(abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1))


def rem(a, b):
    if b == 0: raise Stop("division by zero")
    if b == -1 and a == -BIG: raise Stop("integer overflow, the result needs more than 64 bits")
    return abs(a) % abs(b) * (1 if a >= 0 else -1)


def at(v, i):
    if 0 <= i < len(v): return v[i]
    n = len(v)
    if isinstance(v, list): raise Stop(f"list index {i} outside range, the list has {n} item{'' if n == 1 else 's'}")
    raise Stop(f"byte index {i} outside range, the buffer has {n} byte{'' if n == 1 else 's'}")


def put(v, i, x):
    if isinstance(v, bytes) and not 0 <= x <= 255: raise Stop(f"expected a byte from 0 to 255, found {x}")
    at(v, i)
    return v[:i] + (bytes([x]) if isinstance(v, bytes) else [x]) + v[i + 1:]


def part(v, i, j):
    if not 0 <= i <= j <= len(v): raise Stop("slice")
    return v[i:j]


def signed(n): return (n + BIG) % (2 * BIG) - BIG
def band(a, b): return signed(a & b)
def shr(a, n): return signed((a % (2 * BIG)) >> n) if 0 <= n < 64 else 0
def shl(a, n): return signed(a << n) if 0 <= n < 64 else 0


class Function:
    def __init__(self, rng, name):
        self.r, self.name, self.n, self.d, self.p, self.loops = rng, name, 0, [], [], 0
        self.ints, self.lists, self.open, self.counters = ["a", "b", "c"], ["xs", "ds"], [], []
        self.line(0, f"fn {name}(a: Int, b: Int, c: Int, xs: List<Int>, ds: Bytes) -> Int {{", f"def {name}(a, b, c, xs, ds, tick):")
        self.line(1, "var s = 0", "s = 0")
        self.ints.append("s")
        self.vars = ["s"]
        # In front of everything else that could fail near the limits
        if rng.random() < .4: self.sum(1)
        self.block(1, rng.randint(3, 7))
        e = self.value(2)
        self.line(1, f"return {e[0]}", f"return {e[1]}")
        self.d.append("}")

    def line(self, depth, d, p):
        if d: self.d.append("    " * depth + d)
        if p: self.p.append(" " * depth + p)

    def fresh(self, start):
        self.n += 1
        return f"{start}{self.n}"

    def number(self):
        r = self.r
        v = r.choice(SMALL) if r.random() < .93 else r.choice(FAR)
        if r.random() < .15: v = -v
        return (str(v) if v >= 0 else f"(0 - {-v})"), f"({v})"

    def value(self, depth):
        """An Int, as text of the program and of Python."""
        r = self.r
        k = r.random()
        if depth <= 0 or k < .3:
            k = r.random()
            if k < .6: return (r.choice(self.ints),) * 2
            if k < .75:
                v = r.choice(self.lists)
                return f"{v}.len", f"len({v})"
            return self.number()
        if k < .62:
            a, op = self.value(depth - 1), r.choice("++--*")
            b = self.number() if r.random() < .6 or op == "*" else self.value(depth - 1)
            return f"({a[0]} {op} {b[0]})", f"ck({a[1]} {op} {b[1]})"
        if k < .7:
            a, op = self.value(depth - 1), r.choice("/%%")
            b = (str(r.choice([1, 2, 3, 7, 8, 16, 1000])),) * 2 if r.random() < .8 else self.value(depth - 1)
            return f"({a[0]} {op} {b[0]})", f"{'div' if op == '/' else 'rem'}({a[1]}, {b[1]})"
        if k < .78:
            f, a, b = r.choice(["min", "max"]), self.value(depth - 1), self.value(depth - 1)
            return f"{f}({a[0]}, {b[0]})", f"{f}({a[1]}, {b[1]})"
        if k < .84:
            a, n = self.value(depth - 1), str(r.choice([1, 3, 7, 15, 63, 255, 8, 12]))
            f, n = r.choice([("bitAnd", n), ("shiftRight", r.choice(["1", "2", "3", "60", "63", "64", "0"])), ("shiftLeft", r.choice(["1", "2", "3", "61", "63"]))])
            return f"{f}({a[0]}, {n})", f"{ {'bitAnd': 'band', 'shiftRight': 'shr', 'shiftLeft': 'shl'}[f]}({a[1]}, {n})"
        if k < .88:
            c, a, b = self.test(1), self.value(depth - 1), self.value(depth - 1)
            return f"(if {c[0]} {{ {a[0]} }} else {{ {b[0]} }})", f"({a[1]} if {c[1]} else {b[1]})"
        return self.read(depth)

    def place(self, v, depth=1):
        """A number that is often a place in this list."""
        r = self.r
        k = r.random()
        n = r.choice(self.counters * 2 + self.ints)
        if k < .35: return n, n
        if k < .55:
            m, op = str(r.choice([1, 1, 2, 3, 8])), r.choice("+-")
            return f"{n} {op} {m}", f"ck({n} {op} {m})"
        if k < .65: return f"{v}.len - 1 - {n}", f"ck(ck(len({v}) - 1) - {n})"
        if k < .7: return f"{v}.len - {n}", f"ck(len({v}) - {n})"
        if k < .75: return f"{n} * 2 + 1", f"ck(ck({n} * 2) + 1)"
        if k < .8: return f"{n} / 2", f"div({n}, 2)"
        if k < .85: return f"{n} % {v}.len", f"rem({n}, len({v}))"
        return self.value(depth)

    def read(self, depth=1):
        v = self.r.choice(self.lists)
        i = self.place(v, depth - 1)
        if self.r.random() < .25: return f"{v}[{i[0]}]", f"at({v}, {i[1]})"
        c = self.inside(v, i)
        return f"(if {c[0]} {{ {v}[{i[0]}] }} else {{ 1 }})", f"(at({v}, {i[1]}) if {c[1]} else 1)"

    def inside(self, v, i):
        """A question whether a place is inside, in one of many forms. Now and then it is a wrong one."""
        r = self.r
        low = r.choice([("«» >= 0", "«» >= 0")] * 3 + [("0 <= «»", "0 <= «»"), ("«» > 0 - 1", "«» > -1"), ("!(«» < 0)", "not «» < 0"), ("«» > 0", "«» > 0")] + [("«» >= 0 - 1", "«» >= -1")] * (r.random() < .1))
        high = r.choice([("«» < @.len", "«» < len(@)")] * 3 + [("@.len > «»", "len(@) > «»"), ("«» <= @.len - 1", "«» <= ck(len(@) - 1)"), ("«» + 1 <= @.len", "ck(«» + 1) <= len(@)"), ("!(«» >= @.len)", "not «» >= len(@)"), ("«» < @.len - 1", "«» < ck(len(@) - 1)")] + [("«» <= @.len", "«» <= len(@)")] * (r.random() < .1))
        first, second = r.sample([low, high], 2)
        return tuple(f"({first[k]} {' && ' if k == 0 else ' and '} {second[k]})".replace("«»", i[k]).replace("@", v) for k in (0, 1))

    def test(self, depth):
        r = self.r
        if depth > 0 and r.random() < .35:
            a, b, op = self.test(depth - 1), self.test(depth - 1), r.choice(["&&", "&&", "||"])
            return f"({a[0]} {op} {b[0]})", f"({a[1]} {'and' if op == '&&' else 'or'} {b[1]})"
        k, op = r.random(), r.choice(OPS)
        if k < .08:
            a = self.test(0)
            return f"!({a[0]})", f"(not {a[1]})"
        if k < .55:
            # The usual questions in front of a read
            v, n = r.choice(self.lists), r.choice(self.ints)
            a, b = r.choice([((n, n), (f"{v}.len", f"len({v})")), ((n, n), ("0", "0")), ((f"{n} + 1", f"ck({n} + 1)"), (f"{v}.len", f"len({v})")), ((f"{v}.len", f"len({v})"), self.number()), ((n, n), (f"{v}.len - 1", f"ck(len({v}) - 1)"))])
        else: a, b = self.value(1), self.value(1)
        return f"({a[0]} {op} {b[0]})", f"({a[1]} {op} {b[1]})"

    def block(self, depth, count):
        kept = list(self.ints), list(self.lists), list(self.vars), list(self.open), list(self.counters)
        for _ in range(count): self.statement(depth)
        self.ints, self.lists, self.vars, self.open, self.counters = kept

    def statement(self, depth):
        r = self.r
        k = r.random()
        if depth > 4: k *= .58
        if k < .13:
            n, e, word = self.fresh("n"), self.value(2), r.choice(["let", "var"])
            self.line(depth, f"{word} {n} = {e[0]}", f"{n} = {e[1]}")
            self.ints.append(n)
            if word == "var": self.vars.append(n)
        elif k < .33:
            n, e = r.choice(self.vars), self.read(2)
            if r.random() < .3: self.line(depth, f"{n} = {e[0]}", f"{n} = {e[1]}")
            else: self.line(depth, f"s += {e[0]}", f"s = ck(s + {e[1]})")
        elif k < .4:
            n, op = r.choice(self.vars), r.choice("+-*")
            e = self.number() if op == "*" else self.value(1)
            self.line(depth, f"{n} {op}= {e[0]}", f"{n} = ck({n} {op} {e[1]})")
        elif k < .44:
            c, e = self.test(1), self.value(1)
            self.line(depth, f"if {c[0]} {{ return {e[0]} }}", f"if {c[1]}: return {e[1]}")
        elif k < .5:
            v = r.choice(self.lists)
            if v not in self.open:
                n = self.fresh("v")
                self.line(depth, f"var {n} = {v}", f"{n} = {v}")
                self.open.append(n)
                self.lists.append(n)
                v = n
            i, x = self.place(v), self.value(1)
            if r.random() < .5: x = f"{x[0]} % 256", f"rem({x[1]}, 256)"
            c = self.inside(v, i) if r.random() < .8 else ("true", "True")
            self.line(depth, f"if {c[0]} {{ {v}[{i[0]}] = {x[0]} }}" if c[0] != "true" else f"{v}[{i[0]}] = {x[0]}", f"if {c[1]}: i_ = {i[1]}; {v} = put({v}, i_, {x[1]})")
        elif k < .53:
            v, n, i, j = r.choice(self.lists), self.fresh("v"), self.place("xs"), self.place("xs")
            if r.random() < .8: i, j = [(f"max(0, min({x[0]}, {v}.len))", f"max(0, min({x[1]}, len({v})))") for x in (i, j)]
            if r.random() < .8: j = f"max({i[0]}, {j[0]})", f"max({i[1]}, {j[1]})"
            self.line(depth, f"let {n} = {v}.slice({i[0]}, {j[0]})", f"{n} = part({v}, {i[1]}, {j[1]})")
            self.lists.append(n)
        elif k < .55:
            found = [v for v in self.open]
            if not found: return
            v = r.choice(found)
            self.line(depth, f"if {v}.len > 0 {{ {v} = {v}.slice(1) }}", f"if len({v}) > 0: {v} = {v}[1:]")
        elif k < .58: self.sum(depth)
        elif k < .62 and self.loops:
            c, word = self.test(1), r.choice(["break", "continue"])
            self.line(depth, f"if {c[0]} {{ {word} }}", f"if {c[1]}: {word}")
        elif k < .76:
            c = self.test(1)
            self.line(depth, f"if {c[0]} {{", f"if {c[1]}:")
            self.line(depth + 1, "", "pass")
            self.block(depth + 1, r.randint(1, 3))
            if r.random() < .3:
                self.line(depth, "} else {", "else:")
                self.line(depth + 1, "", "pass")
                self.block(depth + 1, r.randint(1, 2))
            self.line(depth, "}", "")
        elif k < .88:
            v, n = r.choice(self.lists), self.fresh("i")
            low, high = r.choice([("0", "0"), ("0", "0"), ("1", "1"), self.value(1)]), r.choice([(f"{v}.len", f"len({v})")] * 3 + [(f"{v}.len - 1", f"ck(len({v}) - 1)"), (f"{v}.len / 2", f"div(len({v}), 2)"), self.value(1)])
            self.line(depth, f"for {n} in {low[0]}..{high[0]} {{", f"for {n} in range({low[1]}, {high[1]}):")
            self.repeat(depth, n)
        else:
            # A loop with a counter of its own, that may also go past the end
            v, n = r.choice(self.lists), self.fresh("i")
            up, step = r.random() < .6, r.choice([1, 1, 1, 2, 3, 8, 2 ** 61])
            low = r.choice([("0", "0"), ("0", "0"), (r.choice(self.ints),) * 2]) if up else r.choice([(f"{v}.len", f"len({v})"), (f"{v}.len - 1", f"ck(len({v}) - 1)"), (r.choice(self.ints),) * 2])
            high = r.choice([(f"{v}.len", f"len({v})")] * 3 + [self.value(1)]) if up else r.choice([("0", "0"), ("0", "0"), self.value(1)])
            op, sign = r.choice(["<", "<", "<=", "!="]) if up else r.choice([">", ">=", ">=", "!="]), "+" if up else "-"
            self.line(depth, f"var {n} = {low[0]}", f"{n} = {low[1]}")
            self.line(depth, f"while {n} {op} {high[0]} {{", f"while {n} {op} {high[1]}:")
            first = r.random() < .5
            if first: self.line(depth + 1, f"{n} {sign}= {step}", f"{n} = ck({n} {sign} {step})")
            self.repeat(depth, n, "" if first else step, sign)

    def sum(self, depth):
        """A sum that fits only because of what a comparison says."""
        r = self.r
        a, b, op, sign, m = r.choice(self.ints), r.choice(self.ints), r.choice(OPS), r.choice("+-"), r.choice([1, 1, 2, 3, 8])
        self.line(depth, f"if {a} {op} {b} {{ s = ({a} {sign} {m}) % 1000 }}", f"if {a} {op} {b}: s = rem(ck({a} {sign} {m}), 1000)")

    def repeat(self, depth, n, step="", sign=""):
        self.line(depth + 1, "", "tick()")
        self.loops += 0 if step else 1
        loops, self.loops = self.loops, self.loops if not step else 0
        self.ints.append(n)
        self.counters.append(n)
        self.block(depth + 1, self.r.randint(1, 4))
        self.ints.remove(n)
        self.counters.remove(n)
        self.loops = loops - (0 if step else 1)
        if step: self.line(depth + 1, f"{n} {sign}= {step}", f"{n} = ck({n} {sign} {step})")
        self.line(depth, "}", "")


HEAD = """fn number(i: Int) -> Int uses args { return parseInt(arg(i)).getOr(0) }
fn main() uses console, args {
    let n = number(4)
    var xs = emptyList<Int>()
    for i in 0..n { xs.push(i * 3 % 11) }
    var ds = bytes(number(5))
    for i in 0..ds.len { ds[i] = i * 7 % 13 }
    let f = number(0)
    let a = number(1)
    let b = number(2)
    let c = number(3)
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--compiler", default=os.environ.get("DUORYN", str(ROOT / "duoryn")))
    o = p.parse_args()
    folder = pathlib.Path(tempfile.mkdtemp(prefix="duoryn-bounds-"))
    end, programs, calls, failures, wrong = time.time() + o.seconds, 0, 0, 0, 0
    while time.time() < end and wrong < 5:
        r = random.Random(o.seed * 1000003 + programs)
        programs += 1
        functions = [Function(r, f"f{k}") for k in range(12)]
        text = "\n".join("\n".join(f.d) for f in functions) + "\n" + HEAD + "".join(f"    if f == {k} {{ print(f{k}(a, b, c, xs, ds)) }}\n" for k in range(12)) + "}\n"
        path = folder / f"p{programs}.duo"
        path.write_text(quiet(text))
        built = subprocess.run([o.compiler, "build", str(path), "-o", str(folder / f"p{programs}")], capture_output=True, timeout=120)
        if built.returncode:
            wrong += 1
            print(f"WRONG {path}: {(built.stdout + built.stderr).decode(errors='replace')[:500]}", flush=True)
            continue
        names = {k: v for k, v in globals().items() if k in ("ck", "div", "rem", "at", "put", "part", "band", "shr", "shl")}
        for f in functions: exec("\n".join(f.p), names)
        bad = 0
        for call in range(48):
            k, sizes = call % 12, [r.choice([0, 1, 2, 3, 5, 9, 17]), r.choice([0, 1, 2, 8, 40])]
            values = [r.choice(FAR) * r.choice([1, -1]) if r.random() < .08 else r.choice([0, 1, 2, 3, 5, 8, 17, -1, -2, sizes[0], sizes[0] - 1, sizes[1], sizes[1] - 1]) for _ in range(3)]
            if r.random() < .15:
                near = r.choice([BIG - 1, r.choice(FAR)]) * r.choice([1, -1])
                values = [max(-BIG, min(BIG - 1, near + r.choice([0, 1, -1, 2, -2, 7, -7]))) for _ in values]
            left = [3000]
            def tick():
                left[0] -= 1
                if left[0] < 0: raise Skip
            out, why = "", ""
            try: out = str(names[f"f{k}"](*values, [i * 3 % 11 for i in range(sizes[0])], bytes(i * 7 % 13 for i in range(sizes[1])), tick))
            except Skip: continue
            except Stop as e: why = str(e)
            command = [str(folder / f"p{programs}"), str(k), *map(str, values), *map(str, sizes)]
            try: done = subprocess.run(command, capture_output=True, timeout=20)
            except subprocess.TimeoutExpired: done = None
            calls, failures = calls + 1, failures + (why != "")
            error = done.stderr.decode(errors="replace") if done else "no end"
            if done and done.stdout.decode().strip() == out and done.returncode == (1 if why else 0) and (why in error if why else not error): continue
            bad += 1
            if bad == 1: print(f"WRONG {' '.join(command)}: expected {out or why!r}, got {done and done.stdout[:60]!r}, status {done and done.returncode}, {error[:200]!r}", flush=True)
        wrong += bad > 0
        if not bad: path.unlink()
        if not bad: (folder / f"p{programs}").unlink()
    print(f"bounds seed {o.seed}: {programs} programs, {calls} calls, {failures} ended with a failure, {wrong} wrong")
    return 1 if wrong else 0


if __name__ == "__main__": raise SystemExit(main())
