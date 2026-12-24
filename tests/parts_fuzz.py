#!/usr/bin/env python3
"""Random expressions whose parts have statements of their own. The parts of an if or a match
and the lines behind => change variables that the same expression has read before or reads
again later, also the index of the place that gets a new value. Python works out the same
program, where every value stays as it is, from left to right. Every program also checks that
its memory is free again.

    python3 tests/parts_fuzz.py --seed 1 --seconds 60
"""
import argparse, math, os, pathlib, random, re, subprocess, tempfile, time
from unused import quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHOW = {
    "Int": "intText({})", "Bool": "textOfBool({})", "Float": "{}.fixed(0)", "Text": "quoted({})", "Bytes": "{}.lossyText()",
    "List<Int>": "textOfInts({})", "List<Text>": "textOfTexts({})", "List<List<Int>>": "textOfRows({})", "Row": "textOfRow({})", "List<Row>": "textOfAll({})",
    "Map<Text, Int>": "textOfCounts({})", "Map<Text, Text>": "textOfNames({})", "Option<Text>": "textOfOption({})", "Shape": "textOfShape({})",
    "Box": "textOfBox({})", "Pack": "textOfInts({}.xs)", "Map<Text, List<Int>>": "textOfGroups({})"}
FIELDS = {"Row": [("n", "Int"), ("t", "Text"), ("xs", "List<Int>")], "Box": [("row", "Row"), ("name", "Text")], "Pack": [("xs", "List<Int>")]}
HEAD = """use web

record Row { n: Int, t: Text, xs: List<Int> }
record Box { row: Row, name: Text }
record Pack { xs: List<Int> }
enum Shape { Empty One(n: Int) Two(t: Text, xs: List<Int>) }
fn textOfBool(v: Bool) -> Text { return if v { "true" } else { "false" } }
fn textOfInts(v: List<Int>) -> Text { return "[" + v.map(intText).join(",") + "]" }
fn textOfTexts(v: List<Text>) -> Text { return "[" + v.join(",") + "]" }
fn textOfRows(v: List<List<Int>>) -> Text { return "[" + v.map(textOfInts).join(",") + "]" }
fn textOfRow(v: Row) -> Text { return intText(v.n) + ":" + v.t + ":" + textOfInts(v.xs) }
fn textOfAll(v: List<Row>) -> Text { return "[" + v.map(textOfRow).join(",") + "]" }
fn textOfCounts(v: Map<Text, Int>) -> Text { return v.keys().map(k => k + "=" + intText(v[k])).join(",") }
fn textOfNames(v: Map<Text, Text>) -> Text { return v.keys().map(k => k + "=" + v[k]).join(",") }
fn textOfGroups(v: Map<Text, List<Int>>) -> Text { return v.keys().map(k => k + "=" + textOfInts(v[k])).join(",") }
fn textOfBox(v: Box) -> Text { return textOfRow(v.row) + "/" + v.name }
fn textOfOption(v: Option<Text>) -> Text { return match v { Some(t) { "some " + t } None { "none" } } }
fn textOfShape(v: Shape) -> Text { return match v { Empty { "empty" } One(n) { intText(n) } Two(t, xs) { t + textOfInts(xs) } } }
fn mixed(a: Int, b: Int) -> Int { return (a * 3 + b) % 1009 }
fn below(a: Int, b: Int) -> Bool { return a < b }
fn sizes(a: Text, n: Int) -> Int { return a.len * 10 + n }
fn lengths(xs: List<Int>, n: Int, ys: List<Int>) -> Int { return xs.len * 100 + n + ys.len }
fn ofRow(r: Row, n: Int) -> Int { return r.t.len * 10 + r.n + n + r.xs.len }
fn halves(x: Float, n: Int, y: Float) -> Float { return if n > 2 { x } else { y } }
fn glued(a: Text, b: Text) -> Text { return a + "|" + b }
fn joined(xs: List<Int>, ys: List<Int>) -> List<Int> { return xs + ys }
fn longer(xs: List<Int>, n: Int) -> List<Int> { return xs.push(n) }
fn fuller(r: Row, n: Int) -> Row { var s = r s.xs.push(n) return s }
fn packed(p: Pack, n: Int) -> Pack { return Pack { xs: p.xs.push(n) } }
fn renamed(b: Box, t: Text) -> Box { return Box { row: b.row, name: b.name + t } }
fn former<T, U>(a: T, _b: U) -> T { return a }
fn latter<T, U>(_a: T, b: U) -> U { return b }
"""
WORDS = ["", "a", "b", "word", "é", "a text that is longer than sixteen bytes"]
KEYS = ["a", "b", "c"]


class Fail(Exception): pass


class Leave(Exception): pass


class Break(Exception): pass


class Continue(Exception): pass


class TooLong(Exception): pass


def rem(a, b): return int(math.fmod(a, b))


def item(xs, i, what="list"):
    if not 0 <= i < len(xs): raise Fail(f"{what} index {i} outside range")
    return xs[i]


def held(m, key):
    if key not in dict(m): raise Fail(f'the map has no key "{key}"')
    return dict(m)[key]


