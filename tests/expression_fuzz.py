#!/usr/bin/env python3
"""Random typed expressions: items.map(item => ...) and its relatives inside of
each other, if and match as values with parts that leave, getOr, records, enums,
lists and options. Python computes what the program must print, and the program
checks that no memory stays.

    python3 tests/expression_fuzz.py --seed 1 --seconds 60
"""
import argparse, os, pathlib, random, subprocess, tempfile, time
from unused import agrees, quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORDS = ["", "a", "b", "ab", "pear", "fig", "Apple", "x y", "1234567", "12345678", "a longer text of more bytes", "ä"]


class Draws:
    """Random choices that can be repeated from a list, which is 0 beyond its end. Fewer and
    smaller numbers mean a simpler program."""

    def __init__(self, seed=None, numbers=None):
        self.source = random.Random(seed) if numbers is None else None
        self.numbers, self.at = [] if numbers is None else numbers, 0

    def random(self):
        if self.source: self.numbers.append(self.source.random())
        self.at += 1
        if self.at > 400000: raise Skip
        return self.numbers[self.at - 1] if self.at <= len(self.numbers) else 0.0

    def randrange(self, a, b=None):
        a, b = (0, a) if b is None else (a, b)
        return a + int(self.random() * (b - a))

    def choice(self, items):
        return items[self.randrange(len(items))]


class Skip(Exception):
    """This expression leaves the range that both sides compute alike."""


class Leave(Exception):
    """A part that leaves with return, break or continue."""

    def __init__(self, word, value=None): self.word, self.value = word, value


def leave(word, value=None): raise Leave(word, value)


def whole(x):
    if not -2 ** 62 < x < 2 ** 62: raise Skip
    return x


def exact(x):
    if abs(x) > 2 ** 40 or x * 2 ** 12 != int(x * 2 ** 12): raise Skip
    return x


def small(x):
    if len(x) > 3000: raise Skip
    return x


