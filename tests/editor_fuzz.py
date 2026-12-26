#!/usr/bin/env python3
"""Random tests of the language server.

Real programs of this repository are opened, cut and changed at random places, as if somebody
were typing, with questions in between. Every request must get exactly one well-formed answer
within a few seconds, and the server must stay alive. In programs without errors the answers
must also agree with each other and with the compiler:

- nothing is shown as an error,
- the declaration of a name is one of its uses, and all its uses lead to the same declaration,
- after a rename the program still compiles, and the same number of places has the new name.
"""
import argparse
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time

from editor_client import Editor, changed, position, spot

ROOT = Path(__file__).resolve().parents[1]
SLOWEST = 20
WORDS = ["fn", "let", "var", "if", "else", "while", "for", "in", "match", "return", "record", "enum", "const", "test", "use", "private", "uses", "as",
         "Int", "Text", "List<", "Option<Int>", "Some(", "None", "Ok(", "Err(", "=>", "->", "..", "==", "!=", "+=", "{", "}", "(", ")", "[", "]", ",", ":", ".",
         "\"", "\\", "//", "///", "\n", "\n\n", " ", "0", "1.5", "1e", "9999999999999999999999", "ü", "€", "😀", "\r\n", "\t", "main", "x", "?", "&&", "||", "!", "-"]
KINDS = ["hover", "definition", "completion", "signatureHelp", "references", "documentHighlight", "prepareRename", "rename", "documentSymbol", "formatting"]


def programs():
    """Sets of files, the entry file first."""
    sets = []
    for path in sorted((ROOT / "examples").glob("*.duo")) + sorted((ROOT / "tests").glob("*.duo")):
        text = path.read_text()
        if len(text) < 60000 and ("\nfn main(" in text or text.startswith("fn main(")) and "use " not in text.replace("uses ", ""):
            sets.append({path.name: text})
    for path in sorted((ROOT / "std").glob("*.duo")):
        text = path.read_text()
        if len(text) < 30000 and not text.startswith("use ") and "\nuse " not in text:
            sets.append({"main.duo": f"use own_{path.stem}\n\nfn main() {{ }}\n", f"own_{path.stem}.duo": text})
    sets.append(SMALL)
    return sets


SMALL = {
    "main.duo": '''use orders
use shop/prices as costs

/// What a customer buys.
record Basket { items: List<Item>, note: Option<Text> = None }

enum State { Open Paid(at: Int, by: Text) Lost }

const LIMIT: Int = 20

fn describe(state: State) -> Text {
    match state {
        Open { return "open" }
        Paid(at, by) { return "paid at " + intText(at) + by }
        Lost { return "lost" }
    }
}

fn largest<T>(items: List<T>, first: T) -> T {
    var best = first
    for item in items { best = item }
    return best
}

fn visit<T>(items: List<T>, body: fn(T, Int) -> Bool, done: fn() uses none) -> Int {
    var seen = 0
    for item in items { if body(item, seen) { seen += 1 } }
    done()
    return seen
}

fn cheap(items: List<Item>, allowed: fn(Item) -> Bool) -> Int {
    return visit(items, (item, at) => allowed(item) && at < LIMIT, () => { let _ = 0 })
}

fn main() {
    var basket = Basket { items: [Item { name: "a", cents: 5 }, Item { cents: 7, name: "ü😀" }] }
    basket.items.push(Item { name: "c", cents: LIMIT })
    let names = basket.items.map(item => item.name)
    let sum = basket.items.filter(item => item.cents > 5).sum(item => item.cents)
    for i in 0..names.len {
        if names[i] == "a" { print(names[i]) } else { print(orders.label(basket.items[i])) }
    }
    var counts = emptyMap<Text, Int>()
    for name in names { counts.put(name, counts.getOr(name, 0) + 1) }
    let text = if sum > 3 { "much" } else { "little" }
    print(text + intText(sum) + intText(counts.len))
    print(describe(State.Paid(costs.total(basket.items), "me")))
    print(largest([1, 2, 3], 0) + largest([4], 1))
    var finished = false
    let most = visit(names, (name, at) => {
        let long = name.len > 1
        long || at < sum
    }, () => { finished = true })
    if finished { print(most + cheap(basket.items, item => item.cents < most)) }
    match basket.note {
        Some(note) { print(note) }
        None { print("no note") }
    }
}

test "labels" {
    assert(label(Item { name: "a", cents: 1 }) == "a: 1", "label")
}
''',
    "orders.duo": '''/// A thing with its price.
record Item { name: Text, cents: Int }

private fn price(item: Item) -> Int { return item.cents }

/// The name and the price.
fn label(item: Item) -> Text {
    let cents = price(item)
    return item.name + ": " + intText(cents)
}
''',
    "shop/prices.duo": '''use ../orders

private const EXTRA = 1

/// The sum of all prices, with one cent for each.
fn total(items: List<Item>) -> Int {
    var sum = 0
    for item in items { sum += item.cents + EXTRA }
    return sum
}
'''}


