#!/usr/bin/env python3
"""Random programs with lists of rows: records with nothing but a few plain fields, and enums with nothing but such
values, which stand in their list one behind the other. Every operation of a list works on them, also in records, maps, Options and other lists, with copies that
several names share, changes in loops and ways out in the middle. Python runs the same program with values that never
change. A program that fails has to fail at the same place with the same words, and any other one has to give all of its
memory back. Some records and enums have a text or more parts than a row may have, so both kinds of lists do the same.

    python3 tests/rows_fuzz.py --seed 1 --seconds 60

With --before COMPILER every program also runs as another compiler builds it.
"""
import argparse, json, math, os, pathlib, random, re, subprocess, tempfile, time
from unused import quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLAIN = ["Int", "Int", "Int", "Bool", "Float", "Kind"]
KINDS = ["Red", "Green", "Blue"]
WORDS = ["", "a", "word", "a text that needs memory of its own"]
KEYS = ["a", "b", "c"]
# The types of the items: three records and two enums
ITEMS = "ABCEG"
FLOATS = [0.0, -0.0, 0.5, 1.0, -2.25, 1e300, 7.75, math.nan]
BIG = [2 ** 63 - 1, -2 ** 63, 2 ** 31, 2 ** 32 + 1, -1, 0]


class Stop(Exception): """The program fails here."""
class Skip(Exception): """Too much work or too large values."""
class Leave(Exception): """A result, a break or a continue."""


def item(xs, i):
    if not 0 <= i < len(xs): raise Stop(f"list index {i} outside range, the list has {len(xs)} item{'' if len(xs) == 1 else 's'}")
    return xs[i]


def shorter(xs):
    if not xs: raise Stop("dropLast needs a list with an item, this one is empty")
    return xs[:-1]


def alike(a, b):
    """Two values are the same, but a value that is not a number equals nothing."""
    if isinstance(a, tuple) and isinstance(b, tuple): return len(a) == len(b) and all(map(alike, a, b))
    return a == b


def rem(a, b): return abs(a) % b * (1 if a >= 0 else -1)


def held(m, k):
    for key, v in m:
        if key == k: return v
    raise Stop(f'the map has no key "{k}"')


def kept(m, k, v): return tuple((dict(m) | {k: v}).items())


def of(t):
    """The type inside of List<...> or another one."""
    return t[t.index("<") + 1:-1].removeprefix("Text, ")


