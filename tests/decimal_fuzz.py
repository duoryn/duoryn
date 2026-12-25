#!/usr/bin/env python3
"""Random numbers for every function of the module decimal, compared with exact values.

Python works out the exact values with whole numbers and fractions. Many of the
numbers have groups of nine zeros, nines or a half, because carries, borrows and
the estimates of a long division go wrong there first.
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
    assert(number(text) == x, "another form of " + text + ": " + toJson(x))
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


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--seconds", type=float, default=20)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--compiler", type=Path, default=ROOT / "duoryn")
    options = options.parse_args()
    r = random.Random(options.seed)
    stop = time.monotonic() + options.seconds
    count = 0
    with tempfile.TemporaryDirectory() as folder:
        source, program = Path(folder, "decimals.duo"), Path(folder, "decimals")
        source.write_text(PROGRAM)
        subprocess.run([options.compiler, "build", source, "-o", program], check=True, stdout=subprocess.DEVNULL)
        while time.monotonic() < stop or not count:
            asked = [question(r) for _ in range(3000)]
            done = subprocess.run([program], input="\n".join(q for q, _ in asked).encode(), capture_output=True, timeout=60)
            got = done.stdout.decode().splitlines()
            for (q, wanted), answer in zip(asked, got):
                if wanted != answer: sys.exit(f"seed {options.seed}: {q}\nwanted {wanted}\ngot    {answer}")
            if done.returncode or len(got) != len(asked): sys.exit(f"seed {options.seed}: {asked[min(len(got), len(asked) - 1)][0]}\n{done.stderr.decode()[:2000]}")
            count += len(asked)
    print(f"{count} results are exact")


if __name__ == "__main__":
    main()
