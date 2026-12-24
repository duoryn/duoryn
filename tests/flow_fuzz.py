#!/usr/bin/env python3
"""Random functions in which earlier steps decide later questions: flags, states, limits and
sums that only some ways change. The optimizer leaves out questions whose answer is known on
a way, and it chooses between two values without a jump. Other functions pass texts, lists
and records on, look at them, take parts out and leave loops over them early, so that every
way has other owners. The same functions in Python tell what each program must print, and
whether a sum gets too large.

    python3 tests/flow_fuzz.py --seed 1 --seconds 60
"""
import argparse, collections, os, pathlib, random, resource, subprocess, tempfile, time
from unused import quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
KINDS = ["Red", "Green", "Blue", "Dark"]
TYPES = {"Int": "Int", "Bool": "Bool", "Kind": "Kind", "Option": "Option<Int>", "Float": "Float", "Text": "Text", "List": "List<Int>",
         "Texts": "List<Text>", "Row": "Row", "Note": "Option<Text>"}
# How often a function has variables of each type, in one that works with numbers and in one that passes objects on
NUMBERS, OBJECTS = [6, 3, 2, 2, 1, 1, 2, 0, 0, 0], [4, 2, 1, 1, 0, 4, 1, 4, 6, 2]
TEXTS = ["", "a", "bc", "a text that needs a block of its own"]
Row = collections.namedtuple("Row", "name items size")
HELPERS = """record Row { name: Text, items: List<Text>, size: Int }
fn made(n: Int) -> Text { return "a text with the number " + intText(n) }
fn weight(t: Text) -> Int {
    var sum = 7
    for b in t.asBytes() { sum = (sum * 31 + b) % 1009 }
    return sum
}
fn measure(row: Row) -> Int {
    var sum = row.size % 1000
    for i in 0..3 { if i < row.items.len { sum += row.items[i].len * (i + 1) } }
    return sum + row.name.len + row.items.len
}
fn renamed(row: Row, name: Text) -> Row {
    var next = row
    next.name = name
    if next.items.len < 8 { next.items.push(name) }
    return next
}
fn joined(row: Row, items: List<Text>) -> Row { return Row { name: row.name, items: items, size: row.items.len } }
fn picked(items: List<Text>, n: Int) -> Text {
    for x in items { if x.len % 5 == n % 5 { return x } }
    return if items.len > 0 { items[0] } else { made(n) }
}
fn holds(items: List<Text>, t: Text) -> Bool {
    for x in items { if x == t { return true } }
    return false
}
"""


class TooLarge(Exception):
    pass


def fit(n):
    if not -2 ** 63 <= n < 2 ** 63: raise TooLarge
    return n


def div(a, b): return abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)


def either(a, other): return other() if a is None else a


def rest(a, b): return a - b * div(a, b)


def made(n): return f"a text with the number {n}"


def weight(t):
    n = 7
    for b in t.encode(): n = (n * 31 + b) % 1009
    return n


def measure(row): return rest(row.size, 1000) + sum(len(t) * (i + 1) for i, t in enumerate(row.items[:3])) + len(row.name) + len(row.items)


def picked(items, n): return next((x for x in items if len(x) % 5 == rest(n, 5)), items[0] if items else made(n))


MODEL = {"fit": fit, "div": div, "rest": rest, "either": either, "made": made, "weight": weight, "measure": measure, "picked": picked, "Row": Row,
         "renamed": lambda row, name: Row(name, (row.items + [name])[:8], row.size), "joined": lambda row, items: Row(row.name, items, len(row.items)),
         "holds": lambda items, t: t in items}


def total(items, step):
    n = 0
    for x in items: n = fit(n + step(x))
    return n


def shown(v): return str(v).lower() if isinstance(v, bool) else repr(v).removesuffix(".0").replace("e+", "e") if isinstance(v, float) else str(v)