class Program:
    def __init__(self, rng):
        r = self.r = rng
        self.n, self.steps, self.out, self.lines, self.functions = 0, 0, [], [], []
        self.fields = {}
        for name, count in [("A", r.choice([1, 2, 2, 3, 4])), ("B", r.choice([1, 2, 3, 5, 8, 15, 16])), ("C", r.choice([2, 3, 17, 18]))]:
            self.fields[name] = [(f"{name.lower()}{k}", r.choice(PLAIN) if k else "Int") for k in range(count)]
        if len(self.fields["C"]) < 9: self.fields["C"].append(("word", "Text"))
        # The variants of the enums E and G: the name, and the name and type of each value. G is no row.
        self.variants = {}
        for name in "EG":
            # Without a Float the bytes of two lists tell whether they are equal.
            all, plain = [], PLAIN if r.random() < .4 else [t for t in PLAIN if t != "Float"]
            for v in range(r.choice([1, 2, 3, 3, 5])):
                n = 0 if v and r.random() < .4 else r.choice([1, 1, 2, 3, 4, 15 if v < 2 else 1])
                all.append((f"{name}{v}", [(f"{name.lower()}{v}x{k}", r.choice(plain)) for k in range(n)]))
            if name == "G":
                if r.random() < .5: all[-1][1].append(("word", "Text"))
                else: all[-1] = (all[-1][0], [(f"g{k}", r.choice(plain)) for k in range(r.choice([16, 17]))])
            r.shuffle(all)
            self.variants[name] = all
        a, b = self.any_item(), self.any_item()
        self.fields["Box"] = [("rows", f"List<{a}>"), ("best", a), ("name", "Text"), ("others", f"List<{b}>")]
        only = r.choice("ABEE")
        self.fields["Pack"] = [("only", f"List<{only}>")] + ([] if r.random() < .3 else [("n", "Int")])
        lists = [f"List<{x}>" for x in ITEMS]
        self.types = ["Int", "Int", "Bool", *ITEMS, "Box", "Pack"] + 3 * lists + ["List<E>", "List<Int>"]
        self.types += [r.choice([f"List<{x}>", f"Map<Text, {x}>", f"Option<{x}>"]) for x in lists] + [f"Map<Text, {x}>" for x in "ABE"] + ["List<Box>", "Option<A>", "Option<B>", "Option<E>"]
        self.result = None

    def any_item(self): return self.r.choice("AABBCEEEG")

    def values_of(self, x, v):
        """The names and types of the values of a variant, whose model starts with its name."""
        return dict(self.variants[x])[v[0]]

    def number_at(self, values): return next((k for k, (_, t) in enumerate(values) if t == "Int"), None)

    def arms(self, x, body, other):
        """An arm for each variant. It names the first Int, or all values when body wants them."""
        out = []
        for n, (name, values) in enumerate(self.variants[x]):
            k = self.number_at(values)
            whole = body("u", name, values, k) if k is not None else other(n, name, values)
            names = [f"u{j}" if re.search(rf"\bu{j}\b", whole) else "_" for j in range(len(values))]
            out.append(name + (f"({', '.join(names)})" if values else "") + f" {{ {whole} }}")
        return " ".join(out)

    def lead(self, x, code):
        """The first number of an item: the code and what it gives for a value."""
        if x in self.fields: return f"{code}.{self.fields[x][0][0]}", lambda v: v[0]
        inline = f"(match {code} {{ {self.arms(x, lambda p, name, values, k: p + str(k), lambda n, name, values: str(11 * n))} }})"
        return self.r.choice([inline, f"lead{x}({code})"]), lambda v: self.number(x, v)

    def number(self, x, v):
        if x in self.fields: return v[0]
        k = self.number_at(self.values_of(x, v))
        return 11 * [name for name, _ in self.variants[x]].index(v[0]) if k is None else v[1 + k]

    def numbered(self, x, v, n):
        """The value with another first number, when it has one."""
        if x in self.fields: return (n,) + v[1:]
        k = self.number_at(self.values_of(x, v))
        return v if k is None else v[:1 + k] + (n,) + v[2 + k:]

    def fresh(self, start="v"):
        self.n += 1
        return f"{start}{self.n}"

    def step(self, v=None):
        self.steps += 1
        if self.steps > 30000 or isinstance(v, tuple) and len(v) > 300: raise Skip
        return v

    # What a program prints

    def shown(self, t, v):
        if t == "Int": return str(v)
        if t == "Bool": return "true" if v else "false"
        if t == "Float": return "nan" if v != v else "big" if v > 1e6 else f"{v + 0.0:.2f}"
        if t == "Kind" or t == "Text": return v
        if t in self.variants: return v[0] + "(" + ",".join(self.shown(vt, x) for (_, vt), x in zip(self.values_of(t, v), v[1:])) + ")"
        if t in self.fields: return "{" + ",".join(self.shown(ft, x) for (_, ft), x in zip(self.fields[t], v)) + "}"
        if t.startswith("List"): return "[" + ";".join(self.shown(of(t), x) for x in v) + "]"
        if t.startswith("Map"): return "<" + ";".join(k + "=" + self.shown(of(t), x) for k, x in v) + ">"
        return "none" if v is None else "some " + self.shown(of(t), v[0])

    def text(self, t, code):
        """The code that shows a value."""
        if t in ("Int", "Bool", "Float"): return f"text{t}({code})"
        if t == "Kind": return f"{code}.name"
        if t == "Text": return code
        return f"text{self.word(t)}({code})"

    def word(self, t): return "".join(c for c in t if c.isalnum())

    def helpers(self):
        """The functions that show the values of all types."""
        out = ["fn textInt(v: Int) -> Text { return intText(v) }", 'fn textBool(v: Bool) -> Text { return if v { "true" } else { "false" } }',
               'fn textFloat(v: Float) -> Text { return if v != v { "nan" } else if v > 1000000.0 { "big" } else { (v + 0.0).fixed(2) } }']
        for t in sorted(set(self.types) | {x for name in ("Box", "Pack") for _, x in self.fields[name] if "<" in x} | {of(t) for t in self.types if "<" in t}):
            head = f"fn text{self.word(t)}(v: {t}) -> Text {{ "
            if t in ("Int", "Bool"): continue
            if t in self.variants:
                arms = " ".join(name + (f"({', '.join(n for n, _ in values)})" if values else "") + " { " + ' + "," + '.join([self.text(vt, n) for n, vt in values] or ['""']) + " }" for name, values in self.variants[t])
                out.append(head + f'return v.name + "(" + (match v {{ {arms} }}) + ")" }}')
            elif t in self.fields: out.append(head + 'return "{" + ' + ' + "," + '.join(self.text(ft, f"v.{f}") for f, ft in self.fields[t]) + ' + "}" }')
            elif t.startswith("List"): out.append(head + f'return "[" + v.map(x => {self.text(of(t), "x")}).join(";") + "]" }}')
            elif t.startswith("Map"): out.append(head + f'return "<" + v.keys().map(k => k + "=" + {self.text(of(t), "v[k]")}).join(";") + ">" }}')
            else: out.append(head + f'return match v {{ Some(x) {{ "some " + {self.text(of(t), "x")} }} None {{ "none" }} }} }}')
        return out

    # Expressions: the code, and a function that gives the value for the variables in a dict

    def names(self, scope, t): return [n for n, (nt, _) in scope.items() if nt == t]

    def value(self, t, scope, d):
        r, names = self.r, self.names(scope, t)
        if names and r.random() < (.45 if d else .85):
            n = r.choice(names)
            return n, lambda env: env[n]
        if d <= 0: return self.literal(t, scope)
        code, run = self.operation(t, scope, d - 1)
        return code, lambda env: self.step(run(env))

    def literal(self, t, scope):
        r = self.r
        if t == "Int": n = r.choice(BIG) if r.random() < .06 else r.randint(0, 9); return (str(n) if n > -2 ** 63 else "(0 - 9223372036854775807 - 1)"), lambda env: n
        if t == "Bool": b = r.random() < .5; return "true" if b else "false", lambda env: b
        if t == "Float":
            x = r.choice(FLOATS)
            return "(0.0 / 0.0)" if x != x else "1e300" if x > 1e6 else "(0.0 * (0.0 - 1.0))" if math.copysign(1, x) < 0 and x == 0 else f"(0.0 - {-x})" if x < 0 else str(x), lambda env: x
        if t == "Kind": k = r.choice(KINDS); return f"Kind.{k}", lambda env: k
        if t == "Text": w = r.choice(WORDS); return f'"{w}"', lambda env: w
        if t in self.variants: return self.variant(t, scope, 0)
        if t in self.fields:
            parts = [(f, self.value(ft, scope, 0)) for f, ft in self.fields[t]]
            order = r.sample(range(len(parts)), len(parts))
            code = f"{t} {{ " + ", ".join(f"{parts[k][0]}: {parts[k][1][0]}" for k in order) + " }"
            return f"({code})", lambda env: tuple(f(env) for _, (_, f) in parts)
        if t.startswith("List"):
            if r.random() < .06: return f"emptyList<{of(t)}>()", lambda env: ()
            parts = [self.value(of(t), scope, 0) for _ in range(r.choice([1, 2, 3, 3, 4, 6]))]
            return "[" + ", ".join(c for c, _ in parts) + "]", lambda env: tuple([f(env) for _, f in parts])
        if t.startswith("Map"):
            parts = [(k, self.value(of(t), scope, 0)) for k in KEYS[:r.choice([1, 2, 3, 3])]]
            return f"emptyMap<Text, {of(t)}>()" + "".join(f'.put("{k}", {c})' for k, (c, _) in parts), lambda env: tuple([(k, f(env)) for k, (_, f) in parts])
        if r.random() < .3: return f"None<{of(t)}>()", lambda env: None
        c, f = self.value(of(t), scope, 0)
        return f"Some({c})", lambda env: (f(env),)

    def variant(self, t, scope, d):
        name, values = self.r.choice(self.variants[t])
        parts = [(f"{n}: " if self.r.random() < .2 else "", *self.value(vt, scope, d)) for n, vt in values]
        return f"{t}.{name}" + (f"({', '.join(n + c for n, c, _ in parts)})" if parts else ""), lambda env: (name, *[f(env) for _, _, f in parts])

    def front(self, t, scope, d):
        """A value that can stand in front of a dot or a bracket."""
        code, run = self.value(t, scope, d)
        return (code if code.isalnum() or code[0] == "(" else f"({code})"), run

    def index(self, scope, d, size=None):
        """Mostly an index that fits. size is the code and the value of a list."""
        r = self.r
        k = r.random()
        if size and k < .8:
            code, run = size
            n = r.randint(0, 9)
            return f"{n} % max({code}.len, 1)", lambda env: n % max(len(run(env)), 1)
        names = self.names(scope, "At")
        if names and k < .9:
            name = r.choice(names)
            return name, lambda env: env[name]
        n = r.choice([0, 0, 0, 1, 1, 2, 3]) if r.random() < .96 else r.choice([-1, 7, 2 ** 62, -2 ** 63 + 1, 2 ** 61, 2 ** 59 + 1])
        return str(n), lambda env: n

    def of_list(self, t, scope, d):
        """A list with an index that mostly fits."""
        r, names = self.r, self.names(scope, f"List<{t}>")
        if names and r.random() < .75:
            name = r.choice(names)
            x = lambda env: env[name]
            return name, x, *self.index(scope, d, (name, x))
        a, x = self.value(f"List<{t}>", scope, d)
        if r.random() < .1: return self.closed(a), x, *self.index(scope, d)
        b, z = self.value(t, scope, 0)
        return f"filled({a}, {b})", lambda env: (lambda v, w: v or (w,))(x(env), z(env)), "0", lambda env: 0

    def safe(self, a, xs, code, run, other):
        """Most reads of a variable ask first whether its list has items."""
        if not self.known(a) or self.r.random() < .12: return code, run
        c, f = other
        return f"(if {a}.len > 0 {{ {code} }} else {{ {c} }})", lambda env: run(env) if xs(env) else f(env)

    def test(self, t, name, scope, d):
        """A question about the item with this name."""
        if self.r.random() < .3:
            # The whole item leaves for a place where it needs memory of its own.
            b, y = self.value(f"List<{t}>", scope, 0)
            return f"{self.closed(b)}.contains({name})", lambda env: any(alike(u, env[name]) for u in y(env))
        return self.value("Bool", {**scope, name: (t, False)}, d) if self.r.random() < .5 else self.about(t, name)

    def about(self, t, name):
        bare = [v for v, values in self.variants.get(t, []) if not values]
        if bare and self.r.random() < .4:
            v, same = self.r.choice(bare), self.r.random() < .5
            code = f"late{t}({name}, 1)" if self.r.random() < .3 else name
            return f"{code} {'==' if same else '!='} {t}.{v}", lambda env: (env[name][0] == v) == same
        c, f = self.lead(t, name)
        n, op = self.r.randint(0, 9), self.r.choice(["<", ">", "==", "!="])
        return f"{c} {op} {n}", lambda env: (lambda x: {"<": x < n, ">": x > n, "==": x == n, "!=": x != n}[op])(f(env[name]))

    def order(self, t, name):
        if t in self.variants:
            if self.r.random() < .3: return f"{name}.name", lambda env: env[name][0].encode()
            c, f = self.lead(t, name)
            return c, lambda env: f(env[name])
        k = self.r.randrange(len(self.fields[t]))
        f, ft = self.fields[t][k]
        if ft == "Float": return f"if {name}.{f} != {name}.{f} {{ 0.0 }} else {{ {name}.{f} }}", lambda env: 0.0 if env[name][k] != env[name][k] else env[name][k]
        if ft == "Kind": return f"{name}.{f}", lambda env: KINDS.index(env[name][k])
        return f"{name}.{f}", (lambda env: env[name][k].encode()) if ft == "Text" else lambda env: env[name][k]

    def operation(self, t, scope, d):
        r = self.r
        some = lambda x: self.value(x, scope, d)
        if r.random() < .08:
            (c, p), (a, x), (b, y) = some("Bool"), some(t), some(t)
            if r.random() < .5: return f"(if {c} {{ {a} }} else {{ {b} }})", lambda env: x(env) if p(env) else y(env)
            return f"either({c}, {a}, {b})", lambda env: (lambda q, v, w: v if q else w)(p(env), x(env), y(env))
        if r.random() < .06:
            a, x, i, y = self.of_list(t, scope, d) if f"List<{t}>" in self.types else (None,) * 4
            if a: return self.safe(a, x, f"{a}[{i}]", lambda env: (lambda xs, k: item(xs, k))(x(env), y(env)), self.value(t, scope, 0))
        if r.random() < .06 and f"Map<Text, {t}>" in self.types:
            (m, x), k, (b, y) = self.front(f"Map<Text, {t}>", scope, d), r.choice(KEYS), some(t)
            if r.random() < .3: return f'{m}["{k}"]', lambda env: held(x(env), k)
            return f'{m}.getOr("{k}", {b})', lambda env: (lambda found: found[0] if found else y(env))([v for key, v in x(env) if key == k])
        if r.random() < .05 and f"Option<{t}>" in self.types:
            (o, x), (b, y) = self.front(f"Option<{t}>", scope, d), some(t)
            return f"{o}.getOr({b})", lambda env: (lambda v: y(env) if v is None else v[0])(x(env))
        if r.random() < .08:
            holders = [(h, k) for h in ("Box", "Pack") for k, (_, ft) in enumerate(self.fields[h]) if ft == t]
            if holders:
                h, k = r.choice(holders)
                c, x = self.front(h, scope, d)
                return f"{c}.{self.fields[h][k][0]}", lambda env: x(env)[k]
        return getattr(self, "make" + (t if t in ("Int", "Bool") else "Record" if t in self.fields or t in self.variants else t[:t.index("<")] if "<" in t else "Plain"))(t, scope, d)

    def makePlain(self, t, scope, d):
        where = [(x, k) for x in "ABC" for k, (_, ft) in enumerate(self.fields[x]) if ft == t]
        if not where: return self.literal(t, scope)
        x, k = self.r.choice(where)
        return self.field(x, k, scope, d)

    def field(self, x, k, scope, d):
        f = self.fields[x][k][0]
        if self.r.random() < .6:
            a, xs, i, y = self.of_list(x, scope, d)
            return self.safe(a, xs, f"{a}[{i}].{f}", lambda env: (lambda v, n: item(v, n)[k])(xs(env), y(env)), self.value(self.fields[x][k][1], scope, 0))
        c, run = self.front(x, scope, d)
        return f"{c}.{f}", lambda env: run(env)[k]

    def makeInt(self, t, scope, d):
        r, x = self.r, self.any_item()
        k = r.randrange(11)
        if k < 3: return self.makePlain(t, scope, d)
        if k == 10:
            x = r.choice("EEG")
            a, xs, i, y = self.of_list(x, scope, d)
            c, f = self.lead(x, f"{a}[{i}]")
            return self.safe(a, xs, c, lambda env: (lambda v, n: f(item(v, n)))(xs(env), y(env)), self.value(t, scope, 0))
        if k == 3: c, run = self.front(r.choice([f"List<{x}>", "List<Int>"]), scope, d); return f"{c}.len", lambda env: len(run(env))
        a, xs = self.front(f"List<{x}>", scope, d)
        name = self.fresh("x")
        if k == 4:
            c, f = self.lead(x, name)
            return f"{a}.sum({name} => {c} % 100)", lambda env: sum(rem(f(v), 100) for v in xs(env))
        if k == 5: q, p = self.test(x, name, scope, d - 1); return f"{a}.count({name} => {q})", lambda env: sum([p({**env, name: v}) for v in self.step(xs(env))])
        if k == 6: (b, y) = self.value(x, scope, d); return f"{a}.indexOf({b})", lambda env: (lambda v, w: next((n for n, u in enumerate(v) if alike(u, w)), len(v)))(xs(env), y(env))
        (b, y), (c, z) = self.value("Int", scope, d), self.value("Int", scope, d)
        op = r.choice("+-*")
        return f"(({b}) % 1000 {op} (({c}) % 1000))", lambda env: self.small(op, y(env), z(env))

    def small(self, op, a, b):
        a, b = rem(a, 1000), rem(b, 1000)
        return a + b if op == "+" else a - b if op == "-" else a * b

    def makeBool(self, t, scope, d):
        r, x = self.r, self.any_item()
        k = r.randrange(13)
        if k > 9: return self.again(scope, d)
        if k == 9:
            x = r.choice("EEG")
            bare = [v for v, values in self.variants[x] if not values]
            a, xs, i, y = self.of_list(x, scope, d)
            v, same = r.choice(bare or ["none"]), r.random() < .5
            code, right = (f"{a}[{i}] {'==' if same else '!='} {x}.{v}" if bare else f'{a}[{i}].name {"==" if same else "!="} "{v}"'), self.value(t, scope, 0)
            return self.safe(a, xs, f"({code})", lambda env: (lambda u, n: (item(u, n)[0] == v) == same)(xs(env), y(env)), right)
        if k == 0: return self.makePlain(t, scope, d)
        if k == 1: (a, y), (b, z) = self.value("Int", scope, d), self.value("Int", scope, d); return f"({a}) < ({b})", lambda env: y(env) < z(env)
        if k < 4:
            word, name = r.choice(["any", "all"]), self.fresh("x")
            a, xs = self.front(f"List<{x}>", scope, d)
            q, p = self.test(x, name, scope, d - 1)
            return f"{a}.{word}({name} => {q})", lambda env: {"any": any, "all": all}[word](p({**env, name: v}) for v in self.step(xs(env)))
        if k == 4: (a, xs), (b, y) = self.front(f"List<{x}>", scope, d), self.value(x, scope, d); return f"{a}.contains({b})", lambda env: (lambda v, w: any(alike(u, w) for u in v))(xs(env), y(env))
        if k == 5: (a, y), (b, z) = self.value("Bool", scope, d), self.value("Bool", scope, d); op = r.choice(["&&", "||"]); return f"(({a}) {op} ({b}))", lambda env: y(env) and z(env) if op == "&&" else y(env) or z(env)
        other = r.choice([x, f"List<{x}>", f"List<{x}>", f"Option<{x}>" if f"Option<{x}>" in self.types else x] + [t for t in self.types if t.startswith("List<List")])
        (a, y), (b, z) = self.value(other, scope, d), self.value(other, scope, d)
        same = r.random() < .6
        return f"(({a}) {'==' if same else '!='} ({b}))", lambda env: alike(*(y(env), z(env))) == same

    def again(self, scope, d):
        """Compare a list with one that has the same items or almost the same, but got them in another way."""
        r = self.r
        lists = [(n, of(t)) for n, (t, _) in scope.items() if t.startswith("List") and of(t) in ITEMS]
        if not lists: return self.literal("Bool", scope)
        name, x = r.choice(lists)
        same, k = r.random() < .5, r.randrange(4)
        if k == 0 and self.exact(x): code, run = f"again{x}({name})", lambda env: env[name]
        elif k == 1: code, run = f"{name}.filter(u => u == u)", lambda env: tuple(v for v in env[name] if alike(v, v))
        elif k == 2:
            (i, y), (b, z) = self.index(scope, d, (name, lambda env: env[name])), self.value(x, scope, d)
            code, run = f"(if {name}.len > 0 {{ {name}.withItem({i}, {b}) }} else {{ {name} }})", lambda env: self.replaced(env[name], y(env), z(env)) if env[name] else ()
        else: code, run = f"remade{x}({name})", lambda env: env[name]
        sides = r.sample([name, code], 2)
        return f"({sides[0]} {'==' if same else '!='} {sides[1]})", lambda env: alike(env[name], run(env)) == same

    def makeRecord(self, t, scope, d):
        r = self.r
        if t in self.variants and r.random() < .3: return self.variant(t, scope, d)
        if t not in ITEMS or r.random() < .3 and t in self.fields:
            parts = [(f, self.value(ft, scope, d)) for f, ft in self.fields[t]]
            return f"({t} {{ " + ", ".join(f"{f}: {c}" for f, (c, _) in parts) + " })", lambda env: tuple([f(env) for _, (_, f) in parts])
        k = r.randrange(6)
        a, xs, i, y = self.of_list(t, scope, d)
        b, z = self.value(t, scope, d)
        if k < 2: return self.safe(a, xs, f"{a}[{i}]", lambda env: (lambda v, n: item(v, n))(xs(env), y(env)), (b, z))
        if k == 2: return f"{a}.tryGet({i}).getOr({b})", lambda env: (lambda v, n: v[n] if 0 <= n < len(v) else z(env))(xs(env), y(env))
        if k == 3:
            name = self.fresh("x")
            q, p = self.test(t, name, scope, d - 1)
            return f"{a}.find({name} => {q}).getOr({b})", lambda env: (lambda found: z(env) if found is None else found[0])(next(((v,) for v in self.step(xs(env)) if p({**env, name: v})), None))
        if k == 4: return f"moved{t}({b})", lambda env: self.moved(t, z(env))
        return f"former({b}, {a})", lambda env: (z(env), xs(env))[0]

    def moved(self, x, v, by=1): return self.numbered(x, v, self.small("+", self.number(x, v), by))

    def makeList(self, t, scope, d):
        r, x = self.r, of(t)
        if x == "Int":
            y, name = r.choice(ITEMS), self.fresh("x")
            a, xs = self.front(f"List<{y}>", scope, d)
            c, f = self.lead(y, name)
            return f"{a}.map({name} => {c})", lambda env: tuple(f(v) for v in xs(env))
        a, xs = self.front(t, scope, d)
        k = r.randrange(24 if x in ITEMS else 12)
        if k == 0: (b, y) = self.value(x, scope, d); return f"{a}.push({b})", lambda env: xs(env) + (y(env),)
        if k == 1: (b, y) = self.value(t, scope, d); return f"({a} + {self.closed(b)})", lambda env: xs(env) + y(env)
        if k == 2: return f"{a}.reversed()", lambda env: xs(env)[::-1]
        a, xs, i, y = self.of_list(x, scope, d)
        b, z = self.value(x, scope, d)
        whole = a, xs
        if k == 3: return self.safe(a, xs, f"{a}.withItem({i}, {b})", lambda env: self.replaced(xs(env), y(env), z(env)), whole)
        if k == 4:
            (j, u), (c, w) = self.index(scope, d, (a, xs)) if self.known(a) else (i, y), self.value(x, scope, d)
            def two(env):
                v, n, new = xs(env), y(env), z(env)
                item(v, n)
                m, other = u(env), w(env)
                return self.replaced(self.replaced(v, n, new), m, other)
            return self.safe(a, xs, f"{a}.withItem({i}, {b}).withItem({j}, {c})", two, whole)
        if k == 5:
            def inserted(env):
                v, n, new = xs(env), y(env), z(env)
                if n != len(v): item(v, n)
                return v[:n] + (new,) + v[n:]
            return f"{a}.insert({i}, {b})", inserted
        if k == 6: return self.safe(a, xs, f"{a}.remove({i})", lambda env: (lambda v, n: (item(v, n), v[:n] + v[n + 1:])[1])(xs(env), y(env)), whole)
        if k == 7: return f"{a}.push({b}).dropLast()", lambda env: (xs(env), z(env))[0]
        if k == 8:
            n = r.randint(0, 4)
            return f"partOf({a}, {n}, 3)", lambda env: xs(env)[n:n + 3]
        if k == 9: n = r.choice([0, 1, 2, 5, 5, 40]); return f"filledList({n}, {b})", lambda env: (z(env),) * n
        if k == 10:
            (c, w), n, m = self.value(t, scope, d), r.randint(-1, 5), r.randint(0, 6)
            return f"{a}.trySlice({n}, {m}).getOr({c})", lambda env: (lambda v: v[n:m] if 0 <= n <= m <= len(v) else w(env))(xs(env))
        name = self.fresh("x")
        if k == 11 or k < 14:
            other = r.choice(ITEMS)
            c, w = self.front(f"List<{other}>", scope, d)
            e, f = self.value(x, {**scope, name: (other, False)}, d)
            return f"{c}.map({name} => {e})", lambda env: tuple([f({**env, name: v}) for v in self.step(w(env))])
        if k < 17: q, p = self.test(x, name, scope, d - 1); return f"{a}.filter({name} => {q})", lambda env: tuple([v for v in self.step(xs(env)) if p({**env, name: v})])
        if k < 19: q, p = self.order(x, name); return f"{a}.sortedBy({name} => {q})", lambda env: tuple(sorted(xs(env), key=lambda v: p({name: v})))
        if k == 19: return f"{a}.map(moved{x})", lambda env: tuple([self.moved(x, v) for v in xs(env)])
        if k == 20 and f"Map<Text, {x}>" in self.types: m, w = self.front(f"Map<Text, {x}>", scope, d); return f"{m}.values()", lambda env: tuple(v for _, v in w(env))
        if k == 21 and self.exact(x): return f"again{x}({a})", xs
        if k == 22: return f"grown({a}, {b})", lambda env: (lambda v, new: v + (new,) + v[:1])(xs(env), z(env))
        c, w = self.value("Int", scope, d)
        return f"counted{x}({a}, {c})", lambda env: (lambda v, n: tuple([self.moved(x, u, n) for u in v]))(xs(env), w(env))

    def known(self, code): return code.replace("_", "").isalnum()

    def closed(self, code): return code if code.isalnum() or code[0] == "(" else f"({code})"

    def replaced(self, v, i, new):
        item(v, i)
        return v[:i] + (new,) + v[i + 1:]

    def makeMap(self, t, scope, d):
        (m, x), (b, y), k = self.front(t, scope, d), self.value(of(t), scope, d), self.r.choice(KEYS)
        if self.r.random() < .2: return f'{m}.remove("{k}")', lambda env: tuple(p for p in x(env) if p[0] != k)
        return f'{m}.put("{k}", {b})', lambda env: kept(x(env), k, y(env))

    def makeOption(self, t, scope, d):
        x = of(t)
        if x in ITEMS and self.r.random() < .5:
            a, xs, name = *self.front(f"List<{x}>", scope, d), self.fresh("x")
            q, p = self.test(x, name, scope, d - 1)
            return f"{a}.find({name} => {q})", lambda env: next(((v,) for v in self.step(xs(env)) if p({**env, name: v})), None)
        b, y = self.value(x, scope, d)
        return f"Some({b})", lambda env: (y(env),)

    # Statements: each adds its lines and gives a function that runs it

    def add(self, code):
        self.lines.append("    " * self.indent + code)
        return len(self.lines)

    def at(self, line, run):
        """Whatever fails in run belongs to this line."""
        def guarded(env):
            self.step()
            try: return run(env)
            except Stop as s:
                if len(s.args) == 1: s.args = (s.args[0], line)
                raise
        return guarded

    def path(self, scope):
        """A place inside of a variable that can change: its code, its type and the steps to it."""
        r = self.r
        names = [n for n, (t, w) in scope.items() if w and (t in self.fields or "<" in t) and not t.startswith("Option")]
        if not names: return None
        name = r.choice(names)
        code, t, steps, guards = name, scope[name][0], [], []
        while r.random() < (.9 if steps == [] else .7):
            if t.startswith("List"):
                if t == "List<Int>" and r.random() < .7: break
                before = lambda env, before=list(steps): self.part(env[name], [(kind, f(env)) for kind, f in before])
                guards.append((code, before))
                i, y = self.index(scope, 0, (code, before))
                code, t = f"{code}[{i}]", of(t)
                steps.append(("item", y))
            elif t.startswith("Map"):
                k = r.choice(KEYS)
                code, t = f'{code}["{k}"]', of(t)
                steps.append(("key", lambda env, k=k: k))
            elif t in self.fields:
                k = r.randrange(len(self.fields[t]))
                f, ft = self.fields[t][k]
                code, t = f"{code}.{f}", ft
                steps.append(("field", lambda env, k=k: k))
            else: break
        return code, t, name, steps, guards

    def part(self, v, places):
        for kind, i in places: v = item(v, i) if kind == "item" else v[i] if kind == "field" else held(v, i)
        return v

    def changed(self, v, places, new, puts):
        """The value with another part. Every index is checked on the way in, and puts allows a new key at the end."""
        if not places: return new(v)
        (kind, i), rest = places[0], places[1:]
        if kind == "item": return self.replaced(v, i, self.changed(item(v, i), rest, new, puts))
        if kind == "field": return v[:i] + (self.changed(v[i], rest, new, puts),) + v[i + 1:]
        if puts and not rest: return kept(v, i, new(None))
        return kept(v, i, self.changed(held(v, i), rest, new, puts))

    def update(self, scope):
        """A change of a place in a line of its own."""
        r = self.r
        found = self.path(scope)
        if not found: return None
        code, t, name, steps, guards = found
        here = lambda env: self.part(env[name], [(kind, y(env)) for kind, y in steps])
        puts = False
        extra = []
        if t.startswith("List") and r.random() < .75:
            x, form = of(t), r.randrange(8)
            b, z = self.value(x, scope, r.choice([0, 1, 2]))
            if form < 5: line, new = f"{code}.push({b})", lambda v, i, w: v + (w,)
            else:
                if form > 5: guards.append((code, here))
                i, y = self.index(scope, 0, (code, here))
                extra = [y]
                if form == 5: line, new = f"{code}.insert({i}, {b})", lambda v, i, w: (item(v, i) if i != len(v) else 0, v[:i] + (w,) + v[i:])[1]
                elif form == 6: line, z, new = f"{code}.remove({i})", None, lambda v, i, w: (item(v, i), v[:i] + v[i + 1:])[1]
                else: line, z, extra, new = f"{code}.dropLast()", None, [], lambda v, i, w: shorter(v)
        elif t == "Int" and r.random() < .6 and steps:
            b, z = self.value("Int", scope, r.choice([0, 1, 2]))
            n = r.randint(1, 9)
            line, z, new = f"{code} {r.choice(['=', '='])} ({b}) % 1000", (lambda env, z=z: self.small("+", z(env), 0)), lambda v, i, w: w
            if r.random() < .6:
                op = r.choice("+-")
                line, z, new = f"{code} {op}= {n}", lambda env: n, lambda v, i, w: self.inside(v + w if op == "+" else v - w)
            puts = "=" in line and "+=" not in line and "-=" not in line
        else:
            b, z = self.value(t, scope, r.choice([0, 1, 2]))
            line, new, puts = f"{code} = {b}", lambda v, i, w: w, True
        guards = guards if r.random() < .9 else []
        if guards: line = "if " + " && ".join(f"{c}.len > 0" for c, _ in guards) + f" {{ {line} }}"
        at = self.add(line)
        def run(env):
            if not all(f(env) for _, f in guards): return
            places = [(kind, y(env)) for kind, y in steps]
            i = extra[0](env) if extra else 0
            w = z(env) if z else None
            env[name] = self.changed(env[name], places, lambda v: new(v, i, w), puts)
        return self.at(at, run)

    def inside(self, n):
        if not -2 ** 63 <= n < 2 ** 63: raise Stop("overflow")
        return n

    def declaration(self, scope, t=None):
        r = self.r
        t = t or r.choice(self.types)
        code, run = self.value(t, scope, r.choice([0, 1, 2, 3]))
        name, var = self.fresh(), r.random() < .7
        at = self.add(f"{'var' if var else 'let'} {name}{': ' + t if r.random() < .2 else ''} = {code}")
        scope[name] = (t, var)
        def declare(env): env[name] = run(env)
        return self.at(at, declare)

    def written(self, t, v):
        """What toJson makes of a value without Floats."""
        if t in self.variants: return json.dumps({"type": v[0]}, separators=(",", ":"))[:-1] + "".join(f',"{f}":' + self.written(ft, x) for (f, ft), x in zip(self.values_of(t, v), v[1:])) + "}"
        if t in self.fields: return "{" + ",".join(f'"{f}":' + self.written(ft, x) for (f, ft), x in zip(self.fields[t], v)) + "}"
        if t.startswith("List"): return "[" + ",".join(self.written(of(t), x) for x in v) + "]"
        return json.dumps(v)

    def exact(self, t):
        """Whether a value of this type has no Floats."""
        if t in self.variants: return all(self.exact(vt) for _, values in self.variants[t] for _, vt in values)
        return all(self.exact(ft) for _, ft in self.fields[t]) if t in self.fields else self.exact(of(t)) if t.startswith("List") else t in ("Int", "Bool", "Text", "Kind")

    def watched(self, scope):
        """Reads of the same places in front of a change of their list and behind it."""
        lists = [(n, x) for n, (t, w) in scope.items() for x in ITEMS if w and t == f"List<{x}>"]
        if not lists: return None
        (name, x), r = self.r.choice(lists), self.r
        i = r.randint(0, 2)
        c, f = self.lead(x, f"{name}[{i}]")
        self.add(f"if {name}.len > {i} {{")
        self.indent += 1
        look, seen = f"{name}.len * 1000 + {c} % 100", self.fresh()
        self.add(f"var {seen} = {look}")
        change = self.update({name: scope[name], **{n: s for n, s in scope.items() if not s[1]}})
        self.indent -= 1
        # The change can take the item away.
        at = self.add(f"    if {name}.len > {i} {{ {seen} = {seen} * 10 + {look} }}")
        self.add(f"    print({seen})")
        self.add("}")
        read = lambda env: len(env[name]) * 1000 + rem(f(env[name][i]), 100)
        def run(env):
            if len(env[name]) <= i: return
            seen = read(env)
            if change: change(env)
            self.out.append(str(seen * 10 + read(env) if len(env[name]) > i else seen))
        return self.at(at, run)

    def long(self, scope):
        """A list that grows over many pages, of which every 700th item comes back."""
        x, r = self.r.choice("AABEE"), self.r
        (b, y), n, v = self.value(x, scope, 0), r.randint(1, 9000), self.fresh()
        at = self.add(f"var {v} = long{x}({b}, {n})")
        scope[v] = (f"List<{x}>", True)
        def run(env):
            first = y(env)
            env[v] = tuple(self.numbered(x, first, i) for i in range(0, n + 1, 700)) + (self.numbered(x, first, n),)
        return self.at(at, run)

    def size(self, x): return len(self.fields[x] if x in self.fields else self.variants[x])

    def elsewhere(self, scope):
        """Work on every item in other processes."""
        names = [(n, x) for n, (t, _) in scope.items() for x in ITEMS if t == f"List<{x}>"]
        if not names: return None
        (name, x), v = self.r.choice(names), self.fresh()
        at = self.add(f"let {v} = {name}.parallelMap(seen{x}).getOr([-1])")
        scope[v] = ("List<Int>", False)
        def spread(env): env[v] = tuple(rem(self.number(x, i), 1000) + self.size(x) for i in env[name])
        return self.at(at, spread)

    def printed(self, scope):
        names = [n for n in scope if scope[n][0] != "At"]
        if not names: return None
        name = self.r.choice(names)
        t = scope[name][0]
        if self.exact(t) and self.r.random() < .4:
            at = self.add(f"print(toJson({name}))")
            return self.at(at, lambda env: self.out.append(self.written(t, env[name])))
        at = self.add(f"print({self.text(t, name)})")
        def show(env):
            text = self.shown(t, env[name])
            if len(text) > 20000: raise Skip
            self.out.append(text)
        return self.at(at, show)

    def facts(self, scope, name):
        """What has to be true for a variable: a list is the same when it is made in another way, and an enum has one variant."""
        t = scope[name][0]
        if t.startswith("List") and of(t) in ITEMS:
            x = of(t)
            other = f"again{x}({name})" if self.exact(x) else f"remade{x}({name})"
            at = self.add(f"print(({other} == {name}) == (remade{x}({name}) == {name}) && {name} == {name})")
            return [self.at(at, lambda env: self.out.append("true" if alike(env[name], env[name]) else "false"))]
        if t not in self.variants: return []
        bare = [v for v, values in self.variants[t] if not values]
        if not bare: return []
        v = self.r.choice(bare)
        at = self.add(f'print(if {name} == {t}.{v} {{ "it is" }} else {{ {name}.name }})')
        return [self.at(at, lambda env: self.out.append("it is" if env[name][0] == v else env[name][0]))]

    def body(self, scope, count, loop):
        """Some statements with a scope of their own."""
        self.indent += 1
        scope, parts = dict(scope), []
        for _ in range(count):
            s = self.statement(scope, loop)
            if s: parts.append(s)
        if loop is not None and self.r.random() < .25 or self.r.random() < .04:
            leave = self.leave(scope, loop)
            if leave: parts.append(leave)
        self.indent -= 1
        def run(env):
            for s in parts: s(env)
        return run

    def leave(self, scope, loop):
        r = self.r
        word = r.choice((["break", "continue"] if loop else []) + ["return"])
        c, p = self.value("Bool", scope, 1)
        if word != "return":
            at = self.add(f"if {c} {{ {word} }}")
            def jump(env):
                if p(env): raise Leave(word)
            return self.at(at, jump)
        code, run = self.value(self.result, scope, 1) if self.result else ("", lambda env: None)
        ok = f"Ok({code})" if self.result else ""
        at = self.add(f"if {c} {{ return {ok} }}".replace("return  }", "return }"))
        def back(env):
            if p(env): raise Leave("return", (run(env),))
        return self.at(at, back)

    def round(self, run, env):
        self.step()
        try: run(env)
        except Leave as l:
            if l.args[0] == "return": raise
            return l.args[0] == "break"
        return False

    def statement(self, scope, loop):
        r = self.r
        k = r.random()
        if k < .28 or not scope: return self.declaration(scope)
        if k < .32: return self.watched(scope) or self.declaration(scope)
        if k < .33 and self.indent == 1: return self.long(scope)
        if k < .34 and self.indent == 1: return self.elsewhere(scope) or self.declaration(scope)
        if k < .62: return self.update(scope) or self.declaration(scope)
        if k < .72: return self.printed(scope)
        if self.indent > 3: return self.update(scope)
        if k < .82:
            x, name = self.any_item(), self.fresh("a")
            c, xs = self.value(f"List<{x}>", scope, r.choice([0, 0, 1, 2]))
            at = self.add(f"for {name} in {c} {{")
            run = self.body({**scope, name: (x, False)}, r.randint(1, 3), True)
            self.add("}")
            head = self.at(at, xs)
            def each(env):
                for v in head(env):
                    env[name] = v
                    if self.round(run, env): break
            return each
        if k < .9:
            name, lists = self.fresh("i"), [n for n, (t, _) in scope.items() if t.startswith("List")]
            if not lists: return self.declaration(scope)
            xs = r.choice(lists)
            self.add(f"for {name} in 0..{xs}.len {{")
            run = self.body({**scope, name: ("At", False)}, r.randint(1, 3), True)
            self.add("}")
            def count(env):
                for i in range(len(env[xs])):
                    env[name] = i
                    if self.round(run, env): break
            return count
        if k < .93: return self.matching(scope, loop)
        if k < .96:
            c, p = self.value("Bool", scope, r.choice([1, 2]))
            at = self.add(f"if {c} {{")
            yes = self.body(scope, r.randint(1, 2), loop)
            self.add("} else {")
            no = self.body(scope, r.randint(0, 2), loop)
            self.add("}")
            test = self.at(at, p)
            return lambda env: yes(env) if test(env) else no(env)
        x, name = self.any_item(), self.fresh("m")
        a, xs, i, y = self.of_list(x, scope, 1)
        if self.result and r.random() < .4:
            at = self.add(f"let {name} = {a}.tryGet({i})?")
            scope[name] = (x, False)
            def passed(env):
                v, n = xs(env), y(env)
                if not 0 <= n < len(v): raise Leave("return", None)
                env[name] = v[n]
            return self.at(at, passed)
        at = self.add(f"match {a}.tryGet({i}) {{")
        self.indent += 1
        self.add(f"Ok({name}) {{")
        yes = self.body({**scope, name: (x, False)}, r.randint(1, 2), loop)
        self.add("} Err(_) {")
        no = self.body(scope, r.randint(0, 2), loop)
        self.add("}")
        self.indent -= 1
        self.add("}")
        def arms(env):
            v, n = head(env)
            if 0 <= n < len(v):
                env[name] = v[n]
                yes(env)
            else: no(env)
        head = self.at(at, lambda env: (xs(env), y(env)))
        return arms

    def matching(self, scope, loop):
        """A match of an item or of another enum, whose arms name the values."""
        r, x = self.r, self.r.choice("EEG")
        if r.random() < .6:
            a, xs, i, y = self.of_list(x, scope, 1)
            c, run = self.safe(a, xs, f"{a}[{i}]", lambda env: (lambda v, n: item(v, n))(xs(env), y(env)), self.value(x, scope, 0))
        else: c, run = self.value(x, scope, r.choice([0, 0, 1]))
        at = self.add(f"match {c} {{")
        self.indent += 1
        arms = {}
        shown = r.sample(self.variants[x], len(self.variants[x]))
        rest = r.randint(1, len(shown))
        if r.random() < .7: rest = len(shown)
        for name, values in shown[:rest]:
            names = [self.fresh("e") if r.random() < .7 else "_" for _ in values]
            self.add(name + (f"({', '.join(names)})" if values else "") + " {")
            body = self.body({**scope, **{n: (vt, False) for n, (_, vt) in zip(names, values) if n != "_"}}, r.randint(0, 2), loop)
            self.add("}")
            arms[name] = names, body
        if rest < len(shown):
            self.add("else {")
            arms[None] = [], self.body(scope, r.randint(0, 2), loop)
            self.add("}")
        self.indent -= 1
        self.add("}")
        head = self.at(at, run)
        def go(env):
            v = head(env)
            names, body = arms[v[0] if v[0] in arms else None]
            env.update({n: u for n, u in zip(names, v[1:]) if n != "_"})
            body(env)
        return go

    def function(self, k, last):
        r = self.r
        name = "work" if last else f"f{k}"
        params = {} if last else {self.fresh("p"): (r.choice(self.types), False) for _ in range(r.randint(1, 3))}
        self.result = None if last else r.choice(self.types)
        self.lines.append(f"fn {name}({', '.join(f'{n}: {t}' for n, (t, _) in params.items())})" + (f" -> Result<{self.result}>" if self.result else "") + " uses console {")
        self.indent, scope, parts = 1, {**dict(params), **{n: (t, False) for n, (t, _) in self.constants.items()}}, []
        def calls():
            """Now and then a call of an earlier function."""
            if not self.functions: return
            f = r.choice(self.functions)
            args = [self.value(t, scope, 1) for t, _ in f["params"].values()]
            b, y = self.value(f["result"], scope, 0)
            v = self.fresh()
            at = self.add(f"var {v} = {f['name']}({', '.join(c for c, _ in args)}).getOr({b})")
            scope[v] = (f["result"], True)
            def run(env):
                values = [g(env) for _, g in args]
                found = f["run"](dict(zip(f["params"], values)))
                env[v] = found[0] if found else y(env)
            parts.append(self.at(at, run))
        for _ in range(r.randint(8, 18) if last else r.randint(2, 7)):
            if last and r.random() < .3: calls()
            s = self.statement(scope, None)
            if s: parts.append(s)
        for n in [] if last else params: parts += self.facts(scope, n)
        for n in [n for n in scope if n not in self.constants] if last else []:
            t = scope[n][0]
            at = self.add(f"print({self.text(t, n)})")
            parts.append(self.at(at, lambda env, t=t, n=n: self.out.append(self.shown(t, env[n]))))
            parts += self.facts(scope, n)
        if self.result:
            code, end = self.value(self.result, scope, 2)
            at = self.add(f"return Ok({code})")
            end = self.at(at, end)
        self.lines.append("}")
        def run(env):
            env |= {n: v for n, (_, v) in self.constants.items()}
            try:
                for s in parts: s(env)
            except Leave as l:
                # A result of None stands for Err.
                return l.args[1]
            return (end(env),) if f["result"] else None
        f = {"name": name, "params": params, "result": self.result, "run": run}
        self.functions.append(f)
        return f

    def make(self):
        self.lines = ["enum Kind { Red Green Blue }"] + [f"record {x} {{ " + ", ".join(f"{f}: {t}" for f, t in fs) + " }" for x, fs in self.fields.items()]
        self.lines += ["fn either<T>(c: Bool, a: T, b: T) -> T { return if c { a } else { b } }", "fn former<T, U>(a: T, _b: U) -> T { return a }",
                       "fn filled<T>(xs: List<T>, x: T) -> List<T> { return if xs.len > 0 { xs } else { [x] } }",
                       "fn partOf<T>(xs: List<T>, from: Int, n: Int) -> List<T> { return xs.slice(min(from, xs.len), min(from + n, xs.len)) }",
                       "fn grown<T>(xs: List<T>, x: T) -> List<T> {", "    let first = xs.slice(0, min(1, xs.len))", "    return xs.push(x) + first", "}"]
        for x, variants in self.variants.items():
            build = lambda new: lambda p, name, values, k: f"{x}.{name}({', '.join(new if j == k else f'u{j}' for j in range(len(values)))})"
            same = lambda n, name, values: f"{x}.{name}" + (f"({', '.join(f'u{j}' for j in range(len(values)))})" if values else "")
            changed = lambda new: self.arms(x, lambda p, name, values, k: build(new.replace("u#", f"u{k}"))(p, name, values, k), same)
            self.lines += [f"enum {x} {{ " + " ".join(name + (f"({', '.join(f'{n}: {t}' for n, t in values)})" if values else "") for name, values in variants) + " }",
                           f"fn lead{x}(v: {x}) -> Int {{ return match v {{ {self.arms(x, lambda p, name, values, k: p + str(k), lambda n, name, values: str(11 * n))} }} }}",
                           f"fn moved{x}(v: {x}) -> {x} {{ return match v {{ {changed('u# % 1000 + 1')} }} }}",
                           f"fn late{x}(v: {x}, n: Int) -> {x} {{ return if n > 0 {{ late{x}(v, n - 1) }} else {{ moved{x}(v) }} }}",
                           f"fn remade{x}(v: List<{x}>) -> List<{x}> {{ return v.map(u => match u {{ {self.arms(x, lambda p, name, values, k: same(0, name, values), same)} }}) }}",
                           f"fn numbered{x}(v: {x}, n: Int) -> {x} {{ assert(n >= 0) return match v {{ {changed('n')} }} }}",
                           f"fn seen{x}(v: {x}) -> Int {{ return lead{x}(v) % 1000 + {len(variants)} }}",
                           f"fn long{x}(v: {x}, n: Int) -> List<{x}> {{", f"    var all = emptyList<{x}>()", f"    for i in 0..n {{ all.push(numbered{x}(v, i)) }}",
                           f"    let other = all.push(numbered{x}(v, n))", "    let twice = all + other", f"    assert(twice.len == 2 * n + 1 && lead{x}(twice[twice.len - 1]) == lead{x}(numbered{x}(v, n)) && all.len == n)",
                           f"    var some = emptyList<{x}>()", "    for i in 0..n / 700 + 1 { some.push(other[i * 700]) }", "    return some.push(twice[2 * n])", "}",
                           f"fn again{x}(v: List<{x}>) -> List<{x}> {{ return fromJson<List<{x}>>(toJson(v)).getOr(emptyList<{x}>()) }}",
                           f"fn counted{x}(v: List<{x}>, n: Int) -> List<{x}> {{", "    var w = v", f"    for i in 0..w.len {{ match w[i] {{ {self.arms(x, lambda p, name, values, k: 'w[i] = ' + build(f'u{k} % 1000 + n % 1000')(p, name, values, k), lambda n, name, values: 'assert(n == n)')} }} }}", "    return w", "}"]
        for x in "ABC":
            f = self.fields[x][0][0]
            self.lines += [f"fn moved{x}(v: {x}) -> {x} {{", "    var w = v", f"    w.{f} = w.{f} % 1000 + 1", "    return w", "}",
                           f"fn remade{x}(v: List<{x}>) -> List<{x}> {{ return v.map(u => {x} {{ {', '.join(f'{g}: u.{g}' for g, _ in self.fields[x])} }}) }}",
                           f"fn seen{x}(v: {x}) -> Int {{ return v.{f} % 1000 + {len(self.fields[x])} }}",
                           f"fn long{x}(v: {x}, n: Int) -> List<{x}> {{", f"    var all = emptyList<{x}>()", "    var w = v",
                           f"    for i in 0..n {{", f"        w.{f} = i", "        all.push(w)", "    }", f"    w.{f} = n", "    let other = all.push(w)",
                           "    let twice = all + other", f"    assert(twice.len == 2 * n + 1 && twice[twice.len - 1].{f} == n && all.len == n)",
                           f"    var some = emptyList<{x}>()", "    for i in 0..n / 700 + 1 { some.push(other[i * 700]) }", "    return some.push(twice[2 * n])", "}",
                           f"fn again{x}(v: List<{x}>) -> List<{x}> {{ return fromJson<List<{x}>>(toJson(v)).getOr(emptyList<{x}>()) }}",
                           f"fn counted{x}(v: List<{x}>, n: Int) -> List<{x}> {{", "    var w = v", f"    for i in 0..w.len {{ w[i].{f} = w[i].{f} % 1000 + n % 1000 }}", "    return w", "}"]
        self.lines += self.helpers()
        self.constants = {}
        for x in "ABE":
            if self.r.random() < .15:
                code, run = self.literal(f"List<{x}>", {})
                self.lines.append(f"const LIST_{x}: List<{x}> = {code}")
                self.constants[f"LIST_{x}"] = (f"List<{x}>", run({}))
        for k in range(self.r.randint(0, 3)): self.function(k, False)
        work = self.function(0, True)
        self.lines += ["fn main() uses console { work() }"]
        self.out, self.steps, self.failed = [], 0, None
        try: work["run"]({})
        except Stop as s: self.failed = s.args
        return "\n".join(self.lines) + "\n"


