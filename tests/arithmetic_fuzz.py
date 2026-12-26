#!/usr/bin/env python3
"""Random functions that calculate with fields, items, bytes and calls. Python computes every result and the places of every failure.

    python3 tests/arithmetic_fuzz.py --seed 1 --seconds 60
"""
import argparse, copy, math, os, pathlib, random, struct, subprocess, tempfile, time
from unused import quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
BIG = 2 ** 63
SCALARS = ["Int", "Int", "Float", "Float", "Bool"]


class Stop(Exception): """A failure of the program."""
class Skip(Exception): """Python cannot tell what must happen."""
class Return(Exception): """The result of a function."""


def whole(n):
    if not -BIG <= n < BIG: raise Stop("integer overflow, the result needs more than 64 bits")
    return n


def divide(a, b):
    if b == 0: raise Stop("division by zero")
    q = abs(a) // abs(b)
    return whole(q if (a < 0) == (b < 0) else -q)


def rest(a, b):
    if b == 0: raise Stop("division by zero")
    if a == -BIG: raise Skip
    return int(math.copysign(1, a)) * (abs(a) % abs(b))


def quotient(a, b):
    if b != 0: return a / b
    return math.nan if a == 0 or a != a else math.copysign(math.inf, a) * math.copysign(1, b)


def word(n):
    """The lower 64 bits as a number with a sign."""
    return (n + BIG) % 2 ** 64 - BIG


# Operations on the bits of words, which never fail
WORDS = {"bitAnd": lambda a, b: a & b, "bitOr": lambda a, b: a | b, "bitXor": lambda a, b: a ^ b, "wrapAdd": lambda a, b: word(a + b), "wrapSub": lambda a, b: word(a - b),
         "wrapMul": lambda a, b: word(a * b), "mulHigh": lambda a, b: a * b >> 64, "shiftLeft": lambda a, n: word(a << n) if 0 <= n < 64 else 0,
         "shiftRight": lambda a, n: word(a % 2 ** 64 >> n) if 0 <= n < 64 else 0, "shiftRightSigned": lambda a, n: a >> (n if 0 <= n < 64 else 63)}
INT = {"+": lambda a, b: whole(a + b), "-": lambda a, b: whole(a - b), "*": lambda a, b: whole(a * b), "/": divide, "%": rest}
FLOAT = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b, "/": quotient}
COMPARE = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}
RANK = {"*": 6, "/": 6, "%": 6, "+": 5, "-": 5, "<": 4, "<=": 4, ">": 4, ">=": 4, "==": 3, "!=": 3, "&&": 2, "||": 1}


