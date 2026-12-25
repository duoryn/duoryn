#!/usr/bin/env python3
"""Random programs whose functions fail. A failure is passed on with ?, looked at or ignored,
in loops, branches and calls, while the function holds values of its own. Python runs the
same program. Every program also checks that its memory is free again.

    python3 tests/result_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, os, pathlib, random, re, subprocess, tempfile, time
from unused import agrees, quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
TYPES = {"Int": "textOfInt", "Text": "textOfText", "List<Text>": "textOfList", "Row": "textOfRow"}
HEAD = """record Row { items: List<Text>, size: Int }
fn keep<T>(x: T) -> Result<T> { return Ok(x) }
fn refuse<T>(x: T, reason: Text) -> Result<T> { return Err(reason) }
fn same<T>(v: T) -> T { return v }
fn textOfInt(v: Int) -> Text { return intText(v) }
fn textOfText(v: Text) -> Text { return v }
fn textOfList(v: List<Text>) -> Text { return "[" + v.join(",") + "]" }
fn textOfRow(v: Row) -> Text { return textOfList(v.items) + ":" + intText(v.size) }
"""


def quoted(text):
    """A text in a message. A long one only with its start."""
    data = text.encode()
    if len(data) > 300: text = data[:280].decode(errors="ignore") + "…"
    return json.dumps(text, ensure_ascii=False)


class Fail(Exception): pass


class Leave(Exception): pass


class Break(Exception): pass


class Continue(Exception): pass


class TooLong(Exception): pass


def shown(t, v):
    if t == "Int": return str(v)
    if t == "Text": return v
    if t == "List<Text>": return "[" + ",".join(v) + "]"
    return shown("List<Text>", v[0]) + ":" + str(v[1])


class Program:
    """Every part has its code and a function that does the same with the variables in a dict."""

    def __init__(self, rng):
        self.r, self.n, self.functions, self.out, self.steps = rng, 0, [], [], 0

    def fresh(self, prefix):
        self.n += 1
        return f"{prefix}{self.n}"

    def short(self, v):
        if len(v) > 4000: raise TooLong
        return v

    # Expressions

    def value(self, t, scope, depth=2):
        r = self.r
        names = [name for name, (kind, _) in scope.items() if kind == t]
        if names and r.random() < .5:
            name = r.choice(names)
            return name, lambda env: env[name]
        if depth and r.random() < .15:
            code, run = self.value(t, scope, depth - 1)
            return f"same({code})", run
        if t == "Int":
            if depth and r.random() < .4:
                code, run = self.value("List<Text>", scope, depth - 1)
                return f"{code}.len", lambda env: len(run(env))
            n = r.choice([0, 1, 2, 3, 7, -1])
            return str(n), lambda env: n
        if t == "Text":
            k = r.random()
            if depth and k < .25:
                (a, x), (b, y) = self.value("Text", scope, depth - 1), self.value("Text", scope, depth - 1)
                return f"({a} + {b})", lambda env: self.short(x(env) + y(env))
            if depth and k < .4:
                code, run = self.value("Int", scope, depth - 1)
                return f"intText({code})", lambda env: str(run(env))
            word = r.choice(["", "a", "5", "12", "word", "a text that is longer than sixteen bytes"])
            return f'"{word}"', lambda env: word
        if t == "List<Text>":
            k = r.random()
            if depth and k < .3:
                (a, x), (b, y) = self.value(t, scope, depth - 1), self.value("Text", scope, depth - 1)
                return f"{a}.push({b})", lambda env: self.short(x(env) + (y(env),))
            if depth and k < .4:
                code, run = self.value("Row", scope, depth - 1)
                return f"{code}.items", lambda env: run(env)[0]
            parts = [self.value("Text", scope, depth - 1 if depth else 0) for _ in range(r.randint(1, 3))]
            return "[" + ", ".join(code for code, _ in parts) + "]", lambda env: tuple(run(env) for _, run in parts)
        (a, x), (b, y) = self.value("List<Text>", scope, max(depth - 1, 0)), self.value("Int", scope, max(depth - 1, 0))
        return f"Row {{ items: {a}, size: {b} }}", lambda env: (x(env), y(env))

    def attempt(self, scope, t=None):
        """An operation with a Result: its code, the type behind Ok, and what it does."""
        r = self.r
        t = t or r.choice(list(TYPES))
        fitting = [f for f in self.functions if f["type"] == t]
        if fitting and r.random() < .7:
            f = r.choice(fitting)
            arguments = [self.value(kind, scope) for _, kind in f["parameters"]]
            return f"{f['name']}({', '.join(code for code, _ in arguments)})", t, lambda env: self.call(f, [run(env) for _, run in arguments])
        if t == "Int" and r.random() < .6:
            code, run = self.value("Text", scope)

            def number(env):
                found = run(env)
                if not re.fullmatch("-?[0-9]+", found): raise Fail(f"expected an Int, found {quoted(found)}")
                if not -2 ** 63 <= int(found) < 2 ** 63: raise Fail(f"the number {found} does not fit an Int of 64 bits")
                return int(found)
            return f"parseInt({code})", t, number
        if t == "Text" and r.random() < .6:
            (a, x), (b, y) = self.value("List<Text>", scope), self.value("Int", scope)
            if a[0] == "[": a = f"same({a})"  # at the start of a line it would be an index of the line before

            def item(env):
                items, at = x(env), y(env)
                if not 0 <= at < len(items): raise Fail(f"list index {at} outside range, the list has {len(items)} item{'' if len(items) == 1 else 's'}")
                return items[at]
            return f"{a}.tryGet({b})", t, item
        code, run = self.value(t, scope)
        if r.random() < .6: return f"keep({code})", t, run
        why, reason = self.value("Text", scope)

        def refused(env):
            run(env)
            raise Fail(reason(env))
        return f"refuse({code}, {why})", t, refused

    def condition(self, scope):
        r = self.r
        if r.random() < .3:
            code, _, run = self.attempt(scope)

            def went_well(env):
                try: run(env)
                except Fail: return False
                return True
            return f"{code}.isOk()", went_well
        code, run = self.value("Int", scope)
        n, op = r.choice([0, 1, 2]), r.choice(["<", "==", ">"])
        return f"{code} {op} {n}", lambda env: {"<": run(env) < n, "==": run(env) == n, ">": run(env) > n}[op]

    def call(self, f, values):
        env = {name: v for (name, _), v in zip(f["parameters"], values)}
        try: f["body"](env)
        except Leave as leave: return leave.args[0]
        raise AssertionError("no return")

    # Statements: lines, what they do, and whether the end can be reached

    def block(self, count, scope, depth, result, loop):
        scope, lines, runs, open_end = dict(scope), [], [], True
        for _ in range(count):
            more, run, open_end = self.statement(scope, depth, result, loop)
            lines += more
            runs.append(run)
            if not open_end: break

        def all_of(env):
            for run in runs:
                self.steps += 1
                if self.steps > 3000: raise TooLong
                run(env)
        return ["    " + x for x in lines], all_of, open_end

    def let(self, scope, t, code, run, kind=None):
        name, writable = self.fresh("v"), self.r.random() < .5
        scope[name] = (t, writable)
        annotation = f": {t}" if self.r.random() < .3 else ""

        def store(env): env[name] = run(env)
        return [f"{'var' if writable else 'let'} {name}{annotation} = {code}"], store, True

    def statement(self, scope, depth, result, loop):
        r = self.r
        k = r.random()
        if k < .36 and result:
            code, t, run = self.attempt(scope)
            form = r.random()
            if form < .55: return [code + "?"], run, True
            if form < .65: return [f"let _ = {code}?"], run, True
            return self.let(scope, t, code + "?", run)
        if k < .43:
            code, t, run = self.attempt(scope)

            def ignored(env):
                try: run(env)
                except Fail: pass
            return [f"let _ = {code}"], ignored, True
        if k < .48:
            code, t, run = self.attempt(scope)
            other, instead = self.value(t, scope)

            def either(env):
                try: return run(env)
                except Fail: return instead(env)
            return self.let(scope, t, f"{code}.getOr({other})", either)
        if k < .56:
            t = r.choice(list(TYPES))
            return self.let(scope, t, *self.value(t, scope))
        if k < .66:
            changeable = [(name, t) for name, (t, writable) in scope.items() if writable]
            if changeable:
                name, t = r.choice(changeable)
                if t == "List<Text>" and r.random() < .6:
                    code, run = self.value("Text", scope)

                    def push(env): env[name] = self.short(env[name] + (run(env),))
                    return [f"{name}.push({code})"], push, True
                code, run = self.value(t, scope)

                def change(env): env[name] = run(env)
                return [f"{name} = {code}"], change, True
        if k < .74 and depth:
            code, t, run = self.attempt(scope)
            good, bad = self.fresh("g"), self.fresh("b")
            fine, do_fine, end1 = self.block(r.randint(1, 3), {**scope, good: (t, False)}, depth - 1, result, loop)
            wrong, do_wrong, end2 = self.block(r.randint(1, 2), {**scope, bad: ("Text", False)}, depth - 1, result, loop)

            def look(env):
                try: v = run(env)
                except Fail as failure: return do_wrong({**env, bad: failure.args[0]}, env)
                do_fine({**env, good: v}, env)
            do_fine, do_wrong = self.inner(do_fine), self.inner(do_wrong)
            arms = [[f"    Ok({good}) {{"] + ["    " + x for x in fine] + ["    }"], [f"    Err({bad}) {{"] + ["    " + x for x in wrong] + ["    }"]]
            r.shuffle(arms)
            return [f"match {code} {{"] + arms[0] + arms[1] + ["}"], look, end1 or end2
        if k < .84 and depth:
            code, test = self.condition(scope)
            yes, do_yes, end1 = self.block(r.randint(1, 3), scope, depth - 1, result, loop)
            no, do_no, end2 = self.block(r.randint(1, 2), scope, depth - 1, result, loop)
            do_yes, do_no = self.inner(do_yes), self.inner(do_no)
            if r.random() < .5: return [f"if {code} {{"] + yes + ["}"], lambda env: test(env) and do_yes(dict(env), env), True
            return [f"if {code} {{"] + yes + ["} else {"] + no + ["}"], lambda env: (do_yes if test(env) else do_no)(dict(env), env), end1 or end2
        if k < .92 and depth:
            name, times = self.fresh("i"), r.randint(1, 3)
            if r.random() < .5: head, kind, items = f"for {name} in 0..{times}", "Int", lambda env: range(times)
            else:
                code, items = self.value("List<Text>", scope)
                head, kind = f"for {name} in {code}", "Text"
            body, run, _ = self.block(r.randint(1, 3), {**scope, name: (kind, False)}, depth - 1, result, True)
            run = self.inner(run)

            def repeat(env):
                for item in items(env):
                    try: run({**env, name: item}, env)
                    except Break: break
                    except Continue: pass
            return [head + " {"] + body + ["}"], repeat, True
        if k < .95 and (loop or result):
            test, asked = self.condition(scope)
            choices = (["break", "continue"] if loop else []) + (["return"] if result else [])
            word = r.choice(choices)
            if word == "return": code, leave = self.leave(scope, result)
            else:
                code = word

                def leave(env): raise Break if word == "break" else Continue
            return [f"if {test} {{ {code} }}"], lambda env: asked(env) and leave(env), True
        t = r.choice(list(TYPES))
        code, run = self.value(t, scope)
        return [f"print({TYPES[t]}({code}))"], lambda env: self.out.append(shown(t, run(env))), True

    def inner(self, run):
        """A block with variables of its own changes the ones around it."""
        def go(env, outside):
            try: run(env)
            finally: outside.update({name: env[name] for name in outside})
        return go

    def leave(self, scope, result):
        r = self.r
        if r.random() < .3:
            code, run = self.value("Text", scope)

            def fail(env): raise Fail(run(env))
            return f"return Err({code})", fail
        if r.random() < .3: code, _, run = self.attempt(scope, result)
        else:
            code, run = self.value(result, scope)
            code = f"Ok({code})"

        def finish(env): raise Leave(run(env))
        return "return " + code, finish

    def function(self):
        r = self.r
        t = r.choice(list(TYPES))
        parameters = [(self.fresh("p"), r.choice(list(TYPES))) for _ in range(r.randint(1, 3))]
        scope = {name: (kind, False) for name, kind in parameters}
        lines, run, _ = self.block(r.randint(2, 6), scope, 2, t, False)
        code, leave = self.leave(scope, t)

        def body(env):
            run(env)
            leave(env)
        name = self.fresh("f")
        self.functions.append({"name": name, "type": t, "parameters": parameters, "body": body})
        head = ", ".join(f"{p}: {kind}" for p, kind in parameters)
        return f"fn {name}({head}) -> Result<{t}> {{\n" + "\n".join(lines) + f"\n    {code}\n}}\n"

    def source(self):
        code = HEAD + "".join(self.function() for _ in range(self.r.randint(2, 5)))
        lines, runs = [], []
        for f in self.functions * 3:
            arguments = [self.value(kind, {}) for _, kind in f["parameters"]]
            call = f"{f['name']}({', '.join(a for a, _ in arguments)})"
            lines.append(f'match {call} {{ Ok(v) {{ print("ok " + {TYPES[f["type"]]}(v)) }} Err(e) {{ print("no " + e) }} }}')
            runs.append((f, [run for _, run in arguments]))
        rest, last, _ = self.block(self.r.randint(1, 5), {}, 2, None, False)
        code += "fn work() {\n" + "".join(f"    {x}\n" for x in lines) + "\n".join(rest) + "\n}\n"
        code += "fn main() {\n    let before = memoryLive()\n    work()\n    print(memoryLive() - before)\n}\n"
        for f, arguments in runs:
            try: self.out.append("ok " + shown(f["type"], self.call(f, [run({}) for run in arguments])))
            except Fail as failure: self.out.append("no " + failure.args[0])
        last({})
        return code, self.out + ["0"]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end, count, wrong = random.Random(a.seed), time.monotonic() + a.seconds, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        while time.monotonic() < end and wrong < 5:
            seed = rng.randrange(2 ** 60)
            try: raw, out = Program(random.Random(seed)).source()
            except TooLong: continue
            file, code = pathlib.Path(folder) / "r.duo", quiet(raw)
            # Sometimes with the unused names, which the compiler has to find.
            if count % 8 == 0:
                file.write_text(raw)
                wrong += not agrees(compiler, file)
            file.write_text(code)
            got = subprocess.run([compiler, "run", str(file)], capture_output=True, timeout=60)
            want = "".join(x + "\n" for x in out)
            count += 1
            if got.stdout.decode(errors="replace") != want or got.returncode != 0:
                wrong += 1
                keep = pathlib.Path(tempfile.gettempdir()) / f"result-{seed}.duo"
                keep.write_text(code)
                x, y = want.split("\n"), got.stdout.decode(errors="replace").split("\n")
                at = next((i for i, (b, c) in enumerate(zip(x, y)) if b != c), min(len(x), len(y)))
                print("WRONG", keep, "status", got.returncode, got.stderr.decode(errors="replace")[:300], "line", at + 1, "expected", x[at:at + 1], "got", y[at:at + 1])
    print(f"result shard {a.seed}: {count} programs, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