def kept(m, key, v): return tuple((dict(m) | {key: v}).items())


def large(v):
    """Whether a value or a field of a record is longer than quoted shows a text."""
    return isinstance(v, (str, tuple)) and (len(v) > 120 or len(v) < 4 and isinstance(v, tuple) and any(map(large, v)))


def part_of(v, steps, indexes):
    """The part of a value at the end of a path."""
    for (kind, _), i in zip(steps, indexes): v = v[i] if kind == "field" else item(v, i) if kind == "item" else held(v, i)
    return v


def changed(v, steps, indexes, new):
    """The value with another part at the end of the path. An assignment can add a key, so it gets None then."""
    if not steps: return new(v)
    kind, i = steps[0][0], indexes[0]
    if kind == "key":
        old = dict(v).get(i) if len(steps) == 1 else held(v, i)
        return kept(v, i, changed(old, steps[1:], indexes[1:], new))
    old = v[i] if kind == "field" else item(v, i)
    return v[:i] + (changed(old, steps[1:], indexes[1:], new),) + v[i + 1:]


def shown(t, v):
    if t == "Int": return str(v)
    if t == "Float": return str(int(v))
    if t == "Bool": return "true" if v else "false"
    if t == "Text": return '"' + v + '"'
    if t == "Bytes": return v
    if t == "List<Int>": return "[" + ",".join(map(str, v)) + "]"
    if t == "List<Text>": return "[" + ",".join(v) + "]"
    if t in ["List<List<Int>>", "List<Row>"]: return "[" + ",".join(shown(t[5:-1], x) for x in v) + "]"
    if t == "Row": return f"{v[0]}:{v[1]}:{shown('List<Int>', v[2])}"
    if t == "Box": return shown("Row", v[0]) + "/" + v[1]
    if t == "Pack": return shown("List<Int>", v[0])
    if t.startswith("Map"): return ",".join(f"{k}={shown(t[10:-1], x) if t[10] == 'L' else x}" for k, x in v)
    if t == "Option<Text>": return "none" if v is None else "some " + v[0]
    return "empty" if v[0] == "Empty" else str(v[1]) if v[0] == "One" else v[1] + shown("List<Int>", v[2])


def ends(run, env):
    """One round of a loop, and whether it was the last one."""
    try: run(env)
    except Break: return True
    except Continue: pass
    return False


class Variables(dict):
    """The values of the variables, and of paths such as v3[at].xs that expressions read as well."""

    def __init__(self, paths):
        super().__init__()
        self.paths = paths

    def __missing__(self, path): return self.paths[path](self)