class Function:
    """Writes each step twice, for Duoryn and for Python."""

    def __init__(self, r, name, others, shares):
        self.r, self.name, self.duo, self.py, self.depth, self.n, self.loops, self.others, self.shares = r, name, [], [], 1, 0, 0, others, shares
        self.seen = [0, 1]
        self.parameters = [(f"p{i}", t) for i, t in enumerate(["Int"] + r.choices(list(TYPES), shares, k=r.randint(1, 4)))]
        self.vars = [(p, t, False) for p, t in self.parameters]
        for t in ["Int", "Int", "Bool"] + r.choices(list(TYPES), shares, k=3): self.declare(t, True)
        for _ in range(r.randint(2, 8)):
            if self.step(r.randint(1, 3)): return
        # What every variable is at the end
        for name, t, _ in self.vars: self.show(name, t)
        self.line(f"return {self.vars[-1][0]}" if self.vars[-1][1] == "Int" else "return 0", f"return {self.vars[-1][0]}" if self.vars[-1][1] == "Int" else "return 0")

    def line(self, duo, py=None):
        if duo: self.duo.append("    " * self.depth + duo)
        if py: self.py.append("    " * self.depth + py)

    def new(self, letter):
        self.n += 1
        return f"{letter}{self.n}"

    def names(self, t, writable=False): return [name for name, kind, w in self.vars if kind == t and (w or not writable)]

    def constant(self):
        k = self.r.choice(self.seen + [0, 1, 2, 3, -1, 5, 8])
        if len(self.seen) < 12: self.seen.append(k)
        return f"({k})" if k < 0 else str(k)

    def value(self, t, depth):
        """The code of a value in both languages"""
        r, names = self.r, self.names(t)
        if names and r.random() < (.75 if depth <= 0 else .3): return (r.choice(names),) * 2
        if depth > 0 and r.random() < .15:
            condition, a, b = self.value("Bool", depth - 1), self.value(t, depth - 1), self.value(t, depth - 1)
            return f"(if {condition[0]} {{ {a[0]} }} else {{ {b[0]} }})", f"({a[1]} if {condition[1]} else {b[1]})"
        if depth > 0 and r.random() < .08 and self.names("Kind"): return self.by_kind(t, depth)
        return getattr(self, t.lower())(depth)

    def by_kind(self, t, depth):
        kind, picked = self.r.choice(self.names("Kind")), self.r.sample(KINDS, self.r.randint(1, 3))
        arms = [(k, self.value(t, depth - 1)) for k in picked]
        rest = self.value(t, depth - 1)
        duo = " ".join(f"{k} {{ {v[0]} }}" for k, v in arms)
        return f"(match {kind} {{ {duo} else {{ {rest[0]} }} }})", "(" + "".join(f"{v[1]} if {kind} == '{k}' else " for k, v in arms) + rest[1] + ")"

    def items(self, depth):
        """A list of numbers and the name of one of its items"""
        x = self.new("x")
        values = [self.value("Int", depth - 1) for _ in range(self.r.randint(1, 3))]
        if self.names("List") and self.r.random() < .4: return (self.r.choice(self.names("List")),) * 2, x
        return ("[" + ", ".join(v[0] for v in values) + "]", "[" + ", ".join(v[1] for v in values) + "]"), x

    def texts_with_item(self, depth):
        items, x = self.value("Texts", depth - 1), self.new("x")
        return items, x, lambda t: self.with_item(x, t, depth - 1, "Text")

    def with_item(self, x, t, depth, kind="Int"):
        self.vars.append((x, kind, False))
        found = self.value(t, depth)
        self.vars.pop()
        return found

    def int(self, depth):
        r = self.r
        if depth <= 0 or r.random() < .25: return (self.constant(),) * 2
        if self.shares == OBJECTS and r.random() < .5: return self.about_objects(depth)
        name, k = r.choice(self.names("Int")), r.random()
        if k < .3:
            a, sign = self.value("Int", depth - 1), r.choice("+-")
            return f"({name} {sign} {a[0]})", f"fit({name} {sign} {a[1]})"
        if k < .36:
            a = r.randint(2, 9)
            return f"({name} * {a})", f"fit({name} * {a})"
        if k < .54:
            a, by = self.value("Int", depth - 1), r.choice([2, 2, 3, 4, 7, 8, 8, 10, 16, 100])
            if a[0].strip("()-").isdigit(): a = (name, name)
            return (f"({a[0]} % {by})", f"rest({a[1]}, {by})") if r.random() < .6 else (f"({a[0]} / {by})", f"div({a[1]}, {by})")
        if k < .64:
            a, b, f = self.value("Int", depth - 1), self.value("Int", depth - 1), r.choice(["min", "max"])
            return f"{f}({a[0]}, {b[0]})", f"{f}({a[1]}, {b[1]})"
        if k < .76:
            a, b = self.value("Option", depth - 1), self.value("Int", depth - 1)
            return f"{a[0]}.getOr({b[0]})", f"either({a[1]}, lambda: {b[1]})"
        if k < .82 and self.names("List"):
            items, i, other = r.choice(self.names("List")), r.randint(0, 3), self.constant()
            return f"(if {items}.len > {i} {{ {items}[{i}] }} else {{ {other} }})", f"({items}[{i}] if len({items}) > {i} else {other})"
        items, x = self.items(depth)
        if k < .9:
            test = self.with_item(x, "Bool", depth - 1)
            return f"{items[0]}.count({x} => {test[0]})", f"sum(1 for {x} in {items[1]} if {test[1]})"
        if k < .95:
            step = self.with_item(x, "Int", depth - 1)
            return f"{items[0]}.sum({x} => {step[0]})", f"total({items[1]}, lambda {x}: {step[1]})"
        return f"{items[0]}.len", f"len({items[1]})"

    def about_objects(self, depth):
        """A number that a text, a list or a record tells, or another function that gets some"""
        r, k = self.r, self.r.random()
        if k < .3 and self.others and self.loops < 2 and len(self.others) > r.random() * 3:
            f = self.others.pop(r.randrange(len(self.others)))
            given = [self.value(t, 0) for _, t in f.parameters]
            return tuple(f"{f.name}({', '.join(v[i] for v in given)})" for i in (0, 1))
        if k < .4 and self.names("Row"): return (r.choice(self.names("Row")) + ".size",) * 2
        if k < .65:
            row = self.value("Row", depth - 1)
            return tuple(f"measure({v})" for v in row)
        if k < .8:
            text = self.value("Text", depth - 1)
            return tuple(f"weight({v})" for v in text)
        if k < .9:
            items = self.value("Texts", depth - 1)
            return f"{items[0]}.len", f"len({items[1]})"
        items, x, inner = self.texts_with_item(depth)
        test = inner("Bool")
        return f"{items[0]}.count({x} => {test[0]})", f"sum(1 for {x} in {items[1]} if {test[1]})"

    def bool(self, depth):
        r, k = self.r, self.r.random()
        if self.shares == OBJECTS and depth > 0 and r.random() < .3:
            text = self.value("Text", depth - 1)
            if k < .4:
                other = self.value("Text", 0)
                return f"({text[0]} == {other[0]})", f"({text[1]} == {other[1]})"
            if k < .7:
                items = self.value("Texts", depth - 1)
                return f"holds({items[0]}, {text[0]})", f"holds({items[1]}, {text[1]})"
            return f"({text[0]}.len > {(n := r.choice([0, 5, 24, 25]))})", f"(len({text[1]}) > {n})"
        numbers = self.names("Int")
        if depth <= 0 or k < .4:
            a, op, b = r.choice(numbers), r.choice(["==", "==", "!=", "<", "<=", ">", ">="]), r.choice(numbers) if r.random() < .25 else self.constant()
            if a == b: b = self.constant()
            return f"({a} {op} {b})", f"({a} {op} {b})"
        if k < .62:
            a, b, both = self.value("Bool", depth - 1), self.value("Bool", depth - 1), r.random() < .5
            return f"({a[0]} {'&&' if both else '||'} {b[0]})", f"({a[1]} {'and' if both else 'or'} {b[1]})"
        if k < .7:
            a = self.value("Bool", depth - 1)
            return f"!({a[0]})", f"(not {a[1]})"
        if k < .78 and self.names("Kind"):
            a, op, kind = r.choice(self.names("Kind")), r.choice(["==", "!="]), r.choice(KINDS)
            return f"({a} {op} Kind.{kind})", f"({a} {op} '{kind}')"
        if k < .84 and self.names("Option"):
            a, x, other = r.choice(self.names("Option")), self.new("x"), r.random() < .5
            test = self.with_item(x, "Bool", depth - 1)
            return f"(match {a} {{ Some({x}) {{ {test[0]} }} None {{ {shown(other)} }} }})", f"({other} if {a} is None else (lambda {x}: {test[1]})({a}))"
        if k < .9 and self.names("Text"):
            a, b = r.choice(self.names("Text")), r.choice(TEXTS)
            return f'({a} == "{b}")', f'({a} == "{b}")'
        if k < .94:
            a, b, op = self.value("Float", depth - 1), self.value("Float", 0), r.choice(["<", ">", "<=", "=="])
            return f"({a[0]} {op} {b[0]})", f"({a[1]} {op} {b[1]})"
        items, x = self.items(depth)
        test, all_ = self.with_item(x, "Bool", depth - 1), r.random() < .5
        return f"{items[0]}.{'all' if all_ else 'any'}({x} => {test[0]})", f"{'all' if all_ else 'any'}({test[1]} for {x} in {items[1]})"

    def kind(self, _depth):
        kind = self.r.choice(KINDS)
        return f"Kind.{kind}", f"'{kind}'"

    def option(self, depth):
        k = self.r.random()
        if k < .3: return "None<Int>()", "None"
        if k < .7 or depth <= 0:
            a = self.value("Int", depth - 1)
            return f"Some({a[0]})", a[1]
        items, x = self.items(depth)
        test = self.with_item(x, "Bool", depth - 1)
        return f"{items[0]}.find({x} => {test[0]})", f"next(({x} for {x} in {items[1]} if {test[1]}), None)"

    def float(self, depth):
        if depth <= 0 or self.r.random() < .5: return (self.r.choice(["0.0", "0.5", "1.0", "1.75", "(-2.25)"]),) * 2
        a, sign, b = self.value("Float", depth - 1), self.r.choice("+-"), self.value("Float", depth - 1)
        return f"({a[0]} {sign} {b[0]})", f"({a[1]} {sign} {b[1]})"

    def text(self, depth):
        r, k = self.r, self.r.random()
        if self.shares == NUMBERS or k < .15: return (f'"{r.choice(TEXTS)}"',) * 2
        if k < .35 and self.names("Row"): return (r.choice(self.names("Row")) + ".name",) * 2
        if depth <= 0 or k < .55:
            n = self.value("Int", 0)
            return tuple(f"made({v})" for v in n)
        if k < .75:
            items, n = self.value("Texts", depth - 1), self.value("Int", 0)
            return f"picked({items[0]}, {n[0]})", f"picked({items[1]}, {n[1]})"
        if k < .87:
            text, end = self.value("Text", depth - 1), r.choice(["!", " and more"])
            return f'({text[0]} + "{end}")', f'({text[1]} + "{end}")'
        note, other = self.value("Note", depth - 1), self.value("Text", 0)
        return f"{note[0]}.getOr({other[0]})", f"either({note[1]}, lambda: {other[1]})"

    def texts(self, depth):
        r, k = self.r, self.r.random()
        if k < .4 and self.names("Row"): return (r.choice(self.names("Row")) + ".items",) * 2
        if depth <= 0 or k < .7:
            values = [self.value("Text", depth - 1) for _ in range(r.randint(1, 3))]
            return tuple("[" + ", ".join(v[i] for v in values) + "]" for i in (0, 1))
        items, x, inner = self.texts_with_item(depth)
        if k < .85:
            test = inner("Bool")
            return f"{items[0]}.filter({x} => {test[0]})", f"[{x} for {x} in {items[1]} if {test[1]}]"
        text = inner("Text")
        return f"{items[0]}.map({x} => {text[0]})", f"[{text[1]} for {x} in {items[1]}]"

    def row(self, depth):
        r, k = self.r, self.r.random()
        name = self.value("Text", depth - 1)
        if k < .3 and self.names("Row"):
            row = r.choice(self.names("Row"))
            return f"renamed({row}, {name[0]})", f"renamed({row}, {name[1]})"
        items = self.value("Texts", depth - 1)
        if k < .5 and self.names("Row"):
            row = r.choice(self.names("Row"))
            return f"joined({row}, {items[0]})", f"joined({row}, {items[1]})"
        size = self.value("Int", 0)
        return f"Row {{ name: {name[0]}, items: {items[0]}, size: {size[0]} }}", f"Row({name[1]}, {items[1]}, {size[1]})"

    def note(self, depth):
        k = self.r.random()
        if k < .2: return "None<Text>()", "None"
        if k < .6 or depth <= 0:
            a = self.value("Text", depth - 1)
            return f"Some({a[0]})", a[1]
        items, x, inner = self.texts_with_item(depth)
        test = inner("Bool")
        return f"{items[0]}.find({x} => {test[0]})", f"next(({x} for {x} in {items[1]} if {test[1]}), None)"

    def list(self, depth):
        items, x = self.items(max(depth, 1))
        if depth <= 0 or self.r.random() < .5: return items
        test = self.with_item(x, "Bool", depth - 1)
        return f"{items[0]}.filter({x} => {test[0]})", f"[{x} for {x} in {items[1]} if {test[1]}]"

    def declare(self, t, writable):
        value, name = self.value(t, 1 if writable else 2), self.new("v")
        self.line(f"{'var' if writable else 'let'} {name}: {TYPES[t]} = {value[0]}", f"{name} = {value[1]}")
        self.vars.append((name, t, writable))

    def show(self, name, t):
        if t == "List": self.line(f"print({name}.len)", f"say(len({name}))")
        elif t == "Option": self.line(f"print({name}.getOr(-77))", f"say(-77 if {name} is None else {name})")
        elif t == "Texts": self.line(f'print({name}.join("|"))', f'say("|".join({name}))')
        elif t == "Row": self.line(f"print({name}.name + intText(measure({name})))", f"say({name}.name + str(measure({name})))")
        elif t == "Note": self.line(f'print({name}.getOr("nothing"))', f'say("nothing" if {name} is None else {name})')
        else: self.line(f"print({name}{'.name' if t == 'Kind' else ''})", f"say({name})")

    def block(self, steps, names=(), kind="Int"):
        """The steps of a block. Returns whether nothing can stand behind it"""
        r, seen, k, left = self.r, len(self.vars), self.r.random(), False
        self.vars += [(name, kind, False) for name in names]
        self.depth += 1
        self.line("", "pass")
        for _ in range(r.randint(1, 3)): left = left or self.step(steps - 1)
        if not left and (k < .06 or self.loops and k < .24):
            left, value = True, self.value("Int", 1)
            if k < .06: self.line(f"return {value[0]}", f"return {value[1]}")
            else: self.line(word := r.choice(["break", "continue"]), word)
        self.depth -= 1
        del self.vars[seen:]
        return left

    def step(self, steps):
        """One step. Returns whether nothing can stand behind it"""
        r, k = self.r, self.r.random()
        writable = [(name, t) for name, t, w in self.vars if w]
        if self.shares == OBJECTS and r.random() < .3 and (self.names("Row", True) or self.names("Texts", True)): self.change_inside()
        elif steps <= 0 or k < .3:
            name, t = r.choice(writable)
            value = self.value(t, 0 if r.random() < .5 else 2)
            if value[0] == name: value = getattr(self, t.lower())(0)
            self.line(f"{name} = {value[0]}", f"{name} = {value[1]}")
        elif k < .45:
            name, value, sign = r.choice(self.names("Int", True)), self.value("Int", r.randint(0, 2)), r.choice("++-")
            self.line(f"{name} {sign}= {value[0]}", f"{name} = fit({name} {sign} {value[1]})")
        elif k < .5: self.show(*r.choice(self.vars)[:2])
        elif k < .53:
            # Nobody reads this value, so only what can end the program is left of it.
            name, value = self.new("_u"), self.value("Int", 2)
            self.line(f"let {name} = {value[0]}", f"{name} = {value[1]}")
        elif k < .58: self.declare(*r.choices(list(TYPES), self.shares), r.random() < .5)
        elif k < .62 and self.names("List", True):
            name, value = r.choice(self.names("List", True)), self.value("Int", 1)
            self.line(f"{name}.push({value[0]})", f"{name} = {name} + [{value[1]}]")
        elif k < .82: return self.ask(steps)
        elif k < .9: return self.pick(steps)
        elif self.loops < 2: self.loop(steps)
        return False

    def change_inside(self):
        r, k = self.r, self.r.random()
        rows, lists = self.names("Row", True), self.names("Texts", True)
        name = r.choice(rows + lists)
        place = f"{name}.items" if name in rows else name
        put = (lambda items: f"{name} = {name}._replace(items={items})") if name in rows else (lambda items: f"{name} = {items}")
        text = self.value("Text", 1)
        if k < .3: self.line(f"if {place}.len < 8 {{ {place}.push({text[0]}) }}", f"if len({place}) < 8: " + put(f"{place} + [{text[1]}]"))
        elif k < .6 or name in lists:
            i = r.randint(0, 2)
            self.line(f"if {place}.len > {i} {{ {place}[{i}] = {text[0]} }}", f"if len({place}) > {i}: " + put(f"{place}[:{i}] + [{text[1]}] + {place}[{i + 1}:]"))
        elif k < .8: self.line(f"{name}.name = {text[0]}", f"{name} = {name}._replace(name={text[1]})")
        elif k < .9:
            items = self.value("Texts", 1)
            self.line(f"{name}.items = {items[0]}", f"{name} = {name}._replace(items={items[1]})")
        else:
            size = self.value("Int", 1)
            self.line(f"{name}.size = {size[0]}", f"{name} = {name}._replace(size={size[1]})")

    def ask(self, steps):
        """An if with up to two more questions behind it"""
        left = True
        for i in range(self.r.choice([1, 1, 1, 2, 3])):
            question = self.value("Bool", self.r.randint(0, 2))
            self.line(("} else " if i else "") + f"if {question[0]} {{", ("elif " if i else "if ") + question[1] + ":")
            left = self.block(steps) and left
        both = self.r.random() < .5
        if both:
            self.line("} else {", "else:")
            left = self.block(steps) and left
        self.line("}")
        return both and left

    def pick(self, steps):
        left = True
        t = self.r.choice(["Kind", "Option", "Int"] if self.shares == NUMBERS else ["Note", "Note", "Option", "Int"])
        name = self.r.choice(self.names(t) or self.names("Int"))
        if t in ("Option", "Note") and self.names(t):
            x = self.new("x")
            self.line(f"match {name} {{")
            self.line(f"Some({x}) {{", f"if {name} is not None:")
            self.py.append("    " * (self.depth + 1) + f"{x} = {name}")
            left = self.block(steps, [x], "Text" if t == "Note" else "Int")
            self.line("} None {", "else:")
        else:
            kinds = t == "Kind" and self.names(t)
            values = self.r.sample(KINDS if kinds else [0, 1, 2, 3, 5, 8], self.r.randint(1, 3))
            self.line(f"match {name} {{")
            for i, v in enumerate(values):
                self.line(("} " if i else "") + f"{v} {{", ("elif " if i else "if ") + f"{name} == {v!r}:")
                left = self.block(steps) and left
            self.line("} else {", "else:")
        left = self.block(steps) and left
        self.line("} }")
        return left

    def loop(self, steps):
        r, k = self.r, self.r.random()
        self.loops += 1
        name = self.new("i")
        places = self.names("Texts") + [f"{row}.items" for row in self.names("Row")]
        if places and r.random() < .6:
            items = r.choice(places)
            self.line(f"for {name} in {items} {{", f"for {name} in {items}:")
            self.block(steps, [name], "Text")
        elif k < .35:
            a, b = r.randint(-1, 2), r.randint(1, 6)
            start = f"({a})" if a < 0 else a
            self.line(f"for {name} in {start}..{b} {{", f"for {name} in range({a}, {b}):")
            self.block(steps, [name])
        elif k < .6 and self.names("List"):
            items = r.choice(self.names("List"))
            self.line(f"for {name} in {items} {{", f"for {name} in list({items}):")
            self.block(steps, [name])
        else:
            # A flag ends the loop, or a number that counts down.
            flag, left = self.new("f"), r.randint(1, 7)
            self.line(f"var {name} = {left}", f"{name} = {left}")
            question = self.value("Bool", 1)
            if r.random() < .5:
                self.line(f"var {flag} = true", f"{flag} = True")
                self.line(f"while {flag} {{", f"while {flag}:")
                self.depth += 1
                self.line(f"{name} -= 1", f"{name} -= 1")
                self.line(f"if {name} <= 0 || {question[0]} {{ {flag} = false }}", f"if {name} <= 0 or {question[1]}: {flag} = False")
            else:
                self.line(f"while {name} > 0 && {question[0]} {{", f"while {name} > 0 and {question[1]}:")
                self.depth += 1
                self.line(f"{name} -= 1", f"{name} -= 1")
            self.depth -= 1
            self.block(steps, [name])
        self.line("}")
        self.loops -= 1

    def argument(self, t, large):
        """A value and its code"""
        r = self.r
        if t == "Int":
            n = r.choice([2 ** 63 - 1, 2 ** 62, -2 ** 63 + 1, -2 ** 62]) if large and r.random() < .5 else r.choice(self.seen + [r.randint(-20, 100)])
            return n, str(n)
        if t == "Bool": return (n := r.random() < .5), str(n).lower()
        if t == "Kind": return (n := r.choice(KINDS)), f"Kind.{n}"
        if t == "Option": return (n := r.choice([None] + self.seen)), "None<Int>()" if n is None else f"Some({n})"
        if t == "Float": return (n := r.choice([0.0, 0.5, -2.25, 1.0])), str(n)
        if t == "Text": return (made(n := r.randint(0, 99)), f"made({n})") if self.shares == OBJECTS and r.random() < .7 else (n := r.choice(TEXTS), f'"{n}"')
        if t == "Texts":
            values = [self.argument("Text", large) for _ in range(r.randint(1, 4))]
            return [v for v, _ in values], "[" + ", ".join(c for _, c in values) + "]"
        if t == "Row":
            (name, a), (items, b), (size, c) = (self.argument(t, large) for t in ("Text", "Texts", "Int"))
            return Row(name, items, size), f"Row {{ name: {a}, items: {b}, size: {c} }}"
        if t == "Note": return (None, "None<Text>()") if r.random() < .3 else ((v := self.argument("Text", large))[0], f"Some({v[1]})")
        n = [r.choice(self.seen + [r.randint(-9, 99)]) for _ in range(r.randint(0, 6))]
        return n, f"[{', '.join(map(str, n))}]" if n else "emptyList<Int>()"


