#!/usr/bin/env python3
"""Random programs of several files that declare the same names.
Every program is written twice: once with a unique name for each declaration, once with shared names that are
private, plain or behind the name of their module. Both must print the same. Nearly always they are the same
executable, byte for byte: a name with several meanings can only make a value live a little longer.

    python3 tests/names_fuzz.py --seed 1 --seconds 60
"""
import argparse, os, pathlib, random, re, shutil, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASES = ["orders", "users", "shop", "api", "total", "time"]
FOLDERS = ["", "", "a/", "b/", "a/c/"]
# Operations of the language and what the first value of a call can be.
OPERATIONS = {"min": ["Int"], "lower": ["Text"], "take": [], "push": ["list"], "accept": [], "remove": ["list"]}
SHARED = ["total", "item", "show", "create", "limit", "state", "Item", "Status", "min", "lower", "take", "push", "accept", "remove", "isoTime", "Moment", "orders", "users", "queryValue", "addJob", "JobQueue"]
FIELDS = ["total", "item", "show", "id", "state", "Item", "limit", "orders", "api", "len2"]
VARIANTS = ["Open", "Closed", "total", "Item", "state", "create", "Status"]
LOCALS = ["total", "item", "show", "limit", "orders", "users", "api", "shop", "n", "x", "value", "Item", "min", "state", "time"]
# The last two offer the same names.
STANDARD = {"time": ["isoTime", "Moment"], "web": ["queryValue"], "jobs": ["addJob", "JobQueue"], "pgjobs": ["addJob", "JobQueue"]}


def brought(names):
    """The modules of the compiler that are part of a program which loads these. They load others themselves."""
    found, rest = set(), list(names)
    while rest:
        name = rest.pop()
        if name in found: continue
        found.add(name)
        rest += re.findall(r"^use (\w+)$", (ROOT / "std" / f"{name}.duo").read_text(encoding="utf8"), re.M)
    return [name for name in STANDARD if name in found]


class Declaration:
    def __init__(self, module, what, name, private):
        self.module, self.what, self.name, self.private = module, what, name, private
        self.long = f"{name}_{module.number}"


class Use(Declaration):
    """A record or an enum with a type parameter, for one type."""
    def __init__(self, base, to):
        self.__dict__.update(base.__dict__, base=base, to=to)
        known = lambda t: to if t == "T" else (t[0], to) if isinstance(t, tuple) and t[1] == "T" else t
        if base.what == "record": self.fields = [(f, known(t), None) for f, t, _ in base.fields]
        else: self.variants = [(v, [(f, known(t), None) for f, t, _ in values]) for v, values in base.variants]


class Module:
    def __init__(self, number, path):
        self.number, self.path, self.uses, self.standard, self.declarations = number, path, [], [], []