class Program:
    """Every part has its code and a function that does the same with the variables in a dict."""

    def __init__(self, rng):
        self.r, self.n, self.out, self.steps, self.read, self.result, self.paths = rng, 0, [], 0, [], None, {}
        self.loop = False  # whether break and continue can stand here

    def fresh(self, prefix):
        self.n += 1
        return f"{prefix}{self.n}"

    def step(self, v=None):
        self.steps += 1
        if self.steps > 20000 or large(v): raise TooLong
        return v

    # Expressions

    def value(self, t, scope, depth):
        r = self.r
        names = [name for name, (kind, _) in scope.items() if kind == t]
        if names and r.random() < (.5 if depth else .75):
            name = r.choice(names)
            self.read.append(re.match(r"\w+", name)[0])
            return name, lambda env: env[name]
        if not depth: return self.literal(t)
        k = r.random()
        if k < .3: return self.choice(t, scope, depth)
        if k < .4:
            other = r.choice(list(SHOW))
            if r.random() < .5:
                (a, x), (b, y) = self.value(t, scope, depth - 1), self.value(other, scope, depth - 1)
                return f"former({a}, {b})", lambda env: (x(env), y(env))[0]
            (a, x), (b, y) = self.value(other, scope, depth - 1), self.value(t, scope, depth - 1)
            return f"latter({a}, {b})", lambda env: (x(env), y(env))[1]
        code, run = self.operation(t, scope, depth)
        return code, lambda env: self.step(run(env))

    def literal(self, t):
        r = self.r
        if t == "Int": n = r.randint(0, 3); return str(n), lambda env: n
        if t == "Float": n = r.randint(0, 9); return f"{n}.0", lambda env: float(n)
        if t == "Bool": b = r.random() < .5; return "true" if b else "false", lambda env: b
        if t == "Text": w = r.choice(WORDS); return f'"{w}"', lambda env: w
        if t == "Bytes": w = r.choice(WORDS); return f'"{w}".asBytes()', lambda env: w
        if t == "List<Int>": ns = tuple(r.randint(0, 9) for _ in range(r.randint(3, 5))); return str(list(ns)), lambda env: ns
        if t == "List<Text>": ws = tuple(r.choice(WORDS) for _ in range(r.randint(3, 4))); return "[" + ", ".join(f'"{w}"' for w in ws) + "]", lambda env: ws
        if t == "List<List<Int>>":
            parts = [self.literal("List<Int>") for _ in range(3)]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda env: tuple(f(env) for _, f in parts)
        if t == "List<Row>":
            parts = [self.literal("Row") for _ in range(3)]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda env: tuple(f(env) for _, f in parts)
        if t in FIELDS:
            parts = [(field, self.literal(inner)) for field, inner in FIELDS[t]]
            return t + " { " + ", ".join(f"{field}: {c}" for field, (c, _) in parts) + " }", lambda env: tuple(f(env) for _, (_, f) in parts)
        if t.startswith("Map"):
            inner = t[10:-1]
            parts = [(key, self.literal(inner)) for key in KEYS]
            return f"emptyMap<Text, {inner}>()" + "".join(f'.put("{key}", {c})' for key, (c, _) in parts), lambda env: tuple((key, f(env)) for key, (_, f) in parts)
        if t == "Option<Text>":
            if r.random() < .3: return "None<Text>()", lambda env: None
            code, run = self.literal("Text")
            return f"Some({code})", lambda env: (run(env),)
        k = r.random()
        if k < .2: return "Shape.Empty", lambda env: ("Empty",)
        if k < .5: n = r.randint(0, 9); return f"Shape.One({n})", lambda env: ("One", n)
        (a, x), (b, y) = self.literal("Text"), self.literal("List<Int>")
        return f"Shape.Two({a}, {b})", lambda env: ("Two", x(env), y(env))

    def index(self, scope, depth):
        """Mostly a small number, so that it fits."""
        names = [name for name, (kind, _) in scope.items() if kind == "At"]
        if names and self.r.random() < .5:
            name = self.r.choice(names)
            return name, lambda env: env[name]
        if depth and self.r.random() < .6: return self.choice("Int", scope, depth, small=True)
        return self.literal("Int")

    def key(self, scope, depth):
        names = [name for name, (kind, _) in scope.items() if kind == "Key"]
        if names and self.r.random() < .5:
            name = self.r.choice(names)
            return name, lambda env: env[name]
        if depth and self.r.random() < .6: return self.choice("Text", scope, depth, small=True)
        word = self.r.choice(KEYS)
        return f'"{word}"', lambda env: word

    def named(self, t, scope, depth):
        """A value that can stand in front of a dot or a bracket."""
        code, run = self.value(t, scope, depth)
        return (code if self.simple(code) else f"({code})"), run

    def simple(self, code): return re.fullmatch(r'[^\W\d](\w|\.[a-z]|\[\w+\]|\["\w"\])*', code)

    def operation(self, t, scope, depth):
        r, d = self.r, depth - 1
        two = lambda a, b: (self.value(a, scope, d), self.value(b, scope, d))
        if t == "Int":
            k = r.randrange(16)
            if k < 4:
                (a, x), (b, y) = two("Int", "Int")
                op = r.choice("+-*")
                return f"(({a}) {op} ({b})) % 1009", lambda env: (lambda p, q: rem({"+": p + q, "-": p - q, "*": p * q}[op], 1009))(x(env), y(env))
            if k == 4: (a, x), (b, y) = two("Int", "Int"); return f"mixed({a}, {b})", lambda env: (lambda p, q: rem(p * 3 + q, 1009))(x(env), y(env))
            if k == 5: (a, x), (b, y) = two("Text", "Int"); return f"sizes({a}, {b})", lambda env: (lambda p, q: len(p.encode()) * 10 + q)(x(env), y(env))
            if k == 6:
                (a, x), (b, y), (c, z) = self.value("List<Int>", scope, d), self.value("Int", scope, d), self.value("List<Int>", scope, d)
                return f"lengths({a}, {b}, {c})", lambda env: (lambda p, q, s: len(p) * 100 + q + len(s))(x(env), y(env), z(env))
            if k == 7: (a, x), (b, y) = two("Row", "Int"); return f"ofRow({a}, {b})", lambda env: (lambda p, q: len(p[1].encode()) * 10 + p[0] + q + len(p[2]))(x(env), y(env))
            if k == 8: (a, x), (b, y) = self.named("List<Int>", scope, d), self.index(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: item(p, q))(x(env), y(env))
            if k == 9:
                (a, x), (b, y), (c, z) = self.named("List<List<Int>>", scope, d), self.index(scope, d), self.index(scope, d)
                return f"{a}[{b}][{c}]", lambda env: (lambda p, q: item(item(p, q), z(env)))(x(env), y(env))
            if k == 10: (a, x), (b, y) = self.named("Row", scope, d), self.index(scope, d); return f"{a}.xs[{b}]", lambda env: (lambda p, q: item(p[2], q))(x(env), y(env))
            if k == 11: (a, x), (b, y) = self.named("Map<Text, Int>", scope, d), self.key(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: held(p, q))(x(env), y(env))
            if k == 12:
                (a, x), (b, y), (c, z) = self.named("Map<Text, Int>", scope, d), self.key(scope, d), self.value("Int", scope, d)

                def either(env):
                    m, key = dict(x(env)), y(env)
                    return m[key] if key in m else z(env)
                return f"{a}.getOr({b}, {c})", either
            if k == 13:
                name = self.fresh("x")
                (a, x), (b, y) = self.named("List<Int>", scope, d), self.lines("Int", {**scope, name: ("Int", False)}, d)
                return f"{a}.sum({name} => {b}) % 1009", lambda env: rem(sum([y(env) for env[name] in x(env)]), 1009)
            code, run = self.named(r.choice(["Text", "Bytes"]), scope, d)
            return f"{code}.len", lambda env: len(run(env).encode())
        if t == "Bool":
            k = r.randrange(9)
            if k == 8:
                name, word = self.fresh("x"), r.choice(["any", "all"])
                (a, x), (b, y) = self.named("List<Int>", scope, d), self.lines("Bool", {**scope, name: ("Int", False)}, d)
                return f"{a}.{word}({name} => {b})", lambda env: {"any": any, "all": all}[word](y(env) for env[name] in x(env))
            if k < 2: (a, x), (b, y) = two("Int", "Int"); op = r.choice(["<", ">", "==", "!=", "<="]); return f"({a}) {op} ({b})", lambda env: (lambda p, q: {"<": p < q, ">": p > q, "==": p == q, "!=": p != q, "<=": p <= q}[op])(x(env), y(env))
            if k == 2: (a, x), (b, y) = two("Int", "Int"); return f"below({a}, {b})", lambda env: (lambda p, q: p < q)(x(env), y(env))
            if k < 5: other = r.choice(["Text", "Bytes", "List<Int>", "Row", "Option<Text>", "Shape", "Map<Text, Int>", "Float"]); (a, x), (b, y) = two(other, other); return f"({a}) == ({b})", lambda env: (lambda p, q: (sorted(p) == sorted(q)) if other[0] == "M" else p == q)(x(env), y(env))
            if k < 7: (a, x), (b, y) = two("Bool", "Bool"); op = r.choice(["&&", "||"]); return f"({a}) {op} ({b})", lambda env: x(env) and y(env) if op == "&&" else x(env) or y(env)
            (a, x), (b, y) = self.named("Map<Text, Text>", scope, d), self.key(scope, d)
            return f"{a}.has({b})", lambda env: (lambda p, q: q in dict(p))(x(env), y(env))
        if t == "Float":
            if r.random() < .3:
                (a, x), (b, y), (c, z) = self.value(t, scope, d), self.value("Int", scope, d), self.value(t, scope, d)
                return f"halves({a}, {b}, {c})", lambda env: (lambda p, q, s: p if q > 2 else s)(x(env), y(env), z(env))
            (a, x), (b, y) = two(t, t)
            if r.random() < .5: return f"min(({a}) + ({b}), 500.0)", lambda env: min(x(env) + y(env), 500.0)
            return f"max(({a}) - ({b}), 1.0)", lambda env: max(x(env) - y(env), 1.0)
        if t == "Text":
            k = r.randrange(9)
            if k < 3: (a, x), (b, y) = two(t, t); return f"({a}) + ({b})", lambda env: x(env) + y(env)
            if k == 3: (a, x), (b, y), (c, z) = self.value(t, scope, d), self.value(t, scope, d), self.value(t, scope, d); return f"({a}) + ({b}) + ({c})", lambda env: x(env) + y(env) + z(env)
            if k == 4: (a, x), (b, y) = two(t, t); return f"glued({a}, {b})", lambda env: x(env) + "|" + y(env)
            if k == 5: (a, x), (b, y) = self.named("List<Text>", scope, d), self.index(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: item(p, q))(x(env), y(env))
            if k == 6: (a, x), (b, y) = self.named("Map<Text, Text>", scope, d), self.key(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: held(p, q))(x(env), y(env))
            if k == 7:
                (a, x), (b, y) = self.named("Option<Text>", scope, d), self.value(t, scope, d)

                def instead(env):
                    found = x(env)
                    return y(env) if found is None else found[0]
                return f"{a}.getOr({b})", instead
            code, run = self.named("Row", scope, d)
            return f"{code}.t", lambda env: run(env)[1]
        if t == "Bytes":
            if r.random() < .5: code, run = self.named("Text", scope, d); return f"{code}.asBytes()", run
            (a, x), (b, y) = two(t, t)
            return f"({a}) + ({b})", lambda env: x(env) + y(env)
        if t == "List<Int>":
            k = r.randrange(11)
            if k == 9: code, run = self.named("Pack", scope, d); return f"{code}.xs", lambda env: run(env)[0]
            if k == 10: (a, x), (b, y) = self.named("Map<Text, List<Int>>", scope, d), self.key(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: held(p, q))(x(env), y(env))
            if k == 0: (a, x), (b, y) = two(t, t); return f"({a}) + ({b})", lambda env: x(env) + y(env)
            if k == 1: (a, x), (b, y) = two(t, t); return f"joined({a}, {b})", lambda env: x(env) + y(env)
            if k == 2: (a, x), (b, y) = two(t, "Int"); return f"longer({a}, {b})", lambda env: x(env) + (y(env),)
            if k == 3: (a, x), (b, y) = self.named(t, scope, d), self.value("Int", scope, d); return f"{a}.push({b})", lambda env: x(env) + (y(env),)
            if k == 4: (a, x), (b, y) = self.named("List<List<Int>>", scope, d), self.index(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: item(p, q))(x(env), y(env))
            if k == 5: code, run = self.named("Row", scope, d); return f"{code}.xs", lambda env: run(env)[2]
            if k < 8:
                name = self.fresh("x")
                (a, x), (b, y) = self.named(t, scope, d), self.lines("Int" if k == 6 else "Bool", {**scope, name: ("Int", False)}, d)
                if k == 6: return f"{a}.map({name} => {b})", lambda env: tuple([y(env) for env[name] in x(env)])
                return f"{a}.filter({name} => {b}) + [1, 2, 3]", lambda env: tuple([v for v in x(env) if (env.__setitem__(name, v), y(env))[1]]) + (1, 2, 3)
            parts = [self.value("Int", scope, d) for _ in range(3)]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda env: tuple([f(env) for _, f in parts])
        if t == "List<Text>":
            if r.random() < .4: (a, x), (b, y) = self.named(t, scope, d), self.value("Text", scope, d); return f"{a}.push({b})", lambda env: x(env) + (y(env),)
            parts = [self.value("Text", scope, d) for _ in range(3)]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda env: tuple([f(env) for _, f in parts])
        if t in ["List<List<Int>>", "List<Row>"]:
            inner = t[5:-1]
            if r.random() < .4: (a, x), (b, y) = self.named(t, scope, d), self.value(inner, scope, d); return f"{a}.push({b})", lambda env: x(env) + (y(env),)
            parts = [self.value(inner, scope, d) for _ in range(3)]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda env: tuple([f(env) for _, f in parts])
        if t == "Pack":
            if r.random() < .5: (a, x), (b, y) = two(t, "Int"); return f"packed({a}, {b})", lambda env: (lambda p, q: (p[0] + (q,),))(x(env), y(env))
            code, run = self.value("List<Int>", scope, d)
            return f"Pack {{ xs: {code} }}", lambda env: (run(env),)
        if t == "Box":
            if r.random() < .4: (a, x), (b, y) = two(t, "Text"); return f"renamed({a}, {b})", lambda env: (lambda p, q: (p[0], p[1] + q))(x(env), y(env))
            (a, x), (b, y) = two("Row", "Text")
            return f"Box {{ row: {a}, name: {b} }}", lambda env: (x(env), y(env))
        if t == "Row":
            k = r.random()
            if k < .25: (a, x), (b, y) = self.named("List<Row>", scope, d), self.index(scope, d); return f"{a}[{b}]", lambda env: (lambda p, q: item(p, q))(x(env), y(env))
            if k < .4: (a, x), (b, y) = two(t, "Int"); return f"fuller({a}, {b})", lambda env: (lambda p, q: p[:2] + (p[2] + (q,),))(x(env), y(env))
            if k < .5: code, run = self.named("Box", scope, d); return f"{code}.row", lambda env: run(env)[0]
            (a, x), (b, y), (c, z) = self.value("Int", scope, d), self.value("Text", scope, d), self.value("List<Int>", scope, d)
            return f"Row {{ n: {a}, t: {b}, xs: {c} }}", lambda env: (x(env), y(env), z(env))
        if t.startswith("Map"):
            (a, x), (b, y), (c, z) = self.named(t, scope, d), self.key(scope, d), self.value(t[10:-1], scope, d)
            return f"{a}.put({b}, {c})", lambda env: kept(x(env), y(env), z(env))
        if t == "Option<Text>":
            if r.random() < .4: (a, x), (b, y) = self.named("Map<Text, Text>", scope, d), self.key(scope, d); return f"{a}.get({b})", lambda env: (lambda p, q: (dict(p)[q],) if q in dict(p) else None)(x(env), y(env))
            code, run = self.value("Text", scope, d)
            return f"Some({code})", lambda env: (run(env),)
        if r.random() < .4: code, run = self.value("Int", scope, d); return f"Shape.One({code})", lambda env: ("One", run(env))
        (a, x), (b, y) = two("Text", "List<Int>")
        return f"Shape.Two({a}, {b})", lambda env: ("Two", x(env), y(env))

    def part(self, t, scope, depth, small=False, leaves=True):
        """Statements and the value behind them, or a way out of the loop or the function."""
        r, scope, lines, runs = self.r, dict(scope), [], []
        for _ in range(r.choice([0, 1, 1, 1, 2])):
            code, run = self.statement(scope, depth - 1)
            lines += [line + ";" for line in code]  # the next line can start with a bracket
            runs.append(run)
        if leaves and self.result and self.loop and r.random() < .1: code, last = self.away()
        elif leaves and self.result and r.random() < .06:
            code, run = self.value(self.result, scope, depth - 1)

            def last(env): raise Leave(run(env))
            code = "return " + code
        elif small:
            code, last = (lambda n: (str(n), lambda env: n))(r.randint(0, 2)) if t == "Int" else (lambda w: (f'"{w}"', lambda env: w))(r.choice(KEYS))
        else: code, last = self.value(t, scope, depth - 1)

        def go(env):
            for run in runs: run(env)
            return last(env)
        return lines + [code], go

    def away(self):
        code, way = self.r.choice([("break", Break), ("continue", Continue)])

        def leave(env): raise way
        return code, leave

    def lines(self, t, scope, depth):
        """What stands behind =>, where no return can stand."""
        result, self.result = self.result, None
        if depth < 1 or self.r.random() < .4: code, run = self.value(t, scope, max(depth, 0))
        else:
            lines, run = self.part(t, scope, depth)
            code = "{\n" + "\n".join(lines) + "\n}"
        self.result = result
        return code, run

    def choice(self, t, scope, depth, small=False):
        """An if or a match as a value, in parentheses."""
        r, d = self.r, depth - 1
        k = r.random()
        if k < .55:
            (c, test), (a, x), (b, y) = self.value("Bool", scope, d), self.part(t, scope, depth, small), self.part(t, scope, depth, small, False)
            return "(if " + self.head(c) + " {\n" + "\n".join(a) + "\n} else {\n" + "\n".join(b) + "\n})", lambda env: x(env) if test(env) else y(env)
        if k < .8:
            name = self.fresh("s")
            (c, run), (a, x), (b, y) = self.value("Option<Text>", scope, d), self.part(t, {**scope, name: ("Text", False)}, depth, small), self.part(t, scope, depth, small, False)

            def look(env):
                found = run(env)
                if found is None: return y(env)
                env[name] = found[0]
                return x(env)
            arms = [f"Some({name}) {{\n" + "\n".join(a) + "\n}", "None {\n" + "\n".join(b) + "\n}"]
            r.shuffle(arms)
            return "(match " + self.head(c) + " {\n" + "\n".join(arms) + "\n})", look
        n, w, xs = self.fresh("s"), self.fresh("s"), self.fresh("s")
        (c, run), (e, x), (a, y), (b, z) = (self.value("Shape", scope, d), self.part(t, scope, depth, small, False), self.part(t, {**scope, n: ("Int", False)}, depth, small),
                                            self.part(t, {**scope, w: ("Text", False), xs: ("List<Int>", False)}, depth, small))

        def find(env):
            shape = run(env)
            if shape[0] == "Empty": return x(env)
            if shape[0] == "One":
                env[n] = shape[1]
                return y(env)
            env[w], env[xs] = shape[1:]
            return z(env)
        arms = ["Empty {\n" + "\n".join(e) + "\n}", f"One({n}) {{\n" + "\n".join(a) + "\n}", f"Two({w}, {xs}) {{\n" + "\n".join(b) + "\n}"]
        r.shuffle(arms)
        return "(match " + self.head(c) + " {\n" + "\n".join(arms) + "\n})", find

    def head(self, code): return code if code.isalnum() or self.simple(code) else f"({code})"

    # Statements, as lines of code and what they do

    def statement(self, scope, depth):
        r = self.r
        depth = max(depth, 0)
        names = [name for name, (_, writable) in scope.items() if writable]
        recent = [name for name in self.read[-6:] if name in names]
        k = r.random()
        if k < .75 and names:
            name = r.choice(recent if recent and r.random() < .7 else names)
            return self.change(name, scope[name][0], scope, depth)
        if k < .82 or not names:
            t = r.choice(list(SHOW))
            code, run = self.value(t, scope, depth)
            name, writable = self.fresh("v"), r.random() < .5
            scope[name] = (t, writable)

            def let(env): env[name] = run(env)
            return [f"{'var' if writable else 'let'} {name}: {t} = {code}"], let
        t = r.choice(list(SHOW))
        code, run = self.named(t, scope, depth)
        return ["print(" + SHOW[t].format(code) + ")"], lambda env: self.out.append(shown(t, run(env)))

    def change(self, name, t, scope, depth):
        """The new value and the indexes come first, then the variable changes."""
        r = self.r
        if t in ["At", "Key"]:
            code, run = self.literal("Int") if t == "At" else (lambda w: (f'"{w}"', lambda env: w))(r.choice(KEYS))
            if t == "Key" or r.random() < .5: return [f"{name} = {code}"], lambda env: env.__setitem__(name, run(env))
            return [f"{name} = ({name} + 1) % 3"], lambda env: env.__setitem__(name, (env[name] + 1) % 3)
        k = r.random()
        if k < .1 and t.startswith("List"):
            (i, at), (code, run) = self.index(scope, depth), self.value(t[5:-1], scope, depth)

            def insert(env):
                n, v = at(env), run(env)
                if not 0 <= n <= len(env[name]): raise Fail(f"list index {n} outside range")
                env[name] = self.step(env[name][:n] + (v,) + env[name][n:])
            return [f"{name}.insert({i}, {code})"], insert
        if k < .25 and t.startswith("Map"):
            # The place of a key that can be missing.
            inner = t[10:-1]
            (i, find), (code, run) = self.key(scope, depth), self.value("Int" if inner != "Text" else inner, scope, depth)
            word = self.fresh("k")
            scope[word] = ("Text", False)
            other, none = {"Int": ("0", 0), "Text": ('""', ""), "List<Int>": ("[]", ())}[inner]

            def entry(env):
                key = env[word] = find(env)
                v = run(env)
                old = dict(env[name]).get(key, none)
                env[name] = kept(env[name], key, self.step(old + ((v,) if inner[0] == "L" else v)))
                if inner == "Int": env[name] = kept(env[name], key, rem(old + v, 1009))
            place = f"{name}.getOr({word}, {other})"
            return [f"let {word} = {i}", f"{place}.push({code})" if inner[0] == "L" else f"{place} += {code}"] + ([f"{name}[{word}] = {name}[{word}] % 1009"] if inner == "Int" else []), entry
        # Any part of the value: a field, an item or the value of a key, in other parts.
        place, steps, plain = name, [], True
        while r.random() < .65:
            if t in FIELDS:
                at = r.randrange(len(FIELDS[t]))
                field, t = FIELDS[t][at]
                place += "." + field
                steps.append(("field", lambda env, at=at: at))
            elif t.startswith("List") or t.startswith("Map"):
                kind = "item" if t[0] == "L" else "key"
                code, run = (self.index if kind == "item" else self.key)(scope, depth)
                place += f"[{code}]"
                steps.append((kind, run))
                plain = plain and self.simple(f"x[{code}]")
                t = t[5:-1] if kind == "item" else t[10:-1]
            else: break
        if steps and plain:
            # The new value can read its own place.
            self.paths[place] = lambda env: part_of(env[name], steps, [f(env) for _, f in steps])
            scope = {**scope, place: (t, False)}
        change = "="
        if t in ["Text", "Bytes", "List<Int>"] and r.random() < .4: change = "+="
        elif t.startswith("List") and r.random() < .5: change = "push"
        elif t in ["Int", "Float"] and plain and r.random() < .5: change = "%"
        if change == "push": code, run = self.value(t[5:-1], scope, depth)
        elif change == "=" and steps and plain and r.random() < .5: code, run = self.renewed(place, t, scope, depth)
        else: code, run = self.value(r.choice(["Text", t]) if t == "Bytes" and change == "+=" else t, scope, depth)

        def store(env):
            indexes = [f(env) for _, f in steps]
            v = run(env)
            if change != "=": part_of(env[name], steps, indexes)
            if change == "=": new = lambda old: v
            else: new = lambda old: old + ((v,) if change == "push" else v)
            env[name] = changed(env[name], steps, indexes, lambda old: self.step(new(old)))
            if change != "%": return
            # The second line finds its way once more, and the new value may have changed an index.
            indexes = [f(env) for _, f in steps]
            part_of(env[name], steps, indexes)
            env[name] = changed(env[name], steps, indexes, lambda old: min(old, 500.0) if t == "Float" else rem(old, 1009))
        if change == "push": return [f"{place}.push({code})"], store
        if change == "%": return [f"{place} += {code}", f"{place} = min({place}, 500.0)" if t == "Float" else f"{place} = {place} % 1009"], store
        return [f"{place} {change} {code}"], store

    def renewed(self, place, t, scope, depth):
        """A new value for a place that is made of the old one there, sometimes in a part that changes the way to it."""
        old = lambda env: env[place]
        if self.r.random() < .4 and depth:
            (c, test), (lines, _), (code, run) = self.value("Bool", scope, 0), ([], 0), self.renewed(place, t, scope, 0)
            runs = []
            for _ in range(self.r.randint(0, 2)):
                names = [name for name, (kind, writable) in scope.items() if writable and kind in ["At", "Key"]]
                word = self.r.choice(names)
                more, go = self.change(word, scope[word][0], scope, 0)
                lines += [line + ";" for line in more]
                runs.append(go)

            def part(env):
                for go in runs: go(env)
                return run(env)
            return "if " + self.head(c) + " {\n" + "\n".join(lines + [code]) + "\n} else {\n" + place + "\n}", lambda env: part(env) if test(env) else old(env)
        own = {"List<Int>": [("longer", "Int"), ("joined", "List<Int>")], "Text": [("glued", "Text")], "Row": [("fuller", "Int")], "Pack": [("packed", "Int")], "Box": [("renamed", "Text")], "Int": [("mixed", "Int")]}
        if t not in own: return self.value(t, scope, depth)
        word, other = self.r.choice(own[t])
        code, run = self.value(other, scope, depth)

        def go(env):
            v, w = old(env), run(env)
            return {"longer": lambda: v + (w,), "joined": lambda: v + w, "glued": lambda: v + "|" + w, "fuller": lambda: v[:2] + (v[2] + (w,),), "packed": lambda: (v[0] + (w,),),
                    "renamed": lambda: (v[0], v[1] + w), "mixed": lambda: rem(v * 3 + w, 1009)}[word]()
        return f"{word}({place}, {code})", go

    def block(self, scope, count, depth):
        """Statements of a function, some of them in a loop or an if of their own."""
        r, lines, runs, loop = self.r, [], [], self.loop
        for _ in range(count):
            self.read, self.loop = [], loop
            k = r.random()
            if k < .15:
                name, times = self.fresh("i"), r.randint(2, 3)
                inner, self.loop = {**scope, name: ("Int", False)}, True
                body, run = self.block(inner, r.randint(1, 3), depth)

                def repeat(env, name=name, times=times, run=run):
                    for i in range(times):
                        env[name] = i
                        if ends(run, env): break
                lines += [f"for {name} in 0..{times} {{"] + body + ["}"]
                runs.append(repeat)
            elif k < .2:
                name, times = self.fresh("w"), r.randint(1, 3)
                inner = {**scope, name: ("Int", False)}
                self.loop = False
                c, test = self.value("Bool", scope, 2)
                self.loop = True
                body, run = self.block(inner, r.randint(1, 2), depth)

                def again(env, name=name, times=times, test=test, run=run):
                    env[name] = 0
                    while test(env) and env[name] < times:
                        env[name] += 1
                        if ends(run, env): break
                lines += [f"var {name} = 0", f"while ({c}) && {name} < {times} {{", f"{name} += 1"] + body + ["}"]
                runs.append(again)
            elif k < .3:
                (c, test), (a, x), (b, y) = self.value("Bool", scope, 2), self.block(dict(scope), r.randint(1, 2), depth), self.block(dict(scope), 1, depth)
                if self.loop and r.random() < .3:
                    code, leave = self.away()
                    a, x = a + [code], lambda env, x=x, leave=leave: (x(env), leave(env))
                lines += [f"if {self.head(c)} {{"] + a + ["} else {"] + b + ["}"]
                runs.append(lambda env, test=test, x=x, y=y: x(env) if test(env) else y(env))
            else:
                code, run = self.statement(scope, depth)
                lines += code
                runs.append(run)

        self.loop = loop

        def go(env):
            for run in runs: run(env)
        return lines, go

    def function(self, name, result):
        r, scope, lines, runs = self.r, {}, [], []
        for t in r.sample(list(SHOW), r.randint(4, 7)) + r.choices(["Int", "Text", "List<Int>", "Row"], k=2):
            word = self.fresh("v")
            code, run = self.literal(t)
            scope[word] = (t, True)
            lines.append(f"var {word} = {code}")
            runs.append(lambda env, word=word, run=run: env.__setitem__(word, run(env)))
        own = dict(scope)
        # Variables that lead to a place, and the fields of the records.
        for t in ["At", "At", "Key"]:
            word = self.fresh("at")
            code, run = self.literal("Int") if t == "At" else ('"a"', lambda env: "a")
            scope[word] = (t, True)
            lines.append(f"var {word} = {code}")
            runs.append(lambda env, word=word, run=run: env.__setitem__(word, run(env)))
        for word, (t, _) in own.items():
            for i, (field, inner) in enumerate(FIELDS.get(t, [])):
                self.paths[f"{word}.{field}"] = lambda env, word=word, i=i: env[word][i]
                scope[f"{word}.{field}"] = (inner, False)
        self.result = result
        body, run = self.block(scope, r.randint(2, 6), r.randint(2, 3))
        lines += body
        runs.append(run)
        for word, (t, _) in own.items():
            lines.append(f'print("{word} " + ' + SHOW[t].format(word) + ")")
            runs.append(lambda env, word=word, t=t: self.out.append(f"{word} {shown(t, env[word])}"))
        code, last = self.value(result, scope, 1)
        text = f"fn {name}() -> {result} {{\n" + "\n".join(lines) + f"\nreturn {code}\n}}\n"

        def go(env):
            try:
                for f in runs: f(env)
                return last(env)
            except Leave as leave: return leave.args[0]
        return text, go

    def source(self):
        t = self.r.choice(list(SHOW))
        text, run = self.function("work", t)
        code = HEAD + text + "fn main() {\nlet before = memoryLive()\nprint(" + SHOW[t].format("work()") + ")\nprint(memoryLive() - before)\n}\n"
        try: self.out += [shown(t, run(Variables(self.paths))), "0"]
        except Fail as failure: return code, self.out, failure.args[0]
        return code, self.out, None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--one", type=int, help="only the program with this number")
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end, count, wrong = random.Random(a.seed), time.monotonic() + a.seconds, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic() < end and wrong < 5 and not (a.one and count):
            seed = a.one or rng.randrange(2 ** 60)
            try: code, out, reason = Program(random.Random(seed)).source()
            except TooLong: continue
            file = pathlib.Path(folder) / "r.duo"
            file.write_text(quiet(code))
            got = subprocess.run([compiler, "run", str(file)], capture_output=True, timeout=60)
            said, why = got.stdout.decode(errors="replace"), got.stderr.decode(errors="replace")
            want = "".join(x + "\n" for x in out)
            count += 1
            if said != want or got.returncode != (1 if reason else 0) or reason and reason not in why:
                wrong += 1
                keep = pathlib.Path(tempfile.gettempdir()) / f"parts-{seed}.duo"
                keep.write_text(quiet(code))
                x, y = want.split("\n"), said.split("\n")
                at = next((i for i, (b, c) in enumerate(zip(x, y)) if b != c), min(len(x), len(y)))
                print("WRONG", keep, "status", got.returncode, why[:300], "line", at + 1, "expected", x[at:at + 1], "got", y[at:at + 1], "end", reason)
    print(f"parts shard {a.seed}: {count} programs, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
