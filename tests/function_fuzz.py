#!/usr/bin/env python3
"""Random programs whose functions take functions. What stands behind => reads and changes the
variables around it, fails, ends early, calls the functions that its own function got, and stands
in another =>. Functions hand their parameter on, call themselves with it, or call it in a loop.
Others are kept: in variables, records, lists, Options and results, with the values that the
variables around them have at that moment.
Python runs the same program with real functions. Every program also checks that its memory is
free again.

    python3 tests/function_fuzz.py --seed 1 --seconds 60
"""
import argparse, functools, os, pathlib, random, re, subprocess, tempfile, time
from unused import agrees, quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
TYPES = {"Int": "textOfInt", "Text": "textOfText", "List<Text>": "textOfList", "Row": "textOfRow", "Point": "textOfPoint", "List<Point>": "textOfPoints", "Token": "textOfToken", "List<Token>": "textOfTokens", "Map<Text, Int>": "textOfMap"}
HEAD = """record Row { items: List<Text>, size: Int }
record Point { x: Int, y: Int }
enum Token { Mark Number(n: Int) Pair(n: Int, odd: Bool) }
fn keep<T>(x: T) -> Result<T> { return Ok(x) }
fn refuse<T>(x: T, reason: Text) -> Result<T> { return Err(reason) }
fn same<T>(v: T) -> T { return v }
fn textOfInt(v: Int) -> Text { return intText(v) }
fn textOfText(v: Text) -> Text { return v }
fn textOfList(v: List<Text>) -> Text { return "[" + v.join(",") + "]" }
fn textOfRow(v: Row) -> Text { return textOfList(v.items) + ":" + intText(v.size) }
fn textOfPoint(v: Point) -> Text { return intText(v.x) + "/" + intText(v.y) }
fn textOfPoints(v: List<Point>) -> Text { return "[" + v.map(textOfPoint).join(",") + "]" }
fn textOfToken(v: Token) -> Text { return match v { Mark { "-" } Number(n) { intText(n) } Pair(n, odd) { intText(n) + if odd { "!" } else { "?" } } } }
fn textOfTokens(v: List<Token>) -> Text { return "[" + v.map(textOfToken).join(",") + "]" }
fn textOfMap(v: Map<Text, Int>) -> Text { return v.keys().map(key => key + "=" + intText(v[key])).join(",") }
fn run<T>(body: fn() -> T) -> T { return body() }
fn each<T>(items: List<T>, body: fn(T)) { for item in items { body(item) } }
fn fold<T, A>(items: List<T>, start: A, step: fn(A, T) -> A) -> A {
    var all = start
    for item in items { all = step(all, item) }
    return all
}
fn change<T, U>(value: T, first: fn(T) -> U, second: fn(U) -> T) -> T { return second(first(value)) }
fn backwards<T, U>(last: fn(T) -> U, first: fn() -> T) -> U { return last(first()) }
fn retry<T>(times: Int, body: fn(Int) -> Result<T>) -> Result<T> {
    var last = "never"
    for i in 0..times {
        match body(i) {
            Ok(value) { return Ok(value) }
            Err(reason) { last = reason }
        }
    }
    return Err("failed: " + last)
}
fn sortWith<T>(items: List<T>, before: fn(T, T) -> Bool) -> List<T> {
    var all = items
    for i in 1..all.len {
        var j = i
        while j > 0 && before(all[j], all[j - 1]) {
            let other = all[j]
            all[j] = all[j - 1]
            all[j - 1] = other
            j -= 1
        }
    }
    return all
}
"""
# The same helpers, written with a => of their own that hands their parameters on.
INSIDE = [
    ("fn run<T>(body: fn() -> T) -> T { return body() }", "fn once<T>(body: fn() -> T) -> T { return body() }\nfn run<T>(body: fn() -> T) -> T { return once(() => body()) }"),
    ("    for item in items { all = step(all, item) }\n", "    each(items, item => { all = step(all, item) })\n"),
    ("{ return second(first(value)) }", "{ return run(() => value.first().second()) }"),
    ("{ return last(first()) }", "{ return change(first(), value => value, value => value).through(value => last(value)) }\nfn through<T, U>(value: T, body: fn(T) -> U) -> U { return body(value) }"),
    ("fn retry<T>(times: Int, body: fn(Int) -> Result<T>) -> Result<T> {\n", "fn retry<T>(times: Int, body: fn(Int) -> Result<T>) -> Result<T> { return tries(times, i => body(i)) }\nfn tries<T>(times: Int, body: fn(Int) -> Result<T>) -> Result<T> {\n"),
]


class Fail(Exception): pass


class Leave(Exception): pass


class Break(Exception): pass


class Continue(Exception): pass


class TooLong(Exception): pass


def shown(t, v):
    if t == "Int": return str(v)
    if t == "Text": return v
    if t == "List<Text>": return "[" + ",".join(v) + "]"
    if t == "Point": return f"{v[0]}/{v[1]}"
    if t == "List<Point>": return "[" + ",".join(shown("Point", p) for p in v) + "]"
    if t == "Token": return "-" if v[0] is None else f"{v[0]}{ {None: '', True: '!', False: '?'}[v[1]] }"
    if t == "List<Token>": return "[" + ",".join(shown("Token", x) for x in v) + "]"
    if t == "Map<Text, Int>": return ",".join(f"{key}={n}" for key, n in v)
    return shown("List<Text>", v[0]) + ":" + str(v[1])