def run(command, folder):
    try: return subprocess.run(command, cwd=folder, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired: return None


def check(program, compilers, folder, name, memory):
    path = folder / f"{name}.duo"
    for compiler in compilers:
        built = run([compiler, "build", str(path), "-o", str(folder / name)], folder)
        if not built or built.returncode: return f"{compiler} does not compile it: " + (built.stdout + built.stderr if built else b"").decode(errors="replace")[:600]
        done = run([str(folder / name)], folder)
        if not done: return "runs too long"
        out, words = done.stdout.decode(errors="replace").splitlines(), done.stderr.decode(errors="replace").strip()
        for i, line in enumerate(program.out):
            if i >= len(out) or out[i] != line: return f"output {i + 1} is {out[i] if i < len(out) else 'missing'} and not {line}, status {done.returncode}, {words}"
        if len(out) != len(program.out): return f"{len(out)} lines and not {len(program.out)}, status {done.returncode}"
        if program.failed:
            said, line = program.failed
            if done.returncode != 1 or f"{name}.duo:{line}:" not in words or said not in words: return f"it has to fail in line {line} with {said}, but status {done.returncode}, {words}"
        elif done.returncode or words: return f"status {done.returncode}, {words}"
    if memory and not program.failed and not program.constants:
        # Everything belongs to the function work, which has ended. Only constants stay.
        done = run([compilers[0], "simulate", str(path), "--json"], folder)
        if not done or done.returncode: return f"simulate ends with {done and done.returncode}"
        told = json.loads(done.stderr.decode().splitlines()[-1])
        for part in ("live_bytes", "metadata_bytes", "packed_list_bytes", "mapped_bytes"):
            if told[part]: return f"{part} is {told[part]} at the end"
    return ""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=60)
    p.add_argument("--first", type=int, default=0, help="the number of the first program")
    p.add_argument("--count", type=int, default=10 ** 9, help="stop behind so many programs")
    p.add_argument("--compiler", default=os.environ.get("DUORYN", str(ROOT / "duoryn")))
    p.add_argument("--before", help="another compiler that has to agree")
    p.add_argument("--without-memory", action="store_true", help="for the portable edition, which counts no memory")
    a = p.parse_args()
    folder = pathlib.Path(tempfile.mkdtemp(prefix="duoryn-rows-"))
    compilers = [a.compiler] + ([a.before] if a.before else [])
    end, count, skipped, failures, lines, wrong = time.time() + a.seconds, a.first, 0, 0, 0, 0
    while time.time() < end and wrong < 5 and count < a.first + a.count:
        seed, count = a.seed * 1000003 + count, count + 1
        program = Program(random.Random(seed))
        try: text = program.make()
        except (Skip, RecursionError):
            skipped += 1
            continue
        name = f"p{count - 1}"
        (folder / f"{name}.duo").write_text(quiet(text))
        found = check(program, compilers, folder, name, not a.without_memory)
        failures, lines = failures + bool(program.failed), lines + len(program.out)
        if found:
            wrong += 1
            print(f"WRONG {folder}/{name}.duo: {found}", flush=True)
        else:
            for x in (f"{name}.duo", name): (folder / x).unlink()
    print(f"rows seed {a.seed}: {count - a.first} programs, {skipped} left out, {lines} results, {failures} ended with a failure, {wrong} wrong")
    return 1 if wrong else 0


if __name__ == "__main__": raise SystemExit(main())
