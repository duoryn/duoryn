#!/usr/bin/env python3
"""Random record types with random and damaged JSON, and random JSON pointers. Python decides what is right.

    python3 tests/json_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, os, pathlib, random, re, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAMES = ["id", "name", "a", "b", "aa", "value", "items", "next", "kind", "Total", "x1", "long_field_name_here"]
OTHER = ["e-mail", "@id", "a b", "ä", "x/y", "t~z", "type", "q\"q"]
TEXTS = ["", "a", "Ada", "ä€😀", "line\nbreak", "tab\t", "quote\"", "back\\slash", "\x01\x1f", "/", "x" * 15, "y" * 16, "z" * 17, "w" * 5000, "123", "\u007f"]


class Problem(Exception):
    pass


class Invalid(Exception):
    pass


def number(x):
    """How Duoryn writes a Float."""
    if x == 0: return "-0" if str(x)[0] == "-" else "0"
    digits, exp = f"{abs(x):.17e}".split("e")
    for p in range(17):
        t = f"{abs(x):.{p}e}"
        if float(t) == abs(x): digits, exp = t.split("e"); break
    d, e = digits.replace(".", "").rstrip("0") or "0", int(exp)
    sign = "-" if x < 0 else ""
    if e < -6 or e > 14: return sign + d[0] + ("." + d[1:] if len(d) > 1 else "") + f"e{e}"
    if e < 0: return sign + "0." + "0" * (-e - 1) + d
    if len(d) <= e + 1: return sign + d + "0" * (e + 1 - len(d))
    return sign + d[:e + 1] + "." + d[e + 1:]


class Case:
    def __init__(self, rng):
        self.r, self.records = rng, []
        for i in range(rng.randrange(1, 5)):
            fields = []
            for name in rng.sample(NAMES, rng.randrange(0 if i else 1, 7)):
                alias = rng.choice(OTHER) if rng.random() < .25 else name
                if alias in [f[1] for f in fields]: alias = name
                if alias in [f[1] for f in fields]: continue
                kind = self.type(i)
                fields.append((name, alias, kind, self.literal(kind) if rng.random() < .3 else None))
            self.records.append(fields)
        self.root = ("record", len(self.records) - 1) if rng.random() < .7 else self.type(len(self.records), 1)

    def type(self, known, depth=0):
        r = self.r
        k = r.randrange(10 if depth < 3 else 4)
        if r.random() < .1: return ("Decimal",)
        if k < 4: return [("Int",), ("Text",), ("Bool",), ("Float",)][k]
        if k < 6: return ("list", self.type(known, depth + 1))
        if k == 6: return ("option", self.type(known, depth + 1))
        if k == 7: return ("map", r.choice(["Text", "Int"]), self.type(known, depth + 1))
        if known and k == 8: return ("record", r.randrange(known))
        # A record that contains itself, inside something that may be empty.
        return ("list", ("record", known)) if known < 4 and depth == 0 and r.random() < .5 and known == len(self.records) else ("Text",)

    def literal(self, t, depth=0):
        """The code of a value, and the JSON that Duoryn writes for it."""
        r = self.r
        if t[0] == "Int": v = r.choice([0, 5, -7, 123456789]); return str(v), str(v)
        if t[0] == "Text": v = r.choice(["", "a", "ä", "quote\"", "x: 1, y"]); return json.dumps(v, ensure_ascii=False), self.plain(v)
        if t[0] == "Bool": v = r.choice(["true", "false"]); return v, v
        if t[0] == "Float": v = r.choice([0.0, 1.5, -2.25, 1e300]); return repr(v), number(v)
        if t[0] == "Decimal": v = r.choice(["0", "5", "-12.50", "0.000000001", "123456789012345678901234567890.123"]); return f'fixed("{v}")', exact(v)
        few = range(r.choice([0, 1, 2]) if depth < 3 else 0)
        if t[0] == "list":
            parts = [self.literal(t[1], depth + 1) for _ in few if t[1][0] != "record" or t[1][1] < len(self.records)]
            return "[" + ", ".join(c for c, _ in parts) + "]", "[" + ",".join(j for _, j in parts) + "]"
        if t[0] == "option":
            if not few: return f"None<{self.spell(t[1])}>()", "null"
            c, j = self.literal(t[1], depth + 1)
            return f"Some({c})", j
        if t[0] == "map":
            keys = r.sample([1, -5, 77] if t[1] == "Int" else ["a", "b c", "ü"], len(few))
            parts = [(k, *self.literal(t[2], depth + 1)) for k in keys]
            text = lambda k: str(k) if t[1] == "Int" else json.dumps(k, ensure_ascii=False)
            return f"emptyMap<{t[1]}, {self.spell(t[2])}>()" + "".join(f".put({text(k)}, {c})" for k, c, _ in parts), "{" + ",".join(self.plain(str(k)) + ":" + j for k, _, j in parts) + "}"
        given, shown = [], []
        for name, alias, ft, other in self.records[t[1]]:
            if other and r.random() < .5: j = other[1]
            else: c, j = self.literal(ft, depth + 1); given.append(f"{name}: {c}")
            shown.append(json.dumps(alias, ensure_ascii=False) + ":" + j)
        r.shuffle(given)
        return f"R{t[1]} {{ " + ", ".join(given) + " }", "{" + ",".join(shown) + "}"

    def spell(self, t):
        if t[0] == "list": return f"List<{self.spell(t[1])}>"
        if t[0] == "option": return f"Option<{self.spell(t[1])}>"
        if t[0] == "map": return f"Map<{t[1]}, {self.spell(t[2])}>"
        if t[0] == "record": return f"R{t[1]}"
        return t[0]

    def value(self, t, depth=0):
        """A plain Python value whose JSON form fits the type."""
        r = self.r
        few = r.choice([0, 1, 2, 3, 8]) if depth < 3 else 0
        if t[0] == "Int": return r.choice([0, 1, -1, 7, r.randrange(-1000, 1000), 2 ** 63 - 1, -2 ** 63, r.randrange(-2 ** 63, 2 ** 63)])
        if t[0] == "Text": return r.choice(TEXTS) if r.random() < .7 else "".join(r.choice("abc \"\\é\n") for _ in range(r.randrange(40)))
        if t[0] == "Bool": return r.random() < .5
        if t[0] == "Float": return r.choice([0.0, 1.0, -2.5, 1e-7, 1e300, 5e-324, 0.1, r.random(), r.uniform(-1e6, 1e6), float(r.randrange(10 ** 6)), 3])
        if t[0] == "Decimal":
            v = r.choice(["0", "-0", "0.10", "19.99", "-1E-7", "1e+20", "100.000", "1e10000", "1e10001", "-1e-10000", "1e-10001", "0e99999999999999999999", "9" * 19, f"{r.randrange(-10 ** 9, 10 ** 9)}.{r.randrange(10 ** 12):012}",
                          f"{r.randrange(10 ** 30)}e{r.randrange(-60, 60)}", "0." + "0" * r.randrange(30) + str(r.randrange(1, 10 ** 12))])
            return v if r.random() < .3 else Plain(v)
        if t[0] == "list": return [self.value(t[1], depth + 1) for _ in range(few)]
        if t[0] == "option": return None if r.random() < .4 else self.value(t[1], depth + 1)
        if t[0] == "map": return Pairs([(str(self.value(("Int",))) if t[1] == "Int" else self.value(("Text",)), self.value(t[2], depth + 1)) for _ in range(few)]).unique()
        pairs = [(alias, self.value(ft, depth + 1)) for _, alias, ft, other in self.records[t[1]] if ft[0] != "option" and not other or r.random() < .7]
        if r.random() < .3: r.shuffle(pairs)
        if r.random() < .2: pairs.insert(r.randrange(len(pairs) + 1), ("unknown", r.choice([None, 1, "x", [1, {"id": 2}], {"a": [[]]}])))
        return Pairs(pairs)

    def dump(self, v):
        r = self.r
        gap = (lambda: r.choice(["", "", "", " ", "\n", " \t\r\n "])) if self.loose else (lambda: "")
        if isinstance(v, Pairs): return "{" + gap() + ",".join(gap() + self.string(k) + gap() + ":" + gap() + self.dump(x) + gap() for k, x in v) + "}"
        if isinstance(v, list): return "[" + gap() + ",".join(gap() + self.dump(x) + gap() for x in v) + "]"
        if isinstance(v, Plain): return v
        if isinstance(v, str): return self.string(v)
        if isinstance(v, float) and r.random() < .3: return r.choice([repr(v), f"{v:.20e}", f"{v:E}" if float(f"{v:E}") == v else repr(v)])
        return json.dumps(v)

    def string(self, s):
        if self.loose and self.r.random() < .3:
            return '"' + "".join("".join(f"\\u{int.from_bytes(c.encode('utf-16-be')[i:i + 2], 'big'):04{self.r.choice('xX')}}" for i in range(0, len(c.encode("utf-16-be")), 2)) if self.r.random() < .4 else json.dumps(c, ensure_ascii=False)[1:-1] for c in s) + '"'
        return json.dumps(s, ensure_ascii=self.r.random() < .3)

    # What fromJson has to return, as compact JSON, or a Problem.
    def read(self, t, v, path=""):
        def outside(text): raise Problem(f"{text} at {path or 'the top level'}")
        def wrong(text):
            found = {str: "a text", list: "a list", Pairs: "an object", type(None): "null", bool: str(v).lower()}
            raise Problem(f"{text} at {path or 'the top level'}, found {found.get(type(v), 'another number')}")
        kind = t[0]
        if kind == "Int":
            if type(v) is not Whole: wrong("expected Int")
            if not -2 ** 63 <= int(v) < 2 ** 63: outside("Int outside 64 bits")
            return str(int(v))
        if kind == "Text": return self.plain(v) if type(v) is str else wrong("expected Text")
        if kind == "Bool": return ("true" if v else "false") if type(v) is bool else wrong("expected Bool")
        if kind == "Float":
            if type(v) not in (Whole, Decimal): wrong("expected Float")
            x = float(v)
            if x in (float("inf"), -float("inf")): outside("Float outside its range")
            return number(x)
        if kind == "Decimal":
            if type(v) not in (Whole, Decimal, str) or type(v) is str and not re.fullmatch(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][-+]?[0-9]+)?", v, re.A):
                if type(v) is str: raise Problem(f"expected Decimal at {path or 'the top level'}, found another text")
                wrong("expected Decimal")
            x = exact(v)
            if x is None: outside("Decimal with more than 10000 digits on one side of the point")
            return x
        if kind == "option": return "null" if v is None else self.read(t[1], v, path)
        if kind == "list":
            if type(v) is not list: wrong("expected a list")
            return "[" + ",".join(self.read(t[1], x, f"{path}/{i}") for i, x in enumerate(v)) + "]"
        if type(v) is not Pairs: wrong("expected an object")
        step = lambda name: path + "/" + name.replace("~", "~0").replace("/", "~1")
        if kind == "map":
            out = {}
            for k, x in v:
                name = k
                if t[1] == "Int":
                    raw = v.raw(k)
                    if raw is None: raise Problem(f"expected an Int as name at {step(k)}")
                    k = str(raw)
                y = self.read(t[2], x, step(name))
                if k in out: raise Problem(f"name occurs twice at {step(name)}")
                out[k] = y
            return "{" + ",".join(self.plain(k) + ":" + x for k, x in out.items()) + "}"
        fields, out = self.records[t[1]], {}
        for k, x in v:
            for i, (_, alias, ft, _) in enumerate(fields):
                if alias == k:
                    if i in out: raise Problem(f"name occurs twice at {step(k)}")
                    out[i] = self.read(ft, x, step(k))
        for i, (_, alias, ft, other) in enumerate(fields):
            if i not in out:
                if ft[0] != "option" and not other: raise Problem(f"missing value at {step(alias)}")
                out[i] = other[1] if other else "null"
        return "{" + ",".join(json.dumps(fields[i][1], ensure_ascii=False) + ":" + out[i] for i in range(len(fields))) + "}"

    @staticmethod
    def plain(s):
        short = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f"}
        return '"' + "".join(short.get(c) or (f"\\u{ord(c):04x}" if ord(c) < 32 else c) for c in s) + '"'

    def pointer(self, text):
        """The way to a random value in this text, often with a mistake."""
        r, steps, v = self.r, [], json.loads(text, object_pairs_hook=Pairs)
        while isinstance(v, list) and v and r.random() < .85:
            i = r.randrange(len(v))
            step, v = v[i] if isinstance(v, Pairs) else (str(i), v[i])
            steps.append(step.replace("~", "~0").replace("/", "~1"))
        for _ in range(r.choice([0, 0, 0, 1, 2])):
            at = r.randrange(len(steps) + 1)
            steps[at:at + r.randrange(2)] = [r.choice(["", "0", "1", "01", "-1", "12345678901", "~", "~2", "a~", "a", "none", "x" * 400, "\u00e9" * 170])]
        return "".join("/" + step for step in steps)[r.random() < .03:]

    def again(self, value, t):
        if t[0] == "record": return f"again{t[1]}({value})"
        if t[0] == "list" and t[1][0] == "record": return f"all{t[1][1]}({value})"
        return value

    def source(self):
        lines = ["use decimal", "fn fixed(text: Text) -> Decimal { return decimal(text).getOr(Decimal {}) }"]
        for i, fields in enumerate(self.records):
            lines.append(f"record R{i} {{")
            for name, alias, t, other in fields: lines.append(f"    {name}: {self.spell(t)}" + (f" as {json.dumps(alias, ensure_ascii=False)}" if alias != name else "") + (" = " + other[0] if other else ""))
            lines.append("}")
        # Every record goes through its fields once, as a program would use them.
        for i, fields in enumerate(self.records):
            lines.append(f"fn again{i}(r: R{i}) -> R{i} {{ return R{i} {{ " + ", ".join(f"{name}: {self.again('r.' + name, t)}" for name, _, t, _ in self.r.sample(fields, len(fields))) + " } }")
            lines.append(f"fn all{i}(items: List<R{i}>) -> List<R{i}> {{\n    var out = emptyList<R{i}>()\n    for item in items {{ out.push(again{i}(item)) }}\n    return out\n}}")
        return "\n".join(lines) + f"""
