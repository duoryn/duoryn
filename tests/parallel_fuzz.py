#!/usr/bin/env python3
"""Random types and values go through parallelMap and must come back as map gives them.

    python3 -B tests/parallel_fuzz.py --seconds 45 --seed 1
"""
import argparse, concurrent.futures, os, random, subprocess, tempfile, time
from pathlib import Path

DUO = Path(__file__).resolve().parents[1] / "duoryn"


class Program:
    """A few records and enums, and functions that make values of any type from a number."""

    def __init__(self, rng):
        self.rng, self.lines, self.makers, self.records, self.enums = rng, [], {}, {}, {}
        for i in range(rng.randrange(1, 5)):
            if rng.random() < .35:
                self.enums[f"E{i}"] = [(f"V{k}", [self.type(2) for _ in range(rng.choice([0, 0, 1, 2, 5]))]) for k in range(rng.randrange(1, 6))]
                values = lambda types: "(" + ", ".join(f"a{n}: {t}" for n, t in enumerate(types)) + ")" if types else ""
                self.lines.append(f"enum E{i} {{ " + " ".join(name + values(types) for name, types in self.enums[f"E{i}"]) + " }")
            else:
                self.records[f"R{i}"] = [self.type(2) for _ in range(rng.choice([1, 1, 2, 3, 5, 16, 17, 70]))]
                self.lines.append(f"record R{i} {{ " + ", ".join(f"f{n}: {t}" for n, t in enumerate(self.records[f"R{i}"])) + " }")
        if rng.random() < .3:
            self.records["Tree"] = ["Int", "Text", "List<Tree>"]
            self.lines.append("record Tree { f0: Int, f1: Text, f2: List<Tree> }")

    def type(self, depth):
        named = [*self.records, *self.enums]
        kind = self.rng.choice(["plain", "plain", "plain", *["named"] * (2 if named else 0), *["List", "Option", "Map"] * (depth > 0)])
        if kind == "plain": return self.rng.choice(["Int", "Bool", "Float", "Text", "Bytes", "Decimal"])
        if kind == "named": return self.rng.choice(named)
        if kind == "Map": return f"Map<{self.rng.choice(['Text', 'Int'])}, {self.type(depth - 1)}>"
        return f"{kind}<{self.type(depth - 1)}>"

    def maker(self, t):
        """The name of a function from Int to this type. Its values differ with the number."""
        if t in self.makers: return self.makers[t]
        name = self.makers[t] = f"make{len(self.makers)}"
        r, salt = self.rng, self.rng.randrange(1000)
        inner = lambda t, x: f"{self.maker(t)}({x})"
        if t == "Int": body = f"[0, n, -n, 9223372036854775807, n * {salt}, 0 - 9223372036854775807 - 1][n % 6]"
        elif t == "Bool": body = f"(n + {salt}) % 3 == 0"
        elif t == "Float": body = f"[0.0, -0.0, toFloat(n) / 7.0, 1.0 / 0.0, 0.0 / 0.0, 5e-324, toFloat(n) * 1e300][(n + {salt}) % 7]"
        elif t == "Text": body = f"[\"\", \"ä€\", \"x\".repeat(n * 37 % 300), intText(n), \"\\\"\\u0000\\n\"][(n + {salt}) % 5]"
        elif t == "Bytes": body = f"[bytes(0), bytes(n % 9 * 50, n % 256), \"ab\".asBytes()][(n + {salt}) % 3]"
        elif t == "Decimal":
            self.lines.append(f"fn {name}(n: Int) -> Decimal {{ let all: List<Decimal> = [0.00, 1.5, -12345678901234567890.123, decimalOf(n), 0.0000000000000000000000001] return all[(n + {salt}) % 5] }}")
            return name
        elif t == "Tree": body = f"Tree {{ f0: n, f1: intText(n), f2: if n > 0 && n < 100000 {{ [{name}(n / 3), {name}(n / 5)] }} else {{ [] }} }}"
        elif t in self.records: body = f"{t} {{ " + ", ".join(f"f{i}: {inner(f, f'n + {i}')}" for i, f in enumerate(self.records[t])) + " }"
        elif t in self.enums:
            made = [f"{t}.{v}" + ("(" + ", ".join(inner(f, f"n + {i}") for i, f in enumerate(types)) + ")" if types else "") for v, types in self.enums[t]]
            body = f"match (n + {salt}) % {len(made)} {{ " + " ".join(f"{i} {{ {m} }}" for i, m in enumerate(made[:-1])) + f" else {{ {made[-1]} }} }}" if len(made) > 1 else made[0]
        elif t.startswith("List<"):
            self.lines.append(f"fn {name}(n: Int) -> {t} {{ var out = emptyList<{t[5:-1]}>() for i in 0..(n + {salt}) % {r.choice([2, 4, 4, 20])} {{ out.push({inner(t[5:-1], 'n + i')}) }} return out }}")
            return name
        elif t.startswith("Option<"): body = f"if (n + {salt}) % 3 == 0 {{ None }} else {{ Some({inner(t[7:-1], 'n')}) }}"
        elif t.startswith("Result<"): body = f"if (n + {salt}) % 3 == 0 {{ Err(\"no \" + intText(n)) }} else {{ Ok({inner(t[7:-1], 'n')}) }}"
        else:
            key, value = t[4:-1].split(", ", 1)
            keys = "intText(i * 7)" if key == "Text" else "i * 7 - 9"
            self.lines.append(f"fn {name}(n: Int) -> {t} {{ var m = emptyMap<{key}, {value}>() for i in 0..(n + {salt}) % 6 {{ m[{keys}] = {inner(value, 'n + i')} }} if n % 4 == 0 {{ m.remove({keys.replace('i', '1', 1) if key == 'Int' else 'intText(7)'}) }} return m }}")
            return name
        self.lines.append(f"fn {name}(n: Int) -> {t} {{ return {body} }}")
        return name

    def same(self, t, a, b, depth=0):
        """An expression that compares two values bit by bit, also those that are no numbers."""
        self.used = getattr(self, "used", {})
        if t in self.used: return f"{self.used[t]}({a}, {b})"
        name = self.used[t] = f"same{len(self.used)}"
        if t == "Float": body = "return floatBits(a) == floatBits(b)"
        elif t in ("Int", "Bool", "Text", "Bytes", "Decimal"): body = "return a == b"
        elif t in self.records: body = "return " + (" && ".join(self.same(f, f"a.f{i}", f"b.f{i}") for i, f in enumerate(self.records[t])) or "true")
        elif t in self.enums:
            body = "match a { "
            for v, types in self.enums[t]:
                left, right = (("(" + ", ".join(f"{s}{i}" for i in range(len(types))) + ")") if types else "" for s in "xy")
                inside = " && ".join(self.same(f, f"x{i}", f"y{i}") for i, f in enumerate(types)) or "true"
                body += f"{v}{left} {{ match b {{ {v}{right} {{ return {inside} }} " + ("else { return false } " if len(self.enums[t]) > 1 else "") + "} } "
            body += "}"
        elif t.startswith("List<"): body = f"if a.len != b.len {{ return false }} for i in 0..a.len {{ if !{self.same(t[5:-1], 'a[i]', 'b[i]')} {{ return false }} }} return true"
        elif t.startswith("Option<"): body = f"match a {{ Some(x) {{ match b {{ Some(y) {{ return {self.same(t[7:-1], 'x', 'y')} }} None {{ return false }} }} }} None {{ return b.isNone() }} }}"
        elif t.startswith("Result<"): body = f"match a {{ Ok(x) {{ match b {{ Ok(y) {{ return {self.same(t[7:-1], 'x', 'y')} }} Err(_) {{ return false }} }} }} Err(x) {{ match b {{ Ok(_) {{ return false }} Err(y) {{ return x == y }} }} }} }}"
        else:
            value = t[4:-1].split(", ", 1)[1]
            body = f"if a.keys() != b.keys() {{ return false }} for k in a.keys() {{ if !{self.same(value, 'a[k]', 'b[k]')} {{ return false }} }} return true"
        self.lines.append(f"fn {name}(a: {t}, b: {t}) -> Bool {{ {body} }}")
        return f"{name}({a}, {b})"

    def source(self):
        checks = []
        for i in range(4):
            t = self.type(3)
            if self.rng.random() < .2: t = f"Result<{t}>"
            f, count, base = self.maker(t), self.rng.choice([1, 2, 30, 200]), self.rng.randrange(60)
            checks.append(f"    var n{i} = emptyList<Int>() for i in 0..{count} {{ n{i}.push(i + {base}) }}\n"
                          f"    let got{i} = n{i}.parallelMap({f})?\n    let want{i} = n{i}.map({f})\n    if got{i}.len != {count} {{ print(\"WRONG length {t}\") }}\n"
                          f"    for i in 0..{count} {{ if !{self.same(t, f'got{i}[i]', f'want{i}[i]')} {{ print(\"WRONG {t}\", i) }} }}")
        body = "\n".join(checks)
        return "use decimal\n" + "\n".join(self.lines) + "\nfn work() -> Result<Bool> uses console {\n" + body + "\n    return Ok(true)\n}\nfn main() uses console {\n    let before = memoryLive()\n    print(work()?)\n    print(memoryLive() - before)\n}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=45)
    parser.add_argument("--seed", type=int, default=random.randrange(10**6))
    args = parser.parse_args()
    end, count, wrong, seed = time.monotonic() + args.seconds, 0, 0, args.seed * 100000
    with tempfile.TemporaryDirectory() as tmp:
        def one(seed):
            source, program = Path(tmp) / f"p{seed}.duo", Path(tmp) / f"p{seed}"
            source.write_text(Program(random.Random(seed)).source())
            done = subprocess.run([DUO, "build", source, "-o", program], capture_output=True, text=True)
            if not done.returncode: done = subprocess.run([program], capture_output=True, text=True, timeout=120)
            # Many levels of lists can make values of gigabytes.
            fine = done.returncode == 0 and done.stdout == "true\n0\n" or "too large together" in done.stderr
            if fine:
                source.unlink()
                program.unlink()
            return "" if fine else f"seed {seed}: status {done.returncode}, {(done.stdout + done.stderr)[-600:]}\n{source.read_text()[:3000]}"
        with concurrent.futures.ThreadPoolExecutor(max(1, len(os.sched_getaffinity(0)) // 2)) as pool:
            while time.monotonic() < end and not wrong:
                for problem in pool.map(one, range(seed, seed + 32)):
                    count += 1
                    if problem:
                        wrong += 1
                        if wrong == 1: print(problem)
                seed += 32
    print(f"parallel seed {args.seed}: {count} programs, {wrong} wrong")
    return wrong > 0


if __name__ == "__main__": raise SystemExit(main())
