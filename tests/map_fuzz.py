#!/usr/bin/env python3
"""Random programs around maps: keys, maps and values from variables, fields, lists, other maps and calls.
Python computes what they must print. Every program also checks that its memory is free again.

    python3 tests/map_fuzz.py --seed 1 --seconds 60
"""
import argparse, os, pathlib, random, re, subprocess, tempfile, time
from unused import agrees, quiet

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEXTS = ["", "a", "b", "ab", "abc", "key1", "key2", "12345678", "12345679", "1234567890123456", "1234567890123457", "longer than sixteen bytes", "longer than sixteen bytez", "ä€", "x" * 40]
NUMBERS = [0, 1, 2, 3, -1, 7, 1000003, 2 ** 32, -2 ** 62, 4294967297]


def clone(v):
    """A copy that shares nothing, also when the same value stands in two places."""
    if isinstance(v, dict): return {k: clone(x) for k, x in v.items()}
    return [clone(x) for x in v] if isinstance(v, list) else v


class Program:
    def __init__(self, rng):
        self.r, self.n, self.shows, self.functions = rng, 0, {}, []
        self.records = []
        for k in range(rng.randint(1, 3)):
            fields = [self.type(2) for _ in range(rng.randint(1, 3))] + [("map", rng.choice(["Int", "Text"]), self.type(1))]
            rng.shuffle(fields)
            self.records.append([(f"f{i}", t) for i, t in enumerate(fields)])
        self.constants, self.vars = {}, {}

    def fresh(self, p):
        self.n += 1
        return f"{p}{self.n}"

    def copied(self): return {name: [t, clone(v), writable] for name, (t, v, writable) in self.vars.items()}

    # Types and their values

    def type(self, depth):
        k = self.r.random()
        if depth and k < .45: return ("map", self.r.choice(["Text", "Text", "Int"]), self.type(depth - 1))
        if depth and k < .6: return ("list", self.type(depth - 1))
        if self.records and k < .7: return ("rec", self.r.randrange(len(self.records)))
        return self.r.choice(["Int", "Text", "Text", "Bool"])

    def name(self, t):
        if isinstance(t, str): return t
        return f"R{t[1]}" if t[0] == "rec" else f"List<{self.name(t[1])}>" if t[0] == "list" else f"Map<{t[1]}, {self.name(t[2])}>"

    def value(self, t, depth=0):
        r = self.r
        if t == "Int": return r.choice(NUMBERS)
        if t == "Bool": return r.random() < .5
        if t == "Text": return r.choice(TEXTS)
        size = r.choice([0, 1, 2, 3, 9, 14] if depth == 0 else [0, 1, 1, 2, 3])
        if t[0] == "list": return [self.value(t[1], depth + 1) for _ in range(min(size, 4))]
        if t[0] == "map": return {self.value(t[1]): self.value(t[2], depth + 1) for _ in range(size)}
        return {f: self.value(ft, depth + 1) for f, ft in self.records[t[1]]}

    def literal(self, t, v):
        if t == "Int": return str(v)
        if t == "Bool": return str(v).lower()
        if t == "Text": return f'"{v[0]}".repeat({len(v)})' if len(v) > 1000 and v == v[0] * len(v) else f'"{v}"'
        if t[0] == "list": return "[" + ", ".join(self.literal(t[1], x) for x in v) + "]" if v else f"emptyList<{self.name(t[1])}>()"
        if t[0] == "map": return f"emptyMap<{t[1]}, {self.name(t[2])}>()" + "".join(f".put({self.literal(t[1], k)}, {self.literal(t[2], x)})" for k, x in v.items())
        return f"R{t[1]} {{ " + ", ".join(f"{f}: {self.literal(ft, v[f])}" for f, ft in self.records[t[1]]) + " }"

    def other(self, t, v):
        """The same value built in another way: maps get their keys in another order and lose some that were not in v."""
        if isinstance(t, str): return self.literal(t, v)
        if t[0] == "list": return "[" + ", ".join(self.other(t[1], x) for x in v) + "]" if v else f"emptyList<{self.name(t[1])}>()"
        if t[0] == "rec": return f"R{t[1]} {{ " + ", ".join(f"{f}: {self.other(ft, v[f])}" for f, ft in self.records[t[1]]) + " }"
        steps = [(k, f".put({self.literal(t[1], k)}, {self.other(t[2], x)})") for k, x in v.items()]
        for _ in range(self.r.choice([0, 0, 1, 2])):
            k = self.value(t[1])
            if k not in v: steps.append((k, f".put({self.literal(t[1], k)}, {self.literal(t[2], self.value(t[2], 2))}).remove({self.literal(t[1], k)})"))
        self.r.shuffle(steps)
        return f"emptyMap<{t[1]}, {self.name(t[2])}>()" + "".join(code for _, code in steps)

    # Expressions: code and value

    def key(self, t, m, depth):
        """Often a key that is there."""
        r = self.r
        if m and r.random() < .6:
            want = r.choice(list(m))
            k = r.random()
            if k < .3: return self.literal(t, want), want
            for name, (vt, v, _) in r.sample(list(self.vars.items()), len(self.vars)):
                if vt == t and v == want: return name, want
                if vt == ("list", t) and want in v: return f"{name}[{v.index(want)}]", want
            if t == "Text" and len(want) > 1 and k < .9:
                at = r.randrange(1, len(want))
                if r.random() < .5: return f'("{want[:at]}" + "{want[at:]}")', want
                rest = r.choice(TEXTS)
                return f'"{want}{rest}".slice(0, {len(want.encode())})', want
            return f"same{self.short(t)}({self.literal(t, want)})", want
        return self.expr(t, depth)

    def sure(self, t, want):
        """An expression for a key that has to be there."""
        names = [n for n, (vt, v, _) in self.vars.items() if vt == t and v == want]
        if names and self.r.random() < .6: return self.r.choice(names)
        if self.r.random() < .2: return f"same{self.short(t)}({self.literal(t, want)})"
        return self.literal(t, want)

    def short(self, t):
        name = re.sub(r"\W", "", self.name(t))
        self.shows[name] = t
        return name

    def expr(self, t, depth):
        r = self.r
        for _ in range(6):
            k = r.random()
            if k < .3:
                names = [n for n, (vt, _, _) in self.vars.items() if vt == t]
                if names:
                    name = r.choice(names)
                    return name, self.vars[name][1]
            elif k < .45:
                found = self.path(lambda x: x == t)
                if found: return found[0], found[2]
            elif depth and k < .7:
                # A lookup with a default
                found = self.source(t, depth)
                if found:
                    m, kt, mv = found
                    kc, kv = self.key(kt, mv, depth - 1)
                    dc, dv = self.expr(t, depth - 1)
                    return f"{m}.getOr({kc}, {dc})", mv.get(kv, dv)
            elif depth and k < .8:
                c, v = self.expr(t, depth - 1)
                return f"same{self.short(t)}({c})", v
            elif depth and k < .9:
                if t == "Bool" and r.random() < .5:
                    kind = self.type(2)
                    if self.size(kind) < 6:
                        (a, x), (b, y) = self.expr(kind, depth - 1), self.expr(kind, depth - 1)
                        if r.random() < .6: b, y = self.other(kind, x), x
                        op = r.choice(["==", "!="])
                        return f"({a} {op} {b})", (x == y) == (op == "==")
                elif t == "Bool":
                    found = self.any("map", depth)
                    if found:
                        (_, kt, _), m, mv = found
                        kc, kv = self.key(kt, mv, depth - 1)
                        return f"{m}.has({kc})", kv in mv
                elif t == "Int":
                    found = self.any(r.choice(["map", "list"]), depth)
                    if found: return f"{found[1]}.len", len(found[2])
                elif t == "Text":
                    a, b = self.expr("Text", depth - 1), self.expr("Text", depth - 1)
                    if len(a[1] + b[1]) < 9000: return f"({a[0]} + {b[0]})", a[1] + b[1]
                elif t[0] == "map":
                    c, v = self.expr(t, depth - 1)
                    kc, kv = self.key(t[1], v, depth - 1)
                    if r.random() < .3: return f"{c}.remove({kc})", {a: b for a, b in v.items() if a != kv}
                    xc, xv = self.expr(t[2], depth - 1)
                    return f"{c}.put({kc}, {xc})", {**v, kv: xv}
                elif t[0] == "list":
                    for name, (vt, v, _) in r.sample(list(self.vars.items()), len(self.vars)):
                        if vt[0] == "map" and vt[1] == t[1] and r.random() < .5: return f"{name}.keys()", list(v)
                        if vt[0] == "map" and vt[2] == t[1]: return f"{name}.values()", list(v.values())
        v = self.value(t, 1)
        if t == "Text" and r.random() < .04: v = r.choice("pq") * 5000
        return self.literal(t, v), v

    def source(self, t, depth):
        """A map whose values have this type."""
        found = self.path(lambda x: x[0] == "map" and x[2] == t)
        if found and self.r.random() < .8: return found[0], found[1][1], found[2]
        mt = ("map", self.r.choice(["Int", "Text"]), t)
        if self.size(mt) > 5: return None
        c, v = self.expr(mt, depth - 1)
        return c, mt[1], v

    def any(self, what, depth):
        found = self.path(lambda x: x[0] == what)
        return found and (found[1], found[0], found[2])

    def size(self, t): return 1 if isinstance(t, str) else 1 + self.size(t[-1]) if t[0] != "rec" else 3

    def path(self, fits, writable=False):
        """A variable, or a field or an item behind it."""
        r = self.r
        names = [n for n, (_, _, w) in self.vars.items() if w or not writable]
        for name in r.sample(names, len(names)):
            t, v, _ = self.vars[name]
            code, holder = name, (self.vars[name], 1)
            for _ in range(4):
                if fits(t) and r.random() < .7: return code, t, v, holder
                if t[0] == "rec":
                    f, ft = r.choice(self.records[t[1]])
                    code, t, holder, v = f"{code}.{f}", ft, (v, f), v[f]
                elif t[0] == "list" and v:
                    i = r.randrange(len(v))
                    code, t, holder, v = f"{code}[{i}]", t[1], (v, i), v[i]
                elif t[0] == "map" and v:
                    want = r.choice(list(v))
                    code, t, holder, v = f"{code}[{self.sure(t[1], want)}]", t[2], (v, want), v[want]
                else: break
            if fits(t): return code, t, v, holder
        return None

    # Statements

    def text(self, t, v):
        if t == "Text": return "<" + v + ">" if len(v.encode()) < 1000 else f"long{len(v.encode())}"
        if t == "Bool": return str(v).lower()
        if t == "Int": return str(v)
        if t[0] == "list": return "[" + "".join(self.text(t[1], x) + ";" for x in v) + "]"
        if t[0] == "map": return "{" + "".join(self.text(t[1], k) + "=" + self.text(t[2], x) + ";" for k, x in v.items()) + "}"
        return "(" + "".join(self.text(ft, v[f]) + ";" for f, ft in self.records[t[1]]) + ")"

    def show(self, code, t, v): return [f"print(show{self.short(t)}({code}))"], [self.text(t, v)]

    def block(self, count, depth):
        lines, out = [], []
        for _ in range(count):
            l, o = self.step(depth)
            lines += l
            out += o
        return lines, out

    def unused(self, count):
        """Statements of a branch that is not taken."""
        saved = self.vars
        self.vars = self.copied()
        lines, _ = self.block(count, 0)
        self.vars = saved
        return lines

    def inner(self, count, more):
        """Statements of a branch that is taken, with some more variables."""
        before = set(self.vars)
        self.vars.update(more)
        lines, out = self.block(count, 0)
        for name in [n for n in self.vars if n not in before]: del self.vars[name]
        return lines, out

    def item(self):
        """The value of a key as a place."""
        r = self.r
        found = self.path(lambda x: x[0] == "map", True)
        if not found: return None
        code, t, m, (holder, at) = found
        kc, kv = self.key(t[1], m, 1)
        dc, dv = self.expr(t[2], 1)
        old = clone(m.get(kv, dv))
        place = f"{code}[{kc}]" if kv in m and r.random() < .5 else f"{code}.getOr({kc}, {dc})"
        k, vt = r.random(), t[2]
        if k < .2:
            xc, xv = self.expr(vt, 2)
            holder[at] = {**m, kv: clone(xv)}
            return [f"{code}[{kc}] = {xc}"], []
        if k < .3 and not isinstance(vt, str):
            holder[at] = {**m, kv: old}
            again = f"same{self.short(vt)}({place})"
            return [f"{code}[{kc}] = {again}" if r.random() < .5 else f"{code}.put({kc}, {again})"], []
        if k < .6 and code in self.vars:
            # Take the value out, change it, put it back
            key, name = self.fresh("k"), self.fresh("l")
            self.vars[key] = [t[1], kv, False]
            self.vars[name] = [vt, old, True]
            place = f"{code}[{key}]" if kv in m and r.random() < .5 else f"{code}.getOr({key}, {dc})"
            lines, out = self.block(r.randint(0, 3), 0)
            for _ in range(r.randint(0, 2)):
                more = self.change(name, vt, self.vars[name][1])
                if more: lines, self.vars[name][1] = lines + [more[0]], more[1]
            self.vars[code][1] = {**self.vars[code][1], kv: clone(self.vars[name][1])}
            back = f"{code}[{key}] = {name}" if r.random() < .5 else f"{code}.put({key}, {name})"
            return [f"let {key} = {kc}", f"var {name}{r.choice(['', ': ' + self.name(vt)])} = {place}"] + lines + [back], out
        more = self.change(place, vt, old)
        if not more: return None
        holder[at] = {**m, kv: more[1]}
        return [more[0]], []

    def change(self, place, t, old):
        """A statement that changes this place, and its new value."""
        r, old = self.r, clone(old)
        if t == "Int": return (f"{place} += 1", old + 1) if abs(old) < 2 ** 61 else None
        if t == "Text": return (f'{place} += "+"', old + "+") if len(old) < 9000 else None
        if t == "Bool": return None
        if t[0] == "list":
            if old and r.random() < .3: return f"{place}.dropLast()", old[:-1]
            c, v = self.expr(t[1], 1)
            if old and r.random() < .3: return f"{place}[0] = {c}", [clone(v)] + old[1:]
            return f"{place}.push({c})", old + [clone(v)]
        if t[0] == "map":
            kc, kv = self.key(t[1], old, 1)
            c, v = self.expr(t[2], 1)
            return r.choice([f"{place}[{kc}] = {c}", f"{place}.put({kc}, {c})"]), {**old, kv: clone(v)}
        f, ft = r.choice(self.records[t[1]])
        c, v = self.expr(ft, 1)
        return f"{place}.{f} = {c}", {**old, f: clone(v)}

    def step(self, depth=1):
        r = self.r
        if r.random() < .25:
            done = self.item()
            if done: return done
        k = r.random()
        if k < .22:
            t = self.type(2)
            c, v = self.expr(t, 3)
            name, writable = self.fresh("x"), r.random() < .6
            self.vars[name] = [t, clone(v), writable]
            return [f"{'var' if writable else 'let'} {name}: {self.name(t)} = {c}"], []
        if k < .30:
            names = [n for n, (_, _, w) in self.vars.items() if w]
            if names:
                name = r.choice(names)
                c, v = self.expr(self.vars[name][0], 3)
                self.vars[name][1] = clone(v)
                return [f"{name} = {c}"], []
        if k < .52:
            found = self.path(lambda x: x[0] == "map", True)
            if found:
                code, t, m, (holder, at) = found
                kc, kv = self.key(t[1], m, 1)
                if r.random() < .3:
                    m = {a: b for a, b in m.items() if a != kv}
                    holder[at] = m
                    return [f"{code}.remove({kc})"], []
                if t[2] == "Int" and r.random() < .5:
                    d = r.choice([0, 5])
                    if abs(m.get(kv, d)) < 2 ** 61:
                        holder[at] = {**m, kv: m.get(kv, d) + 1}
                        return [f"{code}.put({kc}, {code}.getOr({kc}, {d}) + 1)"], []
                xc, xv = self.expr(t[2], 2)
                holder[at] = {**m, kv: clone(xv)}
                return [f"{code}.put({kc}, {xc})"], []
        if k < .66:
            t = self.type(2)
            c, v = self.expr(t, 3)
            return self.show(c, t, v)
        if k < .78:
            # A match over a lookup
            found = self.any("map", 1)
            if found:
                (_, kt, vt), m, mv = found
                # The statements of the arms can change the map.
                mv = clone(mv)
                kc, kv = self.key(kt, mv, 1)
                name = self.fresh("v")
                if kv in mv:
                    some, out = self.inner(depth, {name: [vt, clone(mv[kv]), False]})
                    l, o = self.show(name, vt, mv[kv])
                    none = self.unused(depth)
                    if r.random() < .5: some, out = l + some, o + out
                    else: some, out = some + l, out + o
                else:
                    self.vars, saved = self.copied(), self.vars
                    self.vars[name] = [vt, self.value(vt, 1), False]
                    some, _ = self.block(depth, 0)
                    self.vars = saved
                    none, out = self.inner(depth, {})
                    none, out = none + ['print("none")'], out + ["none"]
                return [f"match {m}.get({kc}) {{", f"    Some({name}) {{"] + ["        " + x for x in some] + ["    }", "    None {"] + ["        " + x for x in none] + ["    }", "}"], out
        if k < .86:
            c, v = self.expr("Bool", 2)
            taken, out = self.inner(1 + depth, {}) if depth else (['print("yes")'], ["yes"])
            other = self.unused(1) or ['print("no")']
            a, b = (taken, other) if v else (other, taken)
            return [f"if {c} {{"] + ["    " + x for x in a] + ["} else {"] + ["    " + x for x in b] + ["}"], out
        if k < .93:
            # Look up every key
            found = self.any("map", 1)
            if found:
                (_, kt, vt), m, mv = found
                name = self.fresh("k")
                dc, dv = self.literal(vt, x := self.value(vt, 1)), x
                show = self.short(vt)
                return [f"for {name} in {m}.keys() {{ print(show{show}({m}.getOr({name}, {dc}))) }}"], [self.text(vt, x) for x in mv.values()]
        # A function of its own: the parameters are its only variables
        saved, self.vars = self.vars, dict(self.constants)
        t, params, args = self.type(1), {}, []
        for _ in range(r.randint(1, 3)):
            pt = r.choice([("map", r.choice(["Int", "Text"]), t), "Text", "Int", self.type(2)])
            if self.size(pt) > 5: pt = "Text"
            self.vars, inside = saved, self.vars
            c, v = self.expr(pt, 1)
            self.vars = inside
            p = self.fresh("p")
            params[p] = [pt, clone(v), False]
            args.append(c)
        self.vars.update(params)
        body, out = self.block(r.randint(0, 3), 0)
        c, v = self.expr(t, 3)
        name = self.fresh("call")
        self.functions.append(f"fn {name}({', '.join(f'{p}: {self.name(pt)}' for p, (pt, _, _) in params.items())}) -> {self.name(t)} {{\n" + "".join(f"    {x}\n" for x in body) + f"    return {c}\n}}\n")
        self.vars = saved
        l, o = self.show(f"{name}({', '.join(args)})", t, v)
        return l, out + o

    def source_code(self):
        r = self.r
        constants = ""
        for i in range(r.randint(0, 2)):
            t = self.type(2)
            v = self.value(t)
            self.constants[f"C{i}"] = [t, v, False]
            constants += f"const C{i}: {self.name(t)} = {self.literal(t, v)}\n"
        self.vars = dict(self.constants)
        lines, out = [], []
        for _ in range(r.randint(1, 3)):
            t = ("map", r.choice(["Text", "Text", "Int"]), self.type(1))
            v = self.value(t)
            name = self.fresh("m")
            self.vars[name] = [t, v, True]
            lines.append(f"var {name} = {self.literal(t, v)}")
        more, printed = self.block(r.randint(5, 25), 1)
        lines += more
        out += printed
        for t in [("rec", k) for k in range(len(self.records))]: self.short(t)
        code = constants + "".join(f"record R{k} {{ " + ", ".join(f"{f}: {self.name(t)}" for f, t in fields) + " }\n" for k, fields in enumerate(self.records)) + "".join(self.functions)
        # The constants get their values before the memory is counted.
        ready = "".join(f"    assert(show{self.short(t)}({name}).len >= 0)\n" for name, (t, _, _) in self.constants.items())
        done = set()
        while len(done) < len(self.shows):
            for name, t in list(self.shows.items()):
                if name in done: continue
                done.add(name)
                full = self.name(t)
                if t == "Text": body = 'if v.len >= 1000 { return "long" + intText(v.len) } return "<" + v + ">"'
                elif t == "Int": body = "return intText(v)"
                elif t == "Bool": body = 'if v { return "true" } return "false"'
                elif t[0] == "list": body = f'var s = "[" for x in v {{ s += show{self.short(t[1])}(x) + ";" }} return s + "]"'
                elif t[0] == "map": body = f'var s = "{{" let all = v.values() var i = 0 for k in v.keys() {{ s += show{self.short(t[1])}(k) + "=" + show{self.short(t[2])}(all[i]) + ";" i += 1 }} return s + "}}"'
                else: body = 'return "("' + "".join(f' + show{self.short(ft)}(v.{f}) + ";"' for f, ft in self.records[t[1]]) + ' + ")"'
                code += f"fn show{name}(v: {full}) -> Text {{ {body} }}\nfn same{name}(v: {full}) -> {full} {{ return v }}\n"
        code += "fn work() uses console {\n" + "".join(f"    {x}\n" for x in lines) + "}\n"
        code += f"fn main() uses console {{\n{ready}    let before = memoryLive()\n    work()\n    print(memoryLive() - before)\n}}\n"
        code = re.sub(r"^(fn call\d+\(.*) \{$", r"\1 uses console {", code, flags=re.M)
        return code, out + ["0"]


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
            raw, out = Program(random.Random(seed)).source_code()
            file, code = pathlib.Path(folder) / "m.duo", quiet(raw)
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
                keep = pathlib.Path(tempfile.gettempdir()) / f"map-{seed}.duo"
                keep.write_text(code)
                x, y = want.split("\n"), got.stdout.decode(errors="replace").split("\n")
                at = next((i for i, (b, c) in enumerate(zip(x, y)) if b != c), min(len(x), len(y)))
                print("WRONG", keep, "status", got.returncode, got.stderr.decode(errors="replace")[:300], "line", at + 1, "expected", x[at:at + 1], "got", y[at:at + 1])
    print(f"map shard {a.seed}: {count} programs, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
