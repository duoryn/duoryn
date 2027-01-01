#!/usr/bin/env python3
"""Random programs with enums and records. Python computes what they must print.

Every program declares its own enums and records, many of them with type
parameters, shows their values through match, changes copies while the old
values stay in use, compares them, and sends values through JSON. No memory may
be left at the end.

    python3 tests/enum_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, os, pathlib, random, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORDS = ["", "a", "b", "key", "ä", "zz top", "x" * 30, "tab\t", "say \"hi\""]


def quote(s):
    return json.dumps(s, ensure_ascii=False)


# Types are texts for the simple ones, ("list", t), ("option", t), ("map", t),
# ("enum", n) and ("record", n). Values of an enum are (variant, values). Inside a
# declaration with type parameters ("param", i) is one of them, and ("form", (n, types))
# the declaration n with these types. Each such use becomes an enum or a record of its own.
class Program:
    def __init__(self, rng):
        self.r = rng
        self.forms, self.enums, self.records, self.shows, self.changes, self.lines, self.out, self.n = [], [], [], {}, {}, [], [], 0

    def name(self, start="v"):
        self.n += 1
        return f"{start}{self.n}"

    def typename(self, t):
        if isinstance(t, str): return t
        kind, inner = t
        if kind == "list": return f"List<{self.typename(inner)}>"
        if kind == "option": return f"Option<{self.typename(inner)}>"
        if kind == "map": return f"Map<Text, {self.typename(inner)}>"
        if kind == "param": return "TUV"[inner]
        if kind == "form": return self.forms[inner[0]]["name"] + "<" + ", ".join(map(self.typename, inner[1])) + ">"
        return (self.enums if kind == "enum" else self.records)[inner]["name"]

    def plain(self, n):
        return all(not v["values"] for v in self.enums[n]["variants"])

    def use(self, t, types):
        """A type of a declaration for these types of its parameters."""
        if isinstance(t, str) or t[0] in ("enum", "record"): return t
        kind, inner = t
        if kind == "param": return types[inner]
        if kind != "form": return kind, self.use(inner, types)
        form = self.forms[inner[0]]
        own = tuple(self.use(x, types) for x in inner[1])
        if own not in form["uses"]:
            table = self.enums if "variants" in form else self.records
            form["uses"][own] = ("enum" if "variants" in form else "record", len(table))
            made = {"name": f"{form['name']}<{', '.join(map(self.typename, own))}>", "form": form, "tag": form["tag"]}
            table.append(made)
            if "variants" in form: made["variants"] = [{**v, "values": [(n, self.use(x, own), alias) for n, x, alias in v["values"]]} for v in form["variants"]]
            else: made["fields"] = [(n, self.use(x, own)) for n, x in form["fields"]]
        return form["uses"][own]

    def params(self, t):
        if isinstance(t, str) or t[0] in ("enum", "record"): return set()
        if t[0] == "param": return {t[1]}
        return set().union(*map(self.params, t[1][1])) if t[0] == "form" else self.params(t[1])

    def type_of(self, kind, n, parts, wanted):
        """What stands in front of a value. Without its types when the parts or the place settle them."""
        entry = (self.enums if kind == "enum" else self.records)[n]
        if "form" not in entry: return entry["name"]
        settled = wanted or len(set().union(*map(self.params, parts))) == entry["form"]["count"]
        return entry["form"]["name"] if settled and self.r.random() < .6 else entry["name"]

    def some_type(self, depth, known, itself=None):
        r = self.r
        if itself is not None and r.random() < .3: return itself if r.random() < .6 else ("list", itself)
        k = r.random()
        if known and k < .35:
            t = r.choice(known)
            if t[0] != "form" or t[1][1]: return t
            return "form", (t[1][0], tuple(self.some_type(depth + 1, known if depth < 2 else []) for _ in range(self.forms[t[1][0]]["count"])))
        if depth < 2 and k < .5: return (r.choice(["list", "option", "map"]), self.some_type(depth + 1, known))
        return r.choice(["Int", "Bool", "Text", "Float"])

    def declare(self):
        r = self.r
        known = []
        for i in range(r.randrange(1, 5)):
            count = r.choice([0, 0, 1, 1, 2, 3])
            own = tuple(("param", j) for j in range(count))
            form = {"count": count, "uses": {}, "tag": None}
            # Every parameter stands three times among the types to choose from.
            near = known + list(own) * 3
            if i and r.random() < .35:
                fields = [(f"f{j}", self.some_type(0, near)) for j in range(r.randrange(1, 4))]
                declared = {"name": f"R{i}", "fields": fields}
                if count:
                    known.append(("form", (len(self.forms), ())))
                    self.forms.append({**form, **declared})
                else:
                    declared["fields"] = [(n, self.use(t, ())) for n, t in fields]
                    self.records.append(declared)
                    known.append(("record", len(self.records) - 1))
                continue
            t = ("form", (len(self.forms), tuple(r.sample(own, count)))) if count else ("enum", len(self.enums))
            simple = not count and r.random() < .35
            variants = []
            for j in range(r.choice([1, 2, 2, 3, 4, 5, 12])):
                values = []
                if not simple and r.random() < .7:
                    for k in range(r.randrange(1, 4)):
                        # The first variant ends every recursion.
                        values.append((f"a{k}", self.some_type(0, near, t if j else None), f"j {k}" if r.random() < .2 else None))
                variants.append({"name": f"V{j}" if r.random() < .8 else f"Longer{j}", "values": values, "json": f"v-{j}" if r.random() < .3 else None})
            declared = {"name": f"E{i}", "variants": variants, "tag": r.choice([None, None, "kind"])}
            if count:
                if not any(v["values"] for v in variants): variants[-1]["values"].append(("a0", own[0], None))
                known.append(("form", (len(self.forms), ())))
                self.forms.append({**form, **declared})
            else:
                self.enums.append(declared)
                for v in variants: v["values"] = [(n, self.use(x, ()), alias) for n, x, alias in v["values"]]
                known.append(t)
        # What the program works with: every plain declaration, and every other one for some types.
        self.known = [t for t in known if t[0] != "form"]
        for t in known:
            if t[0] == "form":
                for _ in range(r.randrange(1, 3)):
                    types = [self.some_type(1, known) for _ in range(self.forms[t[1][0]]["count"])]
                    # A value of a long type would be longer than any program.
                    self.known.append(self.use(("form", (t[1][0], tuple(x if len(self.typename(x)) < 30 else "Text" for x in types))), ()))
        text = ""
        own = lambda form: form["name"] + ("<" + ", ".join("TUV"[:form["count"]]) + ">" if "count" in form else "")
        for rec in [x for x in self.forms + self.records if "fields" in x and "form" not in x]: text += f"record {own(rec)} {{ " + ", ".join(f"{n}: {self.typename(t)}" for n, t in rec["fields"]) + " }\n"
        for e in [x for x in self.forms + self.enums if "variants" in x and "form" not in x]:
            text += f"enum {own(e)}" + (f' as "{e["tag"]}"' if e["tag"] else "") + " {\n"
            for v in e["variants"]:
                text += "    " + v["name"]
                if v["values"]: text += "(" + ", ".join(f"{n}: {self.typename(t)}" + (f' as "{alias}"' if alias else "") for n, t, alias in v["values"]) + ")"
                text += (f' as "{v["json"]}"' if v["json"] else "") + "\n"
            text += "}\n"
        return text + "".join(map(self.again, self.forms))

    def again(self, form):
        """A generic function that takes a value apart and makes the same one again."""
        types = "<" + ", ".join("TUV"[:form["count"]]) + ">"
        name = lambda: form["name"] + (types if self.r.random() < .5 else "")
        head = f"fn again{form['name']}{types}(x: {form['name']}{types}) -> {form['name']}{types} {{\n"
        if "fields" in form: return head + f"    return {name()} {{ " + ", ".join(f"{n}: x.{n}" for n, _ in form["fields"]) + " }\n}\n"
        arms = ""
        for v in form["variants"]:
            names = "(" + ", ".join("own" + n for n, _, _ in v["values"]) + ")" if v["values"] else ""
            arms += f"        {v['name']}{names} {{ return {name()}.{v['name']}{names} }}\n"
        return head + "    match x {\n" + arms + "    }\n}\n"

    def value(self, t, depth=0, wanted=False):
        """A random value: its source text and its model."""
        r = self.r
        # A value with many parts ends soon.
        self.room = 300 if depth == 0 else self.room - 1
        if self.room < 0: depth = 9
        if t == "Int": x = r.choice([0, 1, -1, 42, r.randrange(-10 ** 6, 10 ** 6), 2 ** 62]); return str(x), x
        if t == "Bool": x = r.random() < .5; return str(x).lower(), x
        if t == "Text": x = r.choice(WORDS); return quote(x), x
        if t == "Float": x = r.choice([0.5, 2.25, 10.0, 0.125]); return repr(x), x
        kind, inner = t
        if kind == "list":
            items = [self.value(inner, depth + 1, wanted) for _ in range(r.randrange(0, 4) if depth < 4 else 0)]
            if not items: return f"emptyList<{self.typename(inner)}>()", []
            return "[" + ", ".join(i[0] for i in items) + "]", [i[1] for i in items]
        if kind == "option":
            if depth > 4 or r.random() < .4: return f"None<{self.typename(inner)}>()", None
            a, b = self.value(inner, depth + 1, wanted)
            return f"Some({a})", (b,)
        if kind == "map":
            text, model = f"emptyMap<Text, {self.typename(inner)}>()", {}
            for _ in range(r.randrange(0, 3) if depth < 4 else 0):
                k, (a, b) = r.choice("pqrs"), self.value(inner, depth + 1)
                text, model[k] = f'{text}.put("{k}", {a})', b
            return text, model
        if kind == "record":
            rec = self.records[inner]
            name = self.type_of(kind, inner, [ft for _, ft in rec["form"]["fields"]] if "form" in rec else [], wanted)
            parts = [(n, self.value(ft, depth + 1, wanted or name == rec["name"])) for n, ft in rec["fields"]]
            return name + " { " + ", ".join(f"{n}: {p[0]}" for n, p in parts) + " }", [p[1] for _, p in parts]
        e = self.enums[inner]
        v = r.randrange(len(e["variants"])) if depth < 4 else 0
        values = e["variants"][v]["values"]
        name = self.type_of(kind, inner, [vt for _, vt, _ in e["form"]["variants"][v]["values"]] if "form" in e else [], wanted)
        parts = [self.value(vt, depth + 1, wanted or name == e["name"]) for _, vt, _ in values]
        named = r.random() < .3
        text = f"{name}.{e['variants'][v]['name']}"
        if values: text += "(" + ", ".join((f"{n}: " if named else "") + p[0] for (n, _, _), p in zip(values, parts)) + ")"
        return text, (v, [p[1] for p in parts])

    # What the generated functions print for a value.
    def shown(self, t, x):
        if t == "Int": return str(x)
        if t == "Bool": return "yes" if x else "no"
        if t == "Text": return f"<{x}>"
        if t == "Float": return str(int(x)) if x == int(x) else repr(x)
        kind, inner = t
        if kind == "list": return "[" + "".join(self.shown(inner, i) + ";" for i in x) + "]"
        if kind == "option": return "none" if x is None else "some " + self.shown(inner, x[0])
        if kind == "map": return "{" + "".join(f"{k}={self.shown(inner, v)};" for k, v in x.items()) + "}"
        if kind == "record": return "(" + "".join(self.shown(ft, v) + ";" for (_, ft), v in zip(self.records[inner]["fields"], x)) + ")"
        v, values = x
        hidden = self.shows[t][1].get(v, set())
        return self.enums[inner]["variants"][v]["name"] + "(" + "".join(("?" if i in hidden else self.shown(vt, y)) + ";" for i, ((_, vt, _), y) in enumerate(zip(self.enums[inner]["variants"][v]["values"], values))) + ")"

    def show(self, t, code):
        """An expression that shows the value of an expression."""
        if t == "Int": return f"intText({code})"
        if t == "Bool": return f"yes({code})"
        if t == "Text": return f'"<" + {code} + ">"'
        if t == "Float": return f"floatText({code})"
        if t not in self.shows: self.make_show(t)
        return f"{self.shows[t][0]}({code})"

    def make_show(self, t):
        r, name = self.r, self.name("show")
        entry = self.shows[t] = [name, {}, ""]
        kind, inner = t
        head = f"fn {name}(x: {self.typename(t)}) -> Text {{\n"
        if kind == "list": body = f'    var out = "["\n    for item in x {{ out = out + {self.show(inner, "item")} + ";" }}\n    return out + "]"\n'
        elif kind == "option":
            arms = [f'Some(item) {{ return "some " + {self.show(inner, "item")} }}', 'None { return "none" }']
            r.shuffle(arms)
            body = "    match x {\n        " + "\n        ".join(arms) + "\n    }\n"
        elif kind == "map":
            body = '    var out = "{"\n    let values = x.values()\n    var i = 0\n    for k in x.keys() {\n' + f'        out = out + k + "=" + {self.show(inner, "values[i]")} + ";"\n        i += 1\n    }}\n    return out + "}}"\n'
        elif kind == "record":
            body = '    var out = "("\n' + "".join(f'    out = out + {self.show(ft, "x." + n)} + ";"\n' for n, ft in self.records[inner]["fields"]) + '    return out + ")"\n'
        else: body = self.show_enum(t, entry)
        entry[2] = head + body + "}\n"

    def show_enum(self, t, entry):
        r, e = self.r, self.enums[t[1]]
        style = r.randrange(3)
        order = list(range(len(e["variants"])))
        r.shuffle(order)
        lines = ['    var out = ""']
        if style == 2: lines.append("    let before = x.name")
        empty = [v for v in order if not e["variants"][v]["values"]]
        together = set(empty) if len(empty) > 1 and r.random() < .6 else set()
        last = together if together and r.random() < .5 else set()
        arms = []
        for v in order:
            variant = e["variants"][v]
            if v in together: continue
            label = (e.get("form", e)["name"] + "." if r.random() < .2 else "") + variant["name"]
            parts = [f'"{variant["name"]}("']
            if variant["values"]:
                names = []
                for i, (n, vt, _) in enumerate(variant["values"]):
                    if r.random() < .12:
                        names.append("_"); entry[1].setdefault(v, set()).add(i); parts.append('"?;"')
                    else:
                        names.append(self.name("p")); parts.append(self.show(vt, names[-1]) + ' + ";"')
                label += "(" + ", ".join(names) + ")"
            arms.append((label, " + ".join(parts + ['")"'])))
        if together:
            label = "else" if last else ", ".join(e["variants"][v]["name"] for v in empty)
            at = len(arms) if last else r.randrange(len(arms) + 1)
            arms.insert(at, (label, 'x.name + "()"'))
        lines.append("    match x {")
        for label, code in arms:
            lines.append(f"        {label} {{ " + (f"return {code}" if style == 0 else f"out = {code}") + " }")
        lines.append("    }")
        if style == 0: return "\n".join(lines[1:]) + "\n"
        if style == 2: lines.append('    if !out.startsWith(before) || x.name != before { return "wrong name" }')
        return "\n".join(lines) + "\n    return out\n"

    # A function that changes every part it can reach in place.
    def change(self, t, code):
        if t not in self.changes: self.make_change(t)
        return f"{self.changes[t][0]}({code})"

    def make_change(self, t):
        name = self.name("change")
        entry = self.changes[t] = [name, ""]
        typename = self.typename(t)
        if t == "Int": body = "    return x % 1000 + 1\n"
        elif t == "Bool": body = "    return !x\n"
        elif t == "Text": body = '    return x + "+"\n'
        elif t == "Float": body = "    return x * 2.0\n"
        elif t[0] == "list":
            body = f"    var out = x\n    for i in 0..out.len {{ out[i] = {self.change(t[1], 'out[i]')} }}\n    if out.len > 0 {{ out.push(out[0]) }}\n    return out\n"
        elif t[0] == "option": body = f"    match x {{\n        Some(item) {{ return Some({self.change(t[1], 'item')}) }}\n        None {{ return x }}\n    }}\n"
        elif t[0] == "map": body = f"    var out = x\n    let values = x.values()\n    var i = 0\n    for k in x.keys() {{\n        out.put(k, {self.change(t[1], 'values[i]')})\n        i += 1\n    }}\n    return out\n"
        elif t[0] == "record":
            rec = self.records[t[1]]
            body = "    var out = x\n" + "".join(f"    out.{n} = {self.change(ft, 'out.' + n)}\n" for n, ft in rec["fields"]) + "    return out\n"
        else:
            e = self.enums[t[1]]
            count = len(e["variants"])
            body = "    match x {\n"
            for v, variant in enumerate(e["variants"]):
                if variant["values"]:
                    names = [self.name("p") for _ in variant["values"]]
                    parts = ", ".join(self.change(vt, n) for n, (_, vt, _) in zip(names, variant["values"]))
                    body += f"        {variant['name']}({', '.join(names)}) {{ return {self.type_of('enum', t[1], [], True)}.{variant['name']}({parts}) }}\n"
                else:
                    other = next((w % count for w in range(v + 1, v + 1 + count) if not e["variants"][w % count]["values"]), v)
                    body += f"        {variant['name']} {{ return {self.type_of('enum', t[1], [], True)}.{e['variants'][other]['name']} }}\n"
            body += "    }\n"
        entry[1] = f"fn {name}(x: {typename}) -> {typename} {{\n{body}}}\n"

    def changed(self, t, x):
        if t == "Int": return (abs(x) % 1000) * (1 if x >= 0 else -1) + 1
        if t == "Bool": return not x
        if t == "Text": return x + "+"
        if t == "Float": return x * 2
        kind, inner = t
        if kind == "list":
            out = [self.changed(inner, i) for i in x]
            return out + out[:1]
        if kind == "option": return None if x is None else (self.changed(inner, x[0]),)
        if kind == "map": return {k: self.changed(inner, v) for k, v in x.items()}
        if kind == "record": return [self.changed(ft, v) for (_, ft), v in zip(self.records[inner]["fields"], x)]
        variants = self.enums[inner]["variants"]
        v, values = x
        if variants[v]["values"]: return (v, [self.changed(vt, y) for (_, vt, _), y in zip(variants[v]["values"], values)])
        return (next((w % len(variants) for w in range(v + 1, v + 1 + len(variants)) if not variants[w % len(variants)]["values"]), v), [])

    def json(self, t, x):
        if t in ("Int", "Bool"): return str(x).lower()
        if t == "Text": return quote(x)
        if t == "Float": return str(int(x)) if x == int(x) else repr(x)
        kind, inner = t
        if kind == "list": return "[" + ",".join(self.json(inner, i) for i in x) + "]"
        if kind == "option": return "null" if x is None else self.json(inner, x[0])
        if kind == "map": return "{" + ",".join(quote(k) + ":" + self.json(inner, v) for k, v in x.items()) + "}"
        if kind == "record": return "{" + ",".join(quote(n) + ":" + self.json(ft, v) for (n, ft), v in zip(self.records[inner]["fields"], x)) + "}"
        e = self.enums[inner]
        variant = e["variants"][x[0]]
        own = quote(variant["json"] or variant["name"])
        if self.plain(inner): return own
        parts = [quote(e["tag"] or "type") + ":" + own] + [quote(alias or n) + ":" + self.json(vt, y) for (n, vt, alias), y in zip(variant["values"], x[1])]
        return "{" + ",".join(parts) + "}"

    def shuffled(self, text):
        """The same JSON with the fields of every object in another order."""
        def turn(x):
            if isinstance(x, dict):
                items = [(k, turn(v)) for k, v in x.items()]
                if all(len(k) > 1 for k in x): self.r.shuffle(items)
                if self.r.random() < .3 and any(k in ("type", "kind") for k in x): items.insert(self.r.randrange(len(items) + 1), ("other", [1, {"type": 2}]))
                return dict(items)
            return [turn(i) for i in x] if isinstance(x, list) else x
        return json.dumps(turn(json.loads(text)), ensure_ascii=self.r.random() < .5, separators=self.r.choice([(",", ":"), (", ", ": "), (" , ", " :\n")]))

    def nested_option(self, t, seen=None):
        """JSON cannot tell Some(None) from None, wherever the type holds one."""
        seen = seen if seen is not None else set()
        if isinstance(t, str) or t in seen: return False
        kind, inner = t
        seen.add(t)
        if kind == "option": return not isinstance(inner, str) and inner[0] == "option" or self.nested_option(inner, seen)
        if kind in ("list", "map"): return self.nested_option(inner, seen)
        if kind == "record": return any(self.nested_option(ft, seen) for _, ft in self.records[inner]["fields"])
        return any(self.nested_option(vt, seen) for v in self.enums[inner]["variants"] for _, vt, _ in v["values"])

    def inline(self, t, code, x, indent="    "):
        """A match right on an expression. Its arms print the parts."""
        r, e = self.r, self.enums[t[1]]
        order = list(range(len(e["variants"])))
        r.shuffle(order)
        shared = r.random() < .5
        lines = [f"match {code} {{"]
        rest = r.randrange(1, len(order)) if len(order) > 1 and r.random() < .4 else len(order)
        for v in order[:rest]:
            variant = e["variants"][v]
            names = [self.name("p") if r.random() < .8 else "_" for _ in variant["values"]]
            label = variant["name"] + ("(" + ", ".join(names) + ")" if names else "")
            parts = [self.show(vt, n) for n, (_, vt, _) in zip(names, variant["values"]) if n != "_"]
            body = " + ".join([f'"{variant["name"]} "'] + parts)
            lines.append(f"    {label} {{ print({body}) }}")
            if v == x[0]: self.out.append(variant["name"] + " " + "".join(self.shown(vt, y) for n, (_, vt, _), y in zip(names, variant["values"], x[1]) if n != "_"))
        if rest < len(order):
            lines.append('    else { print("rest") }')
            if x[0] in order[rest:]: self.out.append("rest")
        lines.append("}")
        self.lines.append(("\n" + indent).join(lines))

    def walk(self, t, code, items):
        """A loop whose arms leave it, skip the rest or go on."""
        r, e = self.r, self.enums[t[1]]
        name, count = self.name("w"), self.name("n")
        todo = {v: r.choice(["break", "continue", "add", "add"]) for v in range(len(e["variants"]))}
        lines = [f"var {count} = 0", f"for {name} in {code} {{", f"    match {name} {{"]
        for v, variant in enumerate(e["variants"]):
            names = [self.name("p") for _ in variant["values"]]
            label = variant["name"] + ("(" + ", ".join(names) + ")" if names else "")
            use = f"{count} += ({self.show(variant['values'][0][1], names[0])}).len" if names else f"{count} += 1"
            lines.append(f"        {label} {{ {use if todo[v] == 'add' else use + ' ' + todo[v]} }}")
        lines += ["    }", *([f"    {count} += 100"] if "add" in todo.values() else []), "}", f"print({count})"]
        total = 0
        for v, values in items:
            variants = e["variants"][v]["values"]
            total += len(self.shown(variants[0][1], values[0]).encode()) if variants else 1
            if todo[v] == "break": break
            if todo[v] == "add": total += 100
        self.lines.append("\n    ".join(lines))
        self.out.append(str(total))

    def look(self, t, code, x):
        """Match on the enums inside a value: fields, items and entries."""
        kind, inner = t
        if kind == "enum": self.inline(t, code, x)
        elif kind == "record":
            for (n, ft), y in zip(self.records[inner]["fields"], x):
                if not isinstance(ft, str): self.look(ft, f"{code}.{n}", y)
        elif kind == "list" and x and not isinstance(inner, str):
            i = self.r.randrange(len(x))
            self.look(inner, f"{code}[{i}]", x[i])
            if inner[0] == "enum": self.walk(inner, code, x)
        elif kind == "map" and x and not isinstance(inner, str) and inner[0] == "enum":
            k = self.r.choice(list(x))
            self.lines.append(f"match {code}.get(\"{k}\") {{ Some({self.name('g')}) {{ print({self.show(inner, 'g' + str(self.n))}) }} None {{ print(\"none\") }} }}")
            self.out.append(self.shown(inner, x[k]))

    def steps(self):
        r = self.r
        live = []
        def say(t, code, x): self.lines.append(f"print({self.show(t, code)})"); self.out.append(self.shown(t, x))
        for t in self.known * 2 + [("list", self.known[0]), ("map", self.known[-1]), ("option", self.known[0])]:
            text, x = self.value(t, wanted=True)
            name = self.name()
            self.lines.append(f"var {name}: {self.typename(t)} = {text}")
            live.append([name, t, x])
            if r.random() < .5: say(t, name, x)
        for _ in range(r.randrange(4, 24)):
            item = r.choice(live)
            name, t, x = item
            k = r.randrange(14)
            if k == 0:
                text, item[2] = self.value(t, wanted=True)
                self.lines.append(f"{name} = {text}")
            elif k == 1:
                copy = self.name()
                self.lines.append(f"var {copy} = {name}")
                live.append([copy, t, x])
            elif k in (2, 3):
                self.lines.append(f"{name} = {self.change(t, name)}")
                item[2] = self.changed(t, x)
            elif k == 4: say(t, self.change(t, name), self.changed(t, x))
            elif k == 5 and not self.nested_option(t):
                text = self.json(t, x)
                self.lines.append(f"print(toJson({name}))")
                self.out.append(text)
                again = self.name("w")
                self.lines.append(f"match fromJson<{self.typename(t)}>({quote(self.shuffled(text))}) {{ Ok({again}) {{ print({self.show(t, again)}) }} Err(reason) {{ print(reason) }} }}")
                self.out.append(self.shown(t, x))
            elif k == 6 and isinstance(t, tuple) and t[0] == "enum":
                e = self.enums[t[1]]
                self.lines.append(f"print({name}.name)")
                self.out.append(e["variants"][x[0]]["name"])
                if self.plain(t[1]):
                    text, other = self.value(t)
                    self.lines.append(f"print({name} {r.choice(['==', '!='])} {text})")
                    self.out.append(str((x[0] == other[0]) == ("==" in self.lines[-1])).lower())
                    found = self.name("w")
                    self.lines.append(f'match {e["name"]}.from({name}.name) {{ Some({found}) {{ print({found} == {name}) }} None {{ print("none") }} }}')
                    self.out.append("true")
            elif k == 7 and isinstance(t, tuple) and t[0] == "list":
                text, y = self.value(t[1], wanted=True)
                self.lines.append(f"{name}.push({text})")
                item[2] = x + [y]
            elif k == 8 and isinstance(t, tuple): self.look(t, name, x)
            elif k == 9:
                one, two = self.name(), self.name()
                self.lines.append(f"let {one} = same([{name}, {name}], 1)")
                self.lines.append(f"match {one} {{ Some({two}) {{ print({self.show(t, two)}) }} None {{ print(\"none\") }} }}")
                self.out.append(self.shown(t, x))
            elif k == 10 and isinstance(t, tuple) and t[0] == "enum":
                self.inline(t, self.change(t, name), self.changed(t, x))
            elif k == 11 and isinstance(t, tuple) and "form" in (entry := (self.enums if t[0] == "enum" else self.records)[t[1]] if t[0] in ("enum", "record") else {}):
                self.lines.append(f"{name} = again{entry['form']['name']}({name})")
            elif k == 12 and isinstance(t, tuple):
                text, y = self.value(t) if r.random() < .5 else (self.change(t, name), self.changed(t, x))
                self.lines.append(f"print({name} == {text})")
                self.out.append(str(x == y).lower())
            else: say(t, name, x)
        for name, t, x in live: say(t, name, x)

    def source(self):
        head = self.declare()
        self.steps()
        functions = "".join(s[2] for s in self.shows.values()) + "".join(c[1] for c in self.changes.values())
        return head + 'fn yes(b: Bool) -> Text {\n    if b { return "yes" }\n    return "no"\n}\nfn same<T>(xs: List<T>, i: Int) -> Option<T> {\n    if i < xs.len { return Some(xs[i]) }\n    return None\n}\n' + functions + "fn main() uses console {\n    " + "\n    ".join(self.lines) + "\n}\n"


def main():
    a = argparse.ArgumentParser(); a.add_argument("--seed", type=int, default=1); a.add_argument("--seconds", type=float, default=30); a = a.parse_args()
    duo = os.environ.get("DUORYN", ROOT / "duoryn"); end = time.time() + a.seconds; count = 0
    action = ["simulate"] if "DUORYN" not in os.environ else ["run"]
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder) / "p.duo"
        while time.time() < end:
            program = Program(random.Random(f"{a.seed}:{count}")); path.write_text(program.source())
            done = subprocess.run([duo, *action, path] + (["--json"] if action == ["simulate"] else []), capture_output=True, timeout=30)
            got = done.stdout.decode()
            left = 0
            if action == ["simulate"] and done.returncode == 0:
                memory = json.loads(done.stderr)
                left = memory["live_bytes"] + memory["metadata_bytes"]
            if done.returncode or left or got != "\n".join(program.out) + "\n":
                bad = pathlib.Path(tempfile.gettempdir()) / f"enum-fuzz-{a.seed}-{count}.duo"; bad.write_text(path.read_text())
                for i, (x, y) in enumerate(zip(got.split("\n"), "\n".join(program.out).split("\n"))):
                    if x != y: print(f"line {i + 1}:\n  got      {x[:300]}\n  expected {y[:300]}"); break
                raise SystemExit(f"{bad}: status {done.returncode}, {left} bytes left {done.stderr.decode()[:300]}")
            count += 1
    print(f"enum shard {a.seed}: {count} programs, 0 wrong")


main()