class Program:
    def __init__(self, rng):
        self.r, self.lines, self.functions, self.at, self.trace, self.steps, self.nested = rng, [], [], 0, [], 0, False
        self.records = []
        self.lines.append("enum Color { Red Green Blue }")
        # Every variant of the second enum has its values.
        self.variants = [(f"V{i}", [rng.choice(["Int", "Float", "Text", ("list", "Int")]) for _ in range(rng.choice([0, 1, 1, 2, 3]))]) for i in range(rng.randint(2, 4))]
        self.lines.append("enum Shape { " + " ".join(n + ("(" + ", ".join(f"w{i}: {self.name(t)}" for i, t in enumerate(ts)) + ")" if ts else "") for n, ts in self.variants) + " }")
        for k in range(rng.randint(1, 3)):
            kinds = ["Int", "Int", "Float", "Float", "Bool", "Text", "Color", "Shape", ("option", "Int"), ("option", "Text")] + ([("list", "Int"), ("list", "Float"), "Bytes", ("rec", 0), ("list", ("rec", 0))] if k else [])
            self.records.append([(f"{rng.choice('abcxyz')}{i}", rng.choice(kinds)) for i in range(rng.randint(1, 9))])
            self.lines.append(f"record R{k} {{ " + ", ".join(f"{f}: {self.name(t)}" for f, t in self.records[k]) + " }")
        self.lines += ["", "fn bitsOf(x: Float) -> Int {", "    if x != x { return 0 - 1 }", "    return floatBits(x)", "}", ""]
        self.again = None
        for k in range(rng.randint(4, 11)):
            if rng.random() < .2: self.recursion(k)
            else: self.function(k)
        self.main()

    def name(self, t): return t if isinstance(t, str) else f"R{t[1]}" if t[0] == "rec" else {"list": "List", "option": "Option"}[t[0]] + f"<{self.name(t[1])}>"

    def type(self):
        r = self.r
        return r.choice(["Int", "Int", "Float", "Float", "Bool", "Text", "Bytes", "Color", "Shape", ("option", r.choice(["Int", "Float", "Text", ("rec", r.randrange(len(self.records)))])), ("list", "Int"), ("list", "Float"), ("list", ("rec", r.randrange(len(self.records))))] + [("rec", k) for k in range(len(self.records))] * 2)

    # Values

    def value(self, t):
        r = self.r
        if t == "Int": return r.choice([0, 1, 2, 3, 5, 7, 10, 100, 255, -1, -2, -9, r.randrange(-1000, 1000), r.randrange(-1000, 1000), 2 ** 31, -2 ** 33, 2 ** 62, BIG - 1])
        if t == "Float": return r.choice([0.0, 1.0, 0.5, 2.0, -1.5, 0.1, 3.25, 100.125, -7.0, 1e10, 1e-9, r.uniform(-100, 100)])
        if t == "Bool": return r.random() < .5
        if t == "Text": return r.choice(["", "a", "bc", "abc", "a text of more bytes than fit inline"])
        if t == "Bytes": return bytes(r.choice([b"a", b"xyz", b"0123456789" * 3, b"\x07" * 9000 + b"\xc8" * 9000]))
        if t == "Color": return r.choice(["Red", "Green", "Blue"])
        if t == "Shape":
            n, types = r.choice(self.variants)
            return (n, *[self.value(x) for x in types])
        if t[0] == "option": return () if r.random() < .3 else (self.value(t[1]),)
        if t[0] == "list": return [self.value(t[1]) for _ in range(r.choice([1, 2, 3, 4, 5]))]
        return {f: self.value(ft) for f, ft in self.records[t[1]]}

    def text(self, t, v, placed=False):
        if t == "Int": return str(v) if v >= 0 else f"(0 - {-v})" if self.r.random() < .5 else str(v)
        if t == "Float": return repr(v) if "e" not in repr(v) else f"{v:.20f}".rstrip("0") + "0"
        if t == "Bool": return str(v).lower()
        if t == "Text": return f'"{v}"'
        if t == "Bytes": return "(bytes(9000, 7) + bytes(9000, 200))" if len(v) > 100 else f'"{v.decode()}".asBytes()'
        if t == "Color": return f"Color.{v}"
        if t == "Shape": return f"Shape.{v[0]}" + ("(" + ", ".join(self.text(x, y, True) for x, y in zip(dict(self.variants)[v[0]], v[1:])) + ")" if len(v) > 1 else "")
        if t[0] == "option": return f"Some({self.text(t[1], v[0], placed)})" if v else "None" if placed else f"None<{self.name(t[1])}>()"
        if t[0] == "list": return "[" + ", ".join(self.text(t[1], x, placed) for x in v) + "]"
        return f"R{t[1]} {{ " + ", ".join(f"{f}: {self.text(ft, v[f], True)}" for f, ft in self.records[t[1]]) + " }"

    # Expressions are a text, a function of the variables and a rank. Operands of a lower rank need parentheses.

    @staticmethod
    def inside(e, rank): return e[0] if e[2] >= rank else f"({e[0]})"

    def step(self):
        self.steps += 1
        if self.steps > 20000: raise Skip

    def paths(self, want, depth=2):
        """All places of the type in the variables, as text, function and the type on the way."""
        found = []
        def walk(code, run, t, depth):
            if t == want: found.append((code, run, 9))
            if depth == 0: return
            if not isinstance(t, str) and t[0] == "rec":
                for f, ft in self.records[t[1]]: walk(f"{code}.{f}", lambda env, run=run, f=f: run(env)[f], ft, depth - 1)
            elif t in ("Text", "Bytes") or t[0] == "list":
                if want == "Int": found.append((f"{code}.len", lambda env: len(run(env)), 9))
                if t != "Text": self.item(code, run, t, depth, walk)
        for n, t in self.scope.items(): walk(n, lambda env, n=n: env[n], t, depth)
        return found

    def item(self, code, run, t, depth, walk):
        r = self.r
        if r.random() < .5 or self.nested:
            i = r.choice([0, 0, 0, 1, 2])
            index, at = str(i), lambda env: i
        else:
            self.nested = True
            e = self.expression("Int", r.choice([0, 0, 1]))
            self.nested = False
            index = f"({self.inside(e, 6)} % {code}.len + {code}.len) % {code}.len"
            at = lambda env: (rest(e[1](env), len(run(env))) + len(run(env))) % len(run(env))
        def get(env):
            v, i = run(env), at(env)
            what, whole, unit = ("byte", "buffer", "byte") if t == "Bytes" else ("list", "list", "item")
            if i >= len(v): raise Stop(f"{what} index {i} outside range, the {whole} has {len(v)} {unit}{'' if len(v) == 1 else 's'}")
            return v[i]
        walk(f"{code}[{index}]", get, "Int" if t == "Bytes" else t[1], depth - 1)

    def expression(self, t, depth):
        r = self.r
        if depth <= 0 or r.random() < .3:
            found = self.paths(t) if r.random() < .75 else []
            if found: return r.choice(found)
            v = self.value(t)
            return self.text(t, v), lambda env: v, 9 if t != "Int" or v >= 0 else 0
        short = [f for f in self.functions if f["short"] and f["result"] == t]
        if short and r.random() < .15: return self.call(r.choice(short), depth)
        if self.again and self.again["result"] == t and r.random() < .3:
            f, less = self.again, r.choice([1, 1, 2])
            args = [(f"n - {less}", lambda env: env["n"] - less, 0)] + [self.expression(x, depth - 1) for _, x in f["params"][1:]]
            return f"{f['name']}({', '.join(a[0] for a in args)})", lambda env: self.enter(f, [a[1](env) for a in args]), 9
        k = r.random()
        if k < .16:
            f = self.pick(t)
            if f: return self.call(f, depth)
        if k < .2:
            e = self.chosen(t, depth)
            if e: return e
        if k < .24:
            c, a, b = self.expression("Bool", depth - 1), self.expression(t, depth - 1), self.expression(t, depth - 1)
            return f"(if {c[0]} {{ {a[0]} }} else {{ {b[0]} }})", lambda env: a[1](env) if c[1](env) else b[1](env), 9
        if t == "Int":
            if k < .3: return self.folded(t, depth)
            if k < .36:
                a, b, f = self.expression(t, depth - 1), self.expression(t, depth - 1), r.choice(["min", "max"])
                return f"{f}({a[0]}, {b[0]})", lambda env: (min if f == "min" else max)(a[1](env), b[1](env)), 9
            if k < .4:
                a = self.expression(t, depth - 1)
                return f"abs({a[0]})", lambda env: whole(abs(a[1](env))), 9
            if k < .5:
                a, f = self.expression(t, depth - 1), r.choice([*WORDS, "swapBytes"])
                if f == "swapBytes": return f"swapBytes({a[0]})", lambda env: int.from_bytes(a[1](env).to_bytes(8, "little", signed=True), "big", signed=True), 9
                n = r.randrange(-1, 66)
                b = (self.text(t, n), lambda env: n, 9) if f.startswith("shift") and r.random() < .7 else self.expression(t, depth - 1)
                def run(env):
                    self.step()
                    x = a[1](env)
                    return WORDS[f](x, b[1](env))
                return f"{f}({a[0]}, {b[0]})", run, 9
            return self.binary(r.choice("++--**/%"), t, INT, depth)
        if t == "Float":
            if k < .3: return self.folded(t, depth)
            if k < .37:
                a = self.expression("Int", depth - 1)
                return f"toFloat({a[0]})", lambda env: float(a[1](env)), 9
            if k < .43:
                a = self.expression(t, depth - 1)
                return f"sqrt({a[0]})", lambda env: math.sqrt(a[1](env)) if a[1](env) >= 0 else math.nan if a[1](env) != 0 else a[1](env), 9
            return self.binary(r.choice("++--**/"), t, FLOAT, depth)
        if t == "Bool":
            if k < .32:
                a = self.expression(t, depth - 1)
                return f"!{self.inside(a, 9)}", lambda env: not a[1](env), 8
            if k < .5:
                a, b, op = self.expression(t, depth - 1), self.expression(t, depth - 1), r.choice(["&&", "||"])
                both = (lambda env: a[1](env) and b[1](env)) if op == "&&" else (lambda env: a[1](env) or b[1](env))
                return f"{self.inside(a, RANK[op])} {op} {self.inside(b, RANK[op] + 1)}", both, RANK[op]
            if k < .55: return self.folded(t, depth)
            return self.binary(r.choice(list(COMPARE)), r.choice(["Int", "Int", "Float", "Float", "Text"]), COMPARE, depth)
        return self.expression(t, 0)

    def chosen(self, t, depth):
        """A match over an enum or an option, or getOr."""
        r = self.r
        options = [(e, kind) for kind in ["Int", "Float", "Text"] + [("rec", k) for k in range(len(self.records))] for e in self.paths(("option", kind))]
        found = options + [(e, "Color") for e in self.paths("Color")] + [(e, "Shape") for e in self.paths("Shape")] * 2
        if not found: return None
        e, kind = r.choice(found)
        if (e, kind) in options:
            if kind == t and r.random() < .4:
                b = self.expression(t, depth - 1)
                return f"{e[0]}.getOr({b[0]})", lambda env: e[1](env)[0] if e[1](env) else b[1](env), 9
            arms = [("Some", [kind]), ("None", [])]
        elif kind == "Color": arms = [("Red", []), ("Green", []), ("Blue", [])]
        else: arms = list(self.variants)
        r.shuffle(arms)
        parts, runs = [], {}
        for n, types in arms:
            names = []
            for x in types:
                self.fresh += 1
                names.append("_" if r.random() < .2 else f"v{self.fresh}")
                if names[-1] != "_": self.scope[names[-1]] = x
            b = self.expression(t, depth - 1)
            for x in names: self.scope.pop(x, None)
            parts.append(n + (f"({', '.join(names)})" if names else "") + f" {{ {b[0]} }}")
            runs[n] = names, b[1]
        def run(env):
            self.step()
            v = e[1](env)
            if (e, kind) in options: v = ("Some", v[0]) if v else ("None",)
            if kind == "Color": v = (v,)
            names, b = runs[v[0]]
            return b({**env, **dict(zip(names, v[1:]))})
        return f"(match {e[0]} {{ {' '.join(parts)} }})", run, 9

    def binary(self, op, t, table, depth):
        a, b, f = self.expression(t, depth - 1), self.expression(t, depth - 1), table[op]
        if op in "/%" and t == "Int":
            v = self.r.choice([1, 2, 3, 7, 8, 10, 1000])
            if self.r.random() < .8: b = (str(v), lambda env: v, 9)
        def run(env):
            self.step()
            x = a[1](env)
            return f(x, b[1](env))
        # Comparisons cannot stand in a row.
        return f"{self.inside(a, RANK[op] + (table is COMPARE))} {op} {self.inside(b, RANK[op] + 1)}", run, RANK[op]

    def folded(self, t, depth):
        """A sum, a number or a test over the items of a list."""
        lists = [(e, kind) for kind in [("list", "Int"), ("list", "Float")] + [("list", ("rec", k)) for k in range(len(self.records))] for e in self.paths(kind)]
        if not lists: return self.expression(t, 0)
        items, kind = self.r.choice(lists)
        name = "any" if t == "Bool" else "count" if t == "Int" and self.r.random() < .4 else "sum"
        fits = [f for f in self.functions if f["result"] == (t if name == "sum" else "Bool") and [x for _, x in f["params"]] == [kind[1]]]
        if fits and self.r.random() < .7:
            f, n = self.r.choice(fits), ""
            e = f["name"], lambda env: self.enter(f, [env[""]])
        else:
            self.fresh += 1
            n = f"v{self.fresh}"
            self.scope[n] = kind[1]
            e = self.expression(t if name == "sum" else "Bool", depth - 1)
            del self.scope[n]
        def run(env):
            total = 0.0 if t == "Float" else 0
            for item in items[1](env):
                self.step()
                v = e[1]({**env, n: item})
                if name == "any":
                    if v: return True
                elif name == "count": total += bool(v)
                else: total = whole(total + v) if t == "Int" else total + v
            return False if name == "any" else total
        return f"{items[0]}.{name}({n + ' => ' if n else ''}{e[0]})", run, 9

    def pick(self, t):
        found = [f for f in self.functions if f["result"] == t]
        return self.r.choice(found) if found else None

    def call(self, f, depth):
        args = []
        for n, t in f["params"]:
            found = self.paths(t) if self.r.random() < .8 else []
            args.append(self.r.choice(found) if found else self.expression(t, depth - 1))
        code = ", ".join(a[0] for a in args)
        if args and args[0][2] == 9 and args[0][0][0].isalpha() and self.r.random() < .3: code = f"{args[0][0]}.{f['name']}({', '.join(a[0] for a in args[1:])})"
        else: code = f"{f['name']}({code})"
        return code, lambda env: self.enter(f, [a[1](env) for a in args]), 9

    def enter(self, f, values):
        self.step()
        here = self.at
        self.trace.append(here)
        v = f["run"](values)
        self.trace.pop()
        self.at = here
        return v

    # Functions

    def function(self, k):
        r = self.r
        names = r.sample(["a", "b", "c", "p", "q", "xs", "data", "item"], r.choice([0, 1, 1, 2, 2, 2, 3, 4]))
        f = {"name": f"f{k}", "params": [(n, self.type()) for n in names], "result": r.choice(SCALARS + ["Text"]), "short": k < 6 and names != []}
        # Short functions often give back what they got.
        if f["short"]:
            f["params"] = [(n, r.choice(SCALARS)) for n in names]
            f["result"] = r.choice(f["params"])[1]
        self.scope, self.fresh, self.writable = dict(f["params"]), 0, []
        head = f"fn {f['name']}(" + ", ".join(f"{n}: {self.name(t)}" for n, t in f["params"]) + f") -> {f['result']} {{"
        style = r.random()
        if style < .45 or f["short"] and style < .75:
            line = len(self.lines) + 1
            e = self.expression(f["result"], r.choice([0, 0, 1] if f["short"] else [1, 1, 2, 2, 3]))
            self.lines.append(f"{head} return {e[0]} }}")
            body = [self.give(line, e)]
        else:
            self.lines.append(head)
            body = []
            if style < .75: self.steady(body, f["result"])
            else: self.changing(body, f["result"])
            self.lines.append("}")
        def run(values):
            env = dict(zip([n for n, _ in f["params"]], values))
            try:
                for s in body: s(env)
            except Return as e: return e.args[0]
        f["run"] = run
        self.functions.append(f)
        self.lines.append("")

    def recursion(self, k):
        r = self.r
        f = {"name": f"f{k}", "params": [("n", "Int")] + [(n, r.choice(SCALARS)) for n in r.sample(["a", "b", "x"], r.choice([0, 0, 1, 2]))], "result": r.choice(SCALARS), "short": False}
        self.scope, self.fresh, self.writable, body = dict(f["params"]), 0, [], []
        self.lines.append(f"fn {f['name']}(" + ", ".join(f"{n}: {t}" for n, t in f["params"]) + f") -> {f['result']} {{")
        low, end = r.choice([0, 1, 2]), self.expression(f["result"], r.choice([0, 0, 1]))
        first = r.choice([f"if n < {low} {{ return n }}"] if f["result"] == "Int" and r.random() < .4 else [f"if n < {low} {{ return {end[0]} }}"])
        plain = first.endswith("{ return n }")
        line = self.add(first)
        top = self.add(f"if n > {r.choice([5, 6, 7])} {{ return {end[0]} }}")
        most = int(self.lines[-1].split()[3])
        f["run"] = None
        self.again = f
        if r.random() < .3:
            self.fresh += 1
            t = r.choice(SCALARS)
            self.keep(body, f"n{self.fresh}", t, self.expression(t, r.choice([1, 2])), "let")
        if r.random() < .3: self.guard(body, f["result"], 1)
        e = self.expression(f["result"], r.choice([2, 2, 3]))
        self.again = None
        body.append(self.give(self.add(f"return {e[0]}"), e))
        self.lines.append("}")
        def run(values):
            env = dict(zip([n for n, _ in f["params"]], values))
            try:
                self.at = line
                if env["n"] < low: raise Return(env["n"] if plain else end[1](env))
                self.at = top
                if env["n"] > most: raise Return(end[1](env))
                for s in body: s(env)
            except Return as e: return e.args[0]
        f["run"] = run
        self.functions.append(f)
        self.lines.append("")

    def give(self, line, e):
        def run(env):
            self.at = line
            raise Return(e[1](env))
        return run

    def add(self, text, indent=1):
        self.lines.append("    " * indent + text)
        return len(self.lines)

    def steady(self, body, result):
        """Names for values, early returns and a last one."""
        r = self.r
        for _ in range(r.randint(1, 4)):
            if r.random() < .5:
                t = r.choice(SCALARS + ["Text", self.type()])
                e = self.expression(t, r.choice([0, 1, 2]))
                self.fresh += 1
                self.keep(body, f"n{self.fresh}", t, e, "let")
            else: self.guard(body, result, 1)
        self.last(body, result, 1)

    def keep(self, body, n, t, e, word):
        line = self.add(f"{word} {n} = {e[0]}")
        def run(env):
            self.at = line
            env[n] = copy.deepcopy(e[1](env))
        body.append(run)
        self.scope[n] = t

    def guard(self, body, result, indent):
        c, e = self.expression("Bool", self.r.choice([1, 2])), self.expression(result, self.r.choice([0, 1, 2]))
        if self.r.random() < .5:
            line = second = self.add(f"if {c[0]} {{ return {e[0]} }}", indent)
        else:
            line = self.add(f"if {c[0]} {{", indent)
            second = self.add(f"return {e[0]}", indent + 1)
            self.add("}", indent)
        def run(env):
            self.at = line
            if c[1](env): self.give(second, e)(env)
        body.append(run)

    def last(self, body, result, indent):
        e = self.expression(result, self.r.choice([1, 2, 3]))
        body.append(self.give(self.add(f"return {e[0]}", indent), e))

    def changing(self, body, result):
        """Variables that a loop changes, also in place."""
        r = self.r
        self.writable = []
        for _ in range(r.randint(1, 4)):
            t = r.choice(["Int", "Float", "Float", ("list", "Int"), ("list", "Float"), ("rec", r.randrange(len(self.records))), ("list", ("rec", r.randrange(len(self.records))))])
            self.fresh += 1
            n = f"n{self.fresh}"
            self.keep(body, n, t, self.expression(t, r.choice([0, 0, 1])), "var")
            self.writable.append(n)
        self.fresh += 1
        i, rounds, inner = f"i{self.fresh}", r.randint(1, 5), []
        line = self.add(f"for {i} in 0..{rounds} {{")
        self.scope[i] = "Int"
        for _ in range(r.randint(1, 4)):
            if r.random() < .15: self.guard(inner, result, 2)
            else: self.change(inner, 2)
        del self.scope[i]
        self.add("}")
        def run(env):
            self.at = line
            for k in range(rounds):
                env[i] = k
                for s in inner: s(env)
        body.append(run)
        if r.random() < .3: self.change(body, 1)
        self.last(body, result, 1)

    def change(self, body, indent):
        """An assignment to a variable or to a place inside it. The place is evaluated before the value."""
        r = self.r
        n = r.choice(self.writable)
        t, code, steps = self.scope[n], n, []
        while not isinstance(t, str):
            if t[0] == "rec":
                fields = [(f, ft) for f, ft in self.records[t[1]] if ft in ("Int", "Float", "Bool") or ft[0] in ("rec", "list")]
                if not fields: return
                f, t = r.choice(fields)
                code += f".{f}"
                steps.append(lambda env, v, f=f: f)
            else:
                e = r.choice([("0", lambda env: 0, 9), self.expression("Int", 0)])
                size = f"{code}.len"
                if e[0] == "0": code += "[0]"
                else: code += f"[({self.inside(e, 6)} % {size} + {size}) % {size}]"
                steps.append(lambda env, v, e=e: (rest(e[1](env), len(v)) + len(v)) % len(v))
                t = t[1]
        op = "=" if t == "Bool" else r.choice(["=", "+=", "-=", "*="])
        e = self.expression(t, r.choice([0, 1, 2, 2]))
        line = self.add(f"{code} {op} {e[0]}", indent)
        def run(env):
            self.at = line
            self.step()
            holder, key = env, n
            for s in steps:
                v = holder[key]
                holder, key = v, s(env, v)
            new = e[1](env)
            if op != "=": new = (INT if t == "Int" else FLOAT)[op[0]](holder[key], new)
            holder[key] = copy.deepcopy(new)
        body.append(run)

    # The calls with their results

    def main(self):
        r = self.r
        self.scope, env, self.fresh = {}, {}, 0
        calls, fails, self.expected, self.failure = [], [], [], None
        start = len(self.lines)
        self.lines.append("fn work() {")
        for t in [self.type() for _ in range(r.randint(3, 8))] + ["Bytes"]:
            n, v = f"g{len(env)}", self.value(t)
            self.add(f"let {n} = {self.text(t, v)}")
            self.scope[n], env[n] = t, v
        for f in self.functions * 3:
            e = self.call(f, 1)
            self.at, self.trace, self.steps, before = len(self.lines) + 1, [], 0, copy.deepcopy(env)
            try: v = e[1](env)
            except Skip: continue
            except Stop as stop:
                if len(e[0]) < 200: fails.append((f, e, str(stop)))
                continue
            assert env == before
            t = f["result"]
            self.add(f"print({f'bitsOf({e[0]})' if t == 'Float' else e[0]})")
            if t == "Float": v = -1 if v != v else struct.unpack("<q", struct.pack("<d", v))[0]
            self.expected.append(str(v).lower() if t == "Bool" else str(v))
        self.lines += ["}", "", "fn last() {"]
        if fails:
            f, e, text = r.choice(fails)
            for n, t in self.scope.items(): self.add(f"let {n} = {self.text(t, env[n])}")
            self.add(f"print({f'bitsOf({e[0]})' if f['result'] == 'Float' else e[0]})")
            self.at, self.trace, self.steps = len(self.lines), [], 0
            try: e[1](env)
            except Stop as stop: self.failure = (str(stop), self.at, self.trace[::-1])
        self.lines += ["}", "", "fn main() {", "    work()", '    assert(memoryLive() == 0, "memory stays")', "    last()", "}"]
        if self.failure: self.failure[2].append(len(self.lines) - 1)

    def check(self, compiler, path):
        path.write_text(quiet("\n".join(self.lines) + "\n"))
        done = subprocess.run([compiler, "run", str(path)], capture_output=True, timeout=60)
        out, wrong = done.stdout.decode(errors="replace").splitlines(), []
        for i, line in enumerate(self.expected):
            if i >= len(out) or out[i] != line:
                wrong.append(f"output {i + 1}: got {out[i] if i < len(out) else 'nothing'}, expected {line}")
                break
        error = done.stderr.decode(errors="replace")
        if self.failure:
            text, at, trace = self.failure
            trace = [n for i, n in enumerate(trace) if i == 0 or n != trace[i - 1]]
            expected = f"{path.name}:{at}: {text}\n" + "".join(f"  called from {path.name}:{n}\n" for n in trace)
            if error != expected or done.returncode != 1: wrong.append(f"failure: got {error[:300]!r}, expected {expected!r}")
        elif error or done.returncode: wrong.append(f"failure: got {error[:300]!r}, expected none")
        return wrong


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--compiler", default=os.environ.get("DUORYN", str(ROOT / "duoryn")))
    a = p.parse_args()
    folder = pathlib.Path(tempfile.mkdtemp(prefix="duoryn-arithmetic-"))
    end, programs, wrong, results, failures = time.time() + a.seconds, 0, 0, 0, 0
    while time.time() < end and wrong < 5:
        program = Program(random.Random(a.seed * 1000003 + programs))
        path = folder / f"p{programs}.duo"
        found = program.check(a.compiler, path)
        programs += 1
        results += len(program.expected)
        failures += program.failure is not None
        if found:
            wrong += 1
            print(f"WRONG {path}: " + "; ".join(found)[:700], flush=True)
        else: path.unlink()
    print(f"{programs} programs with {results} results and {failures} failures, {wrong} wrong")
    return 1 if wrong else 0


if __name__ == "__main__": raise SystemExit(main())
