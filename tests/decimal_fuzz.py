#!/usr/bin/env python3
"""Random numbers for every function of the module decimal, compared with exact values.

Python works out the exact values with whole numbers and fractions. Many of the
numbers have groups of nine zeros, nines or a half, because carries, borrows and
the estimates of a long division go wrong there first.

Between them come random programs with the operators +, -, * and the comparisons, with
numbers in the source, with Ints where a Decimal is wanted, and with print of several values.
Python works out what each prints, also in which order the values are calculated.
"""
import argparse, math, os, random, subprocess, sys, tempfile, time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WAYS = ["HalfEven", "HalfUp", "HalfDown", "Up", "Down", "Ceiling", "Floor"]
PROGRAM = """use decimal
fn number(word: Text) -> Decimal { return match decimal(word) { Ok(x) { x } Err(reason) { stopped(reason) } } }
fn stopped(reason: Text) -> Decimal { assert(false, reason) return Decimal {} }
fn way(name: Text) -> Rounding {
    return match name {
        "HalfEven" { Rounding.HalfEven }
        "HalfUp" { Rounding.HalfUp }
        "HalfDown" { Rounding.HalfDown }
        "Up" { Rounding.Up }
        "Down" { Rounding.Down }
        "Ceiling" { Rounding.Ceiling }
        else { Rounding.Floor }
    }
}
// The text, and whether the fields are the only ones for this value.
fn shown(x: Decimal) -> Text {
    let text = decimalText(x)
    assert(number(text) == x, "another form of " + text)
    assert(toJson(x) == text, "JSON writes " + toJson(x) + " for " + text)
    for form in [text, jsonQuote(text)] {
        let read = fromJson<Decimal>(form)
        assert(read.isOk() && read.getOr(Decimal {}) == x, "JSON reads another number for " + form)
    }
    return text
}
fn main() uses input, console {
    for line in readUpTo(16777216)?.tryText()?.lines() {
        let w = line.split(" ")
        let a = number(w[1])
        print(match w[0] {
            "read" { shown(a) }
            "plus" { shown(plus(a, number(w[2]))) }
            "minus" { shown(minus(a, number(w[2]))) }
            "times" { shown(times(a, number(w[2]))) }
            "over" { shown(dividedBy(a, number(w[2]), parseInt(w[3])?, way(w[4]))) }
            "rest" { shown(remainder(a, number(w[2]))) }
            "round" { shown(rounded(a, parseInt(w[2])?, way(w[3]))) }
            "fixed" { decimalFixed(a, parseInt(w[2])?, way(w[3])) }
            "root" { shown(squareRoot(a, parseInt(w[2])?, way(w[3]))) }
            "power" { shown(raised(a, parseInt(w[2])?)) }
            "order" {
                let b = number(w[2])
                let x = decimalOrder(a)
                let y = decimalOrder(b)
                let texts = if x == y { 0 } else if [x, y].sorted()[0] == x { -1 } else { 1 }
                assert(texts == compared(a, b), "the order of the texts differs")
                assert((a == b) == (texts == 0), "== differs")
                intText(texts)
            }
            "int" { match decimalInt(a) { Ok(n) { shown(decimalOf(n)) } Err(_) { "none" } } }
            else { shares(a, w[2].split(",").map(n => parseInt(n).getOr(0)), parseInt(w[3])?).map(x => shown(x)).join(",") }
        })
    }
}
"""


def text(x):
    """All digits of a Fraction whose denominator divides a power of ten."""
    places = 0
    while x.denominator != 1:
        d = x.denominator
        places = max(places + 1, 0)
        x *= 10
        assert places < 40000 and d
    digits = str(abs(x.numerator)).rjust(places + 1, "0")
    return ("-" if x < 0 else "") + (digits[:-places] + "." + digits[-places:] if places else digits)


def rounded(x, places, way):
    scaled = x * Fraction(10) ** places
    down = math.floor(scaled)
    rest = scaled - down
    if rest:
        half = Fraction(1, 2)
        up = {"Ceiling": True, "Floor": False, "Up": x > 0, "Down": x < 0}.get(way)
        if up is None: up = rest > half or rest == half and {"HalfEven": down % 2 == 1, "HalfUp": x > 0, "HalfDown": x < 0}[way]
        down += up
    return Fraction(down) / Fraction(10) ** places