def quotient(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def order(x):
    """Texts sort by their bytes."""
    return x.encode() if isinstance(x, str) else x


def same(a, b):
    return type(a) is type(b) and a == b


class Color:
    names = ["Red", "Green", "Blue"]


# An enum with values: the names and types of the values of each variant.
SHAPES = [("Dot", ()), ("Box", (("w", "I"), ("label", "T"))), ("Group", (("parts", ("L", "I")), ("note", ("O", "T")), ("size", "F")))]


def shown(t, v):
    """The JSON text of a value."""
    if t == "I": return str(v)
    if t == "B": return str(v).lower()
    if t == "T": return '"' + v + '"'
    if t == "F": return "-0" if v == 0 and str(v)[0] == "-" else str(int(v)) if v == int(v) else repr(v)
    if t == "C": return '"' + Color.names[v] + '"'
    if t == "S": return "{" + ",".join([f'"type":"{SHAPES[v[0]][0]}"'] + [f'"{name}":{shown(part, x)}' for (name, part), x in zip(SHAPES[v[0]][1], v[1:])]) + "}"
    if t[0] == "L": return "[" + ",".join(shown(t[1], x) for x in v) + "]"
    if t[0] == "O": return "null" if v is None else shown(t[1], v[0])
    return "{" + ",".join(f'"{name}":{shown(part, x)}' for (name, part), x in zip(t[2], v)) + "}"


def named(t):
    if t in ("I", "B", "T", "F", "C", "S"): return {"I": "Int", "B": "Bool", "T": "Text", "F": "Float", "C": "Color", "S": "Shape"}[t]
    if t[0] == "L": return f"List<{named(t[1])}>"
    if t[0] == "O": return f"Option<{named(t[1])}>"
    return t[1]


class Program:
    def __init__(self, rng):
        self.r, self.n, self.records, self.functions, self.out = rng, 0, [], [], []
        # The type of a value that can be returned at this place, and whether a loop is open there. None behind =>.
        self.ways = None
        self.depth, self.limit = 0, rng.choice([2, 2, 3, 3, 4, 5, 6])
        for i in range(rng.randrange(1, 4)):
            fields = tuple((f"{'abcdefgh'[j]}{i}", self.type(2)) for j in range(rng.randrange(1, 6)))
            self.records.append(("R", f"Rec{i}", fields))
        # Some fields have a default value: its code and what it is.
        self.defaults, self.env = {}, []
        for _, record, fields in self.records:
            for name, part in fields:
                if rng.random() < .35:
                    self.depth = self.limit - 1
                    try:
                        code, f = self.expr(part)
                        self.defaults[name] = code, f({})
                    except Skip: pass
        self.depth = 0

    def fresh(self, start="v"):
        self.n += 1
        return f"{start}{self.n}"

    def type(self, depth=2):
        r = self.r
        k = r.randrange(13 if depth else 7)
        if k < 7: return "IIBTFCS"[k]
        if k < 10: return ("L", self.type(depth - 1))
        if k < 11: return ("O", self.type(depth - 1))
        return r.choice(self.records) if self.records else "T"

    def literal(self, t):
        r = self.r
        if t == "I":
            x = r.choice([0, 1, -1, 2, 7, r.randrange(-60, 60), r.randrange(-10 ** 6, 10 ** 6)])
            return (str(x) if x >= 0 else f"({x})"), lambda e: x
        if t == "B": b = r.random() < .5; return str(b).lower(), lambda e: b
        if t == "T": w = r.choice(WORDS); return f'"{w}"', lambda e: w
        if t == "F":
            x = r.choice([0.0, 0.5, 1.25, 3.0, 100.125, float(r.randrange(100))]); return str(x), lambda e: x
        if t == "C": c = r.randrange(3); return "Color." + Color.names[c], lambda e: c
        if t == "S":
            v = r.randrange(3); name, values = SHAPES[v]; parts = [self.expr(part) for _, part in values]
            named_values = r.random() < .3
            inside = ", ".join(f"{word}: {c}" if named_values else c for (word, _), (c, _) in zip(values, parts))
            return f"Shape.{name}" + (f"({inside})" if values else ""), lambda e: (v,) + tuple(f(e) for _, f in parts)
        if t[0] == "L":
            if r.random() < .15: return f"emptyList<{named(t[1])}>()", lambda e: []
            parts = [self.expr(t[1]) for _ in range(r.randrange(1, 4))]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda e: [f(e) for _, f in parts]
        if t[0] == "O":
            if r.random() < .3: return f"None<{named(t[1])}>()", lambda e: None
            c, f = self.expr(t[1]); return f"Some({c})", lambda e: (f(e),)
        # In any order, and without some of the fields that have a default value.
        parts = {name: self.expr(part) for name, part in t[2] if name not in self.defaults or r.random() < .5}
        order = list(parts)
        for i in range(len(order)): j = r.randrange(i + 1); order[i], order[j] = order[j], order[i]

        def record(e):
            made = {name: parts[name][1](e) for name in order}
            return tuple(made[name] if name in made else self.defaults[name][1] for name, _ in t[2])

        return f"{t[1]} {{ " + ", ".join(f"{name}: {parts[name][0]}" for name in order) + " }", record

    def paths(self, t):
        """Variables of this type and fields of variables, however deep."""
        found = []

        def walk(code, kind, f, depth):
            if kind == t: found.append((code, f))
            if kind[0] == "R" and depth < 3:
                for i, (name, part) in enumerate(kind[2]): walk(f"{code}.{name}", part, lambda e, f=f, i=i: f(e)[i], depth + 1)

        for name, kind in self.env: walk(name, kind, lambda e, name=name: e[name], 0)
        return found

    def each(self, items):
        """An arrow over the items of a list: its variable, and a way to run a body for one item."""
        name = self.fresh("x")
        self.env.append((name, items))
        return name

    def body(self, name, t):
        ways, self.ways = self.ways, None
        code, f = self.expr(t)
        self.ways = ways
        self.env.pop()

        def run(e, item):
            e = dict(e); e[name] = item
            return f(e)

        return f"{name} => {code}", run

    def subject(self, code):
        """The value behind match. Braces in it need parentheses around them."""
        return f"({code})" if "{" in code or self.r.random() < .1 else code

    def arm(self, names, part):
        """The part of an arm that knows some new variables, and the code of their names."""
        words = [self.fresh("m") if self.r.random() < .85 else "_" for _ in names]
        known = [(word, kind) for word, kind in zip(words, names) if word != "_"]
        self.env += known
        code, f = part()
        if known: del self.env[-len(known):]

        def run(e, values):
            e = dict(e); e.update((word, value) for word, value in zip(words, values) if word != "_")
            return f(e)

        return ", ".join(words), code, run

    def chosen(self, part):
        """if or match as a value. Each call of part makes the code for one pair of braces."""
        r, k = self.r, self.r.randrange(8)
        if k == 0:
            (c, f), (a, g), (b, h) = self.expr("B"), part(), part()
            return f"if {c} {{ {a} }} else {{ {b} }}", lambda e: g(e) if f(e) else h(e)
        if k < 3:
            kind = self.type(1); o, f = self.expr(("O", kind))
            word, a, g = self.arm([kind], part); b, h = part()
            arms = [f"Some({word}) {{ {a} }}", f"None {{ {b} }}"]
            if r.random() < .3: arms.reverse()
            return f"match {self.subject(o)} {{ {' '.join(arms)} }}", lambda e: (lambda v: h(e) if v is None else g(e, v))(f(e))
        if k == 3:
            i, f = self.expr("I"); (a, g), (b, h), (c, m) = part(), part(), part()
            first, second, third = r.choice([(0, 1, 2), (-1, 7, 3), (5, 0, -2)])
            return f"match {self.subject(i)} {{ {first} {{ {a} }} {second}, {third} {{ {b} }} else {{ {c} }} }}", lambda e: (lambda v: g(e) if v == first else h(e) if v in (second, third) else m(e))(f(e))
        if k == 4:
            w, f = self.expr("T"); (a, g), (b, h), (c, m) = part(), part(), part()
            return f'match {self.subject(w)} {{ "a" {{ {a} }} "", "fig" {{ {b} }} else {{ {c} }} }}', lambda e: (lambda v: g(e) if v == "a" else h(e) if v in ("", "fig") else m(e))(f(e))
        if k == 5:
            c, f = self.expr("C"); (a, g), (b, h) = part(), part(); one = r.randrange(3)
            others = "else" if r.random() < .3 else ", ".join(name for i, name in enumerate(Color.names) if i != one)
            return f"match {self.subject(c)} {{ {Color.names[one]} {{ {a} }} {others} {{ {b} }} }}", lambda e: g(e) if f(e) == one else h(e)
        s, f = self.expr("S"); arms, runs = [], []
        for name, values in SHAPES:
            if values and r.random() < .2:
                code, g = part(); arms.append(f"else {{ {code} }}"); runs.append(lambda e, _, g=g: g(e)); break
            words, code, run = self.arm([kind for _, kind in values], part)
            arms.append(f"{name}({words}) {{ {code} }}" if values else f"{name} {{ {code} }}"); runs.append(run)
        return f"match {self.subject(s)} {{ {' '.join(arms)} }}", lambda e: (lambda v: runs[min(v[0], len(runs) - 1)](e, v[1:]))(f(e))

    def leaving(self, t, result, loop):
        """An if or a match. Its parts can leave, but not all of them."""
        parts, sure = [0], self.r.randrange(2)

        def part():
            parts[0] += 1
            if parts[0] - 1 == sure or self.r.random() < .5: return self.expr(t)
            if self.depth < 5 and self.r.random() < .3: return self.leaving(t, result, loop)
            if loop and self.r.random() < .6:
                word = self.r.choice(["break", "continue"])
                return word, lambda e: leave(word)
            code, f = self.expr(result)
            return f"return {code}", lambda e: leave("return", f(e))

        self.depth += 1
        try: return self.chosen(part)
        finally: self.depth -= 1

    def expr(self, t):
        self.depth += 1
        try:
            if self.depth > self.limit or self.r.random() < .12: return self.leaf(t)
            for _ in range(3):
                made = self.compound(t)
                if made: return made
            return self.leaf(t)
        finally:
            self.depth -= 1

    def leaf(self, t):
        known = self.paths(t)
        if known and self.r.random() < .8: return self.r.choice(known)
        if self.depth > self.limit + 2 and len(t) > 1:
            if t[0] == "L": return f"emptyList<{named(t[1])}>()", lambda e: []
            if t[0] == "O": return f"None<{named(t[1])}>()", lambda e: None
        return self.literal(t)

    def compound(self, t):
        r = self.r
        if self.ways and r.random() < .05: return self.leaving(t, *self.ways)
        k = r.random()
        if k > .92: return self.chosen(lambda: self.expr(t))
        # Every type: a choice, a value out of an option, a variable, a call.
        if k < .12:
            (c, f), (a, g), (b, h) = self.expr("B"), self.expr(t), self.expr(t)
            if r.random() < .25:
                (c2, f2), (b2, h2) = self.expr("B"), self.expr(t)
                return f"if {c} {{ {a} }} else if {c2} {{ {b2} }} else {{ {b} }}", lambda e: g(e) if f(e) else h2(e) if f2(e) else h(e)
            return f"if {c} {{ {a} }} else {{ {b} }}", lambda e: g(e) if f(e) else h(e)
        if k < .2:
            (o, f), (d, g) = self.expr(("O", t)), self.expr(t)
            return f"{self.closed(o)}.getOr({d})", lambda e: (lambda v: g(e) if v is None else v[0])(f(e))
        if k < .27:
            fitting = [f for f in self.functions if f[2] == t]
            if fitting:
                name, params, _, run = r.choice(fitting)
                args = [self.expr(p) for p in params]
                return f"{name}(" + ", ".join(c for c, _ in args) + ")", lambda e: run([f(e) for _, f in args])
        if k < .4:
            known = self.paths(t)
            if known: return r.choice(known)
        if k < .45:
            lists = self.paths(("L", t))
            if lists:
                (code, f), (i, g) = r.choice(lists), self.expr("I")

                def item(e):
                    v, at = f(e), g(e)
                    return v[at] if 0 <= at < len(v) else None

                (d, h) = self.expr(t)
                return f"tryGet({code}, {i}).getOr({d})", lambda e: (lambda v, at: v[at] if 0 <= at < len(v) else h(e))(f(e), g(e))
        source = self.type(1)
        if t == "I":
            c = r.randrange(9)
            if c < 3:
                (a, f), (b, g) = self.expr("I"), self.expr("I"); op = r.choice("+-*")
                return f"({a} {op} {b})", lambda e: whole({"+": lambda x, y: x + y, "-": lambda x, y: x - y, "*": lambda x, y: x * y}[op](f(e), g(e)))
            if c == 3:
                (a, f), n = self.expr("I"), r.choice([1, 2, 3, 8, 10, 1000]); op = r.choice("/%")
                return f"({a} {op} {n})", lambda e: (lambda x: quotient(x, n) if op == "/" else x - n * quotient(x, n))(f(e))
            if c == 4: (a, f) = self.expr("T"); return f"{self.closed(a)}.len", lambda e: len(f(e).encode())
            a, f = self.expr(("L", source)); a = self.closed(a)
            if c == 5: return f"{a}.len", lambda e: len(f(e))
            b, g = self.body(self.each(source), "B" if c == 6 else "I")
            if c == 6: return f"{a}.count({b})", lambda e: sum(1 for x in f(e) if g(e, x))
            return f"{a}.sum({b})", lambda e: self.total(f(e), lambda x: g(e, x))
        if t == "F":
            c = r.randrange(4)
            if c < 2:
                (a, f), (b, g) = self.expr("F"), self.expr("F"); op = r.choice("+-*")
                return f"({a} {op} {b})", lambda e: exact({"+": lambda x, y: x + y, "-": lambda x, y: x - y, "*": lambda x, y: x * y}[op](f(e), g(e)))
            if c == 2:
                (a, f), (b, g) = self.expr(("L", source)), self.body(self.each(source), "F")
                return f"{self.closed(a)}.sum({b})", lambda e: self.total(f(e), lambda x: g(e, x), 0.0, exact)
            a, f = self.expr("I"); return f"toFloat({a})", lambda e: exact(float(f(e)))
        if t == "B":
            c = r.randrange(8)
            if c < 2:
                kind = r.choice("IIFT"); (a, f), (b, g) = self.expr(kind), self.expr(kind); op = r.choice(["==", "!=", "<", "<=", ">", ">="])
                return f"({a} {op} {b})", lambda e: (lambda x, y: {"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op])(order(f(e)), order(g(e)))
            if c == 2:
                (a, f), (b, g) = self.expr("B"), self.expr("B"); op = r.choice(["&&", "||"])
                return f"({a} {op} {b})", lambda e: (f(e) and g(e)) if op == "&&" else (f(e) or g(e))
            if c == 3: a, f = self.expr("B"); return f"!({a})", lambda e: not f(e)
            if c == 4:
                kind = r.choice("IT"); (a, f), (b, g) = self.expr(("L", kind)), self.expr(kind)
                return f"{self.closed(a)}.contains({b})", lambda e: (lambda items, x: x in items)(f(e), g(e))
            if c == 5 and EQUAL:
                kind = self.type(2); (a, f), (b, g) = self.expr(kind), self.expr(kind); op = r.choice(["==", "!="])
                return f"({a} {op} {b})", lambda e: (f(e) == g(e)) == (op == "==")
            a, f = self.expr(("L", source)); b, g = self.body(self.each(source), "B"); word = r.choice(["any", "all"])
            return f"{self.closed(a)}.{word}({b})", lambda e: {"any": any, "all": all}[word](g(e, x) for x in f(e))
        if t == "T":
            c = r.randrange(6)
            if c < 2: (a, f), (b, g) = self.expr("T"), self.expr("T"); return f"({a} + {b})", lambda e: small(f(e) + g(e))
            if c == 2: a, f = self.expr("I"); return f"intText({a})", lambda e: str(f(e))
            if c == 3: a, f = self.expr("C"); return f"{self.closed(a)}.name", lambda e: Color.names[f(e)]
            a, f = self.expr(("L", source)); b, g = self.body(self.each(source), "T"); w = r.choice(["", ",", "--"])
            return f'{self.closed(a)}.map({b}).join("{w}")', lambda e: small(w.join(g(e, x) for x in f(e)))
        if t in ("C", "S"): return None
        if t[0] == "L":
            c = r.randrange(9)
            if c < 3:
                a, f = self.expr(("L", source)); b, g = self.body(self.each(source), t[1])
                return f"{self.closed(a)}.map({b})", lambda e: [g(e, x) for x in f(e)]
            a, f = self.expr(t); a = self.closed(a)
            if c < 6: b, g = self.body(self.each(t[1]), "B"); return f"{a}.filter({b})", lambda e: [x for x in f(e) if g(e, x)]
            if c == 6: return f"{a}.reversed()", lambda e: f(e)[::-1]
            if c == 7:
                b, g = self.expr(t); return f"({a} + {b})", lambda e: small(f(e) + g(e))
            b, g = self.body(self.each(t[1]), r.choice("ITFBC")); return f"{a}.sortedBy({b})", lambda e: sorted(f(e), key=lambda x: order(g(e, x)))
        if t[0] == "O":
            if r.random() < .5:
                a, f = self.expr(("L", t[1])); b, g = self.body(self.each(t[1]), "B")
                return f"{self.closed(a)}.find({b})", lambda e: next(((x,) for x in f(e) if g(e, x)), None)
            return None
        return None

    @staticmethod
    def total(items, f, start=0, check=whole):
        for x in items: start = check(start + f(x))
        return start

    @staticmethod
    def closed(code):
        return f"({code})" if code.startswith(("if ", "match ", "!", "-")) else code

    def function(self):
        name, params = self.fresh("f"), [self.type(2) for _ in range(self.r.randrange(1, 4))]
        names, result = [self.fresh("p") for _ in params], self.type(2)
        self.env = list(zip(names, params))
        self.ways = result, False
        lines, steps = [], []
        while len(steps) < 4 and self.r.random() < .35: self.step(result, lines, steps)
        code, f = self.leaving(result, result, False) if self.r.random() < .25 else self.expr(result)
        self.ways = None

        def run(args):
            e = dict(zip(names, args))
            try:
                for step in steps: step(e)
                return f(e)
            except Leave as way: return way.value

        head = f"fn {name}(" + ", ".join(f"{n}: {named(p)}" for n, p in zip(names, params)) + f") -> {named(result)} {{"
        text = head + "\n" + "".join(f"    {line}\n" for line in lines + [f"return {code}"]) + "}\n"
        return text, (name, params, result, run)

    def step(self, result, lines, steps):
        """Statements in a function whose values can leave it."""
        r, t = self.r, self.type(1)
        if r.random() < .3:
            # A loop that collects values, skips some and ends early.
            source, item, value, kept = self.type(1), self.fresh("x"), self.fresh(), self.fresh("k")
            a, f = self.expr(("L", source))
            self.env.append((item, source)); self.ways = result, True
            b, g = self.leaving(t, result, True)
            self.env.pop(); self.ways = result, False
            lines += [f"var {kept} = emptyList<{named(t)}>()", f"for {item} in {self.subject(a)} {{", f"    let {value} = {b}", f"    {kept}.push({value})", "}"]
            self.env.append((kept, ("L", t)))

            def loop(e):
                items = []
                for x in f(e):
                    try: items.append(g({**e, item: x}))
                    except Leave as way:
                        if way.word == "break": break
                        if way.word == "return": raise
                e[kept] = small(items)

            steps.append(loop)
            return
        value = self.fresh(); a, f = self.leaving(t, result, False)
        if r.random() < .3:
            # The variable has a value already, which the new one can use.
            b, g = self.expr(t); self.env.append((value, t)); a, f = self.leaving(t, result, False)
            lines += [f"var {value} = {b}", f"{value} = {a}"]
            steps.append(lambda e: e.__setitem__(value, g(e)))
        else:
            lines.append(f"let {value}{': ' + named(t) if r.random() < .3 else ''} = {a}"); self.env.append((value, t))
        steps.append(lambda e: e.__setitem__(value, f(e)))

    def attempt(self, t):
        """An expression that stays in range with the values of now."""
        while True:
            code, f = self.expr(t)
            if len(code) > 3000: continue
            try: return code, f(self.values)
            except Skip: pass

    def failing(self, lines):
        """The last statement can be an assert that fails and shows both values."""
        t = self.type(2)
        (a, x), (b, y) = self.attempt(t), self.attempt(t)
        holds = {"==": lambda x, y: x == y, "!=": lambda x, y: x != y, "<": lambda x, y: x < y, "<=": lambda x, y: x <= y, ">": lambda x, y: x > y, ">=": lambda x, y: x >= y}
        op = self.r.choice([op for op in (holds if t in ("I", "F", "T") else ["==", "!="]) if not holds[op](order(x), order(y))])

        def words(v): return ("None" if v is None else f"Some({shown(t[1], v[0])})") if t[0] == "O" else shown(t, v)

        reason = self.r.random() < .3
        lines.append(f"    assert({self.closed(a)} {op} {self.closed(b)}" + (', "a" + "b")' if reason else ")"))
        text = f"{words(x)} {op} {words(y)}"
        self.failure = "" if max(len(words(x).encode()), len(words(y).encode())) > 300 else f"assertion failed: ab ({text})\n" if reason else f"assertion failed: {text}\n"

    def show(self, t, name, value, lines, indent):
        lines.append(f"{indent}print(toJson({name}))"); self.out.append(shown(t, value))

    def source(self):
        r, text = self.r, []
        self.env, self.failure = [], None
        for _ in range(r.randrange(0, 4)):
            code, f = self.function()
            text.append(code); self.functions.append(f)
        lines, self.env, self.values, changing = [], [], {}, []
        for _ in range(r.randrange(3, 14)):
            k = r.randrange(10)
            if k < 5 or not self.env:
                t, name = self.type(2), self.fresh()
                code, value = self.attempt(t)
                word = r.choice(["let", "var"])
                typed = f": {named(t)}" if r.random() < .2 else ""
                lines.append(f"    {word} {name}{typed} = {code}")
                if r.random() < .2: lines.append(f"    assert({name} == {self.closed(code)})")
                self.env.append((name, t)); self.values[name] = value
                if word == "var": changing.append((name, t))
            elif k < 7 and changing:
                name, t = r.choice(changing)
                code, value = self.attempt(t)
                lines.append(f"    {name} = {code}"); self.values[name] = value
            elif k == 7:
                # A loop with a sum and a list that depend on its variable.
                n, i, total, kept = r.randrange(1, 9), self.fresh("i"), self.fresh(), self.fresh()
                part = self.type(1)
                self.env.append((i, "I"))
                while True:
                    a, f = self.expr("I"); b, g = self.expr(part); c, h = self.expr("B")
                    if len(a + b + c) > 3000: continue
                    try:
                        acc, items = 0, []
                        for j in range(n):
                            e = dict(self.values); e[i] = j
                            if h(e): acc = whole(acc + f(e))
                            items.append(g(e))
                        break
                    except Skip: pass
                self.env.pop()
                lines.append(f"    var {total} = 0\n    var {kept} = emptyList<{named(part)}>()\n    for {i} in 0..{n} {{\n        if {c} {{ {total} += {a} }}\n        {kept}.push({b})\n    }}")
                self.env += [(total, "I"), (kept, ("L", part))]; self.values[total], self.values[kept] = acc, items
            else:
                t = self.type(2); code, value = self.attempt(t)
                self.show(t, code, value, lines, "    ")
        for name, t in self.env: self.show(t, name, self.values[name], lines, "    ")
        if r.random() < .3: self.failing(lines)
        records = "".join(f"record {name} {{ " + ", ".join(f"{n}: {named(p)}" + (" = " + self.defaults[n][0] if n in self.defaults else "") for n, p in fields) + " }\n" for _, name, fields in self.records)
        shapes = " ".join(name + ("(" + ", ".join(f"{word}: {named(kind)}" for word, kind in values) + ")" if values else "") for name, values in SHAPES)
        return records + "enum Color { Red Green Blue }\nenum Shape { " + shapes + " }\n" + "".join(text) + "fn work() {\n" + "\n".join(lines) + "\n}\nfn main() {\n    work()\n    assert(memoryLive() == 0, \"memory stays\")\n}\n"


EQUAL = True


def attempt(duo, folder, draws):
    """The text of a program, and what is wrong with it or None."""
    program = Program(draws); raw = program.source(); text = quiet(raw)
    path = pathlib.Path(folder) / "p.duo"
    # Sometimes with the unused names, which the compiler has to find.
    if text != raw and len(raw) % 8 == 0:
        path.write_text(raw)
        if not agrees(duo, path): return raw, "other unused names"
    path.write_text(text)
    try: done = subprocess.run([duo, "run", path], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired: return text, "no end after 30 s"
    got, wanted = done.stdout.decode(errors="replace").split("\n"), program.out + [""]
    if program.failure is None and not done.returncode and got == wanted: return text, None
    if program.failure is not None and done.returncode == 1 and got == wanted and program.failure in done.stderr.decode(): return text, None
    if program.failure is not None and got == wanted: return text, f"status {done.returncode} {done.stderr.decode()[:300]}\n  expected {program.failure}"
    for i, (x, y) in enumerate(zip(got, wanted)):
        if x != y: return text, f"status {done.returncode} {done.stderr.decode()[:300]}\nline {i + 1}:\n  got      {x[:300]}\n  expected {y[:300]}"
    return text, f"status {done.returncode} {done.stderr.decode()[:300]}"


def shrink(duo, folder, numbers, seconds):
    """A program that is as wrong as this one, but shorter."""
    end, size = time.time() + seconds, max(1, len(numbers) // 2)

    def wrong(some):
        try: return attempt(duo, folder, Draws(numbers=some))[1] is not None
        except (Skip, RecursionError): return False

    while size and time.time() < end:
        at, better = 0, False
        while at < len(numbers) and time.time() < end:
            for fewer in (numbers[:at] + numbers[at + size:], numbers[:at] + [0.0] * len(numbers[at:at + size]) + numbers[at + size:]):
                if fewer != numbers and wrong(fewer): numbers, better = fewer, True; break
            else: at += size
        if not better or size > 1: size //= 2
    return numbers


def main():
    a = argparse.ArgumentParser(); a.add_argument("--seed", type=int, default=1); a.add_argument("--seconds", type=float, default=30); a.add_argument("--shrink", type=float, default=0); a = a.parse_args()
    duo = os.environ.get("DUORYN", ROOT / "duoryn"); end = time.time() + a.seconds; count = 0
    with tempfile.TemporaryDirectory() as folder:
        while time.time() < end:
            draws = Draws(f"{a.seed}:{count}")
            try: text, wrong = attempt(duo, folder, draws)
            except Skip: text, wrong = "", None
            if wrong:
                if a.shrink: text, wrong = attempt(duo, folder, Draws(numbers=shrink(duo, folder, draws.numbers, a.shrink)))
                if wrong is None: raise SystemExit(f"seed {a.seed}:{count} fails only now and then")
                bad = pathlib.Path(tempfile.gettempdir()) / f"expression-fuzz-{a.seed}-{count}.duo"; bad.write_text(text)
                raise SystemExit(f"{bad}: {wrong}")
            count += 1
    print(f"expression shard {a.seed}: {count} programs, 0 wrong")


main()
