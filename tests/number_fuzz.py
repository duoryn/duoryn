#!/usr/bin/env python3
"""Read and write Floats. Python says what each text means and which digits belong to each Float.

The first round has the decimal numbers of up to 18 digits that lie closest to
the middle between two Floats, for every power of ten. A result that is only
almost exact fails there.

    python3 -B tests/number_fuzz.py --seed 1 --seconds 60
"""
import argparse, decimal, os, pathlib, random, re, struct, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
PROGRAM = """record Box { x: Float }
fn main() uses console, input {
    while true {
        match readLine().getOr(None) {
            Some(line) {
                let end = line.indexOf(" ")
                match parseFloat(line.slice(end + 1)) {
                    Ok(x) {
                        assert(fromJson<Box>(toJson(Box { x: x })) == Ok(Box { x: x }))
                        print(floatText(x) + " " + fixed(x, parseInt(line.slice(0, end))?))
                    }
                    Err(reason) { print(reason) }
                }
            }
            None { return }
        }
    }
}
"""


def real(bits): return struct.unpack("<d", struct.pack("<Q", bits))[0]


def written(x):
    """The text of a Float in Duoryn, with the digits of Python."""
    sign, digits, exponent = decimal.Decimal(repr(x)).as_tuple()
    text = "".join(map(str, digits)).rstrip("0")
    exponent += len(digits) - len(text)
    sign = "-" * sign
    if not text: return sign + "0"
    point = len(text) + exponent
    if not -5 <= point <= 15: return f"{sign}{text[0]}{'.' * (len(text) > 1)}{text[1:]}e{point - 1}"
    if point <= 0: return f"{sign}0.{'0' * -point}{text}"
    if point >= len(text): return sign + text + "0" * (point - len(text))
    return f"{sign}{text[:point]}.{text[point:]}"


def rounded(x, decimals):
    """The exact value with this many decimals, a half away from zero. A zero has no sign."""
    with decimal.localcontext(prec=2000, rounding=decimal.ROUND_HALF_UP):
        return f"{decimal.Decimal(x or 0.0).quantize(decimal.Decimal(1).scaleb(-decimals)):f}"


def expected(decimals, text):
    if not NUMBER.fullmatch(text): return f'expected a Float, found "{text}"'
    x = float(text)
    if x in (float("inf"), float("-inf")): return f"the number {text} does not fit a Float"
    return f"{written(x)} {rounded(x, decimals)}"


def closest(factor, modulus, most):
    """The numbers from 1 to most whose products with the factor lie closest above and below a multiple of the modulus."""
    low, at_low, high, at_high = factor % modulus, 1, modulus, 0
    while low and high:
        if low >= high:
            k = min(low // high - (low % high == 0), (most - at_low) // at_high)
            low, at_low = low - k * high, at_low + k * at_high
        else:
            k = min(high // low - (high % low == 0), (most - at_high) // at_low)
            high, at_high = high - k * low, at_high + k * at_low
        if k <= 0: break
    return [x for x in (at_low, at_high) if x]


def hardest():
    for power in range(-342, 309):
        for size in (54, 57, 60):
            # digits * 5^power against numbers of 54 bits: a Float and the half behind it.
            most, five = min(2**size, 10**18), 5**abs(power)
            if power >= 0:
                found = closest(five, 2**max(1, (most * five).bit_length() - 54), most)
            else:
                shift = five.bit_length() + 54 - size
                found = closest(2**shift % five, five, most)
            for digits in found: yield f"{digits}e{power}"


def question(r):
    kind = r.random()
    if kind < .25: return repr(real(r.getrandbits(63)))
    if kind < .4: return f"{r.randrange(10 ** r.randint(1, 18))}e{r.randint(-345, 310)}"
    if kind < .5: return f"{r.randrange(10 ** r.randint(1, 9)) / 10 ** r.randint(0, 6)}"
    if kind < .55: return repr(r.choice([2.0 ** r.randint(-1074, 1023), float(r.getrandbits(r.randint(1, 63))), real(r.randrange(4000)), 10.0 ** r.randint(-320, 308)]))
    if kind < .8:
        # The middle between two Floats, exactly or almost.
        bits = r.randrange(1, 0x7FEFFFFFFFFFFFFF)
        with decimal.localcontext(prec=1200):
            middle = (decimal.Decimal(real(bits)) + decimal.Decimal(real(bits + 1))) / 2
        _, digits, exponent = middle.as_tuple()
        text = "".join(map(str, digits))
        if r.random() < .5:
            cut = r.randint(1, len(text))
            text, exponent = text[:cut], exponent + len(text) - cut
        if r.random() < .5: text, exponent = str(max(1, int(text) + r.choice([-1, 1]))), exponent
        if r.random() < .3: text, exponent = text + "0" * r.randint(1, 900) + r.choice("01"), exponent - 0
        at = r.randint(0, len(text))
        zeros = len(text) - at
        return f"{text[:at]}.{text[at:]}e{exponent + zeros}" if r.random() < .5 else f"{text}e{exponent}"
    text = r.choice(["", "-", "+"]) + "".join(r.choice("0123456789") for _ in range(r.randint(0, 30)))
    if r.random() < .6: text += "." + "".join(r.choice("00123456789") for _ in range(r.randint(0, 30)))
    if r.random() < .5: text += r.choice("eE") + r.choice(["", "-", "+"]) + "".join(r.choice("0123456789") for _ in range(r.randint(0, 3)))
    if r.random() < .1:
        at = r.randint(0, len(text))
        text = text[:at] + r.choice("+-.eE x_,") + text[at:]
    return text


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--seconds", type=float, default=30)
    a = a.parse_args()
    r, end = random.Random(a.seed), time.monotonic() + a.seconds
    count = wrong = 0
    texts = list(hardest())
    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        (folder / "n.duo").write_text(PROGRAM)
        subprocess.run([os.environ.get("DUORYN", str(ROOT / "duoryn")), "build", folder / "n.duo", "-o", folder / "n"], check=True, stdout=subprocess.DEVNULL)
        while texts and wrong < 5:
            asked = [(r.choice([0, 1, 2, 3, 6, 17, 100]) if r.random() < .3 else 2, text) for text in texts]
            got = subprocess.run([folder / "n"], input="".join(f"{n} {text}\n" for n, text in asked).encode(), capture_output=True)
            lines = got.stdout.decode().split("\n")[:-1]
            if got.returncode or len(lines) != len(asked):
                wrong += 1
                print("STOPPED", got.stderr.decode()[:400], asked[min(len(lines), len(asked) - 1)])
                break
            for (n, text), have in zip(asked, lines):
                count += 1
                want = expected(n, text)
                # Long texts are shortened in a reason.
                if want != have and not (len(text) > 40 and not want[:1].isdigit() and want[:1] != "-" and want[:10] == have[:10]):
                    wrong += 1
                    print(f"WRONG {text[:300]} with {n} decimals\n  expected {want[:300]}\n  got      {have[:300]}")
                    if wrong >= 5: break
            texts = [question(r) for _ in range(3000)] if time.monotonic() < end else []
    print(f"number shard {a.seed}: {count} numbers, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