def root(x, places, way):
    """The square root, rounded from its whole part in units that are 100 times finer."""
    fine = places + 2
    scaled = x * Fraction(100) ** fine
    whole = math.isqrt(math.floor(scaled))
    exact = whole * whole == scaled
    # A digit behind all others stands for the ones that are left out.
    return rounded(Fraction(10 * whole + (not exact)) / Fraction(10) ** (fine + 1), places, way)


def number(r, long=6):
    groups = "".join(r.choice(["000000000", "999999999", "500000000", "499999999", "000000001", "%09d" % r.randrange(10 ** 9), "%09d" % r.randrange(10 ** 9)])
                     for _ in range(r.randint(1, r.choice([1, 2, 3, long]))))
    digits = groups[r.randrange(9):]
    at = r.randint(0, len(digits))
    whole = digits[:at].lstrip("0") if r.random() < .8 else digits[:at]
    word = (whole or "0") + ("." + digits[at:] if at < len(digits) else "")
    if r.random() < .3: word = str(r.randrange(10 ** r.randint(1, 6)) / 100)
    if "e" in word: word = "1"
    if r.random() < .1: word += r.choice("eE") + r.choice(["", "+", "-"]) + str(r.randrange(40))
    return r.choice(["", "-"]) + word


def value(word):
    return Fraction(word)


def question(r):
    kind = r.choice(["read", "plus", "minus", "minus", "times", "over", "over", "over", "rest", "round", "round", "fixed", "root", "power", "order", "int", "shares"])
    a, b = number(r), number(r)
    x, y = value(a), value(b)
    places, way = r.choice([r.randrange(-12, 30), r.randrange(0, 4), 9 * r.randrange(-2, 5)]), r.choice(WAYS)
    if kind == "read": return f"read {a}", text(x)
    if kind in ("plus", "minus", "times"):
        # Neighbours whose difference has almost no digits left
        if r.random() < .2: b, y = text(x), x
        return f"{kind} {a} {b}", text({"plus": x + y, "minus": x - y, "times": x * y}[kind])
    if kind in ("over", "rest"):
        if r.random() < .3: a = text(y * value(number(r, 3)) + r.choice([0, 0, 1, -1]) * Fraction(1, 10 ** r.randrange(30))); x = value(a)
        if not y: return question(r)
        if kind == "over": return f"over {a} {b} {places} {way}", text(rounded(x / y, places, way))
        whole = math.floor(abs(x) / abs(y))
        return f"rest {a} {b}", text((-1 if x < 0 else 1) * (abs(x) - whole * abs(y)))
    if kind in ("round", "fixed"):
        if r.random() < .4: x = rounded(x, places, "Down") + r.choice([1, -1]) * Fraction(1, 2) / Fraction(10) ** places; a = text(x)
        if kind == "round": return f"round {a} {places} {way}", text(rounded(x, places, way))
        places = abs(places)
        wanted = text(rounded(x, places, way))
        if places: wanted = (wanted if "." in wanted else wanted + ".") + "0" * (places - len(wanted.partition(".")[2]))
        return f"fixed {a} {places} {way}", wanted
    if kind == "root":
        x = abs(x)
        if r.random() < .5:
            # The square of a short number, or just beside it: the root then has many zeros or nines
            x = x * x
            if r.random() < .5: x = abs(x + r.choice([1, -1]) * Fraction(1, 10 ** r.randrange(20, 90)))
        places = r.choice([places, r.randrange(0, 60)])
        return f"root {text(x)} {places} {way}", text(root(x, places, way))
    if kind == "power":
        n = r.randrange(12)
        return f"power {a} {n}", text(x ** n)
    if kind == "order":
        if r.random() < .3: y = x + r.choice([0, 1, -1]) * Fraction(1, 10 ** r.randrange(30)); b = text(y)
        return f"order {a} {b}", str((x > y) - (x < y))
    if kind == "int":
        if r.random() < .5: x = Fraction(r.choice([-2 ** 63, 2 ** 63 - 1, 2 ** 63, -2 ** 63 - 1, r.randrange(-2 ** 63, 2 ** 63)])); a = text(x)
        return f"int {a}", text(x) if x.denominator == 1 and -2 ** 63 <= x < 2 ** 63 else "none"
    places = r.choice([0, 2, 2, 3, 9, 12])
    x = rounded(x, places, "Down")
    weights = [r.choice([0, 1, 1, r.randrange(100), r.randrange(10 ** 15)]) for _ in range(r.randint(1, 9))]
    if not sum(weights): weights[0] = 1
    units, total = int(abs(x) * 10 ** places), sum(weights)
    parts = [divmod(units * w, total) for w in weights]
    out = [p[0] for p in parts]
    for i in sorted(range(len(parts)), key=lambda i: -parts[i][1])[:units - sum(out)]: out[i] += 1
    assert sum(out) == units
    return f"shares {text(x)} {','.join(map(str, weights))} {places}", ",".join(text((-1 if x < 0 else 1) * Fraction(n, 10 ** places)) for n in out)


