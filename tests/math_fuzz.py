#!/usr/bin/env python3
"""Random numbers for every function of the module math, compared with exact values.

The exact values are worked out here with whole numbers of 260 bits and more, so
that the error of a result can be told in units of its last digit (ULP). The
documents promise less than one of them, and less than three for tan, asin, acos and atan2.
"""
import argparse, decimal, math, os, random, struct, subprocess, sys, tempfile, time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACES = 260
ONE = 1 << PLACES
LIMITS = {"tan": 3, "asin": 3, "acos": 3, "atan2": 3}
PROGRAM = """use math
fn number(word: Text) -> Float { return floatFromBits(parseInt(word).getOr(0)) }
fn main() uses input, console {
    for line in readUpTo(16777216)?.tryText()?.lines() {
        let w = line.split(" ")
        let x = number(w[1])
        let y = match w[0] {
            "exp" { exp(x) }
            "ln" { ln(x) }
            "log2" { log2(x) }
            "log10" { log10(x) }
            "sin" { sin(x) }
            "cos" { cos(x) }
            "tan" { tan(x) }
            "atan" { atan(x) }
            "asin" { asin(x) }
            "acos" { acos(x) }
            "pow" { pow(x, number(w[2])) }
            else { atan2(x, number(w[2])) }
        }
        print(floatBits(y))
    }
}
"""