def program(r):
    """The code of a program, the lines that it must print, and whether a sum gets too large"""
    functions, shares = [], r.choice([NUMBERS, OBJECTS])
    for i in range(r.randint(1, 3)): functions.append(Function(r, f"f{i}", functions[:], shares))
    calls = [(f, large) for large in (False, True) for f in functions for _ in range(2 if large else 9)]
    code, body, out = "enum Kind { " + " ".join(KINDS) + " }\n" + (HELPERS if shares == OBJECTS else ""), [], []
    space = MODEL | {"total": total, "say": lambda v: out.append(shown(v))}
    for f in functions:
        head = ", ".join(f"{p}: {TYPES[t]}" for p, t in f.parameters)
        code += f"fn {f.name}({head}) -> Int uses console {{\n" + "\n".join(f.duo) + "\n}\n"
        exec(f"def {f.name}({', '.join(p for p, _ in f.parameters)}):\n" + "\n".join(f.py), space)
    fails = False
    for f, large in calls:
        given = [f.argument(t, large) for _, t in f.parameters]
        body.append(f"    print({f.name}({', '.join(c for _, c in given)}))")
        if fails: continue
        try: space["say"](space[f.name](*(v for v, _ in given)))
        except TooLarge: fails = True
    code += "fn main() uses console {\n    let before = memoryLive()\n" + "\n".join(body) + "\n    print(memoryLive() - before)\n}\n"
    return quiet(code), out + ([] if fails else ["0"]), fails


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end, count, wrong, large = random.Random(a.seed), time.monotonic() + a.seconds, 0, 0, 0
    # A program that never ends must not fill the memory with its lines.
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 ** 26, 2 ** 26))
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic() < end and wrong < 5:
            seed = rng.randrange(2 ** 60)
            code, want, fails = program(random.Random(seed))
            file = pathlib.Path(folder) / "p.duo"
            file.write_text(code)
            with open(pathlib.Path(folder) / "out", "w+b") as printed:
                try: status, errors = (got := subprocess.run([compiler, "run", str(file)], stdout=printed, stderr=subprocess.PIPE, timeout=20)).returncode, got.stderr.decode(errors="replace")
                except subprocess.TimeoutExpired: status, errors = "no end", ""
                printed.seek(0)
                lines = printed.read().decode(errors="replace").split("\n")[:-1]
            count += 1
            large += fails
            if lines == want and status == fails and fails == (": integer overflow" in errors): continue
            wrong += 1
            keep = pathlib.Path(tempfile.gettempdir()) / f"flow-{seed}.duo"
            keep.write_text(code)
            at = next((i for i, (x, y) in enumerate(zip(want, lines)) if x != y), min(len(want), len(lines)))
            print("WRONG", keep, "status", status, errors[:300], "line", at + 1, "expected", want[at:at + 1], "got", lines[at:at + 1])
    print(f"flow seed {a.seed}: {count} programs, {large} with a sum that gets too large, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