class Program:
    def __init__(self, seed):
        self.r = r = random.Random(seed)
        paths = set()
        while len(paths) < r.randint(1, 5): paths.add(r.choice(FOLDERS) + r.choice(BASES))
        # A module beside the file that loads it needs ./ when the compiler has one of the same name.
        self.main = Module(0, "main")
        self.modules = [self.main] + [Module(i + 1, p) for i, p in enumerate(sorted(paths))]
        for m in self.modules:
            others = [x for x in self.modules[1:] if x is not m]
            chosen = others if m is self.main else [x for x in others if r.random() < .5]
            r.shuffle(chosen)
            taken = {}
            for name in STANDARD:
                if r.random() < .3:
                    m.standard.append(name)
                    taken[name] = None
            for x in chosen:
                word = x.path.split("/")[-1]
                if word in taken or r.random() < .15: word = r.choice([w for w in ["people", "stock", "other", "extra", "total2", "item2", "five"] if w not in taken])
                taken[word] = x
                m.uses.append((word, x))
        self.all = []
        for m in self.modules:
            names = r.sample(SHARED, r.randint(2, 6))
            for name in names:
                what = r.choice(["fn", "fn", "fn", "const", "record", "enum", "generic"])
                if m is self.main and name == "main": continue
                d = Declaration(m, what, name, r.random() < .25)
                m.declarations.append(d)
                self.all.append(d)
        r.shuffle(self.all)
        # Records and enums first, then constants, then functions, which only call the ones before them.
        rank = {"record": 0, "enum": 0, "const": 1, "fn": 2, "generic": 2}
        self.all.sort(key=lambda d: rank[d.what])
        self.code = {}
        for i, d in enumerate(self.all): d.order, d.defaults, d.open = i, set(), d.what in ("record", "enum") and r.random() < .4
        self.made = {}
        self.constants, filled = 0, False
        for d in self.all:
            if d.what in ("fn", "generic") and not filled: self.fill(); filled = True
            self.declare(d)
        self.start()

    # What a plain name means in a module: a declaration, "standard", None for nothing or "unclear". In a call an
    # operation goes before a function of a module that the file does not load.
    def meaning(self, m, name):
        own = [d for d in m.declarations if d.name == name]
        if own: return own[0]
        found = [d for x in {id(x): x for _, x in m.uses}.values() for d in x.declarations if d.name == name and not d.private]
        if found: return found[0] if len(found) == 1 else "unclear"
        found = [s for s in m.standard if name in STANDARD[s]]
        if found: return "standard" if len(found) == 1 else "unclear"
        rest = [d for d in self.all if d.name == name and not d.private and d.module is not self.main]
        if rest: return rest[0] if len(rest) == 1 else "unclear"
        rest = [d for d in self.main.declarations if d.name == name and not d.private]
        if rest: return rest[0]
        found = {s for x in self.modules for s in brought(x.standard) if name in STANDARD[s]}
        if found: return "standard" if len(found) == 1 else "unclear"
        return None

    # A reference is written for both versions. Variables hide the constants, the enums and the modules of their names.
    def ref(self, m, d, variables, value=False, call=False):
        if isinstance(d, Use):
            found = self.ref(m, d.base, variables, value)
            return found and found + f"<{d.to}>"
        ways = []
        words = [w for w, _ in m.uses] + m.standard
        # What stands before a dot means the module, unless the file itself has a constant or an enum of the name.
        if self.meaning(m, d.name) is d and not self.served(m, d) and not (value and (d.name in variables or d.name in words and d.module is not m)): ways.append(d.name)
        if d.module is not m and not d.private:
            hidden = set(variables) | {x.name for x in m.declarations if x.what in ("const", "enum")}
            for word, x in m.uses:
                if x is d.module and (not value and d.what in ("record", "enum") or word not in hidden): ways.append(word + "." + d.name)
        if not ways: return None
        return Both(d.long, self.r.choice(ways))

    def served(self, m, d):
        if d.name not in OPERATIONS or d.what not in ("fn", "generic") or d.module is m or d.module in [x for _, x in m.uses]: return False
        first = d.parameters[0][1]
        return first == "T" or ("list" if isinstance(first, tuple) else first) in OPERATIONS[d.name]

    def usable(self, m, what, before, variables, value=False):
        found = []
        for d in self.all[:before]:
            if d.what in what:
                ref = self.ref(m, d, variables, value)
                if ref: found.append((d, ref))
        return found

    def use(self, d):
        if not d.open: return d
        to = self.r.choice(["Int", "Text"])
        return self.made.setdefault((d, to), Use(d, to))

    def part(self, d):
        """The type of a part of a record or an enum, often the type parameter."""
        if d.open and self.r.random() < .5: return self.r.choice([("T", Both("T")), (("list", "T"), Both("List<T>"))])
        return self.type(d.module, d.order)

    def type(self, m, before, variables=()):
        r = self.r
        found = self.usable(m, ("record", "enum"), before, variables)
        if found and r.random() < .55:
            d, ref = r.choice(found)
            if d.open: d, ref = (used := self.use(d)), ref + f"<{used.to}>"
            if r.random() < .25: return ("list", d), Both("List<", "List<") + ref + ">"
            return d, ref
        return r.choice([("Int", Both("Int")), ("Text", Both("Text")), ("Int", Both("Int"))])

    def declare(self, d):
        r, m = self.r, d.module
        head = Both("", "private " if d.private else "")
        name = Both(d.long, d.name) + ("<T>" if d.open else "")
        if d.what == "record":
            d.fields = [(f, *self.part(d)) for f in r.sample(FIELDS, r.randint(1, 4))]
            code = head + "record " + name + " { " + join([Both(f + ": ") + ref for f, _, ref in d.fields], ", ") + " }"
        elif d.what == "enum":
            d.variants = [(v, [(f, *self.part(d)) for f in r.sample(FIELDS, r.choice([0, 0, 1, 2]))]) for v in r.sample(VARIANTS, r.randint(1, 4))]
            # Only values need a type.
            if d.open and not any(values for _, values in d.variants): d.variants[0][1].append(("item", "T", Both("T")))
            code = head + "enum " + name + " { " + join([Both(v) + ("(" + join([Both(f + ": ") + ref for f, _, ref in values], ", ") + ")" if values else "") for v, values in d.variants], " ") + " }"
        elif d.what == "const":
            d.type = r.choice(["Int", "Text", "Sum"])
            value = Both(str(r.randint(0, 99))) if d.type == "Int" else Both(f'"text {r.randint(0, 99)}"') if d.type == "Text" else Both(f"[{r.randint(1, 9)}, 2].len + {r.randint(0, 9)}")
            code = head + "const " + name + ("" if d.type != "Sum" else ": Int") + " = " + value
            if d.type == "Sum": d.type = "Int"
        else:
            names = r.sample(LOCALS, r.randint(1, 3))
            d.parameters = [(n, *self.type(m, d.order, names)) for n in names]
            d.result = "Int"
            generic = "<T>" if d.what == "generic" else ""
            if generic: d.parameters[0] = (names[0], "T", Both("T"))
            code = head + "fn " + name + generic + "(" + join([Both(n + ": ") + ref for n, _, ref in d.parameters], ", ") + ") -> Int {\n" + self.body(m, d.order, {n: t for n, t, _ in d.parameters}) + "}"
        self.code[d] = code

    def fill(self):
        """Default values for some fields of the records. They can use every constant."""
        self.constants = len(self.all)
        for d in self.all:
            if d.what != "record": continue
            self.scope, self.names, self.m, self.before = {}, {}, d.module, d.order
            parts = []
            for f, t, ref in d.fields:
                part, value = Both(f + ": ") + ref, self.value(t, 1) if self.r.random() < .35 and t not in ("T", ("list", "T")) else None
                if value is not None: d.defaults.add(f); part = part + " = " + value
                parts.append(part)
            self.code[d] = Both("", "private " if d.private else "") + "record " + Both(d.long, d.name) + ("<T>" if d.open else "") + " { " + join(parts, ", ") + " }"
        self.constants = 0

    def body(self, m, before, variables):
        r = self.r
        # All names of the function count from its start, because a variable hides a module everywhere in it.
        fresh = [n for n in LOCALS if n not in variables and r.random() < .4]
        names = dict.fromkeys(list(variables) + fresh)
        self.scope, self.names, self.m, self.before = dict(variables), names, m, before
        code = Both("    var sum9 = 0\n")
        for n in fresh:
            k = r.random()
            if k < .5:
                t, _ = self.type(m, before, names)
                value = self.value(t, 2)
                if value is None: t, value = "Int", Both("5")
                code += Both(f"    {r.choice(['let', 'var'])} {n} = ") + value + "\n"
                self.scope[n] = t
            elif k < .7:
                self.scope[n] = "Int"
                code += Both(f"    for {n} in 0..{r.randint(0, 3)} {{ sum9 += ") + self.value("Int", 2) + " }\n"
                del self.scope[n]
            else:
                enums = [d for d, _ in self.usable(m, ("enum",), before, names)]
                if not enums: continue
                d = self.use(r.choice(enums))
                value = self.value(d, 1)
                if value is None: continue
                code += Both("    match ") + value + " {\n"
                for v, values in d.variants:
                    ref = self.ref(m, d.base if d.open else d, names, True)
                    arm = (ref + "." + v) if ref and r.random() < .4 else Both(v)
                    # The variables of an arm may have any name that is free here.
                    free = [x for x in LOCALS if x not in names]
                    bound = r.sample(free, len(values)) if len(free) >= len(values) and not any(w in free for w, _ in m.uses) else [f"b{i}" for i in range(len(values))]
                    for x, (_, t, _) in zip(bound, values): self.scope[x] = t
                    self.names = {**names, **dict.fromkeys(bound)}
                    code += Both("        ") + arm + ("(" + ", ".join(bound) + ")" if values else "") + " { sum9 += " + self.value("Int", 2) + " }\n"
                    self.names = names
                    for x in bound: del self.scope[x]
                code += "    }\n"
        # Nothing may use some of the variables, and a module can have the same name as one of them.
        for n in fresh:
            if n in self.scope: code += f"    let _ = {n}\n"
        return code + "    return sum9 + " + self.value("Int", 3) + "\n"

    def value(self, t, depth):
        r = self.r
        ways = [n for n, x in self.scope.items() if x == t]
        if ways and r.random() < .4: return Both(r.choice(ways))
        fields = [Both(f"{n}.{f}") for n, x in self.scope.items() if isinstance(x, Declaration) and x.what == "record" for f, ft, _ in x.fields if ft == t]
        if fields and r.random() < .5: return r.choice(fields)
        if isinstance(t, tuple):
            items = [self.value(t[1], depth - 1) for _ in range(r.randint(1, 2))]
            return None if None in items else Both("[") + join(items, ", ") + "]"
        if isinstance(t, Declaration):
            ref = self.ref(self.m, t, self.names, value=t.what == "enum")
            if ref is None: return Both(ways[0]) if ways else fields[0] if fields else None
            # A part that has the type settles it.
            bare = self.ref(self.m, t.base, self.names, value=t.what == "enum") if t.open and r.random() < .5 else None
            if t.what == "record":
                given = [(f, self.value(ft, depth - 1)) for f, ft, _ in t.fields if f not in t.defaults or r.random() < .5]
                # In front of {} a variable, a constant or an enum goes before a type or a module of its name.
                if not given and ref.b.split(".")[0] in set(self.names) | {x.name for x in self.m.declarations if x.what in ("const", "enum")}: given = [(f, self.value(ft, depth - 1)) for f, ft, _ in t.fields[:1]]
                r.shuffle(given)
                return None if any(p is None for _, p in given) else (bare if bare and any(x == "T" and f == g for f, x, _ in t.base.fields for g, _ in given) else ref) + " { " + join([Both(f + ": ") + p for f, p in given], ", ") + " }"
            v, values = r.choice(t.variants)
            parts = [self.value(ft, depth - 1) for _, ft, _ in values]
            if None in parts: return None
            return (bare if bare and any(x == "T" for w, parts in t.base.variants if w == v for _, x, _ in parts) else ref) + "." + v + ("(" + join([(Both(f + ": ") if r.random() < .3 else Both("")) + p for (f, _, _), p in zip(values, parts)], ", ") + ")" if values else "")
        if t == "Text":
            texts = [ref for d, ref in self.usable(self.m, ("const",), self.constants or self.before, self.names, True) if d.type == "Text"]
            if texts and r.random() < .5: return r.choice(texts)
            if depth > 0 and r.random() < .3: return Both("intText(") + self.value("Int", depth - 1) + ")"
            return Both(f'"t{r.randint(0, 9)}"')
        k = r.random()
        if depth > 0 and k < .55:
            calls = self.usable(self.m, ("fn", "generic"), self.before, self.names)
            if calls:
                d, ref = r.choice(calls)
                types = [r.choice(["Int", "Text"]) if ft == "T" else ft for _, ft, _ in d.parameters]
                args = [self.value(x, depth - 1) for x in types]
                if None not in args:
                    # Behind a variable of the same name < compares.
                    if d.what == "generic" and ref.b not in self.names and r.random() < .5: return ref + f"<{types[0]}>(" + join(args, ", ") + ")"
                    if "." not in ref.b and types[0] != "Int" and r.random() < .5: return (args[0] if args[0].b[0] != "[" else Both("(") + args[0] + ")") + "." + ref + "(" + join(args[1:], ", ") + ")"
                    if d.what == "fn" and types == ["Int"] and r.random() < .4: return Both("[1, 2].map(") + ref + ").len"
                    return ref + "(" + join(args, ", ") + ")"
        if k < .7:
            numbers = [ref for d, ref in self.usable(self.m, ("const",), self.constants or self.before, self.names, True) if d.type == "Int"]
            if numbers: return r.choice(numbers)
        if k < .8 and depth > 0: return Both("(") + self.value("Int", depth - 1) + r.choice([" + ", " - ", " * "]) + self.value("Int", depth - 1) + ")"
        if k < .85 and depth > 0:
            free = [x for x in LOCALS if x not in self.scope and x in self.names]
            if free:
                x = r.choice(free)
                self.scope[x] = "Int"
                code = Both(f"[1, 2].{r.choice(['sum', 'map'])}({x} => ") + self.value("Int", depth - 1) + ")"
                del self.scope[x]
                return code + (".len" if ".map(" in code.a.split("=>")[0] else "")
        if k < .9: return self.value("Text", depth - 1) + ".len"
        return Both(str(r.randint(0, 99)))

    def start(self):
        lines = Both("")
        self.scope, self.names, self.m, self.before = {}, {}, self.main, len(self.all)
        for _ in range(6): lines += Both("    print(") + self.value("Int", 3) + ")\n"
        self.last = Both("fn main() {\n") + lines + "}\n"

    def files(self, unique):
        found = {}
        for m in self.modules:
            up = "../" * m.path.count("/")
            text = "".join(f"use {s}\n" for s in m.standard)
            for word, x in m.uses:
                path = "./" + up + x.path if not up else up + x.path
                if self.number(m, x) % 3 == 0 and x.path not in STANDARD: path = x.path
                text += f"use {path}" + ("" if x.path.split("/")[-1] == word else " as " + word) + "\n"
            parts = [self.code[d] for d in m.declarations] + ([self.last] if m is self.main else [])
            found[m.path + ".duo"] = text + "".join((p.a if unique else p.b) + "\n" for p in parts)
        return found

    # A path from the root of the program works when no file nearer has it.
    def number(self, m, x):
        folder = m.path.rpartition("/")[0]
        near = (folder + "/" if folder else "") + x.path
        return 1 if any(y.path == near and y is not x for y in self.modules) else m.number + x.number