def inverse_arctan(n, one):
    total = term = one // n
    k, sign = 3, -1
    while term:
        term //= n * n
        total += sign * (term // k)
        k, sign = k + 2, -sign
    return total


# pi with 1,500 bits, because the largest Floats lie more than 1,000 bits above their last quarter turn.
WIDE = 1 << 1500
PI = 4 * (4 * inverse_arctan(5, WIDE) - inverse_arctan(239, WIDE))


def wave(x):
    """The sine and the cosine of a Fraction, times ONE."""
    whole = x.numerator * WIDE // x.denominator % (2 * PI)
    turns, rest = divmod(whole + PI // 4, PI // 2)
    t = (rest - PI // 4) >> (1500 - PLACES)
    square = t * t >> PLACES
    s = term = t
    k = 1
    while term:
        term = -(term * square >> PLACES) // ((k + 1) * (k + 2))
        s += term
        k += 2
    c = term = ONE
    k = 0
    while term:
        term = -(term * square >> PLACES) // ((k + 1) * (k + 2))
        c += term
        k += 2
    return [(s, c), (c, -s), (-s, -c), (-c, s)][turns % 4]


def small(x, *parts):
    """A power series for a small x whose further parts do not count any more."""
    return sum((x ** (2 * i + 1) * Fraction(*p) for i, p in enumerate(parts)), Fraction(0))


def angle(y, x):
    """The angle of the point (x, y), both Fractions and not both zero."""
    first = Fraction(math.atan2(float(y), float(x))) if y and abs(y) > abs(x) / (1 << 40) or x < 0 else Fraction(0)
    if not first: return small(y / x, (1, 1), (-1, 3), (1, 5), (-1, 7))
    s, c = wave(first)
    return first + small(Fraction(y * c - x * s, x * c + y * s), (1, 1), (-1, 3), (1, 5))


def root(x):
    """The square root of a Fraction, with some 300 bits."""
    bits = max(0, 600 - (x.numerator.bit_length() - x.denominator.bit_length()))
    bits += bits % 2
    return Fraction(math.isqrt((x.numerator << bits) // x.denominator), 1 << bits // 2)


def exact(kind, a, b):
    x = Fraction(a)
    if kind in ("sin", "cos", "tan"):
        if abs(x) < Fraction(1, 1 << 40):
            if kind == "cos": return 1 - x * x / 2
            return small(x, (1, 1), (-1, 6), (1, 120)) if kind == "sin" else small(x, (1, 1), (1, 3), (2, 15))
        s, c = wave(x)
        return Fraction(s, ONE) if kind == "sin" else Fraction(c, ONE) if kind == "cos" else Fraction(s, c)
    if kind == "atan": return angle(x, Fraction(1))
    if kind == "atan2": return angle(x, Fraction(b))
    if kind == "asin": return angle(x, root(1 - x * x)) if abs(x) >= Fraction(1, 1 << 40) else small(x, (1, 1), (1, 6), (3, 40))
    if kind == "acos": return angle(root(1 - x * x), x)
    d = decimal.Decimal(a)
    if kind == "exp": return Fraction(d.exp())
    if kind == "pow": return Fraction((d.ln() * decimal.Decimal(b)).exp())
    if kind == "log10": return Fraction(d.log10())
    return Fraction(d.ln()) if kind == "ln" else Fraction(d.ln() / decimal.Decimal(2).ln())


def question(r):
    kind = r.choice(["exp", "ln", "log2", "log10", "sin", "sin", "cos", "cos", "tan", "atan", "asin", "acos", "pow", "pow", "atan2"])
    sign = r.choice([-1, 1])
    b = None
    if kind == "exp": a = r.choice([r.uniform(-745, 709.7), r.uniform(-2, 2), sign * 10 ** r.uniform(-20, 2.8)])
    elif kind in ("ln", "log2", "log10"): a = r.choice([10 ** r.uniform(-307, 308), r.uniform(0.5, 2), 1 + sign * 10 ** r.uniform(-15, -1), r.uniform(0, 1e-308) + 5e-324, 2.0 ** r.randrange(-1074, 1024)])
    elif kind in ("sin", "cos", "tan"):
        a = sign * r.choice([r.uniform(0, 7), r.uniform(0, 1e6), 10 ** r.uniform(-300, 308), 10 ** r.uniform(5.9, 6.1), r.uniform(0.7, 0.9), 10 ** r.uniform(6, 17)])
        # Close to a multiple of a quarter turn.
        if r.random() < .3: a = sign * float(Fraction(PI, WIDE) / 2 * r.randrange(1, r.choice([10, 1000, 10 ** 6, 10 ** 12, 10 ** 300]))) * (1 + r.randrange(-3, 4) * 2.0 ** -52)
        # The Float that comes closest to one of them.
        if r.random() < .01: a = sign * 6381956970095103 * 2.0 ** 797
    elif kind == "atan": a = sign * r.choice([10 ** r.uniform(-20, 20), r.uniform(0, 3)])
    elif kind in ("asin", "acos"): a = sign * r.choice([r.uniform(0, 1), 1 - 10 ** r.uniform(-16, -1), 10 ** r.uniform(-20, 0)])
    elif kind == "atan2": a, b = (r.choice([-1, 1]) * r.choice([r.uniform(1e-3, 5), 10 ** r.uniform(-100, 100)]) for _ in range(2))
    else:
        a = r.choice([10 ** r.uniform(-300, 300), r.uniform(0, 10), 1 + sign * 10 ** r.uniform(-14, -2)])
        b = r.uniform(-700, 700) / math.log(a) if a not in (0, 1) else 1.5
        if r.random() < .3: b = float(round(b))
    return kind, a, b


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--seconds", type=float, default=20)
    options.add_argument("--seed", type=int, default=random.randrange(10 ** 6))
    options = options.parse_args()
    decimal.getcontext().prec = 70
    decimal.getcontext().Emax = 999999
    decimal.getcontext().Emin = -999999
    r, end = random.Random(options.seed), time.time() + options.seconds
    worst, wrong, asked = {}, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        source, app = Path(folder, "app.duo"), Path(folder, "app")
        source.write_text(PROGRAM)
        subprocess.run([os.environ.get("DUORYN", ROOT / "duoryn"), "build", source, "-o", app], check=True, stdout=subprocess.DEVNULL)
        while time.time() < end:
            batch = [question(r) for _ in range(4000)]
            text = "".join(" ".join([kind] + [str(struct.unpack("<q", struct.pack("<d", v))[0]) for v in (a, b) if v is not None]) + "\n" for kind, a, b in batch)
            out = subprocess.run([app], input=text.encode(), capture_output=True, timeout=60)
            if out.returncode: sys.exit(out.stderr.decode())
            for (kind, a, b), line in zip(batch, out.stdout.split(), strict=True):
                got, true = struct.unpack("<d", struct.pack("<q", int(line)))[0], exact(kind, a, b)
                asked += 1
                # Beyond the largest Float the right result is infinite, and just below it may be.
                huge = Fraction(sys.float_info.max) * (1 - Fraction(1, 1 << 52))
                if math.isnan(got): error = math.inf
                elif math.isinf(got): error = 0 if abs(true) > huge and (got > 0) == (true > 0) else math.inf
                elif abs(true) > 2 * huge: error = math.inf
                else: error = float(abs(Fraction(got) - true) / Fraction(math.ulp(min(float(abs(true)) if abs(true) < huge else sys.float_info.max, sys.float_info.max))))
                if error > worst.get(kind, (0,))[0]: worst[kind] = (error, a, b, got)
                if error > LIMITS.get(kind, 1):
                    wrong += 1
                    if wrong < 10: print("wrong", kind, repr(a), repr(b), "gives", repr(got), "with an error of", error)
    print(f"math seed {options.seed}: {asked} results, {wrong} wrong, largest error in units of the last digit: " + ", ".join(f"{k} {v[0]:.2f}" for k, v in sorted(worst.items())))
    sys.exit(wrong > 0)


if __name__ == "__main__":
    main()
