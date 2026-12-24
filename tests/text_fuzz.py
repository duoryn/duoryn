#!/usr/bin/env python3
"""Compare the operations on texts and the order of sorted lists with Python.

Many texts repeat themselves, with parts that fit almost everywhere. They lead
a simple search into long comparisons, and the search in linear time into
every one of its branches.

    python3 -B tests/text_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, math, os, pathlib, random, subprocess, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROGRAM = """record Question {
    what: Text
    text: Text = ""
    part: Text = ""
    other: Text = ""
    n: Int = 0
    texts: List<Text> = []
    numbers: List<Option<Float>> = []
}

fn places(text: Text, part: Text) -> List<Int> {
    var found: List<Int> = []
    var at = text.indexOf(part)
    while at < text.len && found.len < 200 {
        found.push(at)
        at = text.asBytes().indexOf(part, at + 1)
    }
    return found
}

fn numbers(q: Question) -> List<Float> { return q.numbers.map(x => x.getOr(0.0 / zero())) }
fn zero() -> Float { return 0.0 }

fn answer(q: Question) -> Text {
    let t = q.text
    match q.what {
        "places" { return toJson(places(t, q.part)) }
        "contains" { return toJson(t.contains(q.part)) }
        "split" { return toJson(t.split(q.part)) }
        "replace" { return toJson(t.replace(q.part, q.other)) }
        "trim" { return toJson(t.trim()) }
        "padStart" { return toJson(t.padStart(q.n, q.part)) }
        "padEnd" { return toJson(t.padEnd(q.n, q.part)) }
        "chars" { return toJson(t.chars()) }
        "lines" { return toJson(t.lines()) }
        "sorted" { return toJson(q.texts.sorted()) }
        "numbers" { return toJson(numbers(q).sorted()) }
        "sortedBy" { return toJson(numbers(q).sortedBy(x => x * 2.0)) }
        else { return "?" }
    }
}