class Both:
    """The same piece of a program with unique and with shared names."""
    def __init__(self, a, b=None): self.a, self.b = a, a if b is None else b
    def __add__(self, x): return Both(self.a + x.a, self.b + x.b) if isinstance(x, Both) else Both(self.a + x, self.b + x)
    def __radd__(self, x): return Both(x + self.a, x + self.b)


def join(parts, by):
    out = Both("")
    for i, p in enumerate(parts): out += (by if i else "") + p
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=30)
    a = p.parse_args()
    compiler = os.environ.get("DUORYN", str(ROOT / "duoryn"))
    rng, end, count, wrong, refused, alike = random.Random(a.seed), time.monotonic() + a.seconds, 0, 0, 0, 0

    def write(folder, files):
        for path, text in files.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text)

    with tempfile.TemporaryDirectory() as place:
        while time.monotonic() < end and wrong < 5:
            seed = rng.randrange(2 ** 60)
            program = Program(seed)
            folder = pathlib.Path(place) / "p"
            shutil.rmtree(folder, ignore_errors=True)
            results = []
            for unique in (True, False):
                write(folder, program.files(unique))
                out = pathlib.Path(place) / "app"
                out.unlink(missing_ok=True)
                done = subprocess.run([compiler, "build", str(folder / "main.duo"), "-o", str(out)], capture_output=True, text=True, timeout=60)
                results.append(out.read_bytes() if done.returncode == 0 else done.stderr)
            count += 1
            problem = None
            if isinstance(results[0], str): problem = "the program with unique names does not build: " + results[0]
            elif isinstance(results[1], str): problem = "shared names: " + results[1]
            elif results[0] != results[1]:
                printed = []
                for data in results:
                    out.unlink(missing_ok=True)
                    out.write_bytes(data)
                    out.chmod(0o755)
                    done = subprocess.run([str(out)], capture_output=True, timeout=60)
                    printed.append((done.returncode, done.stdout, done.stderr))
                if printed[0] != printed[1]: problem = f"shared names print {printed[1]}, unique names {printed[0]}"
            else: alike += 1
            if problem is None:
                # One name that means nothing in a file must be refused there.
                m = program.r.choice(program.modules)
                names = [n for n in SHARED if program.meaning(m, n) in (None, "unclear") and any(d.name == n for d in program.all)]
                if names:
                    name = program.r.choice(names)
                    d = next(d for d in program.all if d.name == name)
                    use = {"record": f"fn last9(x: {name}) {{ }}", "enum": f"fn last9(x: {name}) {{ }}", "const": f"fn last9() -> Int {{ return {name} + 1 }}"}.get(d.what, f"fn last9() -> Int {{ return {name}(1) }}")
                    files = program.files(False)
                    files[m.path + ".duo"] += use + "\n"
                    write(folder, files)
                    done = subprocess.run([compiler, "check", str(folder / "main.duo")], capture_output=True, text=True, timeout=60)
                    want = "stands in several modules" if program.meaning(m, name) == "unclear" else "it is private in"
                    builtin = name in OPERATIONS
                    refused += 1
                    if done.returncode != 1 or want not in done.stderr and not builtin or name not in done.stderr: problem = f"{name} in {m.path}.duo should be refused: {want}, but got status {done.returncode} {done.stderr}"
            if problem:
                wrong += 1
                keep = pathlib.Path(tempfile.gettempdir()) / f"names-{seed}"
                shutil.rmtree(keep, ignore_errors=True)
                write(keep / "unique", program.files(True))
                write(keep / "shared", program.files(False))
                print("WRONG", keep, problem.strip()[:600])
    print(f"names shard {a.seed}: {count} programs, {alike} the same executable, {refused} refused names, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
