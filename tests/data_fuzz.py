#!/usr/bin/env python3
"""Random programs with maps, lists and texts. Python computes what they must print.

    python3 tests/data_fuzz.py --seed 1 --seconds 60
"""
import argparse, os, pathlib, random, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORDS = ["", "a", "b", "ab", "ba", "abc", "key", "Key", "ä", "äö", "zz", "a\\n", "12345678", "123456789", "1234567890123456x", "1234567890123456y", " x ", "€uro", "z" * 40]


def quote(s):
    return '"' + s.replace("\n", "\\n") + '"'


class Program:
    def __init__(self, rng):
        self.r, self.lines, self.out, self.n = rng, [], [], 0
        self.words = [w.replace("\\n", "\n") for w in WORDS]
        self.vars = {"m": {}, "p": {}, "n": {}, "q": {}, "l": [], "f": [], "s": [], "t": ""}
        self.kept = []

    def fresh(self):
        self.n += 1
        return f"v{self.n}"

    def word(self):
        r = self.r
        if r.random() < .3: return "".join(r.choice("ab ,ä") for _ in range(r.randrange(24)))
        return r.choice(self.words)

    def num(self):
        r = self.r
        return r.choice([0, 1, -1, 5, 7, r.randrange(-50, 50), r.randrange(-2 ** 62, 2 ** 62), 2 ** 63 - 1])

    def item(self, name):
        """Code and value of an item for one of the lists."""
        if name == "s": w = self.word(); return quote(w), w
        if name == "l": x = self.num(); return str(x), x
        x = self.r.choice([0.5, 2.25, 3.0, 0.125]); return str(x), x

    def say(self, code, value):
        self.lines.append(f"print({code})")
        self.out.append(str(value).lower() if isinstance(value, bool) else str(value))

    def show(self, name, value):
        if isinstance(value, dict):
            f = "showT" if name[0] in "mp" else "showN"
            self.lines.append(f"{f}({name})")
            self.out.append(f"{len(value)}:" + "".join(f"[{k}={v}]" for k, v in value.items()))
        elif isinstance(value, list):
            if name[0] == "s": self.lines.append(f'print("[" + {name}.join("|") + "]")'); self.out.append("[" + "|".join(value) + "]")
            else: self.lines.append(f"show{'F' if name[0] == 'f' else 'L'}({name})"); self.out.append("L" + "".join(f" {self.fl(x) if name[0] == 'f' else x}" for x in value))
        else: self.say(f'"<" + {name} + ">"', f"<{value}>")

    @staticmethod
    def fl(x):
        return str(int(x)) if x == int(x) else repr(x)

    def step(self):
        r, v, L = self.r, self.vars, self.lines
        k = r.randrange(35)
        if k < 7:
            name = r.choice("mp")
            m, w, x = v[name], self.word(), self.num()
            if k < 3: L.append(f"{name}.put({quote(w)}, {x})" if r.random() < .6 else f"{name} = {name}.put({quote(w)}, {x})"); m[w] = x
            elif k == 3: L.append(f"{name}.remove({quote(w)})"); m.pop(w, None)
            elif k == 4: self.say(f"{name}.getOr({quote(w)}, 77)", m.get(w, 77))
            elif k == 5: self.say(f"{name}.has({quote(w)})", w in m)
            else:
                arms = ["Some(x) { print(x) }", 'None { print("none") }']
                r.shuffle(arms)
                L.append(f"match {name}.get({quote(w)}) {{ {arms[0]} {arms[1]} }}")
                self.out.append(str(m[w]) if w in m else "none")
        elif k < 11:
            name = r.choice("nq")
            m, x, w = v[name], r.choice([self.num(), r.randrange(12)]), self.word()
            if k < 9: L.append(f"{name}.put({x}, {quote(w)})"); m[x] = w
            elif k == 9: L.append(f"{name}.remove({x})"); m.pop(x, None)
            else: self.say(f"{name}.getOr({x}, \"-\")", m.get(x, "-"))
        elif k == 11:
            name, other = r.choice([("m", "p"), ("p", "m"), ("n", "q"), ("q", "n")])
            L.append(f"{name} = {other}"); v[name] = dict(v[other])
        elif k == 12:
            count, mod, step = r.randrange(1, 400), r.randrange(1, 300), r.randrange(1, 9)
            name = r.choice("mpnq")
            i = self.fresh()
            if name in "mp": L.append(f"for {i} in 0..{count} {{ {name}.put(\"k\" + intText({i} * {step} % {mod}), {i}) }}")
            else: L.append(f"for {i} in 0..{count} {{ {name}.put({i} * {step} % {mod}, intText({i})) }}")
            for j in range(count): v[name][f"k{j * step % mod}" if name in "mp" else j * step % mod] = j if name in "mp" else str(j)
        elif k == 13:
            count, mod = r.randrange(1, 300), r.randrange(1, 300)
            name = r.choice("mpnq")
            i = self.fresh()
            key = f"\"k\" + intText({i} * 7 % {mod})" if name in "mp" else f"{i} * 7 % {mod}"
            L.append(f"for {i} in 0..{count} {{ {name}.remove({key}) }}")
            for j in range(count): v[name].pop(f"k{j * 7 % mod}" if name in "mp" else j * 7 % mod, None)
        elif k == 14:
            x = self.num(); L.append(f"l.push({x})"); v["l"].append(x)
            y = r.choice([0.5, -2.25, 3.0, 1e10, -0.125, float(r.randrange(-99, 99))]); L.append(f"f.push({y if y >= 0 else '-' + str(-y)})" if "e" not in str(y) else f"f.push({y:.1f})"); v["f"].append(y)
        elif k == 15:
            w = self.word(); L.append(f"s.push({quote(w)})"); v["s"].append(w)
        elif k == 16:
            for name in "lfs":
                L.append(r.choice([f"{name} = {name}.sorted()", f"{name} = sorted({name})"]))
                v[name] = sorted(v[name], key=(lambda w: w.encode()) if name == "s" else None)
        elif k == 17:
            name = r.choice("lfs"); L.append(f"{name} = {name}.reversed()"); v[name] = v[name][::-1]
        elif k == 18:
            name = r.choice("lfs")
            if v[name]:
                if r.random() < .5: L.append(f"{name}.dropLast()"); v[name] = v[name][:-1]
                else:
                    i = r.randrange(len(v[name])); L.append(f"{name}.remove({i})"); v[name] = v[name][:i] + v[name][i + 1:]
        elif k == 19:
            L.append("s = s.sortedBy(size)"); v["s"] = sorted(v["s"], key=lambda w: len(w.encode()))
        elif k == 20:
            a, b, w = self.word(), self.word(), self.word()
            if a: L.append(f"t = (t + {quote(w)}).replace({quote(a)}, {quote(b)})"); v["t"] = (v["t"] + w).replace(a, b)
            if len(v["t"]) > 4000: L.append('t = ""'); v["t"] = ""
        elif k == 21:
            a = self.word()
            self.say(f"t.contains({quote(a)})", a in v["t"]); self.say(f"t.startsWith({quote(a)})", v["t"].startswith(a)); self.say(f"t.endsWith({quote(a)})", v["t"].endswith(a))
            b = v["t"].encode(); i = b.find(a.encode()); self.say(f"t.indexOf({quote(a)}, 0)", len(b) if i < 0 else i)
        elif k == 22:
            a = self.word() or ","
            L.append(f"s = t.split({quote(a)})"); v["s"] = v["t"].split(a)
        elif k == 23:
            for op, f in (("lower()", str.lower), ("upper()", str.upper), ("asciiLower()", lambda t: "".join(c.lower() if c.isascii() else c for c in t)), ("asciiUpper()", lambda t: "".join(c.upper() if c.isascii() else c for c in t)), ("trim()", lambda t: t.strip(" \t\n\r\v\f"))):
                self.say(f'"<" + t.{op} + ">"', "<" + f(v["t"]) + ">")
        elif k == 24:
            n, side = r.randrange(12), r.random() < .5
            self.say(f't.pad{"Start" if side else "End"}({n}, "ä")', v["t"].rjust(n, "ä") if side else v["t"].ljust(n, "ä"))
            self.say(f'"ab".repeat({n})', "ab" * n)
        elif k == 25:
            c, name = self.fresh(), r.choice("mpnqlfs")
            L.append(f"let {name}{c} = {name}"); self.kept.append((name + c, list(v[name]) if isinstance(v[name], list) else dict(v[name])))
        elif k == 26:
            L.append("m = twice(m)"); v["m"] = {**{k: x for k, x in v["m"].items()}, "twice": len(v["m"])}
        elif k == 27:
            name = r.choice("lfs"); a, b = sorted(r.randrange(len(v[name]) + 1) for _ in range(2))
            if r.random() < .5: self.show(f"{name}.slice({a}, {b})", v[name][a:b])
            else: L.append(f"{name} = {name}.slice({a}, {b})"); v[name] = v[name][a:b]
        elif k == 28:
            name = r.choice("lfs"); i, (code, x) = r.randrange(len(v[name]) + 1), self.item(name)
            L.append(r.choice([f"{name}.insert({i}, {code})", f"{name} = {name}.insert({i}, {code})"])); v[name] = v[name][:i] + [x] + v[name][i:]
        elif k == 29:
            name = r.choice("lfs"); more = [self.item(name) for _ in range(r.randrange(4))]
            code, other = "[" + ", ".join(c for c, _ in more) + "]", [x for _, x in more]
            if r.random() < .5: code, other = name, v[name]
            if len(v[name]) < 3000:
                first = r.random() < .3
                L.append(f"{name} = {code} + {name}" if first and code != "[]" else r.choice([f"{name} += {code}", f"{name} = {name} + {code}"]))
                v[name] = other + v[name] if first and code != "[]" else v[name] + other
        elif k == 30:
            for name in "ls":
                code, x = self.item(name)
                self.say(f"{name}.contains({code})", x in v[name]); self.say(f"{name}.indexOf({code})", v[name].index(x) if x in v[name] else len(v[name]))
        elif k == 31:
            l, s, f = v["l"], v["s"], v["f"]
            third = lambda x: x % 3 != 0
            short = lambda w: len(w.encode()) < 6
            for _ in range(r.randrange(1, 4)):
                c = r.randrange(11)
                if c == 0: L.append("l = l.map(less)"); l = [(abs(x) // 3) * (1 if x >= 0 else -1) - 1 for x in l]
                elif c == 1: L.append("l = l.filter(third)"); l = [x for x in l if third(x)]
                elif c == 2: L.append("s = s.map(trim)"); s = [w.strip(" \t\n\r\v\f") for w in s]
                elif c == 3: L.append("s = s.filter(short)"); s = [w for w in s if short(w)]
                elif c == 4: L.append("l = s.map(size)"); l = [len(w.encode()) for w in s]
                elif c == 5: L.append("s = l.filter(third).map(intText)"); s = [str(x) for x in l if third(x)]
                elif c == 6: L.append("f = f.map(half)"); f = [x * .5 for x in f]
                elif c == 7: L.append("f = f.filter(small).reversed()"); f = [x for x in f if x < 1][::-1]
                elif c == 8: self.say("l.any(third)", any(map(third, l))); self.say("l.all(third)", all(map(third, l)))
                elif c == 9: self.say("s.any(short)", any(map(short, s))); self.say("s.all(short)", all(map(short, s)))
                else: self.say('s.map(mark).join("")', "".join("<" + w + ">" for w in s))
            v["l"], v["s"], v["f"] = l, s, f
        elif k < 34:
            parts = []
            for _ in range(r.randrange(1, 7)):
                c = r.randrange(6)
                if c < 3: w = self.word(); parts.append((quote(w), w))
                elif c == 3: x = self.num(); parts.append((f"intText({x})", str(x)))
                elif c == 4 and v["s"]: i = r.randrange(len(v["s"])); parts.append((f"s[{i}]", v["s"][i]))
                else: parts.append(r.choice([("t", v["t"]), ("mark(t)", "<" + v["t"] + ">")]))
            code, value = " + ".join(c for c, _ in parts), "".join(w for _, w in parts)
            form = r.randrange(5)
            if form == 0: L.append(f"t = {code}"); v["t"] = value
            elif form == 1: self.say(f'"" + {code}', value)
            elif form == 2: L.append(f"t = t + {code}"); v["t"] += value
            else: L.append(f"t += {code}"); v["t"] += value
            if len(v["t"]) > 9000: L.append('t = "ab"'); v["t"] = "ab"
        else:
            count, i = r.randrange(300), self.fresh()
            L.append(f"for {i} in 0..{count} {{ l += [{i}, 7] s += [intText({i}), \"b\"] }}")
            for j in range(count): v["l"] += [j, 7]; v["s"] += [str(j), "b"]
        if r.random() < .25:
            name = r.choice("mpnqlfst"); self.show(name, v[name])

    def source(self):
        for _ in range(self.r.randrange(5, 60)): self.step()
        for name, value in [*self.vars.items(), *self.kept]: self.show(name, value)
        return """fn size(w: Text) -> Int { return w.len }
fn less(x: Int) -> Int { return x / 3 - 1 }
fn third(x: Int) -> Bool { return x % 3 != 0 }
fn short(w: Text) -> Bool { return w.len < 6 }
fn half(x: Float) -> Float { return x * 0.5 }
fn small(x: Float) -> Bool { return x < 1.0 }
fn mark(w: Text) -> Text { return "<" + w + ">" }
fn twice(m: Map<Text, Int>) -> Map<Text, Int> {
    var out = m
    out.put("twice", m.len)
    return out
}
fn showT(m: Map<Text, Int>) uses console {
    var line = intText(m.len) + ":"
    for k in m.keys() { line = line + "[" + k + "=" + intText(m.getOr(k, -99)) + "]" }
    let values = m.values()
    assert(values.len == m.len)
    print(line)
}
fn showN(m: Map<Int, Text>) uses console {
    var line = intText(m.len) + ":"
    let values = m.values()
    var i = 0
    for k in m.keys() {
        line += "[" + intText(k) + "=" + values[i] + "]"
        assert(m.has(k))
        i += 1
    }
    print(line)
}
fn showL(l: List<Int>) uses console {
    var line = "L"
    for x in l { line += " " + intText(x) }
    print(line)
}
fn showF(l: List<Float>) uses console {
    var line = "L"
    for x in l { line += " " + floatText(x) }
    print(line)
}
fn main() uses console {
    var m = emptyMap<Text, Int>()
    var p = emptyMap<Text, Int>()
    var n = emptyMap<Int, Text>()
    var q = emptyMap<Int, Text>()
    var l = emptyList<Int>()
    var f = emptyList<Float>()
    var s = emptyList<Text>()
    var t = ""
    """ + "\n    ".join(self.lines) + "\n}\n"


def main():
    a = argparse.ArgumentParser(); a.add_argument("--seed", type=int, default=1); a.add_argument("--seconds", type=float, default=30); a = a.parse_args()
    duo = os.environ.get("DUORYN", ROOT / "duoryn"); end = time.time() + a.seconds; count = 0
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder) / "p.duo"
        while time.time() < end:
            program = Program(random.Random(f"{a.seed}:{count}")); path.write_text(program.source())
            done = subprocess.run([duo, "run", path], capture_output=True, timeout=30)
            got = done.stdout.decode()
            if done.returncode or got != "\n".join(program.out) + "\n":
                bad = pathlib.Path(tempfile.gettempdir()) / f"data-fuzz-{a.seed}-{count}.duo"; bad.write_text(path.read_text())
                for i, (x, y) in enumerate(zip(got.split("\n"), "\n".join(program.out).split("\n"))):
                    if x != y: print(f"line {i + 1}:\n  got      {x[:300]}\n  expected {y[:300]}"); break
                raise SystemExit(f"{bad}: status {done.returncode} {done.stderr.decode()[:300]}")
            count += 1
    print(f"data shard {a.seed}: {count} programs, 0 wrong")


main()
