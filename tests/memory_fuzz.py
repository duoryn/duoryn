#!/usr/bin/env python3
"""Random programs with types of their own that stand in each other: records and enums that contain themselves in lists,
Options, Results and maps, parts of texts, buffers and lists that share memory, places deep inside a value that change
while others read it, loops that leave early, functions behind => that return early and change what is around them,
variables of the process, and work in other processes. Python runs the same program with values that
never change. Some programs end with a failure. No memory may be left at the end.

    python3 tests/memory_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, os, pathlib, random, subprocess, tempfile, time
from unused import quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
P = 1000003
INTS = [0, 1, 2, 3, 5, 7, 8, 9, 100, 255, 256, -1, -2, 1000]
FAR = [2 ** 63 - 1, -2 ** 63, 2 ** 62, -2 ** 62, 2 ** 61, 2 ** 32, 2 ** 31, 8 * 2 ** 58, 1 - 2 ** 63]
TEXTS = ["", "a", "bc", "key", "x y", "sixteen bytes ok", "a text that needs memory of its own"]
KEYS = {"Text": ["", "a", "key", "a key that needs memory of its own"], "Int": [0, 1, -7, 2 ** 40], "Bytes": [b"", b"a", b"\0\xff", b"\x07" * 40]}


def key_text(q):
    """A key as it stands in the program."""
    if isinstance(q, bytes): return f"bytes({len(q)}, {q[0]})" if len(set(q)) == 1 else '""' if not q else "partOfBytes(bytes(1) + bytes(3, 255), 0, 2)"
    return json.dumps(q) if isinstance(q, str) else str(q) if q >= 0 else f"(0 - {-q})"


class Stop(Exception): """The program fails here."""
class Skip(Exception): """Too much work or too large values."""
class Leave(Exception): """A result, a break or a continue."""


class World(dict):
    """The variables of the process. Each one is worked out at its first use."""
    def __init__(self, first): self.first = first
    def __missing__(self, n):
        self[n] = self.first[n]({})
        return self[n]


class Program:
    def __init__(self, rng):
        self.r, self.n, self.out, self.steps, self.lines, self.functions, self.loops, self.result, self.pure = rng, 0, [], 0, [], [], 0, None, False
        self.arrows, self.filed, self.favorite, self.asks, self.world, self.inArrow = 0, .1, None, True, {}, 0
        self.simple = ["Int", "Int", "Bool", "Text", "Text", "Bytes"]
        self.records, self.enums = [None] * rng.randint(1, 3), [None] * rng.randint(1, 3)
        # A type stands in another one directly only when that one comes later, so every value ends.
        for i in range(len(self.records)):
            self.records[i] = [(f"f{k}", self.type(2, i, i)) for k in range(rng.choice([1, 1, 2, 3, 3, 4, 7, 12]))]
        for i in range(len(self.enums)):
            self.enums[i] = [(f"V{k}", [self.type(2, len(self.records), i) for _ in range(rng.choice([0, 1, 1, 2, 3]))]) for k in range(rng.randint(2, 4))]
            if all(ts for _, ts in self.enums[i]): self.enums[i][0] = ("V0", [])
        self.shown = {}

    # Types are texts for the simple ones, ("List", t), ("Option", t), ("Result", t), ("Map", k, t), ("rec", i) and ("enum", i).

    def type(self, depth=2, records=99, enums=99):
        r = self.r
        k = r.random()
        if depth == 0 or k < .4: return r.choice(self.simple)
        if k < .6: return ("List", self.type(depth - 1))
        if k < .72: return ("Option", self.type(depth - 1))
        if k < .78: return ("Result", self.type(depth - 1))
        if k < .85: return ("Map", r.choice(["Text", "Int", "Bytes"]), self.type(depth - 1))
        known = [("rec", i) for i in range(min(records, len(self.records)))] + [("enum", i) for i in range(min(enums, len(self.enums)))]
        return r.choice(known) if known else r.choice(self.simple)

    def name(self, t):
        if isinstance(t, str): return t
        if t[0] == "rec": return f"R{t[1]}"
        if t[0] == "enum": return f"E{t[1]}"
        return t[0] + "<" + ", ".join(self.name(x) for x in t[1:]) + ">"

    def fresh(self, start="v"):
        self.n += 1
        return f"{start}{self.n}"

    def step(self, n=1):
        self.steps += n
        if self.steps > 60000: raise Skip

    def size(self, v):
        self.step()
        if len(v) > (30000 if isinstance(v, bytes) else 400): raise Skip
        return v

    # A number for each value, worked out by a function of the program

    def show(self, t):
        """The name of the function that shows a type, and the same in Python."""
        if t in self.shown: return self.shown[t]
        name = f"h{len(self.shown)}"
        self.shown[t] = [name, None]
        def mix(s, x): return (s * 31 + x) % P
        if t == "Int": body, run = "return mix(s, v % 1000003)", lambda s, v: mix(s, v % P if v >= 0 else -(-v % P))
        elif t == "Bool": body, run = "return mix(s, if v { 7 } else { 9 })", lambda s, v: mix(s, 7 if v else 9)
        elif t in ("Text", "Bytes"):
            d = "v" if t == "Bytes" else "v.asBytes()"
            body = f"let n = v.len return mix(mix(s, n), if n == 0 {{ 0 }} else {{ {d}[0] * 65536 + {d}[n / 2] * 256 + {d}[n - 1] }})"
            def run(s, v):
                b = v if t == "Bytes" else v.encode()
                return mix(mix(s, len(b)), b[0] * 65536 + b[len(b) // 2] * 256 + b[-1] if b else 0)
        elif t[0] == "List":
            f, g = self.show(t[1])[0], self.shown[t[1]]
            body = f"var h = mix(s, v.len) for x in v {{ h = {f}(h, x) }} return h"
            def run(s, v):
                s = mix(s, len(v))
                for x in v: s = g[1](s, x)
                return s
        elif t[0] == "Map":
            k, f, g, w = self.show(t[1])[0], self.show(t[2])[0], self.shown[t[1]], self.shown[t[2]]
            body = f"var h = mix(s, v.len) for k in v.keys() {{ h = {f}({k}(h, k), v[k]) }} return h"
            def run(s, v):
                s = mix(s, len(v))
                for a, b in v: s = w[1](g[1](s, a), b)
                return s
        elif t[0] == "Option":
            f, g = self.show(t[1])[0], self.shown[t[1]]
            body, run = f"return match v {{ Some(x) {{ {f}(mix(s, 3), x) }} None {{ mix(s, 4) }} }}", lambda s, v: g[1](mix(s, 3), v[1]) if v[0] == "Some" else mix(s, 4)
        elif t[0] == "Result":
            f, g, e, w = self.show(t[1])[0], self.shown[t[1]], self.show("Text")[0], self.shown["Text"]
            body, run = f"return match v {{ Ok(x) {{ {f}(mix(s, 5), x) }} Err(e) {{ {e}(mix(s, 6), e) }} }}", lambda s, v: g[1](mix(s, 5), v[1]) if v[0] == "Ok" else w[1](mix(s, 6), v[1])
        elif t[0] == "rec":
            parts = [(f, self.show(x)[0], self.shown[x]) for f, x in self.records[t[1]]]
            body = "var h = mix(s, 8) " + " ".join(f"h = {g}(h, v.{f})" for f, g, _ in parts) + " return h"
            def run(s, v):
                s = mix(s, 8)
                for (_, _, g), x in zip(parts, v): s = g[1](s, x)
                return s
        else:
            arms, runs = [], {}
            for i, (n, types) in enumerate(self.enums[t[1]]):
                fs = [(self.show(x)[0], self.shown[x]) for x in types]
                code = f"mix(s, {i + 20})"
                for k, (g, _) in enumerate(fs): code = f"{g}({code}, x{k})"
                arms.append(n + ("(" + ", ".join(f"x{k}" for k in range(len(fs))) + ")" if fs else "") + f" {{ {code} }}")
                runs[n] = i + 20, [g for _, g in fs]
            body = "return match v { " + " ".join(arms) + " }"
            def run(s, v):
                k, fs = runs[v[0]]
                s = mix(s, k)
                for g, x in zip(fs, v[1:]): s = g[1](s, x)
                return s
        self.shown[t][1] = run
        self.lines.append(f"fn {name}(s: Int, v: {self.name(t)}) -> Int {{ {body} }}")
        return self.shown[t]

    # An expression is its text and a function of the variables. The scope has the type of each variable and whether it changes.

    def paths(self, want):
        """Places in the variables with this type. A number stands for an index that may be outside."""
        found = []
        def walk(code, run, t, depth, guards=()):
            if t == want: found.append(self.guarded(t, code, run, guards))
            if depth == 0 or isinstance(t, str): return
            if t[0] == "rec":
                for i, (f, x) in enumerate(self.records[t[1]]): walk(f"{code}.{f}", lambda env, i=i: run(env)[i], x, depth - 1, guards)
            if t[0] == "List":
                guards = (*guards, (code, run))
                walk(*self.item(code, run), t[1], depth - 1, guards)
        for n, (t, _) in list(self.scope.items()): walk(n, lambda env, n=n: env[n], t, 3)
        if not self.pure and self.r.random() < .3:
            for n, t in self.globals: walk(n, lambda env, n=n: self.world[n], t, 3)
        return found

    def item(self, code, run):
        index, at = self.index(code, run)
        def get(env):
            v, i = run(env), at(env)
            if not 0 <= i < len(v): raise Stop
            return v[i]
        return f"{code}[{index}]", get

    def guarded(self, t, code, run, guards):
        """The value of a place, or another one when a list on the way there is empty."""
        if not guards or self.r.random() < .03: return code, run
        other = self.literal(t, 0)
        return f"(if {' && '.join(f'{c}.len > 0' for c, _ in guards)} {{ {code} }} else {{ {other[0]} }})", lambda env: run(env) if all(len(g(env)) for _, g in guards) else other[1](env)

    def index(self, code, run):
        """An index that is mostly inside, unless the list is empty."""
        r = self.r
        k = r.random()
        if k < .4: return "0", lambda env: 0
        if k < .6: return f"{code}.len - 1", lambda env: len(run(env)) - 1
        ints = [n for n, (t, _) in self.scope.items() if t == "Int"]
        if not ints: return "0", lambda env: 0
        n = r.choice(ints)
        if k < .605: return n, lambda env: env[n]
        def at(env): return env[n] % len(run(env)) if run(env) else self.fail()
        return f"(({n} % {code}.len) + {code}.len) % {code}.len", at

    def literal(self, t, depth=2):
        r = self.r
        if t == "Int":
            v = r.choice(FAR) if r.random() < .03 else r.choice(INTS)
            return (str(v) if v >= 0 else f"(0 - {-v})" if v > -2 ** 63 else f"(0 - {2 ** 63 - 1} - 1)"), lambda env: v
        if t == "Bool":
            v = r.random() < .5
            return str(v).lower(), lambda env: v
        if t == "Text":
            if r.random() < .5:
                # One with memory and owners, which a text in the program has not
                n = r.randrange(1000)
                return f"made({n})", lambda env: f"made {n}"
            v = r.choice(TEXTS)
            return f'"{v}"', lambda env: v
        if t == "Bytes" and not self.pure and r.random() < self.filed: return self.stays()
        if t == "Bytes":
            n, v = r.choice([0, 1, 3, 16, 17, 40, 5000, 9000]), r.choice([0, 7, 200])
            return f"bytes({n}, {v})", lambda env: bytes([v]) * n
        if t[0] == "List":
            parts = [self.expression(t[1], depth - 1) for _ in range(r.choice([0, 1, 2, 3, 4]) if depth > 0 else 0)]
            if not parts: return f"emptyList<{self.name(t[1])}>()", lambda env: ()
            return "[" + ", ".join(p[0] for p in parts) + "]", lambda env: tuple(p[1](env) for p in parts)
        if t[0] == "Map":
            if depth <= 0 or r.random() < .3: return f"emptyMap<{t[1]}, {self.name(t[2])}>()", lambda env: ()
            return self.put(t, (f"emptyMap<{t[1]}, {self.name(t[2])}>()", lambda env: ()), depth)
        if t[0] in ("Option", "Result"):
            if depth <= 0 or r.random() < .3:
                if t[0] == "Option": return f"None<{self.name(t[1])}>()", lambda env: ("None",)
                e = self.expression("Text", depth - 1)
                return f"Err<{self.name(t[1])}>({e[0]})", lambda env: ("Err", e[1](env))
            e, word = self.expression(t[1], depth - 1), "Some" if t[0] == "Option" else "Ok"
            return f"{word}({e[0]})", lambda env: (word, e[1](env))
        if t[0] == "rec":
            parts = [self.expression(x, depth - 1) for _, x in self.records[t[1]]]
            order = list(range(len(parts)))
            r.shuffle(order)
            def run(env):
                made = {i: parts[i][1](env) for i in order}
                return tuple(made[i] for i in range(len(parts)))
            return f"{self.name(t)} {{ " + ", ".join(f"{self.records[t[1]][i][0]}: {parts[i][0]}" for i in order) + " }", run
        n, types = r.choice([v for v in self.enums[t[1]] if depth > 0 or not v[1]])
        parts = [self.expression(x, depth - 1) for x in types]
        return f"{self.name(t)}.{n}" + ("(" + ", ".join(p[0] for p in parts) + ")" if parts else ""), lambda env: (n, *[p[1](env) for p in parts])

    def put(self, t, m, depth):
        k, v = self.key(t[1]), self.expression(t[2], depth - 1)
        return f"{m[0]}.put({k[0]}, {v[0]})", lambda env: self.size(self.stored(m[1](env), k[1](env), v[1](env)))

    @staticmethod
    def stored(m, k, v): return tuple((a, v if a == k else b) for a, b in m) if any(a == k for a, _ in m) else m + ((k, v),)

    def key(self, t):
        if self.r.random() < .2: return self.expression(t, 1)
        v = self.r.choice(KEYS[t])
        return key_text(v), lambda env: v

    def small(self, depth):
        """An Int from 0 to 9."""
        if self.r.random() < .5:
            n = self.r.choice([0, 0, 1, 1, 2, 3, 5])
            return str(n), lambda env: n
        e = self.expression("Int", depth)
        return f"(({e[0]}) % 5 + 4)", lambda env: (lambda x: (x % 5 if x >= 0 else -(-x % 5)) + 4)(e[1](env))

    def branches(self, t, depth):
        """A match over some value, or an if."""
        r = self.r
        if r.random() < .3:
            c, b = self.expression("Bool", depth - 1), self.expression(t, depth - 1)
            words = [] if self.arrows else ["break", "continue"] * (self.loops > 0) + ["return"] * (self.result is not None)
            if words and r.random() < .3:
                # The way out while other values of the expression wait
                word = r.choice(words)
                e = self.expression(self.result, 0) if word == "return" else ("", lambda env: None)
                def out(env):
                    if c[1](env): raise Leave(word, e[1](env))
                    return b[1](env)
                return f"(if {c[0]} {{ {word} {e[0]} }} else {{ {b[0]} }})", out
            a = self.expression(t, depth - 1)
            return f"(if {c[0]} {{ {a[0]} }} else {{ {b[0]} }})", lambda env: a[1](env) if c[1](env) else b[1](env)
        over = r.choice([("Option", self.type(1)), ("Result", self.type(1)), ("enum", r.randrange(len(self.enums)))] + [x for x, _ in self.scope.values() if x[0] in ("Option", "Result", "enum")] * 3)
        e = self.expression(over, depth - 1)
        arms = self.arms(over)
        parts, runs = [], {}
        for n, types in arms:
            names = [self.fresh() for _ in types]
            for x, y in zip(names, types): self.scope[x] = (y, False)
            b = self.expression(t, depth - 1)
            for x in names: del self.scope[x]
            parts.append(n + (f"({', '.join(names)})" if names else "") + f" {{ {b[0]} }}")
            runs[n] = names, b[1]
        def run(env):
            self.step()
            v = e[1](env)
            names, b = runs[v[0]]
            env.update(zip(names, v[1:]))
            return b(env)
        return f"(match {e[0]} {{ {' '.join(parts)} }})", run

    def arms(self, t):
        arms = [("Some", [t[1]]), ("None", [])] if t[0] == "Option" else [("Ok", [t[1]]), ("Err", ["Text"])] if t[0] == "Result" else list(self.enums[t[1]])
        self.r.shuffle(arms)
        return arms

    def arrow(self, item, t, depth):
        n = self.fresh()
        self.scope[n] = (item, False)
        if self.r.random() < .35 and self.inArrow < 2 and len(self.lines) < 400:
            e = self.steps_behind(t)
            del self.scope[n]
            def leaves(env, x):
                env[n] = x
                return e[1](env)
            return f"{n} => {{\n{e[0]}\n}}", leaves
        self.arrows += 1
        e = self.expression(t, depth)
        self.arrows -= 1
        del self.scope[n]
        def run(env, x):
            env[n] = x
            return e[1](env)
        return f"{n} => {e[0]}", run

    def steps_behind(self, t):
        """Several steps with a return among them, and a last line that gives the value or leaves on all its ways."""
        r = self.r
        kept = self.lines, self.loops, self.result, self.arrows, self.asks, self.indent, self.favorite, dict(self.scope)
        self.lines, self.loops, self.result, self.arrows, self.asks, self.indent, self.favorite = [], 0, t, 0, False, 3, None
        self.inArrow += 1
        body = []
        for _ in range(r.choice([0, 1, 1, 2])): body += self.statement()
        body += self.leave()
        last = self.ending(t)
        self.inArrow -= 1
        lines = self.lines
        self.lines, self.loops, self.result, self.arrows, self.asks, self.indent, self.favorite, self.scope = kept
        self.lines += [l for l in lines if l.startswith("fn h")]
        def run(env):
            try:
                for s in body:
                    self.step()
                    s(env)
                return last[1](env)
            except Leave as e:
                if e.args[0] != "return": raise
                return e.args[1]
        return "\n".join([l for l in lines if not l.startswith("fn h")] + [last[0]]), run

    def ending(self, t):
        """The last line of a function: a value, or a choice whose parts all leave."""
        a = self.expression(t, self.r.choice([0, 1, 2]))
        # A line that starts with [ goes on with the value in the line above.
        if self.r.random() < .6: return a if a[0][0] != "[" else (f"return {a[0]}", a[1])
        b = self.expression(t, 1)
        if self.r.random() < .5:
            c = self.expression("Bool", 1)
            return f"if {c[0]} {{ return {a[0]} }} else {{ return {b[0]} }}", lambda env: a[1](env) if c[1](env) else b[1](env)
        o = self.expression(("Option", "Int"), 1)
        x = self.fresh()
        return f"match {o[0]} {{ Some({x}) {{ if {x} > 1 {{ return {a[0]} }} else {{ return {b[0]} }} }} None {{ return {b[0]} }} }}", lambda env: (lambda v: a[1](env) if v[0] == "Some" and v[1] > 1 else b[1](env))(o[1](env))

    def whole(self, n):
        if not -2 ** 63 <= n < 2 ** 63: raise Stop
        return n

    def expression(self, t, depth):
        r = self.r
        k = r.random()
        if depth <= 0 or k < .3:
            found = self.paths(t) if r.random() < .85 else []
            return r.choice(found) if found else self.literal(t, depth)
        if k < .42:
            fits = [f for f in self.functions if f["result"] == t and (f["pure"] or not self.pure)]
            if fits: return self.call(r.choice(fits), depth)
        if k < .56: return self.branches(t, depth)
        fits = [] if self.pure else [n for n, x in self.globals if x == t]
        if fits and k < .7:
            n, e = r.choice(fits), self.expression(t, depth - 1)
            def swap(env):
                v = e[1](env)
                old, self.world[n] = self.world[n], v
                return old
            return f"exchange({n}, {e[0]})", swap
        if k < .62:
            word = r.choice(["Option", "Result"])
            a, b = self.expression((word, t), depth - 1), self.expression(t, depth - 1)
            def run(env):
                v = a[1](env)
                return v[1] if v[0] in ("Some", "Ok") else b[1](env)
            return f"({a[0]}).getOr({b[0]})", run
        if k < .67:
            m = self.expression(("Map", r.choice(["Text", "Int"]), t), depth - 1)
            q, b = self.key("Text"), self.expression(t, depth - 1)
            m = self.expression(("Map", "Text", t), depth - 1)
            def run(env):
                v, key = dict(m[1](env)), q[1](env)
                return v[key] if key in v else b[1](env)
            return f"({m[0]}).getOr({q[0]}, {b[0]})", run
        return getattr(self, "some" + (t if isinstance(t, str) else t[0]))(t, depth - 1)

    def someInt(self, t, d):
        r = self.r
        k = r.randrange(9)
        if k == 0:
            x = self.type(2)
            e, g = self.expression(x, d), self.show(x)
            return f"{g[0]}(1, {e[0]})", lambda env: (self.step(3), g[1](1, e[1](env)))[1]
        if k == 1:
            x = r.choice(["Text", "Bytes", ("List", self.type(1)), ("Map", "Int", self.type(1))])
            e = self.expression(x, d)
            return f"({e[0]}).len", lambda env: len(e[1](env))
        if k == 2:
            x = self.type(1)
            e = self.expression(("List", x), d)
            if r.random() < .5:
                a = self.arrow(x, "Bool", d)
                return f"({e[0]}).count({a[0]})", lambda env: sum(a[1](env, v) for v in e[1](env))
            a = self.arrow(x, "Int", d)
            def run(env):
                s = 0
                for v in e[1](env): s = self.whole(s + a[1](env, v))
                return s
            return f"({e[0]}).sum({a[0]})", run
        if k == 3:
            e = self.expression("Bytes", d)
            return f"firstOf({e[0]})", lambda env: (*e[1](env)[:1], 9)[0]
        if k == 4:
            x = self.type(1)
            a, b = self.expression(("List", x), d), self.expression(x, d)
            def run(env):
                v, w = a[1](env), b[1](env)
                return v.index(w) if w in v else len(v)
            return f"({a[0]}).indexOf({b[0]})", run
        a, b, op = self.expression("Int", d), self.expression("Int", d), r.choice(["+", "-", "+", "-", "*", "/", "%"])
        if op in "/%":
            n = r.choice([1, 2, 3, 7, 8, 100])
            def run(env):
                x = a[1](env)
                return (abs(x) // n if op == "/" else abs(x) % n) * (1 if x >= 0 else -1)
            return f"({a[0]}) {op} {n}", run
        def run(env):
            x, y = a[1](env), b[1](env)
            return self.whole(x + y if op == "+" else x - y if op == "-" else x * y)
        return f"(({a[0]}) {op} ({b[0]}))", run

    def fail(self): raise Stop

    def someBool(self, t, d):
        r = self.r
        k = r.randrange(5)
        if k == 0:
            a, b, op = self.expression("Int", d), self.expression("Int", d), r.choice(["<", "<=", ">", ">=", "==", "!="])
            return f"(({a[0]}) {op} ({b[0]}))", lambda env: (lambda x, y: {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y, "==": x == y, "!=": x != y}[op])(a[1](env), b[1](env))
        if k == 1:
            x = self.type(2)
            a, b = self.expression(x, d), self.expression(x, d)
            same = lambda env: self.equal(x, a[1](env), b[1](env))
            return f"(({a[0]}) == ({b[0]}))", same
        if k == 2:
            a = self.expression("Bool", d)
            return f"!({a[0]})", lambda env: not a[1](env)
        if k == 3:
            a, b, op = self.expression("Bool", d), self.expression("Bool", d), r.choice(["&&", "||"])
            return f"(({a[0]}) {op} ({b[0]}))", (lambda env: a[1](env) and b[1](env)) if op == "&&" else lambda env: a[1](env) or b[1](env)
        x = self.type(1)
        e = self.expression(("List", x), d)
        a, op = self.arrow(x, "Bool", d), r.choice(["any", "all"])
        def run(env):
            for v in e[1](env):
                if a[1](env, v) == (op == "any"): return op == "any"
            return op == "all"
        return f"({e[0]}).{op}({a[0]})", run

    def equal(self, t, a, b):
        self.step(5)
        if t[0] == "Map" and not isinstance(t, str):
            x, y = dict(a), dict(b)
            return x.keys() == y.keys() and all(self.equal(t[2], x[k], y[k]) for k in x)
        if isinstance(t, str): return a == b
        if t[0] == "List": return len(a) == len(b) and all(self.equal(t[1], x, y) for x, y in zip(a, b))
        if t[0] == "rec": return all(self.equal(x, v, w) for (_, x), v, w in zip(self.records[t[1]], a, b))
        if a[0] != b[0]: return False
        types = [t[1]] if a[0] in ("Some", "Ok") else ["Text"] if a[0] == "Err" else [] if a[0] == "None" else dict(self.enums[t[1]])[a[0]]
        return all(self.equal(x, v, w) for x, v, w in zip(types, a[1:], b[1:]))

    def span(self, e, d, name):
        """A part of a value. Sometimes its places are wrong."""
        a, b, k = self.small(d), self.small(d), self.r.random()
        def run(env):
            v, i, j = e[1](env), a[1](env), b[1](env) if k < .94 or k > .97 else 0
            if k < .94: return v[min(i, len(v)):min(i + j, len(v))]
            if i > len(v) or k > .97 and i + j > len(v): raise Stop
            return v[i:i + j] if k > .97 else v[i:]
        if k < .94: return f"{name}({e[0]}, {a[0]}, {b[0]})", run
        return f"cut{name[6:]}({e[0]}, {a[0]}, {b[0]})" if k > .97 else f"({e[0]}).slice({a[0]})", run

    def someText(self, t, d):
        r = self.r
        k = r.randrange(6)
        if k == 0:
            e = self.expression("Int", d)
            return f"intText({e[0]})", lambda env: str(e[1](env))
        if k == 1:
            e = self.expression("Text", d)
            return self.span(e, d, "partOfText")
        if k == 2:
            e, n = self.expression("Text", d), self.small(d)
            return f"({e[0]}).repeat({n[0]})", lambda env: self.size(e[1](env) * n[1](env))
        if k == 3:
            e, s = self.expression(("List", "Text"), d), self.expression("Text", d)
            return f"({e[0]}).join({s[0]})", lambda env: (lambda a, b: self.size(b.join(a)))(e[1](env), s[1](env))
        a, b = self.expression("Text", d), self.expression("Text", d)
        return f"(({a[0]}) + ({b[0]}))", lambda env: self.size(a[1](env) + b[1](env))

    def someBytes(self, t, d):
        r = self.r
        k = r.randrange(6)
        if k == 0:
            e = self.expression("Text", d)
            return f"({e[0]}).asBytes()", lambda env: e[1](env).encode()
        if k < 3: return self.span(self.expression("Bytes", d), d, "partOfBytes")
        if k == 3 and not self.pure: return self.stays()
        a, b = self.expression("Bytes", d), self.expression("Bytes", d)
        return f"(({a[0]}) + ({b[0]}))", lambda env: self.size(a[1](env) + b[1](env))

    def stays(self):
        """Bytes that stay in their file until something reads them."""
        a, n = self.r.choice([0, 1, 5, 4000]), self.r.choice([0, 1, 7, 6000])
        return f"inFile({a}, {n})", lambda env: self.file[a:a + n]

    def someList(self, t, d):
        r = self.r
        k = r.randrange(12)
        e = self.expression(t, d)
        if k == 0: return self.span(e, d, "partOfList")
        if k == 1:
            b = self.expression(t, d)
            return f"(({e[0]}) + ({b[0]}))", lambda env: self.size(e[1](env) + b[1](env))
        if k == 2: return f"({e[0]}).reversed()", lambda env: e[1](env)[::-1]
        if k == 3: return f"shorter({e[0]})", lambda env: e[1](env)[:-1]
        if k == 4:
            a = self.arrow(t[1], "Bool", d)
            return f"({e[0]}).filter({a[0]})", lambda env: tuple(v for v in e[1](env) if a[1](env, v))
        if k in (5, 6):
            x = self.type(1)
            e, a = self.expression(("List", x), d), self.arrow(x, t[1], d)
            if not self.pure and r.random() < .3: return f"({e[0]}).mapped({a[0]})", lambda env: tuple(a[1](env, v) for v in e[1](env))
            return f"({e[0]}).map({a[0]})", lambda env: tuple(a[1](env, v) for v in e[1](env))
        if k == 7:
            n, v = self.small(d), self.expression(t[1], d)
            return f"filledList({n[0]}, {v[0]})", lambda env: (lambda i, x: (x,) * i)(n[1](env), v[1](env))
        if k == 8:
            x = self.expression(("Map", "Int", t[1]), d)
            return f"({x[0]}).values()", lambda env: tuple(v for _, v in x[1](env))
        if k == 9:
            a = self.arrow(t[1], "Int", d)
            return f"({e[0]}).sortedBy({a[0]})", lambda env: tuple(v for _, _, v in sorted(((a[1](env, v), i, v) for i, v in enumerate(e[1](env))), key=lambda x: x[:2]))
        v = self.expression(t[1], d)
        if k == 10: return f"({e[0]}).push({v[0]})", lambda env: self.size(e[1](env) + (v[1](env),))
        op = r.choice(["insert", "insert", "insert", "withItem"])
        def run(env):
            a, x = e[1](env), v[1](env)
            if op == "insert": return self.size((x,) + a)
            return (x,) + a[1:] if a else self.fail()
        return f"({e[0]}).{op}(0, {v[0]})", run

    def someMap(self, t, d):
        m = self.expression(t, d)
        if self.r.random() < .7: return self.put(t, (f"({m[0]})", m[1]), d + 1)
        k = self.key(t[1])
        return f"({m[0]}).remove({k[0]})", lambda env: (lambda v, key: tuple((a, b) for a, b in v if a != key))(m[1](env), k[1](env))

    def someOption(self, t, d):
        k = self.r.randrange(3)
        if k == 0:
            m, q = self.expression(("Map", "Text", t[1]), d), self.key("Text")
            def run(env):
                v, key = dict(m[1](env)), q[1](env)
                return ("Some", v[key]) if key in v else ("None",)
            return f"({m[0]}).get({q[0]})", run
        if k == 1:
            e, a = self.expression(("List", t[1]), d), self.arrow(t[1], "Bool", d)
            def run(env):
                for v in e[1](env):
                    if a[1](env, v): return ("Some", v)
                return ("None",)
            return f"({e[0]}).find({a[0]})", run
        return self.literal(t, d + 1)

    def someResult(self, t, d):
        if self.r.random() < .4:
            e, i = self.expression(("List", t[1]), d), self.small(d)
            def run(env):
                v, k = e[1](env), i[1](env)
                return ("Ok", v[k]) if k < len(v) else ("Err", "outside")
            return f"outside(({e[0]}).tryGet({i[0]}))", run
        return self.literal(t, d + 1)

    def somerec(self, t, d): return self.literal(t, d + 1)
    def someenum(self, t, d): return self.literal(t, d + 1)

    # Statements

    def add(self, text): self.lines.append("    " * self.indent + text)

    def block(self, count, extra=()):
        """A block with names of its own. The result runs it."""
        kept, self.indent = dict(self.scope), self.indent + 1
        for n, t in extra: self.scope[n] = (t, False)
        done = []
        for _ in range(count): done += self.statement()
        self.scope, self.indent = kept, self.indent - 1
        def run(env):
            for s in done:
                self.step()
                s(env)
        return run

    def declare(self, t=None, word=None):
        t = t or self.type()
        e, n, word = self.expression(t, self.r.choice([0, 1, 1, 2, 3])), self.fresh(), word or self.r.choice(["let", "var", "var"])
        self.add(f"{word} {n} = {e[0]}")
        self.scope[n] = (t, word == "var")
        def run(env): env[n] = e[1](env)
        return [run]

    def print(self):
        found = [(n, t) for n, (t, _) in self.scope.items()]
        if not found or self.pure: return self.declare()
        n, t = self.r.choice(found)
        g = self.show(t)
        self.add(f"print({g[0]}(1, {n}))")
        def run(env):
            self.step(3)
            self.out.append(str(g[1](1, env[n])))
        return [run]

    def change(self):
        """Another value for a place inside of a variable."""
        r = self.r
        found = [(n, t) for n, (t, writable) in self.scope.items() if writable]
        if not found: return self.declare(None, "var")
        n, t = self.favorite or r.choice(found)
        code, steps, guards = n, [], []
        while not isinstance(t, str) and t[0] in ("rec", "List", "Map") and r.random() < .7:
            if t[0] == "rec":
                i = r.randrange(len(self.records[t[1]]))
                f, t = self.records[t[1]][i]
                code += f".{f}"
                steps.append(lambda env, v, i=i: i)
            elif t[0] == "List":
                index, at = self.index("«»", lambda env: self.fail() if self.here is None else self.here)
                index = index.replace("«»", code)
                guards.append((code, len(steps)))
                def inside(env, v, at=at):
                    self.here = v
                    return at(env)
                code += f"[{index}]"
                steps.append(inside)
                t = t[1]
            else:
                q = r.choice(KEYS[t[1]])
                code += f"[{key_text(q)}]"
                if q == -7: return self.print()
                steps.append(lambda env, v, q=q: (q,))
                t = t[2]
        def store(places, v, new, put=False):
            if not places: return new(v)
            i = places[0]
            if isinstance(i, tuple):
                if i[0] not in dict(v): return self.size(v + ((i[0], new(None)),)) if put and len(places) == 1 else self.fail()
                return tuple((a, store(places[1:], b, new, put) if a == i[0] else b) for a, b in v)
            if not 0 <= i < len(v): raise Stop
            return v[:i] + (store(places[1:], v[i], new, put),) + v[i + 1:]
        def places(env):
            """The indexes are worked out in front of the new value. Whether they are inside counts behind it."""
            v, found = env[n], []
            for s in steps:
                i = s(env, v)
                found.append(i)
                if isinstance(i, tuple): v = dict(v or ()).get(i[0])
                else: v = v[i] if v and 0 <= i < len(v) else None
            return found
        k, op = r.random(), r.choice(["push", "push", "push", "insert", "remove", "dropLast"])
        if t[0] == "List" and k < .75 and op in ("remove", "dropLast"): guards.append((code, len(steps)))
        if r.random() < .04: guards = []
        run = self.assign(n, t, code, k, op, places, store, "if " + " && ".join(f"{g}.len > 0" for g, _ in guards) + " { " if guards else "", " }" if guards else "")
        def careful(env):
            """Every list on the way there has an item, or nothing happens."""
            for _, count in guards:
                v = env[n]
                for s in steps[:count]:
                    i = s(env, v)
                    if isinstance(i, tuple): v = dict(v)[i[0]] if i[0] in dict(v) else self.fail()
                    else: v = v[i] if 0 <= i < len(v) else self.fail()
                if not v: return
            run(env)
        return [careful]

    def hold(self):
        """A part of a value has a name of its own while the value around it changes."""
        found = [(n, t) for n, (t, writable) in self.scope.items() if writable and not isinstance(t, str)]
        if not found: return self.declare(None, "var")
        n, t = self.r.choice(found)
        scope, self.scope = self.scope, {n: (t, True)}
        places = [(x, p) for x in ["Text", "Bytes", ("List", "Text"), *(("rec", i) for i in range(len(self.records))), *(("enum", i) for i in range(len(self.enums)))] for p in self.paths(x)]
        self.scope = scope
        if not places: return self.change()
        (x, e), part = self.r.choice(places), self.fresh()
        self.add(f"let {part} = {e[0]}")
        self.scope[part] = (x, False)
        def start(env): env[part] = e[1](env)
        done, self.favorite = [start], (n, t)
        for _ in range(self.r.randint(1, 3)): done += self.change()
        self.favorite = None
        g = self.show(x)
        if self.pure: return done
        self.add(f"print({g[0]}(1, {part}))")
        return done + [lambda env: self.out.append(str(g[1](1, env[part])))]

    def assign(self, n, t, code, k, op, places, store, front, end):
        """One change. The index of a place, what stands there and the new value come in this order."""
        r, depth = self.r, self.r.choice([0, 1, 1, 2, 3])
        if t[0] == "List" and k < .75:
            v = self.expression(t[1], depth)
            self.add(f"{front}{code}.{op}(" + {"push": v[0], "insert": f"0, {v[0]}", "remove": "0", "dropLast": ""}[op] + ")" + end)
            def run(env):
                at = places(env)
                x = v[1](env) if op in ("push", "insert") else None
                def new(a):
                    if op == "push": return self.size(a + (x,))
                    if op == "insert": return self.size((x,) + a)
                    return (a[1:] if op == "remove" else a[:-1]) if a else self.fail()
                env[n] = store(at, env[n], new)
            return run
        if t[0] == "Map" and k < .75:
            q, v = r.choice(KEYS[t[1]][:3]), self.expression(t[2], depth)
            key = key_text(q)
            gone = r.random() < .3
            self.add(front + (f"{code}.remove({key})" if gone else f"{code}.put({key}, {v[0]})" if r.random() < .5 or q == -7 else f"{code}[{key}] = {v[0]}") + end)
            def run(env):
                at = places(env)
                x = None if gone else v[1](env)
                env[n] = store(at, env[n], lambda m: tuple((a, b) for a, b in m if a != q) if gone else self.size(self.stored(m, q, x)))
            return run
        op = "+=" if t in ("Int", "Text", "Bytes") and r.random() < .3 else "="
        v = self.expression(t, depth)
        self.add(f"{front}{code} {op} {v[0]}{end}")
        def run(env):
            at = places(env)
            x = v[1](env)
            def new(a):
                if op == "=": return x
                return self.whole(a + x) if t == "Int" else self.size(a + x)
            env[n] = store(at, env[n], new, op == "=")
        return run

    def poke(self):
        """A byte of a buffer in a variable."""
        found = [n for n, (t, writable) in self.scope.items() if writable and t == "Bytes"]
        if not found: return self.declare("Bytes", "var")
        n, v = self.r.choice(found), self.r.randrange(256)
        index, at = self.index(n, lambda env: env[n])
        self.add(f"if {n}.len > 0 {{ {n}[{index}] = {v} }}")
        def run(env):
            if not env[n]: return
            b, i = env[n], at(env)
            if not 0 <= i < len(b): raise Stop
            env[n] = b[:i] + bytes([v]) + b[i + 1:]
        return [run]

    def loop(self):
        r = self.r
        n, k, count = self.fresh(), r.random(), r.randint(1, 4)
        if k < .5:
            t = self.type(1)
            # A break in the first line of a loop would leave none.
            loops, self.loops = self.loops, 0
            e = self.expression(("List", t), r.choice([0, 0, 1, 2]))
            self.loops = loops
            self.add(f"for {n} in {e[0]} {{")
            items = e[1]
        elif k < .8:
            t, last = "Int", r.randint(1, 5)
            self.add(f"for {n} in 0..{last} {{")
            items = lambda env: range(last)
        else:
            t, last = "Int", r.randint(1, 5)
            count_ = self.fresh()
            self.add(f"var {count_} = 0")
            self.add(f"while {count_} < {last} {{")
            self.add(f"    let {n} = {count_}")
            self.add(f"    {count_} += 1")
            items = lambda env: range(last)
        self.loops += 1
        body = self.block(count, [(n, t)])
        self.add("}")
        self.loops -= 1
        def run(env):
            for v in items(env):
                env[n] = v
                try: body(env)
                except Leave as e:
                    if e.args[0] == "break": break
                    if e.args[0] != "continue": raise
        return [run]

    def choose(self):
        r = self.r
        if r.random() < .35:
            c = self.expression("Bool", 2)
            self.add(f"if {c[0]} {{")
            a, b = self.block(r.randint(1, 3)), None
            if r.random() < .5:
                self.add("} else {")
                b = self.block(r.randint(1, 3))
            self.add("}")
            def run(env):
                if c[1](env): a(env)
                elif b: b(env)
            return [run]
        over = r.choice([("Option", self.type(1)), ("Result", self.type(1)), ("enum", r.randrange(len(self.enums)))] + [x for x, _ in self.scope.values() if x[0] in ("Option", "Result", "enum")] * 4)
        e = self.expression(over, r.choice([0, 0, 1, 2]))
        self.add(f"match {e[0]} {{")
        self.indent += 1
        runs = {}
        for n, types in self.arms(over):
            names = [self.fresh() for _ in types]
            self.add(n + (f"({', '.join(names)})" if names else "") + " {")
            runs[n] = names, self.block(r.randint(1, 3), list(zip(names, types)))
            self.add("}")
        self.indent -= 1
        self.add("}")
        def run(env):
            v = e[1](env)
            names, b = runs[v[0]]
            env.update(zip(names, v[1:]))
            b(env)
        return [run]

    def leave(self):
        words = ["break", "continue"] * (self.loops > 0) + ["return"] * (self.result is not None)
        if not words: return self.print()
        word, c = self.r.choice(words), self.expression("Bool", 1)
        e = self.expression(self.result, 1) if word == "return" else ("", lambda env: None)
        if self.r.random() < .5 and word != "return" or word == "return" and self.r.random() < .4:
            # A value, or the way out in the middle of an expression
            t, n = self.type(1), self.fresh()
            o = self.expression(("Option", t), 1)
            x = self.fresh()
            self.add(f"let {n} = match {o[0]} {{ Some({x}) {{ {x} }} None {{ {word} {e[0]} }} }}")
            self.scope[n] = (t, False)
            def run(env):
                v = o[1](env)
                if v[0] == "None": raise Leave(word, e[1](env))
                env[n] = v[1]
            return [run]
        self.add(f"if {c[0]} {{ {word} {e[0]} }}")
        def run(env):
            if c[1](env): raise Leave(word, e[1](env))
        return [run]

    def question(self):
        """A failure of a call goes to the caller."""
        if self.result is None or self.result[0] != "Result" or not self.asks: return self.leave()
        t, n = self.type(1), self.fresh()
        e = self.expression(("Result", t), 2)
        self.add(f"let {n} = ({e[0]})?")
        self.scope[n] = (t, False)
        def run(env):
            v = e[1](env)
            if v[0] == "Err": raise Leave("return", v)
            env[n] = v[1]
        return [run]

    def parallel(self):
        """The work of a function in other processes."""
        fits = [f for f in self.functions if f["pure"] and len(f["params"]) == 1 and f["result"] in ("Int", "Bool", "Text", "Bytes")]
        if not fits or self.pure or self.loops: return self.print()
        f = self.r.choice(fits)
        self.forks += 1
        t, out = f["params"][0][1], ("List", f["result"])
        self.filed = .6
        e, n, g = self.literal(("List", t), 2) if self.r.random() < .6 else self.expression(("List", t), 2), self.fresh(), self.show(out)
        self.filed = .1
        self.add(f"match ({e[0]}).parallelMap({f['name']}) {{ Ok({n}) {{ print({g[0]}(1, {n})) }} Err(_) {{ print(\"failed\") }} }}")
        def run(env):
            items = e[1](env)
            try: self.out.append(str(g[1](1, tuple(self.enter(f, [v]) for v in items))))
            except Stop: self.out.append("failed")
        return [run]

    def remember(self):
        """A new value for a variable of the process."""
        if self.pure or not self.globals: return self.change()
        n, t = self.r.choice(self.globals)
        e = self.expression(t, self.r.choice([0, 1, 2, 3]))
        self.add(f"{n} = {e[0]}")
        def run(env):
            v = e[1](env)
            self.world[n] # the old value is worked out first, and that can fail
            self.world[n] = v
        return [run]

    def statement(self):
        k = self.r.random()
        if self.indent > 4 or len(self.lines) > 260: return self.declare() if k < .3 else self.print() if k < .5 else self.change()
        if k < .2: return self.declare()
        if k < .45: return self.change()
        if k < .5: return self.hold()
        if k < .55: return self.poke()
        if k < .67: return self.loop()
        if k < .8: return self.choose()
        if k < .87: return self.leave()
        if k < .91: return self.question()
        if k < .925 and not self.inArrow: return self.parallel()
        if k < .96: return self.remember()
        return self.print()

    # Functions

    def call(self, f, depth):
        args = [self.expression(t, depth - 1) for _, t in f["params"]]
        return f"{f['name']}({', '.join(a[0] for a in args)})", lambda env: self.enter(f, [a[1](env) for a in args])

    def enter(self, f, values):
        self.step(3)
        env = dict(zip([n for n, _ in f["params"]], values))
        try: f["run"](env)
        except Leave as e: return e.args[1]

    def function(self, k, last=False):
        r = self.r
        pure, self.indent = not last and r.random() < .5, 0
        f = {"name": "work" if last else f"g{k}", "params": [] if last else [(self.fresh("p"), self.type()) for _ in range(r.choice([0, 1, 1, 1, 2, 3, 7]))], "result": None if last else self.type(), "pure": pure}
        reads = False
        if pure and len(f["params"]) == 1 and r.random() < .6:
            # Such a function can work in other processes, also with bytes that are still in their file.
            f["result"] = r.choice(self.simple)
            if r.random() < .4: reads, f["result"], f["params"] = True, "Int", [(f["params"][0][0], r.choice(["Bytes", ("Option", "Bytes")]))]
        self.scope, self.loops, self.result, self.pure = {n: (t, False) for n, t in f["params"]}, 0, f["result"], pure
        uses = "" if pure else " uses console, files, workspace"
        self.lines.append(f"fn {f['name']}({', '.join(f'{n}: {self.name(t)}' for n, t in f['params'])})" + (f" -> {self.name(f['result'])}" if f["result"] else "") + uses + " {")
        # Lines that a helper adds in the middle stand in front of the function.
        start, body = len(self.lines) - 1, []
        self.indent = 1
        for _ in range(r.randint(8, 16) if last else r.randint(0, 7)): body += self.statement()
        for _ in range(0 if pure else 5 if last else 2): body += self.print()
        if not last:
            e = self.expression(f["result"], r.choice([0, 1, 2, 3]))
            if reads:
                (n, t), = f["params"]
                g = self.show(t)
                e = f"{g[0]}(1, {n})", lambda env: g[1](1, env[n])
            if not reads and r.random() < .3: e = self.ending(f["result"])
            self.add(e[0] if e[0].startswith(("if ", "match ", "return ")) else f"return {e[0]}")
            def end(env): raise Leave("return", e[1](env))
            body.append(end)
        self.lines.append("}")
        helpers = [l for l in self.lines[start:] if l.startswith("fn h")]
        self.lines[start:] = helpers + [l for l in self.lines[start:] if not l.startswith("fn h")]
        def run(env):
            for s in body: s(env)
        f["run"] = run
        self.functions.append(f)
        return f

    def make(self):
        self.forks, self.file, self.scope = 0, bytes((i * 7) % 256 for i in range(9000)), {}
        self.lines = [f"record R{i} {{ " + ", ".join(f"{f}: {self.name(t)}" for f, t in fields) + " }" for i, fields in enumerate(self.records)]
        self.lines += [f"enum E{i} {{ " + " ".join(n + ("(" + ", ".join(f"w{k}: {self.name(t)}" for k, t in enumerate(ts)) + ")" if ts else "") for n, ts in variants) + " }" for i, variants in enumerate(self.enums)]
        self.lines += ["fn shorter<T>(v: List<T>) -> List<T> { return if v.len > 0 { v.dropLast() } else { v } }",
                       "fn mix(s: Int, x: Int) -> Int { return ((s * 31 + x) % 1000003 + 1000003) % 1000003 }",
                       "fn outside<T>(r: Result<T>) -> Result<T> { return match r { Ok(v) { Ok(v) } Err(_) { Err(\"outside\") } } }",
                       "fn made(n: Int) -> Text { return \"made \" + intText(n) }",
                       "fn firstOf(b: Bytes) -> Int { return if b.len > 0 { b[0] } else { 9 } }",
                       "fn inFile(at: Int, n: Int) -> Bytes uses files { return match fileBytes(\"data\", at, n) { Ok(b) { b } Err(_) { bytes(0) } } }"]
        for t in ["Text", "Bytes", "List"]:
            u, g = ("List<T>", "<T>") if t == "List" else (t, "")
            self.lines.append(f"fn partOf{t}{g}(v: {u}, i: Int, n: Int) -> {u} {{ return v.slice(min(i, v.len), min(i + n, v.len)) }}")
            self.lines.append(f"fn cut{t}{g}(v: {u}, i: Int, n: Int) -> {u} {{ return v.slice(i, i + n) }}")
        self.lines.append("fn mapped<A, B>(items: List<A>, work: fn(A) -> B uses console, files, workspace) -> List<B> uses console, files, workspace {\nvar out = emptyList<B>()\nfor one in items { out.push(work(one)) }\nreturn out\n}")
        self.globals, self.world, self.pure, self.asks, self.indent, self.loops, self.result = [], {}, True, True, 0, 0, None
        for k in range(self.r.choice([0, 1, 2, 3])):
            t = self.type(2)
            if t[0] not in ("List", "Map", "Option"): t = self.r.choice([("Option", t), ("List", t)])
            e = self.literal(t, 2)
            self.lines.append(f"var w{k}: {self.name(t)} = {e[0]}")
            self.world[f"w{k}"] = e[1]
            self.globals.append((f"w{k}", t))
        first = dict(self.world)
        for k in range(self.r.randint(2, 6)): self.function(k)
        work = self.function(0, True)
        # What the variables of the process still keep is given back before the count.
        gone = [f"    {n} = " + {"List": "emptyList()", "Map": "emptyMap()", "Option": f"None<{self.name(t[1])}>()"}[t[0]] for n, t in self.globals]
        self.lines += ["fn main() uses console, files, workspace {", "    work()", *gone, "    print(memoryLive())", "}"]
        self.out, self.steps, self.failed = [], 0, False
        try:
            self.world = World(first)
            work["run"]({})
            for n in first: self.world[n]
            self.out.append("0")
        except Stop: self.failed = True
        except Leave: pass
        return "\n".join(self.lines) + "\n"


def check(program, text, compiler, folder, name):
    path = folder / f"{name}.duo"
    path.write_text(quiet(text))
    (folder / "data").write_bytes(program.file)
    built = subprocess.run([compiler, "build", str(path), "-o", str(folder / name)], capture_output=True, timeout=120)
    if built.returncode: return "does not compile: " + (built.stdout + built.stderr).decode(errors="replace")[:600]
    try: done = subprocess.run([str(folder / name)], cwd=folder, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired: return "runs too long"
    out = done.stdout.decode(errors="replace").splitlines()
    for i, line in enumerate(program.out):
        if i >= len(out) or out[i] != line: return f"output {i + 1} is {out[i] if i < len(out) else 'missing'} and not {line}, status {done.returncode}, {done.stderr[:300]!r}"
    if len(out) != len(program.out): return f"{len(out)} lines and not {len(program.out)}, status {done.returncode}"
    if done.returncode != (1 if program.failed else 0): return f"status {done.returncode}, {done.stderr[:300]!r}"
    return ""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--first", type=int, default=0, help="the number of the first program")
    p.add_argument("--compiler", default=os.environ.get("DUORYN", str(ROOT / "duoryn")))
    a = p.parse_args()
    folder = pathlib.Path(tempfile.mkdtemp(prefix="duoryn-memory-"))
    end, count, skipped, failures, forks, lines, wrong = time.time() + a.seconds, a.first, 0, 0, 0, 0, 0
    while time.time() < end and wrong < 5:
        seed, count = a.seed * 1000003 + count, count + 1
        program = Program(random.Random(seed))
        try: text = program.make()
        except (Skip, RecursionError):
            skipped += 1
            continue
        found = check(program, text, a.compiler, folder, f"p{count - 1}")
        failures, forks, lines = failures + program.failed, forks + program.forks, lines + len(program.out)
        if found:
            wrong += 1
            print(f"WRONG {folder}/p{count - 1}.duo: {found}", flush=True)
        else:
            for x in (f"p{count - 1}.duo", f"p{count - 1}"): (folder / x).unlink()
    print(f"memory seed {a.seed}: {count - a.first} programs, {skipped} left out, {lines} results, {failures} ended with a failure, {forks} with other processes, {wrong} wrong")
    return 1 if wrong else 0


if __name__ == "__main__": raise SystemExit(main())