HEAD = """use decimal
const RATE: Decimal = 0.19
const DEBT: Decimal = -1_000.50
record Item { name: Text price: Decimal = 12.50 }
fn said(x: Decimal, word: Text) -> Decimal { print(word) return x }
fn told(x: Int, word: Text) -> Int { print(word) return x }
fn same<T>(x: T) -> T { return x }
fn total<T>(items: List<T>, start: T) -> T { var all = start for x in items { all += x } return all }
fn using(x: Decimal, f: fn(Decimal) -> Decimal) -> Decimal { return f(x) }
fn some(x: Decimal, there: Bool) -> Option<Decimal> { return if there { Some(x) } else { None } }
fn below(a: Decimal, b: Decimal) -> Bool noalloc uses none { return a < b || a == b && 0 == 1 }
"""


class Program:
    """A random program and the lines that it has to print. Each expression is its code and
    a function that works out the value, which writes down what the calls print."""

    def __init__(self, r):
        self.r, self.names, self.whole, self.lines, self.out, self.n = r, [], [], [], [], 0
        self.names += [("RATE", Fraction(19, 100)), ("DEBT", Fraction(-10005, 10))]

    def literal(self):
        """A number in the source, without a sign."""
        r = self.r
        word = r.choice([str(r.randrange(20)), str(r.randrange(10 ** 6)), f"{r.randrange(100)}.{r.randrange(1000):03}", f"0.{r.randrange(10 ** 12):012}",
                         number(r).lstrip("-"), f"{r.randrange(1, 10)}.{r.randrange(100)}e{r.choice(['', '+', '-'])}{r.randrange(25)}", "0", "1", "0.1", "1.0", "0.000"])
        if r.random() < .05:
            n = r.randrange(2 ** r.randrange(1, 63))
            return hex(n), Fraction(n)
        x = value(word)
        # Between two digits in front of the point
        front = len(word) - len(word.lstrip("0123456789"))
        if r.random() < .2 and front > 1:
            at = r.randrange(1, front)
            word = word[:at] + "_" + word[at:]
        return word, x

    def number(self, depth):
        """Numbers alone, which their place makes exact."""
        r = self.r
        k = r.randrange(6) if depth else 0
        if k < 3:
            word, x = self.literal()
            return word, lambda: x
        if k == 3: code, f = self.number(0); return f"-{code}", lambda: -f()
        a, f = self.number(depth - 1)
        if k == 4: return f"({a})", f
        return self.binary((a, f), self.number(depth - 1))

    def entire(self):
        """An Int that is no number in the source. Beside a Decimal it becomes one."""
        r = self.r
        n = r.choice([0, 1, -1, 2 ** 63 - 1, -2 ** 63 + 1, 10 ** 9, -10 ** 18, r.randrange(-100, 100), r.randrange(-2 ** 63 + 1, 2 ** 63)])
        k = r.randrange(5)
        if k == 0 or not self.whole:
            word = f"i{r.randrange(100)}"
            return f'told({n}, "{word}")', lambda: self.out.append(word) or Fraction(n)
        if k == 1: n = r.randrange(5); return f'"{"x" * n}".len', lambda: Fraction(n)
        name, x = r.choice(self.whole)
        if k == 2: return f"-{name}", lambda: -x
        return name, lambda: x

    def mixed(self, depth):
        """Ints and numbers in the source, for a place that wants a Decimal."""
        r = self.r
        if not depth or r.random() < .3: return self.entire() if r.random() < .6 else self.number(0)
        if r.random() < .2:
            code, f = self.mixed(depth - 1)
            return "-" + (code if simple(code) and code[0] != "-" else f"({code})"), lambda: -f()
        return self.binary(self.mixed(depth - 1), self.mixed(depth - 1))

    def binary(self, left, right):
        op = self.r.choice("+-*")
        (a, f), (b, g) = left, right
        if self.r.random() < .5: a = f"({a})"
        # Without parentheses the text would mean something else.
        elif op == "*" and not simple(a): a = f"({a})"
        if not simple(b): b = f"({b})"

        def run():
            x = f(); y = g()
            return x + y if op == "+" else x - y if op == "-" else x * y
        return f"{a} {op} {b}", run

    def exact(self, depth, wanted=True):
        """A Decimal. Where nothing says that one is wanted, not all of it can be numbers."""
        r = self.r
        if wanted and r.random() < .35: return self.number(min(depth, 2)) if r.random() < .5 else self.mixed(min(depth, 2))
        if not depth or r.random() < .1:
            name, x = r.choice(self.names)
            return name, lambda: x
        k = r.randrange(23)
        if k == 20:
            # The Decimal comes last, and the number before it learns from it that it is exact.
            i, f = self.entire(); x = Fraction(r.randrange(1, 1000), 8); b, g = self.exact(depth - 1, False)
            first, second = r.choice("+-*"), r.choice("+-*")
            if not simple(b): b = f"({b})"

            def run():
                n, y = f(), g()
                at = lambda op, a, b: a + b if op == "+" else a - b if op == "-" else a * b
                return at(first, n, x * y) if second == "*" and first != "*" else at(second, at(first, n, x), y)
            return f"({i} {first} {float(x)} {second} {b})", run
        if k > 20:
            parts = [self.exact(depth - 1, i > 0) for i in range(r.randrange(1, 5))]; at = r.randrange(len(parts)); down = r.random() < .5

            def run(): return sorted([f() for _, f in parts], reverse=down)[at]
            return f"[{', '.join(c for c, _ in parts)}].{'sortedBy(x => -x)' if down else 'sorted()'}[{at}]", run
        if k > 17:
            name = r.choice(["min", "max"])
            sides = [self.exact(depth - 1, False), r.choice([lambda: self.number(r.randrange(3)), self.entire, lambda: self.exact(depth - 1, False)])()]
            dotted = simple(sides[0][0]) and sides[0][0][0] != "-" and r.random() < .3
            if not dotted and r.random() < .5: sides.reverse()
            (a, f), (b, g) = sides

            def run(): x = f(); y = g(); return min(x, y) if name == "min" else max(x, y)
            return f"{a}.{name}({b})" if dotted else f"{name}({a}, {b})", run
        if k == 17: a, f = self.exact(depth - 1, False); return f"abs({a})", lambda: abs(f())
        if k < 6:
            sides = [self.exact(depth - 1, False), r.choice([lambda: self.number(r.randrange(3)), self.entire, lambda: self.exact(depth - 1, False)])()]
            if r.random() < .5: sides.reverse()
            return self.binary(*sides)
        if k == 6: code, f = self.exact(depth - 1, False); return "-" + (code if simple(code) and code[0] != "-" else f"({code})"), lambda: -f()
        if k == 7:
            code, f = self.exact(depth - 1); word = f"s{r.randrange(100)}"

            def run(): x = f(); self.out.append(word); return x
            return f'said({code}, "{word}")', run
        if k == 8:
            c, h = self.truth(depth - 1); a, f = self.exact(depth - 1, False); b, g = self.exact(depth - 1)
            return f"(if {c} {{ {a} }} else {{ {b} }})", lambda: f() if h() else g()
        if k == 9:
            a, f = self.exact(depth - 1); c, h = self.truth(0); b, g = self.exact(depth - 1)

            def run(): x = f(); return x if h() else g()
            return f"some({a}, {c}).getOr({b})", run
        if k == 10: a, f = self.exact(depth - 1, False); return f"same({a})", f
        if k == 11:
            parts = [self.exact(depth - 1, i > 0) for i in range(r.randrange(1, 4))]; b, g = self.exact(depth - 1)

            def run(): xs = [f() for _, f in parts]; return g() + sum(xs)
            return f"total([{', '.join(c for c, _ in parts)}], {b})", run
        if k == 12:
            a, f = self.exact(depth - 1); word, x = self.literal(); op = r.choice("+-*")
            inside = f"x {op} {word}" if r.random() < .5 else f"{word} {op} x"
            sign = -1 if op == "-" and inside[0] != "x" else 1

            def run(): y = f(); return y * x if op == "*" else y + x if op == "+" else sign * (y - x)
            return f"using({a}, x => {inside})", run
        if k == 13:
            a, f = self.exact(depth - 1); return f'Item {{ name: "a", price: {a} }}.price', f
        if k == 14: return 'Item { name: "b" }.price', lambda: Fraction(25, 2)
        if k == 15:
            # decimal takes a Text, an Int or a Float, and numbers in the source are exact in there too.
            way = r.randrange(4)
            if way == 0: a, f = self.number(r.randrange(3))
            elif way == 1: n = r.randrange(-10 ** r.randrange(1, 18), 10 ** 18); a, f = f'told({n}, "w")', lambda: self.out.append("w") or Fraction(n)
            elif way == 2: n = r.choice([0.1, 0.1 + 0.2, 1e-7, 1e22, 123456.789, r.random()]); a, f = f"abs({n!r})", lambda: Fraction(repr(n))
            else: word = number(r); a, f = f'"{word}"', lambda: value(word)
            # Only a Text and a Float can fail.
            return f"decimal({a})" if way < 2 else f"decimal({a}).getOr(77)", f
        parts = [self.exact(depth - 1, i > 0) for i in range(r.randrange(1, 4))]
        a, x = self.literal()
        return f"[{', '.join(c for c, _ in parts)}].sum(x => {a} * x)", lambda: sum(x * y for y in [f() for _, f in parts])

    def truth(self, depth):
        r = self.r
        k = r.randrange(8) if depth else r.randrange(4)
        if k == 7:
            (a, f), (b, g) = self.truth(depth - 1), self.truth(depth - 1)
            if r.random() < .5: return f"({a} && {b})", lambda: f() and g()
            return f"({a} || {b})", lambda: f() or g()
        a, f = self.exact(depth, False)
        if k == 6:
            parts = [self.exact(0, i > 0) for i in range(r.randrange(1, 4))]

            def run(): xs = [g() for _, g in parts]; return f() in xs
            return f"[{', '.join(c for c, _ in parts)}].contains({a})", run
        # The same number again in another form is as likely as any other.
        b, g = r.choice([lambda: self.number(r.randrange(3)), self.entire, lambda: self.exact(depth, False)])()
        if r.random() < .3:
            name, x = r.choice(self.names)
            a, f, b, g = name, lambda: x, plain(r, x), lambda: x
        if k == 5: return f"below({a}, {b})", lambda: f() < g()
        if r.random() < .5: a, f, b, g = b, g, a, f
        op = r.choice(["==", "!=", "<", "<=", ">", ">="])

        def run():
            x = f(); y = g()
            return {"==": x == y, "!=": x != y, "<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
        return f"{a} {op} {b}", run

    def shown(self):
        """An argument of print, and its text."""
        r, k = self.r, self.r.randrange(9)
        if k < 4: a, f = self.exact(3, False); return a, lambda: text(f())
        if k == 4: a, f = self.truth(2); return a, lambda: str(f()).lower()
        if k == 5:
            n, word = r.choice([0, 7, -2 ** 63 + 1, 2 ** 63 - 1, r.randrange(-1000, 1000)]), f"t{r.randrange(100)}"

            def run(): self.out.append(word); return str(n)
            return f'told({n}, "{word}")', run
        if k == 6: x = r.choice([0.5, -1.25, 0.1 + 0.2, 1e300, 1e-7, 123456.789]); return repr(x), lambda: repr(x).replace("e+", "e").replace("e-0", "e-")
        if k == 7: w = r.choice(["", "a", "ä b", "x" * 30]); return f'"{w}"', lambda: w
        # Around the 4096 bytes that a line without a joined text can have
        n = r.choice([100, r.randrange(3900, 4120), 9000]); return f'"y".repeat({n})', lambda: "y" * n

    def source(self):
        r = self.r
        changing = []
        for i in range(r.randrange(4)):
            n = r.choice([0, 1, 3, 2 ** 63 - 1, -2 ** 63 + 1, r.randrange(-10 ** 6, 10 ** 6)])
            self.lines.append(f"let n{i} = {n}")
            self.whole.append((f"n{i}", Fraction(n)))
        for _ in range(r.randrange(4, 14)):
            k = r.randrange(10)
            if k < 3:
                self.n += 1
                name, word = f"v{self.n}", r.choice(["let", "var"])
                typed = r.random() < .5
                a, f = self.exact(3, typed)
                x = f()
                self.lines.append(f"{word} {name}{': Decimal' if typed else ''} = {a}")
                self.names.append((name, x))
                if word == "var": changing.append(name)
            elif k < 5 and changing:
                name = r.choice(changing)
                x = dict(self.names)[name]
                a, f = self.exact(2)
                op = r.choice(["", "+", "-", "*"])
                y = f()
                y = {"": y, "+": x + y, "-": x - y, "*": x * y}[op]
                # What repeated products make would soon take all the time.
                if y.numerator.bit_length() + y.denominator.bit_length() > 4000: return None
                self.lines.append(f"{name} {op}= {a}")
                self.names = [(n, y if n == name else z) for n, z in self.names]
            elif k == 5:
                a, f = self.truth(2)
                yes = f()
                self.lines.append(f"assert(({a}) == {str(yes).lower()})" if r.random() < .5 or not yes or "&&" in a or "||" in a else f"assert({a})")
            else:
                values = [self.shown() for _ in range(r.choice([0, 1, 1, 2, 3, 4, r.randrange(17)]))]
                self.lines.append(f"print({', '.join(a for a, _ in values)})")
                words = [f() for _, f in values]
                self.out.append(" ".join(words))
        # Each name is used at least once.
        for name, x in self.whole: self.lines.append(f"print({name})")
        self.out += [text(x) for _, x in self.whole]
        for name, _ in self.names[2:]: self.lines.append(f"print({name})")
        self.out += [text(x) for _, x in self.names[2:]]
        return HEAD + "fn work() {\n    " + "\n    ".join(self.lines) + '\n}\nfn main() {\n    work()\n    assert(memoryLive() == 0, "memory stays")\n}\n'


def simple(code):
    """Whether an operand stands together without parentheses around it."""
    depth = 0
    for i, c in enumerate(code):
        if c in "([{": depth += 1
        if c in ")]}": depth -= 1
        if c == " " and not depth: return False
    return True


def plain(r, x):
    """A number of the source with this value, which can have zeros at its end."""
    word = text(x)
    if r.random() < .5: word += ("" if "." in word else ".") + "0" * r.randrange(1, 12)
    return word


def programs(r, compiler, folder, many):
    """Run some random programs. The answer is their number."""
    path = Path(folder, "program.duo")
    for _ in range(many):
        program = Program(r)
        source = program.source()
        if source is None: continue
        path.write_text(source)
        done = subprocess.run([compiler, "run", path], capture_output=True, timeout=60)
        got, wanted = done.stdout.decode().split("\n"), program.out + [""]
        if not done.returncode and got == wanted: continue
        line = next((i for i, (a, b) in enumerate(zip(got, wanted)) if a != b), min(len(got), len(wanted)) - 1)
        kept = Path(tempfile.gettempdir(), f"decimal-fuzz-{os.getpid()}.duo")
        kept.write_text(source)
        sys.exit(f"{kept}: line {line + 1}\nwanted {wanted[line][:300]}\ngot    {got[line][:300]}\n{done.stderr.decode()[:1000]}")
    return many


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--seconds", type=float, default=20)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--compiler", type=Path, default=ROOT / "duoryn")
    options.add_argument("--programs", action="store_true", help="only the random programs")
    options = options.parse_args()
    r = random.Random(options.seed)
    stop = time.monotonic() + options.seconds
    count = made = 0
    with tempfile.TemporaryDirectory() as folder:
        source, program = Path(folder, "decimals.duo"), Path(folder, "decimals")
        source.write_text(PROGRAM)
        subprocess.run([options.compiler, "build", source, "-o", program], check=True, stdout=subprocess.DEVNULL)
        while time.monotonic() < stop or not made:
            made += programs(r, options.compiler, folder, 10)
            if options.programs: continue
            asked = [question(r) for _ in range(3000)]
            done = subprocess.run([program], input="\n".join(q for q, _ in asked).encode(), capture_output=True, timeout=60)
            got = done.stdout.decode().splitlines()
            for (q, wanted), answer in zip(asked, got):
                if wanted != answer: sys.exit(f"seed {options.seed}: {q}\nwanted {wanted}\ngot    {answer}")
            if done.returncode or len(got) != len(asked): sys.exit(f"seed {options.seed}: {asked[min(len(got), len(asked) - 1)][0]}\n{done.stderr.decode()[:2000]}")
            count += len(asked)
    print(f"{count} results are exact, {made} programs print what they have to")


if __name__ == "__main__":
    main()