fn main() uses console, input {{
    while true {{
        match readLine() {{
            Ok(next) {{
                match next {{
                    Some(line) {{
                        let parts = line.split("@")
                        if parts.len == 2 {{ find(parts[1].asBytes(), parts[0].asBytes()) }} else {{ show(line.asBytes()) }}
                    }}
                    None {{ break }}
                }}
            }}
            Err(e) {{ break }}
        }}
    }}
    if memoryLive() > 100 {{ print("leak of " + intText(memoryLive())) }}
}}
fn show(line: Bytes) uses console {{
    match tryText(unhex(line)) {{
        Ok(text) {{
            match fromJson<{self.spell(self.root)}>(text) {{ Ok(v) {{ print("=" + toJson({self.again("v", self.root)})) }} Err(e) {{ print("!" + e.replace("\\n", "\\\\n")) }} }}
        }}
        Err(e) {{ print("?") }}
    }}
}}
fn find(line: Bytes, pointer: Bytes) uses console {{
    match tryText(unhex(line)) {{
        Ok(text) {{ print(told(jsonGet(text, tryText(unhex(pointer)).getOr(""))) + told(jsonRaw(text, tryText(unhex(pointer)).getOr("")))) }}
        Err(e) {{ print("?") }}
    }}
}}
fn told(r: Result<Text>) -> Text {{ return match r {{ Ok(v) {{ "=" + jsonQuote(v) }} Err(e) {{ "!" + jsonQuote(e) }} }} }}
fn unhex(line: Bytes) -> Bytes {{
    var data = bytes(line.len / 2)
    for i in 0..data.len {{ data[i] = digit(line[2 * i]) * 16 + digit(line[2 * i + 1]) }}
    return data
}}
fn digit(c: Int) -> Int {{
    if c > 96 {{ return c - 87 }}
    return c - 48
}}
"""


class Plain(str): """A number as it stands in JSON."""


def exact(text):
    """All digits of a number without an exponent, or None for too many."""
    sign, whole, part, power = re.fullmatch(r"(-?)([0-9]+)\.?([0-9]*)(?:[eE]([-+]?[0-9]+))?", text).groups()
    digits, scale = (whole + part).lstrip("0"), len(part) - max(min(int(power or 0), 10 ** 9), -10 ** 9)
    if not digits: return "0"
    if scale > 10000 or len(digits) - scale > 10000: return None
    if scale <= 0: return sign + digits + "0" * -scale
    digits = digits.rjust(scale + 1, "0")
    return sign + (digits[:-scale] + "." + digits[-scale:]).rstrip("0").rstrip(".")


class Whole(str): pass
class Decimal(str): pass


class Pairs(list):
    def unique(self):
        seen, out = set(), Pairs()
        for k, v in self:
            if k not in seen: seen.add(k); out.append((k, v))
        return out

    def raw(self, k):
        if not k or not (k[1:] if k[0] == "-" else k).isdecimal() or not k.isascii(): return None
        digits = k.lstrip("-")
        if len(k) - len(digits) > 1 or len(digits) > 1 and digits[0] == "0": return None
        return int(k) if -2 ** 63 <= int(k) < 2 ** 63 else None


def parse(text):
    def no(x): raise Invalid
    try:
        value = json.loads(text, object_pairs_hook=Pairs, parse_int=Whole, parse_float=Decimal, parse_constant=no)
        json.dumps(value, ensure_ascii=False).encode()  # half of a surrogate pair is no text
        return value
    except (ValueError, RecursionError): raise Invalid from None


def fault(data):
    """Why these bytes are no JSON, in the words of Duoryn."""
    class Stop(Exception): pass
    at = lambda p: data[p:p + 1]
    def no(p, reason): raise Stop(p, reason)
    def lacks(p, reason): no(p, reason if p < len(data) else "the text ends too early")
    def space(p): return re.compile(rb"[ \t\r\n]*").match(data, p).end()
    def text(p):
        q = p + 1
        while q < len(data):
            if at(q) == b'"': return q + 1
            if data[q] < 32: no(q, "a line end or another control character in a text needs an escape such as \\n")
            if at(q) == b"\\":
                step = re.compile(rb'\\(?:["\\/bfnrt]|u(?:[dD][89abAB][0-9a-fA-F]{2}\\u[dD][c-fC-F][0-9a-fA-F]{2}|(?![dD][89a-fA-F])[0-9a-fA-F]{4}))').match(data, q)
                if not step: no(q, "an unknown escape")
                q = step.end()
            else: q += 1
        no(p, "this text has no end")
    def digits(p, reason="expected a digit"):
        q = re.compile(rb"[0-9]*").match(data, p).end()
        return q if q > p else lacks(p, reason)
    def value(p, depth):
        c = at(p)
        if c == b'"': return text(p)
        if c in (b"[", b"{"):
            if depth == 128: no(p, "more than 128 levels")
            close = b"]" if c == b"[" else b"}"
            p = space(p + 1)
            if at(p) == close: return p + 1
            while True:
                if c == b"{":
                    if at(p) != b'"': lacks(p, "expected a name in double quotes")
                    p = space(text(p))
                    if at(p) != b":": lacks(p, "expected a colon")
                    p = space(p + 1)
                p = space(value(p, depth + 1))
                if at(p) == close: return p + 1
                if at(p) != b",": lacks(p, "expected a comma or " + close.decode())
                p = space(p + 1)
                if at(p) == close: no(p, "a comma stands in front of the end")
        word = re.compile(rb"true|false|null").match(data, p)
        if word: return word.end()
        if not re.compile(rb"[-0-9]").match(data, p): lacks(p, "a text needs double quotes" if c == b"'" else "expected a value")
        if c == b"-": p += 1
        p = p + 1 if at(p) == b"0" else digits(p)
        if at(p) == b".": p = digits(p + 1)
        if at(p) in (b"e", b"E"): p = digits(p + 1 + (at(p + 1) in (b"+", b"-")))
        return p
    try:
        p = space(value(space(0), 0))
        if p < len(data): no(p, "expected nothing more behind the value")
    except Stop as stop:
        p, reason = stop.args
        row = data.count(b"\n", 0, p) + 1
        return f"invalid JSON at byte {p}{f' in line {row}' * (row > 1)}: {reason}"
    return None


def pointed(data, pointer):
    """The value that a JSON pointer names, as text and as JSON, or the reason why there is none."""
    text, reason = data.decode(), fault(data)
    if reason: return None, reason
    read, skip = json.JSONDecoder().raw_decode, lambda p: re.compile(r"[ \t\r\n]*").match(text, p).end()
    steps = pointer.split("/")
    p, twice, problem = skip(0), False, "expected a JSON pointer such as /users/0/name, found " if steps[0] else None
    for step in steps[1:]:
        if problem: break
        if text[p] not in "{[": problem = "no value at "
        elif re.search("~(?![01])", step): problem = "expected 0 or 1 behind a ~ in the JSON pointer "
        elif text[p] == "[" and not re.fullmatch("0|[1-9][0-9]{0,9}", step): problem = "expected a number for a list in the JSON pointer "
        else:
            q, places, item, step = skip(p + 1), [], 0, step.replace("~1", "/").replace("~0", "~")
            while text[q] not in "]}":
                member = str(item)
                if text[p] == "{":
                    member, q = read(text, q)
                    q = skip(skip(q) + 1)
                if member == step: places.append(q)
                q = skip(read(text, q)[1])
                if text[q] == ",": q = skip(q + 1)
                item += 1
            twice = twice or len(places) > 1
            if places: p = places[0]
            else: problem = "no value at "
    if twice: problem = "a name occurs twice on the way to "
    if problem:
        name = pointer.encode()
        return None, problem + (pointer if len(name) <= 300 else name[:280].decode("utf8", "ignore") + "\u2026")
    v, end = read(text, p)
    return v if isinstance(v, str) else text[p:end], text[p:end]


def main():
    a = argparse.ArgumentParser(); a.add_argument("--seed", type=int, default=1); a.add_argument("--seconds", type=float, default=30); a = a.parse_args()
    duo = os.environ.get("DUORYN", ROOT / "duoryn"); finish = time.time() + a.seconds; programs = texts = good = 0
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder) / "p.duo"
        while time.time() < finish:
            r = random.Random(f"{a.seed}:{programs}"); case = Case(r); path.write_text(case.source()); inputs, wanted = [], []
            for i in range(120):
                case.loose = i % 2 == 1
                text = case.dump(case.value(case.root))
                pointer = case.pointer(text) if r.random() < .25 else None
                text = text.encode("utf-8", "surrogatepass")
                if len(text) > 100000: text = text[:100000]
                for _ in range(r.choice([0, 0, 0, 1, 1, 2])):
                    at = r.randrange(len(text) + 1); how = r.randrange(5)
                    if how == 0: text = text[:at]
                    elif how == 1: text = text[:at] + r.choice([b",", b"]", b"}", b"{", b"[", b'"', b"0", b"-", b".", b"e", b" ", b"\\", b"null", b"true", b":", b"\x00", b"1", b"\xff"]) + text[at:]
                    elif how == 2: text = text[:at] + text[at + r.choice([1, 1, 2, 5]):]
                    elif how == 3: text = text.replace(r.choice([b"1", b"true", b"null", b'""', b"[]", b"{}"]), r.choice([b"1.5", b"null", b"false", b'"x"', b"{}", b"[]", b"99999999999999999999", b"1e999"]), 1)
                    else: text = text[:at] + bytes([r.randrange(256)]) + text[at + 1:]
                inputs.append(text.hex() if pointer is None else pointer.encode().hex() + "@" + text.hex())
                try:
                    decoded = text.decode()
                    if pointer is not None:
                        got, raw = pointed(text, pointer)
                        wanted.append("!" + case.plain(raw) + "!" + case.plain(raw) if got is None else "=" + case.plain(got) + "=" + case.plain(raw))
                        continue
                    try: wanted.append("=" + case.read(case.root, parse(decoded)))
                    except Problem as e: wanted.append("!" + str(e).replace("\n", "\\n"))
                    except Invalid: wanted.append("!" + fault(text))
                except UnicodeDecodeError: wanted.append("?")
            done = subprocess.run([duo, "run", path], input="".join(t + "\n" for t in inputs).encode(), capture_output=True, timeout=30)
            got = done.stdout.decode().split("\n")[:-1]
            if len(got) > len(wanted):
                bad = pathlib.Path(tempfile.gettempdir()) / f"json-fuzz-{a.seed}-{programs}"; bad.with_suffix(".duo").write_text(case.source()); bad.with_suffix(".txt").write_text("".join(t + "\n" for t in inputs))
                raise SystemExit(f"{bad}.duo prints {len(got)} lines for {len(wanted)} texts, the last is {got[-1]}")
            for i, (g, w) in enumerate(zip(got + [""] * (len(wanted) - len(got)), wanted)):
                texts += 1; good += w[0] == "="
                # A text that is no JSON may show another problem in front of its mistake.
                if g != w and not (w.startswith("!invalid JSON") and g[:1] == "!" and not g.startswith("!invalid JSON")):
                    bad = pathlib.Path(tempfile.gettempdir()) / f"json-fuzz-{a.seed}-{programs}"; bad.with_suffix(".duo").write_text(case.source()); bad.with_suffix(".txt").write_text("".join(t + "\n" for t in inputs))
                    raise SystemExit(f"{bad}.duo, text {i}, status {done.returncode} {done.stderr[:200]}\n  got      {g[:300]}\n  expected {w[:300]}")
            if done.returncode: raise SystemExit(f"status {done.returncode}: {done.stderr[:300]}")
            programs += 1
    print(f"json shard {a.seed}: {programs} programs, {texts} texts, {good} of them valid, 0 wrong")


main()
