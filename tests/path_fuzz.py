#!/usr/bin/env python3
"""Random programs that read and change paths such as v.items[i].price. Python computes what they must print.

    python3 tests/path_fuzz.py --seed 1 --seconds 60
"""
import argparse, copy, os, pathlib, random, re, subprocess, tempfile, time
from unused import agrees, quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Program:
    def __init__(self, rng):
        self.r, self.records, self.lines, self.out, self.n, self.fails = rng, [], [], [], 0, None
        for k in range(rng.randint(1, 4)):
            fields = [(f"f{i}", self.type(2, k)) for i in range(rng.choice([1, 1, 2, 3, 4]))]
            self.records.append(fields)
        self.vars = {}      # name: [type, value, writable]

    def type(self, depth, records):
        k = self.r.random()
        if depth and k < .4: return ("list", self.type(depth - 1, records))
        if records and k < .7: return ("rec", self.r.randrange(records))
        return self.r.choice(["Int", "Int", "Bool", "Text", "Bytes"])

    def name(self, t):
        return t if isinstance(t, str) else f"List<{self.name(t[1])}>" if t[0] == "list" else f"R{t[1]}"

    def value(self, t, depth=0):
        r = self.r
        if t == "Int": return r.choice([0, 1, 2, -1, r.randrange(-99, 99), 2 ** 62])
        if t == "Bool": return r.random() < .5
        if t == "Text": return r.choice(["", "a", "bc", "long enough for a block of its own", "ä€"])
        if t == "Bytes": return bytes(r.choice([b"", b"xyz", b"0123456789" * 3]))
        if t[0] == "list": return [self.value(t[1], depth + 1) for _ in range(r.choice([0, 1, 2, 3, 3] if depth else [1, 2, 3, 4]))]
        return {f: self.value(ft, depth + 1) for f, ft in self.records[t[1]]}

    def code(self, t, v):
        if t == "Int": return str(v)
        if t == "Bool": return str(v).lower()
        if t == "Text": return f'"{v}"'
        if t == "Bytes": return f'"{v.decode()}".asBytes()'
        if t[0] == "list": return "[" + ", ".join(self.code(t[1], x) for x in v) + "]" if v else f"emptyList<{self.name(t[1])}>()"
        return f"R{t[1]} {{ " + ", ".join(f"{f}: {self.code(ft, v[f])}" for f, ft in self.records[t[1]]) + " }"

    def index(self, n, depth):
        """Code and value of an index below n."""
        r, i = self.r, self.r.randrange(n)
        k = r.random()
        if k < .15: return str(i), i
        if k < .3:
            name = r.choice(list(self.known))
            return (f"{name} + {i - self.known[name]}" if i >= self.known[name] else f"{name} - {self.known[name] - i}"), i
        if k < .45: return f"same({i})", i
        if k < .6 and depth:
            # The size of the whole variable, also as its last use
            name = r.choice(list(self.vars))
            size = self.size(self.vars[name][1])
            return f"size{self.short(self.vars[name][0])}({name}) - {size - i}" if size >= i else f"size{self.short(self.vars[name][0])}({name}) + {i - size}", i
        if k < .8 and depth:
            found = self.walk(depth - 1, {"Int"})
            if found and abs(found[2]) < 1000: return f"{found[0]} + {i - found[2]}" if i >= found[2] else f"{found[0]} - {found[2] - i}", i
        return f"one + {i - 1}" if i else "one - 1", i

    @staticmethod
    def short(t): return re.sub(r"\W", "", t if isinstance(t, str) else str(t).replace("rec", "R").replace("list", "L"))

    def size(self, v):
        return len(v.encode() if isinstance(v, str) else v) if not isinstance(v, (int, bool)) else 1

    def walk(self, depth, want=None, writable=False):
        """A random path: code, type, value and the place that holds it."""
        r = self.r
        for _ in range(8):
            names = [n for n in self.vars if not writable or self.vars[n][2]]
            if not names: return None
            name = r.choice(names)
            t, v, _ = self.vars[name]
            code, place = name, (self.vars[name], 1)
            for _ in range(r.randint(1, 6)):
                if t == "Text" or t == "Bytes" or t[0] == "list":
                    n = self.size(v)
                    if (r.random() < .2 or t == "Text") and not writable:
                        code, t, v, place = code + ".len", "Int", n, None
                        break
                    if t == "Text" or not n or t == "Bytes" and writable: break
                    text, i = self.index(n, depth)
                    code, place = f"{code}[{text}]", (v, i)
                    t, v = ("Int", v[i]) if t == "Bytes" else (t[1], v[i])
                elif t[0] == "rec":
                    f, ft = r.choice(self.records[t[1]])
                    code, t, place, v = f"{code}.{f}", ft, (v, f), v[f]
                else: break
            if (want is None or t in want) and code != name and place != (self.vars[name], 1) or writable and place: return code, t, v, place
        return None

    def say(self, code, v):
        self.lines.append(f"print({code})")
        self.out.append(str(v).lower() if isinstance(v, bool) else str(v))

    def show(self, code, t, v):
        if self.plain(t):
            self.lines.append(f"print(toJson({code}))")
            self.out.append(self.json(t, v))
        elif t == "Bytes" or t[0] == "list": self.say(f"{code}.len", len(v))

    def plain(self, t):
        return t != "Bytes" and (isinstance(t, str) or (self.plain(t[1]) if t[0] == "list" else all(self.plain(ft) for _, ft in self.records[t[1]])))

    def json(self, t, v):
        if t == "Text": return f'"{v}"'
        if t == "Bool": return str(v).lower()
        if t == "Int": return str(v)
        if t[0] == "list": return "[" + ",".join(self.json(t[1], x) for x in v) + "]"
        return "{" + ",".join(f'"{f}":{self.json(ft, v[f])}' for f, ft in self.records[t[1]]) + "}"

    def step(self):
        r = self.r
        k = r.random()
        if k < .5:
            found = self.walk(2, {"Int", "Bool", "Text"})
            if found: self.say(found[0], found[2])
        elif k < .6:
            a, b = self.walk(1, {"Int"}), self.walk(1, {"Int"})
            if a and b and abs(a[2]) < 10 ** 6 and abs(b[2]) < 10 ** 6: self.say(*r.choice([(f"{a[0]} * 3 + {b[0]}", a[2] * 3 + b[2]), (f"{a[0]} < {b[0]}", a[2] < b[2]), (f"{a[0]} - {b[0]} == 0 || {a[0]} > 5", a[2] == b[2] or a[2] > 5)]))
        elif k < .75:
            found = self.walk(2)
            if found and not isinstance(found[1], str):
                self.n += 1
                writable = r.random() < .5
                self.lines.append(f"{'var' if writable else 'let'} x{self.n} = {found[0]}")
                self.vars[f"x{self.n}"] = [found[1], copy.deepcopy(found[2]), writable]
        elif k < .87:
            found = self.walk(1, writable=True)
            if found and found[3]:
                code, t, _, (holder, key) = found
                new = self.value(t, 1)
                self.lines.append(f"{code} = {self.code(t, new)}")
                holder[key] = new
        elif k < .95:
            name = r.choice(list(self.vars))
            t, v, _ = self.vars[name]
            self.show(name, t, v)
        else:
            # A loop over a list behind a path
            found = self.walk(1)
            if found and found[1][0] == "list" and found[1][1] in ("Int", "Bool", "Text") and "[" not in found[0]:
                item = found[1][1]
                self.n += 1
                self.lines.append(f"for i{self.n} in 0..{found[0]}.len {{ print({found[0]}[i{self.n}]) }}")
                self.out += [str(x).lower() if item == "Bool" else str(x) for x in found[2]]

    def source(self):
        r = self.r
        first = ("rec", len(self.records) - 1)
        # Some constants are single literals, some known to the compiler, the rest is worked out by the program.
        constants, self.known = "", {}
        for k in range(r.randint(1, 4)):
            a, b = r.randrange(1, 40), r.randrange(1, 9)
            code, value = r.choice([(str(a), a), (f"{a} * {b}", a * b), (f"{a} - {b}", a - b), (f"-{b}", -b), (f"{a} / {b} + 1", a // b + 1)] + [(f"{name} * 2", 2 * x) for name, x in self.known.items()] + [(f"{name} % 7", x % 7) for name, x in self.known.items() if x >= 0])
            constants += f"const N{k}{r.choice(['', ': Int'])} = {code}\n"
            self.known[f"N{k}"] = value
        for k in range(r.randint(0, 3)):
            t = r.choice([first, ("list", first), self.type(2, len(self.records)), ("list", "Text"), ("list", ("list", "Int"))])
            self.vars[f"C{k}"] = [t, self.value(t), False]
            constants += f"const C{k}: {self.name(t)} = {self.code(t, self.vars[f'C{k}'][1])}\n"
        ready = " + ".join(f"size{self.short(t)}({name})" for name, (t, _, _) in self.vars.items()) or "0"
        self.vars["v"] = [first, self.value(first), True]
        second = ("list", first)
        self.vars["w"] = [second, self.value(second), False]
        given = self.code(second, self.vars["w"][1])
        start = self.code(first, self.vars["v"][1])
        for _ in range(r.randint(8, 40)): self.step()
        # The last line of some programs reads behind the end.
        if r.random() < .15:
            for _ in range(20):
                found = self.walk(1)
                if found and found[1] != "Text" and (found[1] == "Bytes" or found[1][0] == "list"):
                    self.fails = f"{found[0]}[{self.size(found[2])}]"
                    break
        sizes = {self.short(t): t for t, _, _ in self.vars.values()}
        code = "".join(f"record R{k} {{ " + ", ".join(f"{f}: {self.name(t)}" for f, t in fields) + " }\n" for k, fields in enumerate(self.records))
        code = constants + code if r.random() < .5 else code + constants
        code += "fn same(n: Int) -> Int { return n }\n"
        for key, t in sizes.items():
            body = "return 1" if t in ("Int", "Bool") else "return v.len" if t in ("Text", "Bytes") or t[0] == "list" else f"return {len(self.records[t[1]])}"
            code += f"fn size{key}(v: {self.name(t)}) -> Int {{ {body} }}\n"
        code += f"fn work(w: {self.name(second)}, one: Int) {{\n    var v = {start}\n"
        code += "".join(f"    {line}\n" for line in self.lines)
        if self.fails: code += f"    let last = {self.fails}\n    print(\"never\")\n"
        code += "}\n" + f"fn main() uses console {{\n    assert({ready} >= 0)\n    let before = memoryLive()\n    work({given}, 1)\n    print(memoryLive() - before)\n}}\n"
        if not self.fails: self.out.append("0")
        return code


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end, count, wrong = random.Random(a.seed), time.monotonic() + a.seconds, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic() < end and wrong < 5:
            seed = rng.randrange(2 ** 60)
            q = Program(random.Random(seed))
            code = q.source()
            file = pathlib.Path(folder) / "p.duo"
            # Sometimes with the unused names, which the compiler has to find.
            if count % 8 == 0:
                file.write_text(code)
                wrong += not agrees(compiler, file)
            file.write_text(quiet(code))
            got = subprocess.run([compiler, "run", str(file)], capture_output=True, timeout=30)
            want = "".join(x + "\n" for x in q.out)
            ok = got.stdout.decode(errors="replace") == want
            if q.fails: ok = ok and got.returncode == 1 and re.search(rb"p\.duo:%d: (index|byte index|list index)" % (code[:code.index("    let last = ")].count("\n") + 1), got.stderr) is not None
            else: ok = ok and got.returncode == 0
            count += 1
            if not ok:
                wrong += 1
                keep = pathlib.Path(tempfile.gettempdir()) / f"path-{seed}.duo"
                keep.write_text(quiet(code))
                a_, b_ = want.split("\n"), got.stdout.decode(errors="replace").split("\n")
                at = next((i for i, (x, y) in enumerate(zip(a_, b_)) if x != y), min(len(a_), len(b_)))
                print("WRONG", keep, "status", got.returncode, got.stderr.decode(errors="replace")[:300], "line", at + 1, "expected", a_[at:at + 1], "got", b_[at:at + 1])
    print(f"path shard {a.seed}: {count} programs, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