fn main() uses console, input {
    while true {
        match readLine().getOr(None) {
            Some(line) {
                match fromJson<Question>(line) {
                    Ok(q) { print(answer(q)) }
                    Err(reason) { print(reason) }
                }
            }
            None { return }
        }
    }
}
"""


def word(r):
    """A text of one of several shapes, often one that repeats itself."""
    kind = r.random()
    letters = r.choice(["ab", "abc", "a", "a\u00e4", "xyz ", "\u4e2d\u6587a"])
    size = r.choice([5, 40, 300, 3000]) if r.random() < .97 else 90000
    if kind < .3:
        base = "".join(r.choice(letters) for _ in range(r.randint(1, 12)))
        return (base * (size // len(base) + 1))[:size]
    if kind < .45:
        a, b = r.choice(letters), r.choice(letters)
        while len(b) < size: a, b = b, b + a
        return b[:size]
    if kind < .55:
        text = letters[0]
        while len(text) < size: text += "".join(letters[-1] if c == letters[0] else letters[0] for c in text)
        return text[:size]
    if kind < .75: return "".join(r.choice(letters) for _ in range(min(size, 3000)))
    return "".join(r.choice("abcdefgh  \t\r\n.,\u00a0\u00fc\u20ac\U0001f600\x0b\x0c\x85\u2028") for _ in range(r.randint(0, 120)))


def changed(r, text):
    """The text with a few characters exchanged."""
    for _ in range(r.choice([0, 1, 1, 2, 5])):
        if text:
            at = r.randrange(len(text))
            text = text[:at] + r.choice(["", "a", "b", "z", text[r.randrange(len(text))]]) + text[at + 1:]
    return text


def places(text, part):
    text, part, found, at = text.encode(), part.encode(), [], -1
    while len(found) < 200 and (at := text.find(part, at + 1)) >= 0: found.append(at)
    return found


def filled(text, n, part):
    missing = n - len(text)
    return (part * (missing // len(part) + 1))[:missing] if missing > 0 and part else ""


def lines(text):
    *ended, last = text.split("\n")
    return [line.removesuffix("\r") for line in ended] + [last] * bool(last)


def order(x): return (2, 0) if x is None else (1, x, math.copysign(1, x))


def question(r):
    text, kind = word(r), r.random()
    if kind < .6:
        if r.random() < .85 and text:
            size = r.choice([1, 3, 9, 20, 70, 200, 1500])
            at = r.randrange(len(text))
            part = text[at:at + size]
        else: part = word(r)[:r.choice([1, 5, 100, 2000])]
        part = changed(r, part) or "a"
        text = changed(r, text)
        if kind < .3: return {"what": "places", "text": text, "part": part}, places(text, part)
        if kind < .4: return {"what": "contains", "text": text, "part": part}, part in text
        if kind < .5: return {"what": "split", "text": text, "part": part}, text.split(part)
        other = r.choice(["", "x", part + part, "\u00fc"])
        return {"what": "replace", "text": text, "part": part, "other": other}, text.replace(part, other)
    if kind < .65: return {"what": "trim", "text": text}, text.strip(" \t\n\r\v\f")
    if kind < .7: return {"what": "chars", "text": text[:300]}, list(text[:300])
    if kind < .75: return {"what": "lines", "text": text}, lines(text)
    if kind < .85:
        text, part, n = text[:r.randint(0, 20)], r.choice(["", " ", "ab", "\u00e4", "abc", "x\u4e2d", word(r)[:5]]), r.randint(-2, 60)
        if kind < .8: return {"what": "padStart", "text": text, "part": part, "n": n}, filled(text, n, part) + text
        return {"what": "padEnd", "text": text, "part": part, "n": n}, text + filled(text, n, part)
    if kind < .93:
        texts = [text[:r.choice([0, 7, 8, 9, 100, 3000])] + word(r)[:r.randint(0, 12)] if r.random() < .8 else word(r)[:200] for _ in range(r.choice([2, 10, 60]))]
        return {"what": "sorted", "texts": texts}, sorted(texts)
    numbers = [r.choice([None, 0.0, -0.0, 1.0, -1.0, 1e308, -1e308, 5e-324, r.uniform(-9, 9), r.uniform(-1e9, 1e9)]) for _ in range(r.choice([1, 5, 30, 200]))]
    if kind < .97: return {"what": "numbers", "numbers": numbers}, sorted(numbers, key=order)
    return {"what": "sortedBy", "numbers": numbers}, sorted(numbers, key=lambda x: order(x)[:2])


def same(want, have):
    """Whether both are the same, also in the signs of zeros."""
    return want == have and (type(want) is not list or not want or type(want[0]) is not float and want[0] is not None
                             or [order(x) for x in want] == [order(x) for x in have])


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--seconds", type=float, default=30)
    a = a.parse_args()
    r, end = random.Random(a.seed), time.monotonic() + a.seconds
    count = wrong = 0
    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        (folder / "t.duo").write_text(PROGRAM)
        subprocess.run([os.environ.get("DUORYN", str(ROOT / "duoryn")), "build", folder / "t.duo", "-o", folder / "t"], check=True, stdout=subprocess.DEVNULL)
        while time.monotonic() < end and wrong < 5:
            asked = [question(r) for _ in range(1000)]
            got = subprocess.run([folder / "t"], input="".join(json.dumps(q) + "\n" for q, _ in asked).encode(), capture_output=True)
            answers = got.stdout.decode().split("\n")[:-1]
            if got.returncode or len(answers) != len(asked):
                wrong += 1
                print("STOPPED", got.stderr.decode()[:400], json.dumps(asked[min(len(answers), len(asked) - 1)][0])[:2000])
                break
            for (q, want), have in zip(asked, answers):
                count += 1
                if not have[:1] or not have[0] in '[{"tf' or not same(want, json.loads(have, parse_int=float)):
                    wrong += 1
                    print(f"WRONG {json.dumps(q)[:1500]}\n  expected {json.dumps(want)[:500]}\n  got      {have[:500]}")
                    if wrong >= 5: break
    print(f"text shard {a.seed}: {count} questions, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