def is_place(place):
    return isinstance(place, dict) and all(isinstance(place[k], int) and place[k] >= 0 for k in ("line", "character"))


def is_range(value):
    return is_place(value["start"]) and is_place(value["end"]) and \
        (value["start"]["line"], value["start"]["character"]) <= (value["end"]["line"], value["end"]["character"])


def inside(text, value):
    """Whether a range is in a text. Raises when a place is outside."""
    return position(text, value["start"]) <= position(text, value["end"]) <= len(text)


class Trial:
    def __init__(self, editor, rng, texts):
        self.editor, self.rng, self.texts = editor, rng, dict(texts)
        self.main = next(iter(texts))
        self.asked = 0

    def check(self, condition, what):
        if not condition:
            raise AssertionError(what)

    def params(self, name, place, kind):
        params = {"textDocument": {"uri": self.editor.uri(name)}, "position": spot(self.texts[name], place)}
        if kind == "references":
            params["context"] = {"includeDeclaration": self.rng.random() < 0.7}
        if kind == "rename":
            params["newName"] = self.rng.choice(["renamed_here", "main", "x", "Item", "if", "5", "", "a b", "print"])
        if kind == "formatting":
            params["options"] = {"tabSize": 4, "insertSpaces": True}
        return params

    def ask(self, name, place, kind):
        started = time.monotonic()
        result = self.editor.ask("textDocument/" + kind, self.params(name, place, kind), SLOWEST)
        self.asked += 1
        self.check(time.monotonic() - started < SLOWEST, "too slow")
        self.form(name, kind, result)
        return result

    def form(self, name, kind, result):
        """Check that an answer has the form of the protocol and stays in the text."""
        if isinstance(result, tuple):
            self.check(kind == "rename" and result[0] in (-32602, -32803) and result[1] != "", (kind, result))
            return
        if result is None:
            self.check(kind not in ("documentSymbol", "rename"), f"null for {kind}")
            return
        text = self.texts[name]
        if kind == "hover":
            self.check(result["contents"]["kind"] == "markdown" and result["contents"]["value"] and inside(text, result["range"]), result)
        elif kind == "definition":
            self.check(is_range(result["range"]) and result["uri"].startswith("file://"), result)
        elif kind == "completion":
            labels = [item["label"] for item in result["items"]]
            self.check(all(labels) and all(isinstance(item["kind"], int) for item in result["items"]), result)
        elif kind == "signatureHelp":
            self.check(result["signatures"] and all(p["label"] in s["label"] for s in result["signatures"] for p in s["parameters"]), result)
        elif kind == "references":
            self.check(all(is_range(x["range"]) for x in result), result)
        elif kind in ("documentHighlight", "formatting"):
            self.check(all(inside(text, x["range"]) for x in result), result)
        elif kind == "prepareRename":
            self.check(inside(text, result), result)
        elif kind == "documentSymbol":
            for item in result:
                self.check(item["name"] and inside(text, item["range"]) and inside(text, item["selectionRange"]), item)
                for child in item["children"]:
                    self.check(child["name"] and inside(text, child["range"]) and inside(text, child["selectionRange"]), child)

    def typed(self, name):
        """Change a text as somebody does who is typing, or worse."""
        rng, text = self.rng, self.texts[name]
        at = rng.randrange(len(text) + 1)
        kind = rng.random()
        if kind < 0.3:
            new, last = rng.choice(WORDS), at
        elif kind < 0.55:
            new, last = "", min(len(text), at + rng.choice([1, 1, 2, 5, 20, 200]))
        elif kind < 0.7:
            new, last = "", len(text)
        elif kind < 0.85:
            line = text.rfind("\n", 0, at) + 1
            new, last = text[line:line + rng.randrange(1, 300)], at
        else:
            new, last = "".join(rng.choice(WORDS) for _ in range(rng.randrange(1, 6))), min(len(text), at + rng.randrange(6))
        whole = text[:at] + new + text[last:]
        changes = None
        if rng.random() < 0.7:
            changes = [{"range": {"start": spot(text, at), "end": spot(text, last)}, "text": new}]
            # A place inside a line end is not one of the protocol.
            if text[at - 1:at + 1] == "\r\n" or text[last - 1:last + 1] == "\r\n":
                changes = None
        self.texts[name] = whole
        self.editor.change(name, whole, changes)

    def broken(self):
        """Damage the texts and ask at random places."""
        names = [name for name in self.texts if name in self.editor.versions]
        for _ in range(self.rng.randrange(1, 12)):
            name = self.rng.choice(names)
            if self.rng.random() < 0.6:
                self.typed(name)
            else:
                text = self.texts[name]
                self.ask(name, self.rng.randrange(len(text) + 1), self.rng.choice(KINDS))
        name = self.rng.choice(names)
        for row, column, code, message in self.editor.findings(name, SLOWEST):
            self.check(message != "", (row, column, code))

    def fine(self):
        """Ask about names of a program without errors."""
        rng, editor = self.rng, self.editor
        names = [name for name in self.texts if name in editor.versions]
        name = rng.choice(names)
        text = self.texts[name]
        # What is shown in one file depends on the texts of all others. The
        # answer to a question comes after all that one check shows.
        for other in names:
            editor.findings(other, SLOWEST)
        self.ask(name, 0, "documentSymbol")
        editor.findings(name, SLOWEST)
        # A warning, such as a private function that nothing calls, is no error.
        shown = [(d["code"], d["range"], d["message"]) for d in editor.shown[editor.uri(name)] if d["severity"] == 1]
        self.check(shown == [], f"errors in {name}: {shown}")
        for _ in range(rng.randrange(1, 5)):
            places = [i for i in range(len(text)) if (text[i].isalpha() or text[i] == "_") and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_"))]
            place = rng.choice(places)
            target = self.ask(name, place, "definition")
            hover = self.ask(name, place, "hover")
            if target is None:
                continue
            word = text[place:]
            word = word[:next((i for i, c in enumerate(word) if not (c.isalnum() or c == "_")), len(word))]
            uses = self.editor.ask("textDocument/references", {"textDocument": {"uri": editor.uri(name)}, "position": spot(text, place), "context": {"includeDeclaration": True}}, SLOWEST)
            here = {"uri": editor.uri(name), "range": {"start": spot(text, place), "end": spot(text, place + len(word))}}
            if target["range"]["start"] == target["range"]["end"]:
                continue
            what = f"{name}:{spot(text, place)['line'] + 1}:{spot(text, place)['character'] + 1} {word}"
            self.check(hover is not None, f"no hover for {what}")
            if "/std/" in target["uri"]:
                continue
            self.check(target in uses, f"the declaration of {what} is no use of it: {target} {uses}")
            self.check(here in uses, f"{what} is no use of its declaration: {here} {uses}")
            other = rng.choice(uses)
            other_name = str(Path(other["uri"][7:]).relative_to(editor.folder))
            if other_name in editor.versions:
                again = editor.ask("textDocument/definition", {"textDocument": {"uri": other["uri"]}, "position": other["range"]["start"]}, SLOWEST)
                self.check(again == target, f"the use {other} of {what} leads to {again} instead of {target}")
            if rng.random() < 0.5:
                self.renamed(name, place, what, uses)

    def renamed(self, name, place, what, uses):
        editor = self.editor
        # Only a name that starts with an underscore may stay unused.
        new = "_renamed_here" if self.texts[name][place] == "_" else "Renamed_here"
        result = editor.ask("textDocument/rename", {"textDocument": {"uri": editor.uri(name)}, "position": spot(self.texts[name], place), "newName": new}, SLOWEST)
        if what.endswith(" main") and not isinstance(result, dict):
            self.check(result == (-32803, "the program starts at main, so main keeps its name"), f"no rename of {what}: {result}")
            return
        self.check(isinstance(result, dict), f"no rename of {what}: {result}")
        self.check(sum(len(edits) for edits in result["changes"].values()) == len(uses), f"the rename of {what} changes other places")
        with tempfile.TemporaryDirectory(dir=editor.folder.parent) as folder:
            for other, text in self.texts.items():
                target = Path(folder, other)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(changed(text, result["changes"].get(editor.uri(other), [])), newline="")
            done = subprocess.run([str(editor.compiler), "check", str(Path(folder, self.main))], capture_output=True, timeout=60)
            self.check(done.returncode == 0, f"the rename of {what} breaks the program: {done.stderr.decode()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--seed", type=int, default=int(time.time()))
    parser.add_argument("--compiler", default=str(ROOT / "duoryn"))
    args = parser.parse_args()
    rng = random.Random(args.seed)
    sets = programs()
    until = time.monotonic() + args.seconds
    trials = asked = wrong = 0
    with tempfile.TemporaryDirectory(prefix="duoryn-editor-") as scratch:
        while time.monotonic() < until and wrong < 5:
            folder = Path(scratch, f"t{trials}")
            seed = rng.randrange(1 << 40)
            own = random.Random(seed)
            texts = own.choice(sets) if own.random() < 0.6 else SMALL
            for name, text in texts.items():
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(text, newline="")
            with Editor(args.compiler, folder) as editor:
                editor.compiler = args.compiler
                trial = Trial(editor, own, texts)
                history = []
                try:
                    names = [name for name in texts if own.random() < 0.7] or [own.choice(list(texts))]
                    own.shuffle(names)
                    for name in names:
                        editor.open(name, texts[name])
                    for _ in range(own.randrange(1, 4)):
                        trial.fine()
                    for _ in range(own.randrange(0, 5)):
                        trial.broken()
                        history = {name: trial.texts[name] for name in editor.versions}
                        if own.random() < 0.5:
                            for name in list(editor.versions):
                                trial.texts[name] = texts[name]
                                editor.change(name, texts[name])
                            trial.fine()
                    status, errors = editor.stop()
                    trial.check(status == 0 and errors == b"" and not editor.others, f"ended with {status}: {errors!r} {editor.others}")
                except (AssertionError, KeyError, ValueError, TypeError, IndexError, BrokenPipeError) as problem:
                    wrong += 1
                    kept = Path(tempfile.mkdtemp(prefix=f"duoryn-editor-wrong-{seed}-"))
                    for name, text in trial.texts.items():
                        (kept / name).parent.mkdir(parents=True, exist_ok=True)
                        (kept / name).write_text(text, newline="")
                    (kept / "messages.txt").write_bytes(b"\n".join(editor.sent))
                    print(f"WRONG seed {seed} ({'/'.join(texts)}): {type(problem).__name__} {str(problem)[:1500]}\n      texts in {kept}", flush=True)
                asked += trial.asked
            trials += 1
            shutil.rmtree(folder)
    print(json.dumps({"seed": args.seed, "trials": trials, "requests": asked, "wrong": wrong}))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
