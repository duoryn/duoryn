#!/usr/bin/env python3
"""Random patterns on random texts. Python's own regular expressions say what the module pattern must find.

    python3 tests/pattern_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, os, pathlib, random, re, signal, subprocess, tempfile, time
try: from re import _parser as parser
except ImportError: import sre_parse as parser
from opened import opened

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALPHABET = "abcAB01_ -.\nöß€😀"
PROGRAM = '''use ./pattern
record Question { p: Text, t: Text, new: Text }
record Answer { places: List<List<Int>>, text: Text, parts: List<Text> }
fn ask(q: Question) {
    match tryPattern(q.p) {
        Ok(ready) {
            let b = q.t.asBytes()
            let slots = 2 * ready.names.len
            // The search with a table and the one without must give the same answers.
            var plain = ready
            plain.table = patternNoTable()
            var places: List<List<Int>> = []
            var together: List<Int> = []
            var start = 0
            while start <= b.len {
                let found = patternRun(plain, b, start, slots, false)
                assert(patternPlaces(ready, b, start, slots, false) == found, "one match")
                match matchFrom(ready, q.t, start) {
                    Some(m) { assert(m.start == found[0] && m.end == found[1]) }
                    None { assert(found.len == 0) }
                }
                if found.len == 0 { start = b.len + 1 } else {
                    places.push(found)
                    together += found
                    start = patternNext(b, found[0], found[1])
                }
            }
            assert(patternRun(plain, b, 0, slots, true) == together, "all matches without a table")
            assert(patternPlaces(ready, b, 0, slots, true) == together, "all matches")
            assert(matches(ready, q.t) == (places.len > 0) && matches(plain, q.t) == (places.len > 0), "whether there is one")
            print(toJson(Answer { places: places, text: replaceMatches(ready, q.t, q.new), parts: splitMatches(ready, q.t) }))
        }
        Err(reason) { print(toJson(reason)) }
    }
}
fn main() uses input, console {
    var open = true
    while open {
        match readLine() {
            Ok(found) {
                match found {
                    Some(line) { match fromJson<Question>(line) { Ok(q) { ask(q) } Err(reason) { print(reason) } } }
                    None { open = false }
                }
            }
            Err(reason) { open = false }
        }
    }
}
'''


class Maker:
    """Writes the same pattern for Duoryn and, where the two differ, for Python."""

    def __init__(self, rng, every, lines):
        self.r = rng
        self.loose = False
        self.dot = "(?s:.)" if every else "[^\n\r\u2028\u2029]"
        # In Python only a line feed ends a line, and $ also matches before the last one.
        self.end = "(?=[\n\r\u2028\u2029]|\\Z)" if lines else "\\Z"
        self.start = "(?:(?<=[\n\r\u2028\u2029])|\\A)" if lines else "\\A"

    def atom(self, depth):
        r, k = self.r, self.r.random()
        if k < .45: return (r.choice(["a", "b", "c", "A", "0", "1", "_", " ", "-", "ö", "€", "😀", "\\.", "\\n", "\\x61", "ab", "ba", "ß"]),) * 2
        if k < .55: return ".", self.dot
        if k < .68: return (r.choice(["\\d", "\\w", "\\D", "\\W", "\\s", "\\S"]),) * 2
        if k < .8:
            parts = "".join(r.choice(["a", "b", "a-c", "0-9", "A-Z", "ö", "\\d", "\\w", "\\.", "_", "€-😀", " ", "\\n", "\\W", "\\S"]) for _ in range(r.randint(1, 3)))
            return ("[" + r.choice(["", "", "^"]) + parts + "]",) * 2
        if k < .86: return r.choice([("^", self.start), ("$", self.end), ("\\b", "\\b"), ("\\B", "(?!\\b)")])
        if depth <= 0: return "a", "a"
        a, b = self.choice(depth - 1)
        if r.random() < .3: return f"(?:{a})", f"(?:{b})"
        return f"({a})", f"({b})"

    def piece(self, depth):
        a, b = self.atom(depth)
        if a in ("^", "$", "\\b", "\\B") or self.r.random() < .55: return a, b
        more = self.r.choice(["*", "+", "?", "{2}", "{1,2}", "{0,2}", "{2,}", "{0}", "{0,}"] + ["{0,70}", "{20}", "{3,90}"] * (self.r.random() < .1)) + self.r.choice(["", "", "?"])
        # Engines disagree about an empty round of a repeated part.
        if "(" in a and parser.parse(b).getwidth()[0] == 0: self.loose = True
        return a + more, b + more

    def join(self, parts, sign):
        return tuple(sign.join(side) for side in zip(*parts)) if parts else ("", "")

    def choice(self, depth):
        r = self.r
        return self.join([self.join([self.piece(depth) for _ in range(r.randint(0 if depth < 2 else 1, 4))], "") for _ in range(r.choice([1, 1, 1, 2, 3]))], "|")


def question(rng):
    flags = rng.choice(["", "", "", "i", "m", "s", "im"])
    maker = Maker(rng, "s" in flags, "m" in flags)
    ours, theirs = maker.choice(2)
    letters = rng.choice([ALPHABET, ALPHABET, "ab", "aB0ö", "a😀 "])
    text = "".join(rng.choice(letters) for _ in range(rng.choice([0, 1, 3, 6, 12, 25, 70])))
    new = "".join(rng.choice(["x", "$1", "$1", "$2", "$&", "$$", "-", "$9", "ö", "$"]) for _ in range(rng.randint(0, 3)))
    if rng.random() < .4:
        # Mostly patterns for a whole text, as programs use them.
        theirs = maker.start + "(?:" + theirs + ")" + (maker.end if rng.random() < .6 else "")
        ours = "^(?:" + ours + ")" + ("$" if theirs.endswith(maker.end) else "")
    return {"p": (f"(?{flags})" if flags else "") + ours, "t": text, "new": new}, theirs, "i" in flags, maker.loose


def matches(p, t):
    """All matches. After an empty one the search goes on behind the next character."""
    at = 0
    while at <= len(t) and (m := p.search(t, at)):
        yield m
        at = m.end() + (m.end() == m.start())


def answer(q, theirs, fold):
    p, t = re.compile(theirs, re.ASCII | (re.IGNORECASE if fold else 0)), q["t"]
    at = [0]
    for c in t: at.append(at[-1] + len(c.encode()))
    places, text, last = [], "", 0
    for m in matches(p, t):
        places.append([at[x] if x >= 0 else -1 for g in range(p.groups + 1) for x in m.span(g)])
        text += t[last:m.start()] + re.sub(r"\$([1-9&$])", lambda d: "$" if d[1] == "$" else m[0] if d[1] == "&" else d[0] if int(d[1]) > p.groups else m[int(d[1])] or "", q["new"])
        last = m.end()
    parts, start, k = [], 0, 0
    while k < len(t):
        m = p.match(t, k)
        if m is None or m.end() == start: k += 1; continue
        parts.append(t[start:k])
        start = k = m.end()
    return {"places": places, "text": text + t[last:], "parts": parts + [t[start:]]}


def expected(*question):
    """Python needs exponential time for some patterns. Give up on those after a second."""
    signal.setitimer(signal.ITIMER_REAL, 1)
    try: return answer(*question)
    except TimeoutError: return None
    finally: signal.setitimer(signal.ITIMER_REAL, 0)


def late(*_): raise TimeoutError


def main():
    signal.signal(signal.SIGALRM, late)
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--seconds", type=float, default=30)
    a = a.parse_args()
    rng, end = random.Random(a.seed), time.monotonic() + a.seconds
    count = found = slow = wrong = 0
    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        opened(folder, "pattern")
        (folder / "p.duo").write_text(PROGRAM)
        subprocess.run([os.environ.get("DUORYN", str(ROOT / "duoryn")), "build", folder / "p.duo", "-o", folder / "p"], check=True, stdout=subprocess.DEVNULL)
        while time.monotonic() < end and wrong < 5:
            asked = [question(rng) for _ in range(2000)]
            got = subprocess.run([folder / "p"], input="".join(json.dumps(q, ensure_ascii=False) + "\n" for q, *_ in asked).encode(), capture_output=True)
            lines = got.stdout.decode().split("\n")[:-1]
            if got.returncode or len(lines) != len(asked):
                wrong += 1
                print("STOPPED", got.stderr.decode()[:400], json.dumps(asked[min(len(lines), len(asked) - 1)][0], ensure_ascii=False))
                break
            for (q, theirs, fold, loose), line in zip(asked, lines):
                have = json.loads(line)
                if isinstance(have, str) and "too large" in have: continue
                want = have if loose and isinstance(have, dict) else expected(q, theirs, fold)
                if want is None: slow += 1; continue
                count += not loose
                found += bool(want["places"])
                if want != have:
                    wrong += 1
                    print("WRONG", json.dumps(q, ensure_ascii=False), "expected", want, "got", have)
                    if wrong >= 5: break
    print(f"pattern shard {a.seed}: {count} compared, {found} with a match, {slow} too slow in Python, {wrong} wrong")
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()