def written(f):
    """The type of a function: its parameters, its result or None, and whether it can fail."""
    parts, result, fails = f
    if result is None: return f"fn({', '.join(parts)})"
    return f"fn({', '.join(parts)}) -> " + (f"Result<{result}>" if fails else result)


class Program:
    """Every part has its code and a function that does the same. The variables stand in a dict,
    each in a list of its own, so that a function in Python shares them with the one around it.
    What can fail raises Fail."""

    def __init__(self, rng):
        self.r, self.n, self.takers, self.plain, self.out, self.steps = rng, 0, [], [], [], 0
        # What a program declares for each type of function that it keeps, and whether it also keeps
        # its parameters. Then nothing behind => may change a variable around it.
        self.keepers, self.keeps = {}, rng.random() < .5

    def fresh(self, prefix):
        self.n += 1
        return f"{prefix}{self.n}"

    def step(self):
        self.steps += 1
        if self.steps > 4000: raise TooLong

    def short(self, v):
        if len(v) > 3000: raise TooLong
        return v

    def small(self, v):
        if abs(v) > 2 ** 60: raise TooLong
        return v

    # Expressions

    def calls(self, t, fails, scope, depth):
        """A call of a function that the program declares or has as a parameter, or None."""
        r = self.r
        own = [(name, kind) for name, (kind, _) in scope.items() if isinstance(kind, tuple) and kind[1:] == (t, fails)]
        if own and r.random() < .6:
            name, kind = r.choice(own)
            found = [self.value(part, scope, depth - 1) for part in kind[0]]
            codes = [code for code, _ in found]

            # The first value can stand in front, as with every function. The function is read where it stands.
            front = bool(codes) and r.random() < .3

            def given(env):
                first = [found[0][1](env)] if front else []
                f = env[name][0]
                values = first + [run(env) for _, run in found[len(first):]]
                self.step()
                return f(*values)
            if front: return f"same({codes[0]}).{name}({', '.join(codes[1:])})", given
            return f"{name}({', '.join(codes)})", given
        found = [f for f in self.takers if (f["result"], f["fails"]) == (t, fails)]
        if not found or not depth: return None
        f = r.choice(found)
        return self.callOf(f, scope, depth)

    def callOf(self, f, scope, depth):
        parts = [self.functionFor(kind, scope, depth - 1) if isinstance(kind, tuple) else self.value(self.r.choice(list(TYPES)) if kind == "G" else kind, scope, depth - 1) for _, kind in f["parameters"]]
        self.changeLater([kind for _, kind in f["parameters"]], parts, scope, depth)

        def taker(env):
            values = [run(env) for _, run in parts]
            return self.call(f, values)
        return f"{f['name']}({', '.join(code for code, _ in parts)})", taker

    def changeLater(self, kinds, parts, scope, depth):
        """Sometimes one argument is a variable with a function, and a later argument gives it another one."""
        r = self.r
        ways = [(i, j, n) for i, one in enumerate(kinds) for j in range(i + 1, len(kinds)) if not isinstance(kinds[j], tuple) and kinds[j] != "G"
                for n, (k, writable) in scope.items() if writable and k == one and isinstance(k, tuple)]
        if not ways or depth <= 0 or r.random() < .5: return
        i, j, name = r.choice(ways)
        (code, run), (new, make), (other, _) = parts[j], self.kept(kinds[i], scope, depth - 1), self.value(kinds[j], scope, 0)
        parts[i] = name, lambda env: env[name][0]

        def change(env):
            env[name][0] = make(env)
            return run(env)
        parts[j] = f"if true {{\n    {name} = {new}\n    same({code})\n}} else {{ {other} }}", change

    def call(self, f, values):
        self.step()
        env = {name: [v] for (name, _), v in zip(f["parameters"], values)}
        try: f["body"](env)
        except Leave as leave: return leave.args[0]
        if f["result"] is not None: raise AssertionError("no return")

    def value(self, t, scope, depth=2):
        r = self.r
        names = [name for name, (kind, _) in scope.items() if kind == t]
        if names and r.random() < .45:
            name = r.choice(names)
            return name, lambda env: env[name][0]
        if depth > 0 and r.random() < .35:
            found = self.calls(t, False, scope, depth)
            if found: return found
        if depth > 0 and r.random() < .3: return self.helper(t, scope, depth)
        if t == "Point":
            (a, x), (b, y) = self.value("Int", scope, depth - 1), self.value("Int", scope, depth - 1)
            return f"Point {{ x: {a}, y: {b} }}", lambda env: (x(env), y(env))
        if t == "Token":
            if r.random() < .3: return "Token.Mark", lambda env: (None, None)
            code, run = self.value("Int", scope, depth - 1)
            odd = r.choice([None, True, False])
            return f"Token.Number({code})" if odd is None else f"Token.Pair({code}, {str(odd).lower()})", lambda env: (run(env), odd)
        if t in ("List<Point>", "List<Token>"):
            item = t[5:-1]
            if depth > 0 and r.random() < .5:
                (a, x), (b, y) = self.value(t, scope, depth - 1), self.value(item, scope, depth - 1)
                return f"{a}.push({b})", lambda env: self.short(x(env) + (y(env),))
            parts = [self.value(item, scope, depth - 1) for _ in range(r.randint(1, 3))]
            return "same([" + ", ".join(code for code, _ in parts) + "])", lambda env: tuple(run(env) for _, run in parts)
        if t == "Map<Text, Int>":
            if depth > 0 and r.random() < .6:
                (a, x), (b, y), (c, z) = self.value(t, scope, depth - 1), self.value("Text", scope, 0), self.value("Int", scope, depth - 1)

                def put(env):
                    before, key, n = x(env), y(env), z(env)
                    return self.short(tuple({**dict(before), key: n}.items()))
                return f"{a}.put({b}, {c})", put
            return "emptyMap<Text, Int>()", lambda env: ()
        if t == "Int":
            k = r.random()
            if depth > 0 and k < .1:
                code, run = self.value("Point", scope, depth - 1)
                if code.startswith("Point"): code = f"same({code})"
                side = r.choice([0, 1])
                return f"{code}.{'xy'[side]}", lambda env: run(env)[side]
            if depth > 0 and k < .2:
                (a, x), (b, y) = self.value("Map<Text, Int>", scope, depth - 1), self.value("Text", scope, 0)
                return f"{a}.getOr({b}, 9)", lambda env: dict(x(env)).get(y(env), 9)
            if depth > 0 and k < .3:
                code, run = self.value("List<Text>", scope, depth - 1)
                return f"{code}.len", lambda env: len(run(env))
            if depth > 0 and k < .55:
                (a, x), (b, y), op = self.value("Int", scope, depth - 1), self.value("Int", scope, depth - 1), r.choice("+-")

                def sum_of(env):
                    left, right = x(env), y(env)
                    return self.small(left + right if op == "+" else left - right)
                return f"({a} {op} {b})", sum_of
            n = r.choice([0, 1, 2, 3, 7])
            return str(n), lambda env: n
        if t == "Text":
            k = r.random()
            if depth > 0 and k < .3:
                (a, x), (b, y) = self.value("Text", scope, depth - 1), self.value("Text", scope, depth - 1)
                return f"({a} + {b})", lambda env: self.short(x(env) + y(env))
            if depth > 0 and k < .45:
                code, run = self.value("Int", scope, depth - 1)
                return f"intText({code})", lambda env: str(run(env))
            word = r.choice(["", "a", "5", "12", "word", "a text that is longer than sixteen bytes"])
            return f'"{word}"', lambda env: word
        if t == "List<Text>":
            k = r.random()
            if depth > 0 and k < .3:
                (a, x), (b, y) = self.value(t, scope, depth - 1), self.value("Text", scope, depth - 1)
                return f"{a}.push({b})", lambda env: self.short(x(env) + (y(env),))
            if depth > 0 and k < .4:
                code, run = self.value("Row", scope, depth - 1)
                return f"{code}.items", lambda env: run(env)[0]
            parts = [self.value("Text", scope, depth - 1) for _ in range(r.randint(1, 3))]
            return "same([" + ", ".join(code for code, _ in parts) + "])", lambda env: tuple(run(env) for _, run in parts)
        (a, x), (b, y) = self.value("List<Text>", scope, depth - 1), self.value("Int", scope, depth - 1)
        return f"Row {{ items: {a}, size: {b} }}", lambda env: (x(env), y(env))

    def helper(self, t, scope, depth):
        """One of the functions with type parameters from the start of the program, or an operation of the language."""
        r, k = self.r, self.r.random()
        if k < .15 and depth > 1:
            # The type of the body is open while the compiler looks at the functions in it.
            code, run = self.helper(t, scope, depth - 1)
            return f"run(() => {code})", run
        if k < .4:
            code, make = self.functionFor(((), t, False), scope, depth - 1)
            return f"run({code})", lambda env: make(env)()
        if k < .65:
            (a, x), (b, y) = self.value("List<Text>", scope, depth - 1), self.value(t, scope, depth - 1)
            code, make = self.functionFor(((t, "Text"), t, False), scope, depth - 1)

            def fold(env):
                items, all_ = x(env), y(env)
                step = make(env)
                for item in items: all_ = step(all_, item)
                return all_
            return f"fold({a}, {b}, {code})", fold
        if k < .73:
            # Only the second function tells the types of the first one.
            middle = "Int" if t == "Text" and r.random() < .5 else r.choice(list(TYPES))
            two, g = self.functionFor(((middle,), t, False), scope, depth - 1)
            one, f = self.functionFor(((), middle, False), scope, depth - 1)
            return f"backwards({two}, {one})", lambda env: g(env)(f(env)())
        if k < .82:
            middle = r.choice(list(TYPES))
            a, x = self.value(t, scope, depth - 1)
            (one, f), (two, g) = self.functionFor(((t,), middle, False), scope, depth - 1), self.functionFor(((middle,), t, False), scope, depth - 1)

            def change(env):
                v = x(env)
                return g(env)(f(env)(v))
            # The first function has to tell the type in the middle.
            return f"change<{t}, {middle}>({a}, {one}, {two})", change
        a, x = self.value("List<Text>", scope, depth - 1)
        if t == "List<Text>" and r.random() < .5:
            code, make = self.lambdaFor((("Text", "Text"), "Bool", False), scope, depth - 1)

            def sort(env):
                all_, before = list(x(env)), make(env)
                for i in range(1, len(all_)):
                    j = i
                    while j > 0 and before(all_[j], all_[j - 1]):
                        self.step()
                        all_[j], all_[j - 1] = all_[j - 1], all_[j]
                        j -= 1
                return tuple(all_)
            return f"sortWith({a}, {code})", sort
        if t == "List<Text>":
            code, make = self.functionFor((("Text",), "Text", False), scope, depth - 1, True)

            def each(env):
                items, f = x(env), make(env)
                return tuple([f(item) for item in items])
            return f"{a}.map({code})", each
        return self.value(t, scope, depth - 1)

    def functionFor(self, kind, scope, depth, operation=False):
        """An argument for a parameter with this type, and what makes the function in Python."""
        r = self.r
        if r.random() < .15: return self.kept(kind, scope, depth)
        # The only operation of the language with a name of its own that suits a type here
        if kind == (("Int",), "Text", False) and r.random() < .5: return "intText", lambda env: str
        own = [name for name, (k, _) in scope.items() if k == kind]
        if own and r.random() < .5:
            name = r.choice(own)
            return name, lambda env: env[name][0]
        plain = [f for f in self.plain if f["kind"] == kind]
        if plain and r.random() < .5:
            f = r.choice(plain)
            return f["name"], lambda env: lambda *values: self.call(f, values)
        return self.lambdaFor(kind, scope, depth, operation)

    def kept(self, kind, scope, depth):
        """An expression that gives a function as a value."""
        r = self.r
        if kind not in self.keepers: self.keepers[kind] = self.fresh("K")
        name = self.keepers[kind]

        def one():
            names = [n for n, (k, _) in scope.items() if k == kind and (self.keeps or n[0] == "s")]
            if names and r.random() < .4:
                own = r.choice(names)
                return own, lambda env: env[own][0]
            plain = [f for f in self.plain if f["kind"] == kind]
            if plain and r.random() < .5:
                f = r.choice(plain)
                return f["name"], lambda env: lambda *values: self.call(f, values)
            if depth > 0 and r.random() < .3: return self.kept(kind, scope, depth - 1)
            still = {n: (k, False) for n, (k, _) in scope.items() if self.keeps or not isinstance(k, tuple) or n[0] == "s"}
            code, make = self.lambdaFor(kind, still, depth - 1)
            return code, lambda env: make({n: [v[0]] for n, v in env.items()})
        (a, x), form = one(), r.randrange(6)
        if form == 0: return f"hand{name}({a})", x
        if form == 1: return f"{name} {{ f: {a}, n: 1 }}.f", x
        if form == 2: return f"later{name}({a})", x
        (b, y), first = one(), r.random() < .5

        def either(env):
            one, two = x(env), y(env)
            return one if first else two
        if form == 3: return f"pick{name}([{a}, {b}], {0 if first else 1})", either
        if form == 4: return f"maybe{name}({f'Some({a})' if first else 'None()'}, {b})", lambda env: (x if first else y)(env)
        return f"change{name}({a}, {b}, {str(first).lower()})", either

    def declared(self):
        """The records and functions for the functions that are kept."""
        code = ""
        for kind, name in self.keepers.items():
            t, values = written(kind), ", ".join("abc"[:len(kind[0])])
            code += f"""record {name} {{ f: {t}, n: Int }}
fn hand{name}(f: {t}) -> {t} {{ return f }}
fn later{name}(f: {t}) -> {t} {{ return {values if len(kind[0]) == 1 else f"({values})"} => f({values}) }}
fn pick{name}(all: List<{t}>, i: Int) -> {t} {{ return all[i] }}
fn maybe{name}(f: Option<{t}>, other: {t}) -> {t} {{ return match f {{ Some(own) {{ own }} None {{ other }} }} }}
fn change{name}(one: {t}, two: {t}, first: Bool) -> {t} {{
    var kept = {name} {{ f: two, n: 0 }}
    if first {{ kept.f = one }}
    var all = [kept]
    all.push(kept)
    return all[1].f
}}
"""
        return code

    def lambdaFor(self, kind, scope, depth, operation=False):
        r = self.r
        if self.keeps: scope = {n: (t, False) for n, (t, _) in scope.items()}
        parts, result, fails = kind
        names = [self.fresh("x") for _ in parts]
        inner = {**scope, **{name: (t, False) for name, t in zip(names, parts)}}
        head = names[0] if len(names) == 1 else f"({', '.join(names)})"
        body, lines = None, []
        if depth <= 0 or r.random() < .35:
            if fails: code, _, last = self.attempt(inner, result, depth)
            elif result is None: code, last = self.line(inner, depth)
            elif result == "Bool": code, last = self.condition(inner, depth)
            else: code, last = self.value(result, inner, depth)
        else:
            # The operations of the language pass a ? on to the function around them.
            lines, body, _ = self.block(r.randint(1, 3), inner, depth - 1, None, False, fails and not operation)
            inner = self.scope_after
            if fails: code, last = self.lastPart(result, inner, depth)
            elif result is None: code, last = self.line(inner, depth - 1)
            elif result == "Bool": code, last = self.condition(inner, depth - 1)
            else: code, last = self.value(result, inner, depth - 1)
            if code[0] == "(": code = f"same({code})"  # at the start of a line it would call the value of the line before
            lines = "\n".join(lines + ["    " + code])
            code = "{\n" + lines + "\n}"

        def make(env):
            def f(*values):
                self.step()
                own = {**env, **{name: [v] for name, v in zip(names, values)}}
                if body: body(own)
                return last(own)
            return f
        return f"{head} => {code}", make

    def lastPart(self, t, scope, depth):
        """The last line of a function that can fail."""
        r, k = self.r, self.r.random()
        if k < .4:
            code, _, run = self.attempt(scope, t, depth - 1)
            return code, run
        if k < .7:
            code, run = self.value(t, scope, depth - 1)
            return f"Ok({code})", run
        (test, asked), (b, y) = self.condition(scope, depth - 1), self.value("Text", scope, depth - 1)
        if r.random() < .5:
            # The first part says nothing yet about the type of the value.
            code, run = self.lastPart(t, scope, depth - 1)

            def refused(env):
                if asked(env): raise Fail(y(env))
                return run(env)
            return f"if {test} {{ Err({b}) }} else {{ {code} }}", refused
        a, x = self.value(t, scope, depth - 1)

        def either(env):
            if asked(env): return x(env)
            raise Fail(y(env))
        return f"if {test} {{ Ok({a}) }} else {{ Err({b}) }}", either

    def line(self, scope, depth):
        """One statement without a result."""
        r = self.r
        found = self.calls(None, False, scope, depth) if r.random() < .6 else None
        if found: return found
        if depth > 0 and r.random() < .4:
            a, x = self.value("List<Text>", scope, depth - 1)
            code, make = self.functionFor((("Text",), None, False), scope, depth - 1)

            def each(env):
                items, body = x(env), make(env)
                for item in items: body(item)
            return f"each({a}, {code})", each
        changed = self.update(scope, depth) if r.random() < .6 else None
        if changed and not re.search(r"\.push\(", changed[0].split("\n")[0]): return changed
        t = r.choice(list(TYPES))
        code, run = self.value(t, scope, depth)
        return f"print({TYPES[t]}({code}))", lambda env: self.out.append(shown(t, run(env)))

    def update(self, scope, depth):
        """A new value for a variable, or None. The value is known before the variable changes."""
        r = self.r
        names = [(name, t) for name, (t, writable) in scope.items() if writable]
        if not names: return None
        name, t = r.choice(names)
        if isinstance(t, tuple):
            code, make = self.kept(t, scope, depth)

            def another(env): env[name][0] = make(env)
            return f"{name} = {code}", another
        if t == "List<Text>" and r.random() < .6:
            code, run = self.value("Text", scope, depth)

            def push(env):
                v = run(env)
                env[name][0] = self.short(env[name][0] + (v,))
            return f"{name}.push({code})", push
        if t == "Point" and r.random() < .7:
            code, run = self.value("Int", scope, depth)
            side = r.choice([0, 1])

            def move(env):
                v, point = run(env), list(env[name][0])
                point[side] = v
                env[name][0] = tuple(point)
            return f"{name}.{'xy'[side]} = {code}", move
        if t in ("List<Point>", "List<Token>") and r.random() < .7:
            code, run = self.value(t[5:-1], scope, depth)
            if r.random() < .5:
                def place(env):
                    v = run(env)
                    if env[name][0]: env[name][0] = (v,) + env[name][0][1:]
                return f"if {name}.len > 0 {{ {name}[0] = {code} }}", lambda env: env[name][0] and place(env)

            def add_point(env):
                v = run(env)
                env[name][0] = self.short(env[name][0] + (v,))
            return f"{name}.push({code})", add_point
        if t == "Map<Text, Int>" and r.random() < .7:
            (a, x), (b, y) = self.value("Text", scope, 1), self.value("Int", scope, depth)

            def enter(env):
                key, n = x(env), y(env)
                env[name][0] = self.short(tuple({**dict(env[name][0]), key: n}.items()))
            return f"{name}[{a}] = {b}", enter
        if t == "Row" and r.random() < .7:
            code, run = self.value("Int", scope, depth)

            def grow(env):
                v = run(env)
                env[name][0] = (env[name][0][0], self.small(env[name][0][1] + v))
            return f"{name}.size += {code}", grow
        if t in ("Int", "Text") and r.random() < .6:
            code, run = self.value(t, scope, depth)

            def add(env):
                v = run(env)
                env[name][0] = self.small(env[name][0] + v) if t == "Int" else self.short(env[name][0] + v)
            return f"{name} += {code}", add
        code, run = self.value(t, scope, depth)

        def store(env): env[name][0] = run(env)
        return f"{name} = {code}", store

    def attempt(self, scope, t=None, depth=2):
        """An operation with a Result: its code, the type behind Ok, and what it does."""
        r = self.r
        t = t or r.choice(list(TYPES))
        if r.random() < .5:
            found = self.calls(t, True, scope, depth)
            if found: return found[0], t, found[1]
        if depth > 0 and r.random() < .3:
            times = r.randint(1, 3)
            code, make = self.functionFor((("Int",), t, True), scope, depth - 1)

            def retry(env):
                body, last = make(env), "never"
                for i in range(times):
                    try: return body(i)
                    except Fail as failure: last = failure.args[0]
                raise Fail("failed: " + last)
            return f"retry{r.choice(['', f'<{t}>'])}({times}, {code})", t, retry
        code, run = self.value(t, scope, depth - 1)
        if r.random() < .6: return f"keep({code})", t, run
        why, reason = self.value("Text", scope, depth - 1)

        def refused(env):
            run(env)
            raise Fail(reason(env))
        return f"refuse({code}, {why})", t, refused

    def condition(self, scope, depth=1):
        r = self.r
        if r.random() < .3:
            code, _, run = self.attempt(scope, None, depth)

            def went_well(env):
                try: run(env)
                except Fail: return False
                return True
            return f"{code}.isOk()", went_well
        if r.random() < .2:
            code, run = self.value("Token", scope, depth)
            return f"same({code}) == Token.Mark", lambda env: run(env)[0] is None
        if r.random() < .4:
            (a, x), (b, y) = self.value("Text", scope, depth), self.value("Text", scope, depth)

            def less(env):
                left = x(env)
                return left.encode() < y(env).encode()
            return f"{a} < {b}", less
        code, run = self.value("Int", scope, depth)
        n, op = r.choice([0, 1, 2]), r.choice(["<", "==", ">"])

        def compared(env):
            v = run(env)
            return {"<": v < n, "==": v == n, ">": v > n}[op]
        return f"{code} {op} {n}", compared

    # Statements: lines, what they do, and whether the end can be reached

    def block(self, count, scope, depth, result, loop, fails):
        scope, lines, runs, open_end = dict(scope), [], [], True
        for _ in range(count):
            more, run, open_end = self.statement(scope, depth, result, loop, fails)
            lines += more
            runs.append(run)
            if not open_end: break
        self.scope_after = scope

        def all_of(env):
            for run in runs:
                self.step()
                run(env)
        return ["    " + x for line in lines for x in line.split("\n")], all_of, open_end

    def let(self, scope, t, code, run):
        name, writable = self.fresh("v"), self.r.random() < .7
        scope[name] = (t, writable)
        annotation = f": {t}" if self.r.random() < .3 else ""

        def store(env): env[name] = [run(env)]
        return [f"{'var' if writable else 'let'} {name}{annotation} = {code}"], store, True

    def statement(self, scope, depth, result, loop, fails):
        """result: what the function gives, as a pair of a type and whether it can fail, or None behind =>."""
        r = self.r
        k = r.random()
        if k < .15 and fails:
            code, t, run = self.attempt(scope)
            if r.random() < .5: return [f"let _ = {code}?"], run, True
            return self.let(scope, t, code + "?", run)
        if k < .2:
            code, t, run = self.attempt(scope)

            def ignored(env):
                try: run(env)
                except Fail: pass
            return [f"let _ = {code}"], ignored, True
        if k < .26:
            kinds = [kind for kind in self.keepers] + [f["kind"] for f in self.plain]
            kind = r.choice(kinds) if kinds and r.random() < .7 else self.kind()
            code, make = self.kept(kind, scope, 1)
            name, writable = self.fresh("s"), r.random() < .5
            scope[name] = (kind, writable)

            def keep(env): env[name] = [make(env)]
            return [f"{'var' if writable else 'let'} {name}: {written(kind)} = {code}"], keep, True
        if k < .4:
            t = r.choice(list(TYPES))
            return self.let(scope, t, *self.value(t, scope))
        if k < .55:
            changed = self.update(scope, 2)
            if changed: return [changed[0]], changed[1], True
        if k < .7:
            code, run = self.line(scope, 2)
            return [code], run, True
        if k < .77 and depth > 0:
            code, t, run = self.attempt(scope)
            good, bad = self.fresh("g"), self.fresh("b")
            fine, do_fine, end1 = self.block(r.randint(1, 2), {**scope, good: (t, False)}, depth - 1, result, loop, fails)
            wrong, do_wrong, end2 = self.block(r.randint(1, 2), {**scope, bad: ("Text", False)}, depth - 1, result, loop, fails)

            def look(env):
                try: v = run(env)
                except Fail as failure: return do_wrong({**env, bad: [failure.args[0]]})
                do_fine({**env, good: [v]})
            return [f"match {code} {{", f"    Ok({good}) {{", *("    " + x for x in fine), "    }", f"    Err({bad}) {{", *("    " + x for x in wrong), "    }", "}"], look, end1 or end2
        if k < .85 and depth > 0:
            code, test = self.condition(scope)
            yes, do_yes, end1 = self.block(r.randint(1, 2), scope, depth - 1, result, loop, fails)
            no, do_no, end2 = self.block(r.randint(1, 2), scope, depth - 1, result, loop, fails)
            if r.random() < .5: return [f"if {code} {{"] + yes + ["}"], lambda env: test(env) and do_yes(dict(env)), True
            return [f"if {code} {{"] + yes + ["} else {"] + no + ["}"], lambda env: (do_yes if test(env) else do_no)(dict(env)), end1 or end2
        if k < .93 and depth > 0:
            name, times = self.fresh("i"), r.randint(1, 3)
            if r.random() < .5: head, kind, items = f"for {name} in 0..{times}", "Int", lambda env: range(times)
            else:
                code, items = self.value("List<Text>", scope)
                head, kind = f"for {name} in {code}", "Text"
            body, run, _ = self.block(r.randint(1, 3), {**scope, name: (kind, False)}, depth - 1, result, True, fails)

            def repeat(env):
                for item in items(env):
                    try: run({**env, name: [item]})
                    except Break: break
                    except Continue: pass
            return [head + " {"] + body + ["}"], repeat, True
        if k < .97 and (loop or result):
            test, asked = self.condition(scope)
            word = r.choice((["break", "continue"] if loop else []) + (["return"] if result else []))
            if word == "return": code, leave = self.leave(scope, result)
            else:
                code = word

                def leave(env): raise Break if word == "break" else Continue
            return [f"if {test} {{", *("    " + x for x in code.split("\n")), "}"], lambda env: asked(env) and leave(env), True
        t = r.choice(list(TYPES))
        code, run = self.value(t, scope)
        return [f"print({TYPES[t]}({code}))"], lambda env: self.out.append(shown(t, run(env))), True

    def leave(self, scope, result):
        t, fails = result
        if t is None: return "return", lambda env: (_ for _ in ()).throw(Leave(None))
        if fails: code, run = self.lastPart(t, scope, 2)
        else: code, run = self.value(t, scope)

        def finish(env): raise Leave(run(env))
        return "return " + code, finish

    # Declarations

    def kind(self):
        """The type of a parameter that is a function."""
        r = self.r
        parts = tuple(r.choice(list(TYPES)) for _ in range(r.choice([0, 1, 1, 1, 2, 2, 3])))
        k = r.random()
        if k < .25: return parts, None, False
        return parts, r.choice(list(TYPES)), k < .5

    def function(self):
        """A function that takes one or two others. Some call themselves with a smaller number."""
        r = self.r
        t = r.choice([*TYPES, None])
        fails = t is not None and r.random() < .4
        again = r.random() < .4
        name = self.fresh("f")
        kinds = [self.kind() for _ in range(r.choice([1, 1, 2]))]
        parameters = [(self.fresh("p"), r.choice(list(TYPES))) for _ in range(r.randint(0, 2))] + [(self.fresh("b"), kind) for kind in kinds]
        # Some have a type parameter, so that their versions differ in more than the functions.
        open_ = self.fresh("g") if r.random() < .4 else None
        if open_: parameters.append((open_, "G"))
        r.shuffle(parameters)
        if again: parameters.insert(0, (self.fresh("n"), "Int"))
        scope = {p: (kind, False) for p, kind in parameters if kind != "G"}
        f = {"name": name, "result": t, "fails": fails, "parameters": parameters}
        lines, run, _ = self.block(r.randint(1, 4), scope, 2, (t, fails), False, fails)
        if open_: lines.insert(0, f"    let _ = {r.choice(['same({})', 'run(() => same({}))', 'run(() => [{}]).len']).format(open_)}")
        inner, first, itself = self.scope_after, [], None
        if again:
            n = parameters[0][0]
            code, stop = self.leave(scope, (t, fails))
            first = [f"    if {n} < 1 {{", *("        " + x for x in code.split("\n")), "    }"]
            parts = []
            for p, kind in parameters[1:]:
                same = [q for q, k in parameters if k == kind]
                if isinstance(kind, tuple) or kind == "G": q = r.choice(same); parts.append((q, functools.partial(lambda q, env: env[q][0], q)))
                else: parts.append(self.value(kind, inner, 1))
            code = f"{name}({', '.join([n + ' - 1'] + [c for c, _ in parts])})"

            def itself(env): return self.call(f, [env[n][0] - 1] + [run(env) for _, run in parts])
            if fails: code = f"let _ = {code}"
            elif t is not None: code = f"print({TYPES[t]}({code}))"
            lines += ["    " + x for x in code.split("\n")]
        last, leave = self.leave(inner, (t, fails)) if t is not None else ("", None)

        def body(env):
            if again and env[parameters[0][0]][0] < 1: stop(env)
            run(env)
            if itself:
                try: v = itself(env)
                except Fail: v = None
                else:
                    if t is not None and not fails: self.out.append(shown(t, v))
            if leave: leave(env)
        f["body"] = body
        self.takers.append(f)
        head = ", ".join(f"{p}: {written(kind) if isinstance(kind, tuple) else kind}" for p, kind in parameters)
        result = "" if t is None else f" -> Result<{t}>" if fails else f" -> {t}"
        return f"fn {name}{'<G>' if open_ else ''}({head}){result} {{\n" + "\n".join(first + lines + ["    " + x for x in last.split("\n") if x]) + "\n}\n"

    def named(self):
        """A function that others get by its name."""
        kinds = [kind for f in self.takers for _, kind in f["parameters"] if isinstance(kind, tuple)]
        kind = self.r.choice(kinds) if kinds and self.r.random() < .7 else self.kind()
        parts, t, fails = kind
        parameters = [(self.fresh("p"), part) for part in parts]
        lines, run, _ = self.block(self.r.randint(1, 2), {p: (part, False) for p, part in parameters}, 1, (t, fails), False, fails)
        last, leave = self.leave(self.scope_after, (t, fails)) if t is not None else ("", None)

        def body(env):
            run(env)
            if leave: leave(env)
        name = self.fresh("f")
        self.plain.append({"name": name, "kind": kind, "parameters": parameters, "result": t, "body": body})
        result = "" if t is None else f" -> Result<{t}>" if fails else f" -> {t}"
        return f"fn {name}({', '.join(f'{p}: {part}' for p, part in parameters)}){result} {{\n" + "\n".join(lines + ["    " + x for x in last.split("\n") if x]) + "\n}\n"

    def source(self):
        code = HEAD
        for plain, inside in INSIDE:
            assert code.count(plain) == 1
            if self.r.random() < .3: code = code.replace(plain, inside)
        for _ in range(self.r.randint(2, 4)):
            code += self.function()
            if self.r.random() < .6: code += self.named()
        # Variables for the functions behind =>, then calls.
        scope, lines, runs = {}, [], []
        for t in TYPES:
            more, run, _ = self.let(scope, t, *self.value(t, {}, 1))
            lines += more
            runs.append(run)
        for f in self.takers * 2:
            kinds = [kind for _, kind in f["parameters"]]
            if self.r.random() < .5 and any(isinstance(one, tuple) and any(not isinstance(k, tuple) for k in kinds[i:]) for i, one in enumerate(kinds)):
                kind = next(k for k in kinds if isinstance(k, tuple))
                first, make = self.kept(kind, scope, 1)
                name = self.fresh("s")
                scope[name] = (kind, True)
                lines += f"var {name}: {written(kind)} = {first}".split("\n")
                runs.append(lambda env, name=name, make=make: env.__setitem__(name, [make(env)]))
            call, run = self.callOf(f, scope, 3)
            t = f["result"]
            if f["fails"]:
                lines += [f"match {call} {{", f'    Ok(v) {{ print("ok " + {TYPES[t]}(v)) }}', '    Err(e) { print("no " + e) }', "}"]

                def tried(env, run=run, t=t):
                    try: self.out.append("ok " + shown(t, run(env)))
                    except Fail as failure: self.out.append("no " + failure.args[0])
                runs.append(tried)
            elif t is None:
                lines.append(call)
                runs.append(run)
            else:
                lines.append(f"print({TYPES[t]}({call}))")
                runs.append(lambda env, run=run, t=t: self.out.append(shown(t, run(env))))
            for name, (kind, _) in list(scope.items()):
                if isinstance(kind, tuple): continue
                lines.append(f"print({TYPES[kind]}({name}))")
                runs.append(lambda env, name=name, kind=kind: self.out.append(shown(kind, env[name][0])))
        rest, last, _ = self.block(self.r.randint(1, 4), scope, 2, None, False, False)
        code += self.declared() + "fn work() {\n" + "".join(f"    {x}\n" for line in lines for x in line.split("\n")) + "\n".join(rest) + "\n}\n"
        code += "fn main() {\n    let before = memoryLive()\n    work()\n    print(memoryLive() - before)\n}\n"
        env = {}
        for run in runs: run(env)
        last(env)
        return code, self.out + ["0"]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--keep", default=tempfile.gettempdir(), help="the folder for wrong programs")
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end, count, large, wrong = random.Random(a.seed), time.monotonic() + a.seconds, 0, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic() < end and wrong < 5:
            seed = rng.randrange(2 ** 60)
            try: raw, out = Program(random.Random(seed)).source()
            except (TooLong, RecursionError): continue
            file, code = pathlib.Path(folder) / "f.duo", quiet(raw)
            # Sometimes with the unused names, which the compiler has to find. The portable edition has no lint.
            if count % 8 == 0 and "DUORYN" not in os.environ:
                file.write_text(raw)
                wrong += not agrees(compiler, file)
            file.write_text(code)
            got = subprocess.run([compiler, "run", str(file)], capture_output=True, timeout=60)
            # The variables around a => count as parameters, and a function has at most 16. The portable edition
            # has room for fewer versions.
            if b"E105 " in got.stderr or "DUORYN" in os.environ and re.search(rb"E4(04|10)  this program has too many ", got.stderr):
                large += 1
                continue
            want = "".join(x + "\n" for x in out)
            count += 1
            if got.stdout.decode(errors="replace") != want or got.returncode != 0:
                wrong += 1
                keep = pathlib.Path(a.keep) / f"function-{seed}.duo"
                keep.write_text(code)
                x, y = want.split("\n"), got.stdout.decode(errors="replace").split("\n")
                at = next((i for i, (b, c) in enumerate(zip(x, y)) if b != c), min(len(x), len(y)))
                print("WRONG", keep, "status", got.returncode, got.stderr.decode(errors="replace")[:300], "line", at + 1, "expected", x[at:at + 1], "got", y[at:at + 1])
    print(f"function shard {a.seed}: {count} programs, {large} too large, {wrong} wrong")
    raise SystemExit(wrong > 0 or count == 0)


if __name__ == "__main__":
    main()
