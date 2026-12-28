"""Independent production regressions. Runs locally with Python's standard library."""
import base64
import calendar
import collections
import concurrent.futures
import contextlib
import csv
import ctypes
import datetime
import decimal
import errno
import fcntl
import fractions
import gzip
import hashlib
import hmac
import ipaddress
import html
import http.client
import http.server
import io
import json
import math
import os
from pathlib import Path
import queue
import random
import re
import resource
import select
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

from editor_client import Editor, changed
from opened import opened
import postgres_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import runtime
DUO = ROOT / "duoryn"


class Applications(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def cli(self, *args, status=0, data=b"", env=None, seconds=15):
        result = subprocess.run([DUO, *args], cwd=self.dir, input=data,
                                timeout=seconds, capture_output=True, env=env)
        self.assertEqual(result.returncode, status,
                         (args, result.stderr[:512], result.stdout[:512]))
        return result

    def source(self, code, name="app.duo"):
        path = self.dir / name
        path.write_text(code, encoding="utf-8")
        return path

    def build(self, code):
        app = self.dir / "server"
        self.cli("build", self.source(code), "-o", app)
        return app

    def test_isolation(self):
        src = self.source('test "early" {exitProgram(0)} test "bad" {assert(false)} '
                          'test "survivor" {assert(true)}')
        output = self.cli("test", src, status=1).stdout
        for part in [b"FAIL early", b"FAIL bad", b"PASS survivor", b"1 passed, 2 failed"]:
            self.assertIn(part, output)
        src = self.source("fn main(){}")
        self.cli("test", src, status=1)
        self.cli("test", src, "--allow-empty")

    def test_diagnostics(self):
        for code in ["fn main(){emptyList<List<Missing>>()}",
                     'fn main(){Err<List<Missing>>("oops")}',
                     "record Name{} fn Name(){}",
                     "fn bad<T>(x:T){ nonsense[ }",
                     "fn main(){break}", "fn main(){continue}", "fn main(){print(1e-)}"]:
            doc = self.cli("check", self.source(code), "--json", status=1)
            self.assertFalse(json.loads(doc.stdout)["ok"], code)
        self.cli("check", self.source("fn main(){let use=1 print(use)}"))
        lint = self.cli("lint", self.source('fn main(){parseInt("7")}'), "--json", status=1)
        self.assertEqual(json.loads(lint.stdout)["error"]["code"], "E502")
        generic = ROOT / "examples/generic.duo"
        self.assertEqual(json.loads(self.cli("diff", generic, generic, "--json").stdout), {"changes":[]})
        first = self.source("record Row { item:Int } fn first<T>(v:T)->T{return v}")
        second = self.source("record Row { item:Text }", "other.duo")
        changes = json.loads(self.cli("diff", first, second, "--json", status=2).stdout)["changes"]
        self.assertEqual({c["name"] for c in changes}, {"Row", "first"})

    def test_library_scale_and_snapshots(self):
        self.cli("run", ROOT / "tests/library.duo")
        code = """fn main() {
    var m = emptyMap<Text, Text>()
    var s = emptyMap<Int, Bool>()
    var values = emptyList<Int>()
    for i in 0..20000 {
        m.put(intText(i), intText(i))
        s.put(i, true)
        values = values.push(i * 137 % 19997)
    }
    let old = s
    let prior = m
    for i in 0..10000 {
        m.remove(intText(2 * i))
        s.remove(2 * i)
    }
    for j in 0..20000 {
        assert(old.has(j) && prior.has(intText(j)))
        assert(s.has(j) == (j % 2 == 1))
        match m.get(intText(j)) {
            Some(found) { assert(found == intText(j) && j % 2 == 1) }
            None { assert(j % 2 == 0) }
        }
    }
    assert(m.len == 10000 && prior.len == 20000)
    let result = sorted(values)
    for i in 1..result.len { assert(result[i - 1] <= result[i]) }
    assert(values[1] == 137)
    print(memoryCopied())
}"""
        self.assertLess(int(self.cli("run", self.source(code)).stdout), 16000000)

    def test_known_answers(self):
        self.cli("run", ROOT / "tests/ciphers.duo")
        opened(self.dir, "tls")
        self.cli("run", self.source((ROOT / "tests/handshake.duo").read_text()))

    def test_vector_kernels(self):
        self.cli("run", ROOT / "tests/vectors.duo")
        for bad in ["dot([1.0], [2.0, 1.0])", "dot32(bytes(5),bytes(5))",
                    "dot32At(bytes(4),-1,bytes(4))", "dot32At(bytes(4),1,bytes(4))",
                    "dot32At(bytes(4),9223372036854775807,bytes(0))",
                    "dot32(bytes(4),bytes(0))", "dot32Rows(bytes(0),bytes(0)).len",
                    "dot32Rows(bytes(7),bytes(4)).len"]:
            result = self.cli("run", self.source("use math\nfn main(){print(" + bad + ")}"), status=1)
            self.assertIn(b"math.duo:3:" if bad.startswith("dot(") else b"app.duo:2:", result.stderr)
        self.cli("check", self.source("fn main(){packedDot([1],[2])}"), status=1)

    def test_format_symlink(self):
        original = "fn main(){\nprint(1)\n}\n"
        source = self.source(original)
        link = self.dir / "link.duo"
        link.symlink_to(source)
        old = self.source("preserve", "link.duo.duoryn-tmp.0")
        for _ in range(3):
            self.assertIn(b"expected a file, found a link: ", self.cli("fmt", link, status=1).stderr)
        self.assertTrue(link.is_symlink())
        self.assertEqual(source.read_text(), original)
        self.assertEqual(old.read_text(), "preserve")
        self.assertEqual(list(self.dir.glob("*.duoryn-tmp.*")), [old])
        self.cli("fmt", source)
        self.cli("fmt", source, "--check")

    def test_multiple_diagnostics(self):
        source = self.source('fn f(){pritn(7)}\nfn good(){}\nfn g(){print(missing)}')
        result = self.cli("check", source, "--all", "--json", status=1)
        errors = [json.loads(line)["error"] for line in result.stdout.splitlines()]
        self.assertEqual([e["line"] for e in errors], [1, 3])
        self.assertIn("pritn", errors[0]["message"])
        # Errors of the text and of the headers hide nothing in other functions.
        source = self.source('fn f(){pritn(7)}\nfn g(a: Real){}\nfn h(){ print("a) }\nfn i(){ print((1) }\nfn j(){\nfn k(){ print(x) }')
        errors = [json.loads(line)["error"] for line in self.cli("check", source, "--all", "--json", status=1).stdout.splitlines()]
        self.assertEqual(sorted((e["line"], e["code"]) for e in errors), [(1, "E205"), (2, "E210"), (3, "E101"), (4, "E106"), (6, "E102"), (6, "E205")])
        lines = self.cli("check", source, "--all", status=1).stderr.decode().splitlines()
        self.assertEqual(len(lines), 6)
        # A name may come from the module that is missing.
        source = self.source('use nowhere\nfn f(){pritn(7)}\nfn g(){ print(1 + "a") }')
        errors = [json.loads(line)["error"] for line in self.cli("check", source, "--all", "--json", status=1).stdout.splitlines()]
        self.assertEqual([(e["line"], e["code"]) for e in errors], [(1, "E110"), (3, "E206")])
        self.cli("check", self.source('fn main(){print(answer())} fn answer()->Int{return 3}'), "--all")

    def editor(self, **texts):
        """A client of the language server with open documents that nobody has saved."""
        client = Editor(DUO, self.dir)
        self.addCleanup(client.__exit__)
        for name, text in texts.items(): client.open(name + ".duo", text)
        return client

    SHOP = '''use orders
use time

/// What a customer buys.
record Basket { items: List<Item>, note: Text = "" }

enum State { Open Paid(at: Int) }

const LIMIT = 20

fn total(basket: Basket, extra: Int) -> Int {
    let sum = basket.items.sum(item => item.cents)
    return sum + extra
}

fn main() {
    var basket = Basket { items: [Item { name: "\u00fc\U0001f600", cents: LIMIT }] }
    basket.items.push(Item { name: "b", cents: 4 }) print("\U0001f600") print(basket.note)
    print(total(basket, 1))
    print(orders.label(basket.items[0]) + isoTime(0))
    match State.Paid(5) {
        Open { print("open") }
        Paid(when) { print(when) }
    }
}
'''
    SHOP_ORDERS = '''/// A thing with its price.
record Item { name: Text, cents: Int }

/// The name and the price.
fn label(item: Item) -> Text { return item.name + price(item) }

private fn price(item: Item) -> Text { return intText(item.cents) }
'''

    def test_editor_explains_names(self):
        e = self.editor(main=self.SHOP, orders=self.SHOP_ORDERS)
        self.assertEqual((e.findings("main.duo"), e.findings("orders.duo")), ([], []))
        for mark, code, more in [
            ("print(|total(basket", "fn total(basket: Basket, extra: Int) -> Int", ""),
            ("orders.|label(", "fn label(item: Item) -> Text", "\n\nThe name and the price.\n\nIn orders.duo"),
            ("item.|cents)", "cents: Int", "\n\nA field of Item\n\nIn orders.duo"),
            ("sum(|item =>", "item: Item", ""),
            ("cents: |LIMIT", "const LIMIT = 20", ""),
            ("    |basket.items.push", "var basket: Basket", ""),
            ("let |sum =", "let sum: Int", ""),
            ("print(basket.|note)", 'note: Text = ""', "\n\nA field of Basket"),
            ("return sum + |extra", "extra: Int", ""),
            ("record |Basket", 'record Basket { items: List<Item>, note: Text = "" }', "\n\nWhat a customer buys."),
            ("List<|Item>", "record Item { name: Text, cents: Int }", "\n\nA thing with its price.\n\nIn orders.duo"),
            ("match State.|Paid", "State.Paid(at: Int)", ""),
            ("print(|when)", "when: Int", ""),
        ]:
            with self.subTest(mark):
                self.assertEqual(e.at("hover", "main.duo", mark)["contents"], {"kind": "markdown", "value": "```duoryn\n" + code + "\n```" + more})
        self.assertIn("```duoryn\nfn isoTime(millis: Int) -> Text\n```\n\nText such as 2026-", e.at("hover", "main.duo", "|isoTime(0)")["contents"]["value"])
        self.assertIn("items.push(value: T) -> List<T>", e.at("hover", "main.duo", "items.|push")["contents"]["value"])
        # Columns count units of UTF-16.
        self.assertEqual(e.at("hover", "main.duo", 'print(basket.|note)')["range"],
                         {"start": e.place("main.duo", "print(basket.|note)"), "end": e.place("main.duo", "print(basket.note|)")})
        for mark in ["|match State", "\"|open\"", "|// ", "[|0]"]:
            if mark.replace("|", "") in self.SHOP: self.assertIsNone(e.at("hover", "main.duo", mark), mark)

        def leads(mark, name="main.duo"):
            found = e.at("definition", name, mark)
            return found and (Path(found["uri"]).name, found["range"]["start"]["line"] + 1, found["range"]["start"]["character"] + 1)
        for mark, target in [("print(|total(basket", ("main.duo", 11, 4)), ("orders.|label(", ("orders.duo", 5, 4)), ("|orders.label(", ("orders.duo", 1, 1)),
                             ("use |orders", ("orders.duo", 1, 1)), ("item.|cents)", ("orders.duo", 2, 27)), ("=> |item.cents", ("main.duo", 12, 32)),
                             ("State.|Paid(5)", ("main.duo", 7, 19)), ("|State.Paid(5)", ("main.duo", 7, 6)), ("print(|when)", ("main.duo", 23, 14)),
                             ("cents: |LIMIT", ("main.duo", 9, 7)), ("{ |items: [", ("main.duo", 5, 17)), ("|print(\"open", None), ("basket.items.|push", None)]:
            with self.subTest(mark): self.assertEqual(leads(mark), target)
        self.assertEqual(leads("+ |price(item)", "orders.duo"), ("orders.duo", 7, 12))
        # The modules of the compiler stand beside it.
        clock = (ROOT / "std/time.duo").read_text().split("\n")
        name, row, column = leads("|isoTime(0)")
        self.assertEqual((name, clock[row - 1][column - 1:].startswith("isoTime(millis")), ("time.duo", True))
        self.assertEqual(e.stop(), (0, b""))

    def test_editor_completes(self):
        e = self.editor(main=self.SHOP, orders=self.SHOP_ORDERS)

        def offers(after, typed, kind="completion"):
            text = self.SHOP.replace(after, after + typed.replace("|", ""), 1)
            e.change("main.duo", text)
            return e.at(kind, "main.duo", after + typed if "|" in typed else after + typed + "|")

        def labels(after, typed): return [item["label"] for item in sorted(offers(after, typed)["items"], key=lambda item: item["sortText"])]
        line = "    print(total(basket, 1))\n"
        self.assertEqual(labels(line, "    basket."), ["items", "note", "total"])
        self.assertEqual(labels(line, "    let x = basket.items[0].na"), ["name"])
        self.assertEqual(labels(line, "    let x = basket.items[0]."), ["cents", "name", "label"])
        self.assertEqual(labels(line, "    orders."), ["Item", "label"])
        self.assertEqual(labels(line, "    let s = State."), ["Open", "Paid"])
        self.assertEqual(labels(line, "    let b = Basket { | }\n"), ["items", "note"])
        self.assertEqual(labels(line, "    match State.Open { | }\n"), ["Open", "Paid(at)", "else"])
        self.assertEqual(labels(line, '    let t = "a b".spl'), ["padStart", "slice", "split", "startsWith", "trySlice"])
        found = labels(line, "    let y = b")
        self.assertEqual((found[0], {"Basket", "bytes", "bitAnd"} <= set(found)), ("basket", True))
        self.assertNotIn("price", labels(line, "    let y = p"))
        found = labels("const LIMIT = 20\n", "fn other(a: ")
        self.assertLessEqual({"Int", "List", "Basket", "State", "Item"}, set(found))
        self.assertNotIn("total", found)
        self.assertEqual(labels("const LIMIT = 20\n", ""), ["const", "enum", "fn", "private", "record", "test", "use"])
        self.assertEqual(labels("use time\n", "use o"), ["orders"])
        self.assertLessEqual({"orders", "time", "web"}, set(labels("use time\n", "use ")))
        # A function of a module that is not loaded brings its line with it.
        extra = [item for item in offers(line, "    print(fetchedHe")["items"] if item["label"] == "fetchedHeader"][0]
        self.assertEqual(extra["additionalTextEdits"], [{"range": {"start": {"line": 2, "character": 0}, "end": {"line": 2, "character": 0}}, "newText": "use client\n"}])
        # Nothing stands in texts, comments and in front of new names.
        for typed in ['    print("bas|")\n', "    // bas|\n", "    let bas| = 5\n", "    print(12|)\n"]:
            self.assertIsNone(offers(line, typed), typed)

        def call(typed):
            shown = offers(line, typed, "signatureHelp")
            return shown and (shown["signatures"][shown["activeSignature"]]["label"], shown["activeParameter"])
        self.assertEqual(call("    print(total("), ("fn total(basket: Basket, extra: Int) -> Int", 0))
        self.assertEqual(call("    print(total(basket, "), ("fn total(basket: Basket, extra: Int) -> Int", 1))
        self.assertEqual(call("    print(total(basket, |3))\n"), ("fn total(basket: Basket, extra: Int) -> Int", 1))
        self.assertEqual(call("    basket.items.slice(|)\n"), ("items.slice(from: Int) -> List<T>", 0))
        self.assertEqual(call("    basket.items.slice(1, |)\n"), ("items.slice(from: Int, to: Int) -> List<T>", 1))
        self.assertEqual(call("    print(total(basket, 1)|)\n")[0], "print(value: Text, ...) uses console")
        self.assertIsNone(call("    let z = (|4)\n"))
        self.assertEqual(e.stop(), (0, b""))

    def test_editor_names_type_parameters(self):
        """In a generic function that is still being written, a value of the type T is one, whatever stands around it."""
        for text in ("fn visit<T>(n: T, body: fn(T) -> Bool) { for item { if body(n) { let z = 1 |\n", "fn pair<K, V>(k: K, v: V, both: fn(K, V) -> Bool) { let w = v if both(k, w) { let z = 1 |\n",
                     "fn keep<K, T>(list: List<T>, k: K) { let first = list[0] let same = [k].map(x => x) for one in list { let z = 1 |\n"):
            with self.subTest(text):
                e = self.editor(main=text.replace("|", ""))
                items = {item["label"]: item.get("detail") for item in e.at("completion", "main.duo", "let z = 1 |")["items"]}
                for name, detail in {"n": "n: T", "k": "k: K", "v": "v: V", "w": "let w: V", "first": "let first: T", "same": "let same: List<K>", "one": "one: T", "list": "list: List<T>"}.items():
                    if name + ":" in text or f" {name} " in text: self.assertEqual(items.get(name), detail)

    def test_editor_renames(self):
        e = self.editor(main=self.SHOP, orders=self.SHOP_ORDERS)

        def uses(mark, name="main.duo", own=True):
            return [(Path(x["uri"]).name, x["range"]["start"]["line"] + 1, x["range"]["start"]["character"] + 1)
                    for x in e.at("references", name, mark, context={"includeDeclaration": own})]
        self.assertEqual(uses("item.|cents)"), [("main.duo", 12, 45), ("main.duo", 17, 55), ("main.duo", 18, 41), ("orders.duo", 2, 27), ("orders.duo", 7, 60)])
        self.assertEqual(uses("item.|cents)", own=False), [("main.duo", 12, 45), ("main.duo", 17, 55), ("main.duo", 18, 41), ("orders.duo", 7, 60)])
        self.assertEqual(uses("record |Item", "orders.duo"), [("main.duo", 5, 29), ("main.duo", 17, 35), ("main.duo", 18, 23), ("orders.duo", 2, 8), ("orders.duo", 5, 16), ("orders.duo", 7, 24)])
        self.assertEqual(uses("|State.Paid"), [("main.duo", 7, 6), ("main.duo", 21, 11)])
        self.assertEqual(uses("|Open Paid"), [("main.duo", 7, 14), ("main.duo", 22, 9)])
        self.assertEqual(uses("total(|basket: Basket"), [("main.duo", 11, 10), ("main.duo", 12, 15)])
        self.assertEqual(len(e.at("documentHighlight", "main.duo", "item.|cents)")), 3)
        self.assertEqual(uses("|print(total"), [])

        def renamed(mark, new, name="main.duo"):
            result = e.at("rename", name, mark, newName=new)
            if isinstance(result, tuple): return result
            return {name: changed(text, result["changes"].get(e.uri(name), [])) for name, text in e.texts.items()}
        texts = renamed("item.|cents)", "price")
        self.assertEqual(texts["orders.duo"], self.SHOP_ORDERS.replace("cents", "price"))
        self.assertEqual(texts["main.duo"], self.SHOP.replace("cents", "price"))
        for name, text in texts.items(): self.source(text, name)
        self.cli("check", "main.duo")
        self.assertEqual(renamed("total(|basket: Basket", "b")["main.duo"], self.SHOP.replace("total(basket: B", "total(b: B").replace("= basket.items.sum", "= b.items.sum"))
        self.assertEqual(renamed("sum(|item =>", "x")["main.duo"], self.SHOP.replace("item => item.cents", "x => x.cents"))
        for mark, new, code, reason in [("total(|basket: Basket", "extra", -32803, "extra is the name of another variable"),
                                        ("fn |total(", "main", -32803, "main has neither parameters nor a result, use arg(i) and exitProgram(code)"),
                                        ("fn |total(", "a b", -32602, "a name has letters, digits and _"),
                                        ("|isoTime(0)", "x", -32803, "there is nothing here that can get another name"),
                                        ("|print(total", "x", -32803, "there is nothing here that can get another name"),
                                        ("fn |main(", "start", -32803, "the program starts at main, so main keeps its name")]:
            result = renamed(mark, new)
            self.assertEqual((result[0], result[1][:len(reason)]), (code, reason))
        self.assertIsNone(e.at("prepareRename", "main.duo", "|print(total"))
        self.assertEqual(e.at("prepareRename", "main.duo", "fn to|tal("), {"start": {"line": 10, "character": 3}, "end": {"line": 10, "character": 8}})

        tree = e.ask("textDocument/documentSymbol", {"textDocument": {"uri": e.uri("main.duo")}})
        self.assertEqual([(x["name"], x["kind"], x["detail"], [(y["name"], y["detail"]) for y in x["children"]]) for x in tree],
                         [("Basket", 23, "record", [("items", "List<Item>"), ("note", "Text")]), ("State", 10, "enum", [("Open", ""), ("Paid", "(at: Int)")]),
                          ("LIMIT", 14, "const", []), ("total", 12, "fn total(basket: Basket, extra: Int) -> Int", []), ("main", 12, "fn main()", [])])
        self.assertEqual(tree[3]["range"], {"start": {"line": 10, "character": 0}, "end": {"line": 13, "character": 1}})
        document = {"textDocument": {"uri": e.uri("main.duo")}}
        self.assertEqual(e.ask("textDocument/formatting", document), [])
        e.change("main.duo", self.SHOP.replace("    print(total(basket, 1))", "print( total(basket ,1) )"))
        self.assertEqual(changed(e.texts["main.duo"], e.ask("textDocument/formatting", document)), self.SHOP)
        e.change("main.duo", 'fn main() { print("a) }')
        self.assertIsNone(e.ask("textDocument/formatting", document))
        self.assertEqual(e.stop(), (0, b""))

    def test_editor_shows_every_error(self):
        text = '''fn main() {
    print(missing)
    print("not shown")
}

fn second() -> Int {
    return "\U0001f600" + wrong
}

record Point { x: Int, y: Real }

fn third(a: Int) -> Int {
    let unused = 5
    return a * (2 + 3
}
'''
        e = self.editor(main=text)
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(2, 11, "E205"), (7, 19, "E205"), (10, 27, "E210"), (14, 16, "E106")])
        self.assertEqual(e.shown[e.uri("main.duo")][0]["range"]["end"], {"line": 1, "character": 17})
        # Only what has changed is sent, with places in UTF-16.
        e.change("main.duo", text.replace("+ wrong", ""), [{"range": {"start": {"line": 6, "character": 16}, "end": {"line": 6, "character": 23}}, "text": ""}])
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(2, 11, "E205"), (7, 5, "E206"), (10, 27, "E210"), (14, 16, "E106")])
        self.assertIn("this ( is never closed", e.findings("main.duo")[3][3])
        # A missing brace damages one function only.
        e.change("main.duo", "fn main() {\n    if true {\n        print(1)\n}\n\nfn other() -> Int { return missing }\n")
        self.assertEqual(e.findings("main.duo"), [(6, 1, "E102", "a } is missing before this line, the function main from line 1 goes on until here"),
                                                  (6, 28, "E205", "unknown variable: missing")])
        e.change("main.duo", "use nothing\n\nfn main() { nothing.go() }\n\nfn other() -> Int { return 5 + }\n")
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(1, 5, "E110"), (5, 32, "E104")])
        # A function that nothing calls is only a warning. Unused names are marked as such.
        e.change("main.duo", "fn main() {\n    let a = 5\n    deleteDir(\"x\")\n}\n\nprivate fn helper() { }\n")
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(1, 4, "E303"), (2, 9, "E501"), (3, 5, "E502"), (6, 12, "E501")])
        self.assertEqual({(d["code"], d["severity"], *d["tags"]) for d in e.shown[e.uri("main.duo")]}, {("E303", 1), ("E501", 1, 1), ("E501", 2, 1), ("E502", 1)})
        self.assertIn("deleteDir in line 3 needs files", e.findings("main.duo")[0][3])
        e.change("main.duo", "fn main() { print(5) }\n")
        self.assertEqual(e.findings("main.duo"), [])
        self.assertEqual(e.stop(), (0, b""))

    def test_editor_knows_the_program(self):
        (self.dir / "lib").mkdir()
        (self.dir / "lib/m\u00fcnzen.duo").write_text("fn cents(a: Int) -> Int { return a }\n")
        self.source("use lib/other as other\n\nfn main() { print(other.twice(3)) }\n", "main.duo")
        (self.dir / "lib/other.duo").write_text("fn twice(a: Int) -> Int { return 2 * a }\n")
        # The program of a module is found on the disk, and its files need not be open.
        e = self.editor()
        e.open("lib/other.duo", "fn twice(a: Text) -> Int { return missing }\n")
        self.assertEqual(e.findings("lib/other.duo"), [(1, 35, "E205", "unknown variable: missing")])
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(3, 19, "E206")])
        self.assertEqual(e.at("definition", "lib/other.duo", "fn |twice")["uri"], e.uri("lib/other.duo"))
        self.assertEqual([Path(x["uri"]).name for x in e.at("references", "lib/other.duo", "fn |twice", context={"includeDeclaration": True})], ["main.duo", "other.duo"])
        # Without the document its file counts again.
        e.close("lib/other.duo")
        e.open("lib/m\u00fcnzen.duo", "fn cents(a: Int) -> Int { return b }\n")
        self.assertEqual(e.findings("lib/m\u00fcnzen.duo"), [(1, 34, "E205", "unknown variable: b")])
        self.assertEqual((e.findings("main.duo"), e.shown[e.uri("lib/other.duo")]), ([], []))
        # A document may have no file at all.
        e.tell("textDocument/didOpen", {"textDocument": {"uri": "untitled:New", "version": 1, "text": "fn main() { print(x) }"}})
        while "untitled:New" not in e.shown: self.assertIsNotNone(e.receive())
        self.assertEqual([d["code"] for d in e.shown["untitled:New"]], ["E205"])
        self.assertFalse((self.dir / "lib/other.duo.duoryn-tmp").exists())
        self.assertEqual(e.stop(), (0, b""))

    def test_editor_and_pipes(self):
        """A pipe in the folder keeps nobody waiting, and many names on one line are found quickly."""
        os.mkfifo(self.dir / "main.duo")
        os.mkfifo(self.dir / "other.duo")
        os.mkfifo(self.dir / "duoryn.toml")
        text = "use other\nfn helper() -> Int { return 1 }\n"
        e = self.editor(a=text)
        started = time.monotonic()
        here = {"textDocument": {"uri": e.uri("a.duo")}, "position": {"line": 1, "character": 4}}
        self.assertEqual([part["name"] for part in e.ask("textDocument/documentSymbol", here)], ["helper"])
        for method in ("hover", "definition", "completion", "references"): e.ask("textDocument/" + method, {**here, "context": {"includeDeclaration": True}})
        self.assertIn("E110", [error[2] for error in e.findings("a.duo")])
        fields = [f"a{i}" for i in range(20000)]
        e.open("wide.duo", '/* \U0001f600 */ record R { ' + ", ".join(f"{name}: Int" for name in fields) + " }")
        found = e.ask("textDocument/documentSymbol", {"textDocument": {"uri": e.uri("wide.duo")}})[0]
        self.assertEqual([part["name"] for part in found["children"]], fields)
        at = found["selectionRange"]["start"]["character"] + len("R { ")
        for part in found["children"]:
            self.assertEqual((part["range"]["start"]["character"], part["range"]["end"]["character"]), (at, at + len(part["name"] + ": Int")))
            at += len(part["name"] + ": Int, ")
        self.assertLess(time.monotonic() - started, 8)
        self.source("use other\nfn main() {}", "b.duo")
        self.assertIn(b"expected a file, found a pipe or a device", self.cli("check", self.dir / "b.duo", status=1).stderr)
        (self.dir / "duoryn.toml").unlink()
        self.assertIn(b"cannot resolve module other", self.cli("check", self.dir / "b.duo", status=1).stderr)

    def test_editor_protocol(self):
        with Editor(DUO, self.dir, start=False) as e:
            self.assertEqual(e.ask("textDocument/hover", {}), (-32002, "initialize comes first"))
            e.tell("exit", None)
            self.assertEqual(e.proc.wait(10), 1)
        e = self.editor(main="fn main() { print(x) }")
        self.assertEqual(e.abilities["positionEncoding"], "utf-16")
        here = {"textDocument": {"uri": e.uri("main.duo")}, "position": {"line": 0, "character": 12}}
        self.assertEqual(e.ask("textDocument/unheardOf", here), (-32601, "unknown method textDocument/unheardOf"))
        self.assertEqual(e.ask("workspace/unheardOf", {}), (-32601, "unknown method workspace/unheardOf"))
        self.assertEqual(e.ask("textDocument/hover", {**here, "position": {"line": "0"}}), (-32602, "expected Int at /params/position/line, found a text"))
        self.assertEqual(e.ask("initialize", {})[0], -32600)
        for line, character in [(10 ** 9, 10 ** 9), (-4, -4), (0, 10 ** 9)]:
            self.assertIsNone(e.ask("textDocument/hover", {**here, "position": {"line": line, "character": character}}))
        self.assertIsNone(e.ask("textDocument/hover", {**here, "textDocument": {"uri": e.uri("not open.duo")}}))
        for body in [b"{ damaged", b"\xff\xfe", b""]:
            e.send(body)
            message = e.receive()
            while "method" in message: message = e.receive()
            self.assertEqual((message["id"], message["error"]["code"]), (None, -32700))
        # Notifications that nobody knows, and answers, are passed over.
        e.tell("$/setTrace", {"value": "off"})
        e.send(b'{"jsonrpc":"2.0","id":99,"result":null}')
        # An id may be a text, and the letters of a header may be small.
        body = b'{"jsonrpc":"2.0","id":"a\\"b","method":"textDocument/hover","params":' + json.dumps(here).encode() + b"}"
        e.proc.stdin.write(b"content-type: x\r\ncontent-length:%d\r\n\r\n" % len(body) + body)
        e.proc.stdin.flush()
        self.assertIn("print(value: Text, ...)", e.answer('a"b')["result"]["contents"]["value"])
        # A large document, and many changes of which only the last one counts.
        text = "fn main() { print(1) }\n" + "".join(f"\nfn f{i}(a: Int) -> Int {{ return a + {i} }}\n" for i in range(20000))
        e.open("large.duo", text)
        for i in range(50): e.change("large.duo", text + "// " + "x" * i, [{"range": {"start": {"line": 40001, "character": 0}, "end": {"line": 40001, "character": 3 + max(i - 1, 0)}}, "text": "// " + "x" * i}])
        self.assertEqual(e.findings("large.duo"), [])
        self.assertEqual(e.others, [])
        self.assertEqual(e.stop(), (0, b""))
        # The end of the input without a word ends the server after its last check.
        e = self.editor(main="fn main() { print(x) }")
        e.proc.stdin.close()
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(1, 19, "E205")])
        self.assertEqual((e.proc.wait(10), e.proc.stderr.read()), (0, b""))

    def test_native_traps(self):
        self.source("fn fail(x:Int) -> Int {\n let list=[2]\n return list[x]\n}", "read.duo")
        program=self.source("use read\nfn main(){print(fail(1))}")
        self.assertIn(b"read.duo:3: list index 1 outside range, the list has 1 item\n",
                      self.cli("run",program,status=1).stderr)
        large=b"integer overflow, the result needs more than 64 bits\n"
        for bad,why in [("9223372036854775807+1",large),("1/0",b"division by zero\n"),("1%0",b"division by zero\n"),("-9223372036854775808 * -1",large),("-9223372036854775808 / -1",large)]:
            program=self.source('fn main(){\n print('+bad+')\n}')
            self.assertEqual(self.cli("run",program,status=1).stderr,b"app.duo:2: "+why)
        program=self.source("fn main(){\n assert(false)\n}")
        self.assertIn(b"app.duo:2:",self.cli("run",program,status=1).stderr)

    def test_source_locations(self):
        source = self.dir/"app.duo"
        def issue(code, path, line):
            result = self.cli("check", source, "--json", status=1)
            e = json.loads(result.stdout)["error"]
            self.assertEqual((e["code"], e["file"], e["line"]), (code, str(path), line))
        issue("E112",source,1)
        self.source("fn f(x:Unknown){\n print(1)\n}")
        issue("E210",source,1)
        self.source("use math\nfn withItem(){}")
        issue("E211",source,2)
        self.source("use lib\nfn main(){}")
        lib = self.source("use app\nfn f(x: Unknown) { }", "lib.duo")
        issue("E210",lib,2)
        self.source("\ufefffn main(){print(2)}")
        self.assertEqual(self.cli("run",source).stdout,b"2\n")

    def test_window_reader(self):
        # A line straddles the reader window. The final line has no newline.
        path = self.dir/"input.log"
        path.write_bytes(b"X"*(262144-11)+b"\n"+
                         b"2026-12-22T10:15:30.123Z ERROR api req=abcdef01 user=7 ms=91 path=/")
        result = self.cli("run",ROOT/"examples/log-reader.duo","--",path)
        self.assertEqual(result.stdout,b"2\n1\n91\nready\nabcdef01 abcdef01\n")
        path.write_bytes(b"X"*262144)
        self.assertIn(b"line exceeds window",self.cli("run",ROOT/"examples/log-reader.duo","--",path,status=1).stderr)

    def test_retention_and_capacity(self):
        code = 'fn hold(b:Bytes){retains b <= 1B print(b[0])} fn main(){'
        for expression in ["bytes(3000).hold()", "hold(bytes(3000))", "let a=bytes(3000) a.hold()"]:
            self.assertEqual(self.cli("run", self.source(code + expression + "}")).stdout, b"0\n")
        for expression in ["a.hold()", "hold(a)"]:
            self.cli("check", self.source(code+"let a=bytes(3000) "+expression+" print(a[1])}"), status=1)
        fields = ",".join(f"k{i}:Int" for i in range(95))
        values = ",".join(f"k{i}:{i}" for i in range(95))
        src = self.source(f"record Row{{{fields}}} fn main(){{let row=Row{{{values}}} print(row.k94)}}")
        self.assertEqual(self.cli("run", src).stdout, b"94\n")
        src = self.source("fn main(){\n" + "".join(f"let x{i}=bytes(1)\n" for i in range(211))
                          + "".join(f"assert(x{i}[0]==0)\n" for i in range(211)) + "}")
        self.cli("run", src)
        events = json.loads(self.cli("explain", src, "--memory", "--json").stdout)
        self.assertEqual(len(events["functions"][0]["memory"]), 210)

    def test_peak_and_retain(self):
        good = self.source("fn main() peak 8MiB { print(bytes(1024).len) }")
        data = json.loads(self.cli("check", good, "--json").stdout)
        self.assertEqual(data["functions"][0]["peak_mapped_bytes"], 8 << 20)
        bad = self.source("fn main() peak 8MiB {print(bytes(9000000).len)}")
        self.assertIn(b"E306", self.cli("check", bad, status=1).stderr)
        bad = self.source("fn main() uses args,console peak 8MiB {print(bytes(parseInt(arg(0))?).len)}")
        self.assertIn(b"peak limit", self.cli("run", bad, "--", "9000000", status=1).stderr)
        for bound, status in [(30, 1), (31, 0)]:
            src = self.source("record R{items:List<Bytes>} fn f()->R retains "+str(bound)+
                              "B {return R{items:[bytes(7),bytes(0)]}} fn main(){print(f().items[0].len)}")
            self.cli("check", src, status=status)

    def test_dynamic_position(self):
        src = self.source("""fn main() uses args,console {
            let b=bytes(8192,7) let i=parseInt(arg(0))? print(b[2])
            let next=bytes(8192,8) print(memoryLive())
            if i>=0 {print(b[i])} print(next[2])
        }""")
        self.assertEqual(self.cli("run",src,"--","2048").stdout,b"7\n8193\n7\n8\n")
        self.assertIn(b"runtime index i",self.cli("explain",src,"--memory","--json").stdout)
        self.assertEqual(self.cli("run",src,"--","-1").returncode,0)
        self.assertIn(b"byte index", self.cli("run",src,"--","9000",status=1).stderr)
        # Local slots and names may be reused in disjoint branches.
        src = self.source("""fn main(){
            var raw=bytes(8192,1) raw[4444]=7 let b=raw
            if true {let i=15 print(i) let a=bytes(4096) print(a[0])}
            if true {let i=4444 print(b[i])}
        }""")
        self.assertEqual(self.cli("run",src).stdout,b"15\n0\n7\n")

    def test_codegen_oracles(self):
        rng = random.Random(71212)
        # Unaligned, empty, tail and page boundaries, both sides of a split.
        src = self.source("""fn main(){
           var data=bytes(20000,10)
           for i in 0..20000 {data[i]=i%251}
           let first=data.slice(4096,12288)
           data[5000]=255
           for i in 0..20000 {
              let step=(i*19)%255
              var x=i
              while x<data.len && data[x]!=step {x+=1}
              assert(data.indexOf(step,i)==x)
           }
           assert(data.indexOf(255,0)==5000)
           assert(first.indexOf(255,0)==first.len)
           assert(first.indexOf(1,first.len)==first.len)
        }""")
        self.cli("run",src)
        # Compare randomly generated, strictly ordered arithmetic with Python.
        for batch in range(10):
            code = ["fn main(){var x=0.25 var y=1.75 for k in 0..2 {"]
            expected=[]
            for _ in range(45):
                r = [round(rng.uniform(0.1, 5.0), 6) for i in range(4)]
                code.append(f"print(x*{r[0]}+y/{r[1]}-{r[2]}*x*y+{r[3]})")
                expected.append(0.25*r[0]+1.75/r[1]-r[2]*0.25*1.75+r[3])
                a,b,c = [rng.randrange(100) for i in range(3)]
                code.append(f"if {a}<{b} && {b}>={c} || {c}=={a} {{print(1)}} else {{print(0)}}")
                expected.append(int(a<b and b>=c or c==a))
            code.append("}}")
            got=self.cli("run",self.source("\n".join(code))).stdout.splitlines()
            self.assertEqual(list(map(float,got)),expected*2,batch)

    def test_directory_and_stream(self):
        folder=self.dir/"names"
        folder.mkdir()
        names=["value-"+str(i) for i in range(1200)] + ["🌍", ".env", "a b"]
        for name in names:
            (folder/name).touch()
        src=self.source("""fn main() uses console,files,input {
           match listDir("names"){Ok(items){for name in items {print(name)}} Err(e){assert(false)}}
           match readFile("absent"){Ok(data){assert(false)} Err(e){print(e)}}
           match readUpTo(8192){Ok(chunk){print(chunk.len)} Err(e){assert(false)}}
        }""")
        got=self.cli("run",src,data=b"abc").stdout.decode().splitlines()
        self.assertCountEqual(got[:-2], names)
        self.assertEqual(got[-2:],["no such file or folder: absent","3"])
        src=self.source('fn main() uses console,files {print(readFile("absent")?.len)}')
        self.assertIn(b"no such file or folder: absent", self.cli("run",src,status=1).stderr)
        app = self.build('fn main(){print("hello")}')
        with open("/dev/full","wb") as file:
            proc=subprocess.run([app],stdout=file,stderr=subprocess.PIPE,timeout=2)
            self.assertNotEqual(proc.returncode,0)
            self.assertEqual(proc.stderr, b"app.duo:1: cannot write the output: no space left on the disk\n")

    def test_round_trip(self):
        rng = random.Random(111)
        cases = ["0.0", "-0.0", "1e-324", "5e-324", "1e-300", "1e308",
                 "1.7976931348623157e308", "900719925474099.5", "900719925474099.6"]
        for _ in range(5000):
            value = struct.unpack("d", rng.randbytes(8))[0]
            if math.isfinite(value):
                cases.append(repr(value))
        for _ in range(2500):
            s = "0." + str(rng.randrange(10**15, 10**16))
            cases.extend([s, s + "0"])
        for start in range(0, len(cases), 250):
            batch = cases[start:start+250]
            src = self.source("fn main(){" + " ".join(f"print({s})" for s in batch) + "}")
            got = self.cli("run", src).stdout.splitlines()
            self.assertEqual(len(got), len(batch))
            for original, printed in zip(batch, got):
                self.assertEqual(struct.pack("d", float(original)), struct.pack("d", float(printed)), original)

    def test_list_histories(self):
        rng = random.Random(17803)
        for _ in range(20):
            lines = ["fn main(){var xs=[0]"]
            xs = [0]
            for i in range(30):
                len_before = len(xs)
                n = rng.randrange(1000)
                lines.append(f"let old{i}=xs")
                for _ in range(5):
                    form = rng.randrange(5)
                    if form == 0:
                        lines.append(f"xs=push(xs,{n})")
                        xs.append(n)
                    elif form == 1:
                        lines.append(f"xs=xs.push({n}).push(xs.len)")
                        xs.extend([n,len(xs)])
                    elif form == 2:
                        k = rng.randrange(len(xs))
                        lines.append(f"xs=xs.withItem({k},xs.len)")
                        xs[k] = len(xs)
                    elif form == 3:
                        lines.append("for j in 0..3 {xs=xs.push(j)}")
                        xs.extend(range(3))
                    else:
                        lines.append(f"if true {{let next=xs.push({n}) xs=next}}")
                        xs.append(n)
                lines.append(f"assert(xs.len=={len(xs)}) assert(old{i}.len=={len_before})")
            lines.append("for v in xs {print(v)} }")
            result = self.cli("run", self.source("\n".join(lines)))
            self.assertEqual(list(map(int, result.stdout.splitlines())), xs)

    def test_cost_of_changes(self):
        """None of these ways to change a value may copy it at every step."""
        ways = [
            # A list in a variable.
            ("xs", """
xs.push(i)                                                                 | xs == upTo(n)
xs = xs.push(i)                                                            | xs == upTo(n)
xs = push(xs, i)                                                           | xs == upTo(n)
xs = xs.add(i)                                                             | xs == upTo(n)
xs = xs.push(xs.len)                                                       | xs == upTo(n)
xs = add(xs, xs.len)                                                       | xs == upTo(n)
xs = add2(xs, i)                                                           | xs == upTo(n)
xs = add3(xs, i)                                                           | xs.len == 2 * n && xs[2 * n - 1] == n - 1
xs = xs.push(i).push(i + 1)                                                | xs.len == 2 * n && xs[2 * n - 1] == n
xs = xs.push(if xs.len == 0 { 0 } else { xs[xs.len - 1] + 1 })             | xs == upTo(n)
let last = if xs.len == 0 { -1 } else { xs[xs.len - 1] } xs = xs.push(last + 1) | xs == upTo(n)
let ys = xs.push(i) xs = ys                                                | xs == upTo(n)
let ys = xs.push(i) let zs = ys.push(i) xs = zs                            | xs.len == 2 * n && xs[2 * n - 1] == n - 1
let ys = xs.push(i) let k = i + 1 xs = ys if k < 0 { print(k) }            | xs == upTo(n)
let ys = xs xs = add(ys, i)                                                | xs == upTo(n)
let ys = xs xs = [] xs = add(ys, i)                                        | xs == upTo(n)
var ys = xs ys.push(i) xs = ys                                             | xs == upTo(n)
if i % 2 == 0 { xs = xs.push(i) }                                          | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
if i % 2 == 0 { xs = add(xs, i) } else { xs = add2(xs, i) }                | xs == upTo(n)
if i % 2 == 0 { let ys = add(xs, i) xs = ys }                              | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
xs = if i % 2 == 0 { add(xs, i) } else { xs }                              | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
xs = if i % 2 == 0 { xs.push(i) } else { xs }                              | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
xs = if i % 2 == 0 { let ys = add(xs, i) ys } else { xs }                  | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
xs = match i % 3 { 0 { add(xs, i) } 1 { xs } else { add2(xs, i) } }        | xs.len == 2 * n / 3 && xs[2 * n / 3 - 1] == n - 1
xs = even(xs, i)                                                           | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
xs = part(xs, i)                                                           | xs.len == n / 2 && xs[n / 2 - 1] == n - 2
xs = either(xs, i)                                                         | xs.len == n && xs[n - 1] == n
xs = tryAdd(xs, i)?                                                        | xs == upTo(n)
xs = tryAdd(xs, i).getOr([])                                               | xs == upTo(n)
xs = match tryAdd(xs, i) { Ok(ys) { ys } Err(e) { return Err(e) } }        | xs == upTo(n)
xs = match tryAdd(xs, i) { Ok(ys) { ys } Err(_) { [] } }                   | xs == upTo(n)
match tryAdd(xs, i) { Ok(ys) { xs = ys } Err(e) { return Err(e) } }        | xs == upTo(n)
xs = both(xs, i).list                                                      | xs == upTo(n)
let o = both(xs, i) xs = o.list                                            | xs == upTo(n)
"""),
            # A list with n items whose items change.
            ("full", """
xs[i] += 1                                                                 | xs[0] == 1 && xs[n - 1] == n
xs = xs.withItem(i, xs[i] + 2)                                             | xs[0] == 2 && xs[n - 1] == n + 1
xs = bump(xs, i)                                                           | xs[0] == 1 && xs[n - 1] == n
xs = swap(xs, i, n - i - 1)                                                | xs == upTo(n)
let j = n - i - 1 xs = xs.withItem(i, xs[j]).withItem(j, xs[i])            | xs == upTo(n)
"""),
            # A list in a record, and this record in another one.
            ("o", """
o.list.push(i) o.count += 1                                                | o.list == upTo(n) && o.count == n
o.list = o.list.push(i)                                                    | o.list == upTo(n)
o.list = add(o.list, i)                                                    | o.list == upTo(n)
o.list = add(o.list, o.count) o.count += 1                                 | o.list == upTo(n)
o.list = tryAdd(o.list, i)?                                                | o.list == upTo(n)
o.list = if i % 2 == 0 { add(o.list, i) } else { o.list }                  | o.list.len == n / 2 && o.list[n / 2 - 1] == n - 2
o.list = match i % 3 { 0 { o.list.push(i) } 1 { add2(o.list, i) } else { o.list } } | o.list.len == 2 * n / 3 && o.list[2 * n / 3 - 1] == n - 2
let l = o.list o.list = add(l, i)                                          | o.list == upTo(n)
let l = o.list o = Out { list: add(l, i), count: o.count + 1 }             | o.list == upTo(n) && o.count == n
o = step(o, i)                                                             | o.list == upTo(n) && o.count == n
o = step2(o, i)                                                            | o.list == upTo(n) && o.count == n
o = step3(o, i)                                                            | o.list == upTo(n) && o.count == n
o = step4(o, i)                                                            | o.list == upTo(n) && o.count == n
o = step5(o, i)?                                                           | o.list == upTo(n) && o.count == n
o = step6(o, i)                                                            | o.list.len == n / 2 && o.list[n / 2 - 1] == n - 1
o = step7(o, i)                                                            | o.list == upTo(n) && o.count == n
o = some(o, i)                                                             | o.list.len == 2 * n / 3 && o.count == 0
o = step(o, o.list.len)                                                    | o.list == upTo(n) && o.count == n
o = Out { list: o.list.push(i), count: o.count + 1 }                       | o.list == upTo(n) && o.count == n
o = Out { count: o.list.len, list: o.list.push(i) }                        | o.list == upTo(n) && o.count == n - 1
o = Out { list: add(o.list, i), count: o.count + 1 }                       | o.list == upTo(n) && o.count == n
o = if i % 2 == 0 { step(o, i) } else { o }                                | o.list.len == n / 2 && o.count == n / 2
o = if i % 2 == 0 { Out { list: add(o.list, i), count: 1 } } else { Out { list: o.list, count: 0 } } | o.list.len == n / 2 && o.count == 0
o = match i % 3 { 0 { step(o, i) } else { o } }                            | o.list.len == n / 3 && o.count == n / 3
let r = step(o, i) o = r                                                   | o.list == upTo(n) && o.count == n
let r = step(o, i) if r.count < 0 { return Err("less") } o = r             | o.list == upTo(n) && o.count == n
let r = step(o, i) if i < 0 { print(i) } o = r                             | o.list == upTo(n) && o.count == n
var r = o r.list.push(i) o = r                                             | o.list == upTo(n)
b = deep(b, i)                                                             | b.out.list == upTo(n) && b.name == "a"
b = deep2(b, i)                                                            | b.out.list == upTo(n) && b.name == "a"
b = deep3(b, i)                                                            | b.out.list == upTo(n) && b.name == "a"
b = deep(b, b.out.list.len)                                                | b.out.list == upTo(n) && b.name == "a"
b.out = step(b.out, i)                                                     | b.out.list == upTo(n) && b.name == "a"
b.out.list = add(b.out.list, i)                                            | b.out.list == upTo(n) && b.name == "a"
b = Box { name: b.name, out: Out { list: add(b.out.list, i), count: 1 } }  | b.out.list == upTo(n) && b.name == "a"
b.name = b.name + "abcdefgh"                                               | b.name.len == 8 * n + 1
b.name = if i % 2 == 0 { b.name + "abcdefgh" } else { b.name }             | b.name.len == 4 * n + 1
w = named(w, "a")                                                          | w.names.len == n && w.names[n - 1] == "a" && w.at == n
"""),
            # A list in a list, in a map or in a variant.
            ("rows", """
rows[1].push(i)                                                            | rows[1] == upTo(n)
rows[1] = add(rows[1], i)                                                  | rows[1] == upTo(n)
rows[rows.len - 1] = add(rows[rows.len - 1], i)                            | rows[1] == upTo(n)
rows = rows.withItem(0, rows[0].push(i))                                   | rows[0] == upTo(n)
let j = i % 2 rows = rows.withItem(j, rows[j].push(i))                     | rows[1].len == n / 2 && rows[1][n / 2 - 1] == n - 1
outs[1].list.push(i) outs[0].count += i                                    | outs[1].list == upTo(n)
outs[1] = step(outs[1], i)                                                 | outs[1].list == upTo(n) && outs[1].count == n
outs[outs.len - 1] = step(outs[outs.len - 1], i)                           | outs[1].list == upTo(n) && outs[1].count == n
outs = outs.withItem(1, step(outs[1], i))                                  | outs[1].list == upTo(n) && outs[1].count == n
outs = item(outs, 1, i)                                                    | outs[1].list == upTo(n) && outs[1].count == n
m["a"] = add(m["a"], i)                                                    | m["a"] == upTo(n)
m.put("a", add(m.getOr("a", []), i))                                       | m["a"] == upTo(n)
m.getOr("b", []).push(i)                                                   | m["b"] == upTo(n)
s = grown(s, i)                                                            | items(s) == upTo(n)
s = grown2(s, i)                                                           | items(s) == upTo(n)
match s { Full(l) { s = Shape.Full(add(l, i)) } Empty { s = Shape.Full([i]) } } | items(s) == upTo(n)
s = match s { Full(l) { Shape.Full(l.push(i)) } Empty { Shape.Full([i]) } } | items(s) == upTo(n)
match s { Full(l) { s = Shape.Full(add(l, i)) } Empty { if i == 0 { s = Shape.Full([0]) } } } | items(s) == upTo(n)
kept = Some(add(kept.getOr([]), i))                                        | kept.getOr([]) == upTo(n)
match kept { Some(l) { kept = Some(l.push(i)) } None { kept = Some([i]) } } | kept.getOr([]) == upTo(n)
let old = kept kept = None kept = Some(add(old.getOr([]), i))              | kept.getOr([]) == upTo(n)
"""),
            # A text.
            ("t", """
t += "abcdefgh"                                                            | t.len == 8 * n
t = t + "abcdefgh"                                                         | t.len == 8 * n
t = t + "ab" + "cd"                                                        | t.len == 4 * n
t = pad(t)                                                                 | t.len == 8 * n
t = if i % 2 == 0 { t + "abcdefgh" } else { t + "ijklmnop" }               | t.len == 8 * n && t.endsWith("ijklmnop")
t = t.slice(0) + "abcdefgh"                                                | t.len == 8 * n
"""),
        ]
        setups = {"xs": "var xs: List<Int> = []", "full": "var xs = upTo(n)", "o": 'var o = Out { list: [], count: 0 } var b = Box { name: "a", out: o } var w = Names { names: [], at: 0 }',
                  "rows": 'var rows: List<List<Int>> = [[], []] var outs = [Out { list: [], count: 0 }, Out { list: [], count: 0 }] var m = emptyMap<Text, List<Int>>() m["a"] = [] var s = Shape.Empty var kept = None<List<Int>>()',
                  "t": 'var t = ""'}
        head = """record Out { list: List<Int>, count: Int }
record Box { name: Text, out: Out }
record Names { names: List<Text>, at: Int }
enum Shape { Empty Full(items: List<Int>) }
fn upTo(n: Int) -> List<Int> { var l: List<Int> = [] for i in 0..n { l.push(i) } return l }
fn add(l: List<Int>, v: Int) -> List<Int> { return l.push(v) }
fn add2(l: List<Int>, v: Int) -> List<Int> { var m = l m.push(v) return m }
fn add3(l: List<Int>, v: Int) -> List<Int> { return add2(add(l, v), v) }
fn bump(l: List<Int>, i: Int) -> List<Int> { return l.withItem(i, l[i] + 1) }
fn swap(l: List<Int>, i: Int, j: Int) -> List<Int> { return l.withItem(i, l[j]).withItem(j, l[i]) }
fn even(l: List<Int>, i: Int) -> List<Int> { if i % 2 == 0 { return l.push(i) } return l }
fn part(l: List<Int>, i: Int) -> List<Int> { return if i % 2 == 0 { add2(l, i) } else { l } }
fn either(l: List<Int>, i: Int) -> List<Int> { if i % 2 == 0 { return l.push(i) } else { return l.push(i + 1) } }
fn tryAdd(l: List<Int>, v: Int) -> Result<List<Int>> { if v < 0 { return Err("less") } return Ok(l.push(v)) }
fn both(l: List<Int>, i: Int) -> Out { return Out { list: add(l, i), count: i } }
fn step(o: Out, i: Int) -> Out { return Out { list: o.list.push(i), count: o.count + 1 } }
fn step2(o: Out, i: Int) -> Out { var r = o r.list.push(i) r.count += 1 return r }
fn step3(o: Out, i: Int) -> Out { let r = o return Out { list: add(r.list, i), count: r.count + 1 } }
fn step4(o: Out, i: Int) -> Out { let l = add(o.list, i) return Out { list: l, count: o.count + 1 } }
fn step5(o: Out, i: Int) -> Result<Out> { let l = tryAdd(o.list, i)? return Ok(Out { list: l, count: o.count + 1 }) }
fn step6(o: Out, i: Int) -> Out { if i % 2 == 0 { return o } return Out { list: add(o.list, i), count: o.count + 1 } }
fn step7(o: Out, i: Int) -> Out { return Out { count: o.count + 1, list: o.list.push(i) } }
fn some(o: Out, i: Int) -> Out { return match i % 3 { 0 { Out { list: o.list.push(i), count: o.count + 1 } } 1 { Out { list: add2(o.list, i), count: 0 } } else { o } } }
fn deep(b: Box, i: Int) -> Box { return Box { name: b.name, out: step(b.out, i) } }
fn deep2(b: Box, i: Int) -> Box { var c = b c.out.list.push(i) return c }
fn deep3(b: Box, i: Int) -> Box { var c = b c.out = step(c.out, i) return c }
fn named(w: Names, t: Text) -> Names { return Names { names: w.names.push(t), at: w.at + 1 } }
fn item(l: List<Out>, k: Int, i: Int) -> List<Out> { return l.withItem(k, step(l[k], i)) }
fn items(s: Shape) -> List<Int> { return match s { Empty { [] } Full(l) { l } } }
fn grown(s: Shape, i: Int) -> Shape { match s { Empty { return Shape.Full([i]) } Full(l) { return Shape.Full(l.push(i)) } } }
fn grown2(s: Shape, i: Int) -> Shape { return match s { Empty { Shape.Full([i]) } Full(l) { Shape.Full(add(l, i)) } } }
fn pad(t: Text) -> Text { return t + "abcdefgh" }
"""
        steps, functions = [], []
        for setup, lines in ways:
            for entry in lines.strip().split("\n"):
                step, check = (x.strip() for x in entry.rsplit(" | ", 1))
                # Only the variables that this way uses.
                parts = [x for x in re.split(r" (?=var |m\[)", setups[setup]) if re.search(r"\b" + re.sub(r"^var |[\[: =].*", "", x) + r"\b", step)]
                if "b" in re.findall(r"\w+", step) and "o" not in [re.sub(r"^var |[\[: =].*", "", x) for x in parts]: parts = [x.replace("out: o ", "out: Out { list: [], count: 0 } ") for x in parts]
                steps.append(step)
                functions.append(f"fn way{len(functions)}(n: Int) -> Result<Int> {{\n    {' '.join(parts)}\n    let before = memoryCopied()\n    for i in 0..n {{ {step} }}\n    let copied = memoryCopied() - before\n"
                                 f"    assert({check})\n    return Ok(copied)\n}}\n")
        app = self.build(head + "".join(functions) + "fn main() uses args, console {\n    let n = parseInt(arg(0))?\n" + "".join(f"    print(way{i}(n)?)\n" for i in range(len(steps))) + "    print(memoryLive())\n}\n")
        # Two sizes show whether the work grows with the square of the steps.
        for n in 6000, 60000:
            copied = [int(x) for x in self.run_app(app, str(n))]
            self.assertEqual(copied.pop(), 0)
            for step, count in zip(steps, copied, strict=True): self.assertLess(count, n * 48, step)

    def test_last_reads(self):
        """A value moves on at the last read of its variable, but not when another way still needs it."""
        app = self.build("""record One { list: List<Int> }
record Out { list: List<Int>, count: Int }
fn add(l: List<Int>, v: Int) -> List<Int> { return l.push(v) }
fn sizes(a: List<Int>, b: List<Int>) -> Int { return a.len * 10 + b.len }
fn sure(l: List<Int>, n: Int) -> Result<Text> { if n % 3 == 0 { return Err("no") } return Ok(toJson(l.push(n))) }
// The next round needs the list when this one ends early.
fn rounds(start: List<Int>) -> Text {
    var l = start
    var seen = ""
    for i in 0..6 {
        match Some(i) {
            Some(k) {
                let t = match sure(l, k) { Err(_) { seen += "-" continue } Ok(t) { t } }
                seen += t
            }
            None { if i > 3 { continue } }
        }
        l = [i, i]
    }
    return seen
}
// Behind the loop somebody needs the list that a break leaves.
fn leaves(start: List<Int>) -> Text {
    var l = start
    for i in 1..9 {
        let more = add(l, i)
        if more.len > 4 { break }
        l = more
    }
    return toJson(l)
}
// Only one way gives the variable another value.
fn passed(start: List<Int>, c: Bool) -> Text {
    var l = start
    let n = add(l, 5).len
    if c { l = [n] }
    return toJson(l)
}
// A part of the return gives the variable another value.
fn renewed(o: Option<List<Int>>) -> Int {
    var v = o
    return match v { None { v = Some([1, 2]) v.getOr([]).len } Some(l) { v = None l.len + v.getOr([4, 4, 4]).len } }
}
fn filled(o: Option<List<Int>>) -> Int {
    var v = o
    return match v { None { v = Some([1, 2]) v.getOr([]).len } Some(l) { l.len } }
}
// One part returns behind its read, the other way goes on.
fn early(l: List<Int>, c: Bool) -> Int {
    let n = if c { let m = add(l, 1) return m.len } else { 3 }
    return n + l.len
}
// Somebody else has the record as well.
fn shared(l: List<Int>) -> Text {
    let a = Out { list: l, count: 0 }
    let b = a
    let more = add(a.list, 5)
    return toJson(more) + toJson(b.list)
}
// A record with one field is stored as this field.
fn twice(o: One) -> Int { return sizes(o.list, o.list) }
fn longer(o: One) -> Int { return sizes(o.list.push(1), o.list) }
fn before(o: Out) -> Int { return sizes(o.list, o.list.push(o.count)) + sizes(o.list.push(1), o.list) }
fn main() {
    let one = [1, 2]
    print(rounds(one) + leaves(one) + passed(one, true) + passed(one, false) + shared(one) + toJson(one))
    let kept = Some(one)
    print(toJson([renewed(None), renewed(kept), filled(None), filled(kept), early(one, true), early(one, false), twice(One { list: one }), longer(One { list: one }), before(Out { list: one, count: 3 })]) + toJson(kept))
    // The new value of a place changes the index that leads to it.
    var rows = [[1], [2]]
    var i = 0
    rows[i] = if rows.len > 1 { i += 1 rows[i].push(9) } else { [] }
    var m = emptyMap<Text, List<Int>>()
    m["a"] = [1]
    m["b"] = [2]
    var k = "a"
    m[k] = if rows.len > 1 { k = "b" add(m[k], 9) } else { [] }
    var outs = [Out { list: [1], count: 0 }, Out { list: [2], count: 1 }]
    var j = 0
    outs[j].list = if rows.len > 1 { j = 1 add(outs[j].list, 7) } else { [] }
    print(toJson(rows) + toJson(m) + toJson(outs))
    // The key belongs to the place that gets a new value.
    var maps = [emptyMap<Text, Int>(), emptyMap<Text, Int>()]
    var lists = [emptyMap<Text, List<Int>>()]
    for n in 0..3 {
        maps[1].put("a", maps[1].getOr("a", 0) + 1)
        maps[1].put("b", maps[1].getOr("a", 0) + n)
        lists[0].put("a", add(lists[0].getOr("b", []), n))
        lists[0].put("b", add(lists[0].getOr("a", []), n))
    }
    print(toJson(maps) + toJson(lists))
    print(memoryLive() < 2000)
}""")
        self.assertEqual(self.run_app(app), [
            "-[1,2,1][1,1,2]-[2,2,4][4,4,5][1,2,1,2][3][1,2][1,2,5][1,2][1,2]", "[2,5,2,2,3,5,22,32,55][1,2]",
            '[[2,9],[2]]{"a":[2,9],"b":[2]}[{"list":[2,7],"count":0},{"list":[2],"count":1}]',
            '[{},{"a":3,"b":5}][{"a":[0,0,1,1,2],"b":[0,0,1,1,2,2]}]', "true"])

    def test_update_snapshots_and_failures(self):
        src = self.source("""
fn main() {
    var rows=[[1],[2]]
    let old=rows
    rows=rows.withItem(0,rows[0].push(10))
    assert(rows[0][1]==10 && old[0].len==1)
    rows=rows.withItem(1,rows[0].push(11))
    assert(rows[1][2]==11 && rows[0].len==2)
    let copy=rows
    rows=rows.withItem(0,rows[1]).withItem(1,rows[0])
    assert(rows[0][2]==11 && rows[1][1]==10 && copy[0].len==2)
    rows=rows.withItem(1,[3]).withItem(1,[4])
    assert(rows[1][0]==4 && copy[1][2]==11)
}
""")
        self.cli("run",src)
        self.assertIn(b"list index", self.cli("run",self.source(
            'fn main(){var xs=[1] xs=xs.withItem(1,3).withItem(0,1/0)}'),status=1).stderr)
        bad=self.cli("check",self.source("fn main(){\nlet count=1\npritn(count)\n}"),"--json",status=1)
        error=json.loads(bad.stdout)["error"]
        self.assertEqual((error["line"],error["column"],error["code"]),(3,1,"E205"))
        self.assertIn('pritn',error['message'])
        for text in ['1e400','-1.8e308']:
            self.cli("run",self.source('fn main(){match parseFloat("'+text+'"){Ok(x){assert(false)} Err(msg){}}}'))

    def test_list_growth(self):
        for expr in ["xs=xs.push(i)", "xs=push(xs,i)", "xs=xs.add(i)",
                     "let next=xs.push(i) xs=next", "s=State{items:s.items.push(i),count:s.count+1}"]:
            code = """record State {items:List<Int>,count:Int}
fn add(l:List<Int>,v:Int)->List<Int>{return l.push(v)}
fn main(){var xs=emptyList<Int>() var s=State{items:xs,count:0}
for i in 0..80000 {""" + expr + "} print(" + ("s.items.len" if expr.startswith("s=") else "xs.len+s.count") + ")}"
            result = self.cli("profile", self.source(code), "--json")
            self.assertEqual(result.stdout, b"80000\n")
            profile = json.loads(result.stderr)
            # Blocks up to 64 KiB are copied, and larger ones are remapped by the kernel.
            self.assertLess(profile["copied_bytes"], 200_000)
            self.assertGreater(profile["copied_bytes"], 1_000)

    def test_profile_by_function(self):
        """The function that works most stands first, also in other processes."""
        # So much code that no compiler puts these functions in the place of their calls, also not those of the changed ones.
        code = """fn heavy(n: Int) -> Int {
    var sum = 0
    for i in 0..n / 100 { HEAVY }
    return sum
}

fn light(n: Int) -> Int {
    var sum = 1
    for i in 0..n / 100 { LIGHT }
    return sum
}

fn many(i: Int) -> Int { return heavy(60000000 + i) }

fn main() uses console, args {
    print(light(10000000) != heavy(90000000))
    if argCount() > 0 { print([1, 2].parallelMap(many).getOr([]).len) exitProgram(3) }
}"""
        code = code.replace("HEAVY", " ".join(["sum = wrapMul(sum + i, 31) / 3"] * 100)).replace("LIGHT", " ".join(["sum = wrapMul(sum + i, 37) / 3"] * 100))
        source = self.source(code)
        counts = []
        for more, status in (([], 0), (["--", "x"], 3)):
            told = json.loads(self.cli("profile", source, "--json", *more, status=status).stderr)
            by = {f["function"]: f for f in told["functions"]}
            self.assertEqual(told["functions"][0], {"function": "heavy", "place": "app.duo:1", "samples": by["heavy"]["samples"]})
            self.assertEqual(sum(f["samples"] for f in told["functions"]) + told["outside_samples"], told["samples"])
            self.assertGreater(by["heavy"]["samples"], 1.5 * by["light"]["samples"])
            self.assertGreater(by["light"]["samples"], 3)
            counts.append(by["heavy"]["samples"] / by["light"]["samples"])
        self.assertGreater(counts[1], 1.5 * counts[0])
        text = self.cli("profile", source).stderr.decode()
        self.assertRegex(text, r"Time by function, \d+ samples\n +\d+\.\d %  heavy  app\.duo:1\n +\d+\.\d %  light  app\.duo:7\n")
        # Without the command, no program has a timer or the names.
        app = self.build(code)
        self.assertNotIn(b"heavy", app.read_bytes())

    def test_server_with_its_own_protocol(self):
        """The example of the documents, with many guests who come in parts, are slow, go away or send too much, and on a local socket."""
        text = (ROOT / "docs/language.md").read_text()
        code = re.search(r"## Servers with their own protocol.*?```duoryn\n(.*?)```", text, re.S)[1]
        for local in (False, True):
            path = str(self.dir / "door")
            app = self.build(code.replace('openListener("127.0.0.1", 0)', f'openListener("unix:{path}", 0)') if local else code)
            server = subprocess.Popen([app], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                port = int(server.stdout.readline())
                self.assertEqual(port == 0, local)

                def connect():
                    s = socket.socket(socket.AF_UNIX if local else socket.AF_INET)
                    s.settimeout(20)
                    s.connect(path if local else ("127.0.0.1", port))
                    return s
                guests = [connect() for _ in range(300)]
                for n, s in enumerate(guests): s.sendall(b"x" * n)
                for s in guests[::7]: s.close()
                for n, s in enumerate(guests):
                    if n % 7: s.sendall(b"yy\n\nabc\n")
                for n, s in enumerate(guests):
                    want = b"%d\n0\n3\n" % (n + 2)
                    if n % 7: self.assertEqual(s.recv(len(want), socket.MSG_WAITALL), want)
                # One who sends far too much without a line is closed, and the others go on.
                with connect() as s, self.assertRaises((ConnectionError, AssertionError)):
                    s.sendall(b"z" * 5000000)
                    self.assertNotEqual(s.recv(1), b"")
                # One who does not read the answers does not hold up anybody.
                slow = connect()
                slow.settimeout(0.5)
                with contextlib.suppress(TimeoutError):
                    while True: slow.sendall(b"\n" * 65536)
                guests[1].sendall(b"last\n")
                self.assertEqual(guests[1].recv(2, socket.MSG_WAITALL), b"4\n")
                memory = int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{server.pid}/status").read_text())[1])
                self.assertLess(memory, 30000)
                self.assertIsNone(server.poll())
                for s in guests + [slow]: s.close()
                late = connect()
                late.sendall(b"12345\n")
                self.assertEqual(late.recv(2, socket.MSG_WAITALL), b"5\n")
                late.close()
                if not local:
                    again = self.cli("run", self.source(f'fn main() uses net {{ let _ = openListener("127.0.0.1", {port})? }}'), status=1).stderr
                    self.assertIn(b"another program uses this port", again)
            finally:
                server.kill()
                server.communicate()
        self.assertEqual(self.run_app(self.build("""fn main() uses net, connect, console {
    let door = openListener("127.0.0.1", 0)?
    print(acceptConnection(door)? == None) print(waitConnections([door], [], 0).len) print(listenerPort(door) > 0)
    let two = openListener("127.0.0.1", 0)?
    print(listenerPort(two) != listenerPort(door)) print(closeConnection(door)) print(listenerPort(door))
    print(match acceptConnection(door) { Ok(_) { "?" } Err(e) { e } })
    print(match receiveData(two, 5, 0) { Ok(_) { "?" } Err(e) { e } })
}"""), "x"), ["true", "0", "true", "true", "true", "0", "listener is not open", "connection lost"])

    def test_packets(self):
        """The example of the documents, with IPv4 and IPv6, empty and large packets, other senders and wrong uses."""
        text = (ROOT / "docs/language.md").read_text()
        code = re.search(r"## UDP packets.*?```duoryn\n(.*?)```", text, re.S)[1]
        for host in ("127.0.0.1", "::1", "::"):
            server = subprocess.Popen([self.build(code.replace("127.0.0.1", host))], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                port = int(server.stdout.readline())
                for target in {"127.0.0.1": ["127.0.0.1"], "::1": ["::1"], "::": ["127.0.0.1", "::1"]}[host]:
                    guests = [socket.socket(socket.AF_INET6 if ":" in target else socket.AF_INET, socket.SOCK_DGRAM) for _ in range(20)]
                    for n in (0, 1, 1200, 65507):
                        for s in guests:
                            s.settimeout(20)
                            s.sendto(b"x" * n, (target, port))
                            self.assertEqual(s.recvfrom(100)[0], b"%d" % n)
                    # Somebody who has gone does no harm to the others.
                    for s in guests[1:]:
                        s.sendto(b"y", (target, port))
                        s.close()
                    guests[0].sendto(b"yy", (target, port))
                    self.assertEqual(guests[0].recv(9), b"2")
                    guests[0].close()
                self.assertIsNone(server.poll())
                self.assertIn(b"another program uses this port", self.cli("run", self.source(f'use udp\nfn main() uses net {{ let _ = openUdp("{host}", {port})? }}'), status=1).stderr)
            finally:
                server.kill()
                server.communicate()
        self.assertEqual(self.run_app(self.build("""use udp
fn said(result: Result<Bool>) -> Text { return match result { Ok(_) { "sent" } Err(e) { e } } }
fn main() uses net, connect, console {
    let a = openUdp("127.0.0.1", 0)?
    let home = numericAddress("127.0.0.1", listenerPort(a))
    let start = monotonicNanos()
    print(nextPacket(a, 0)? == None, nextPacket(a, 60)? == None, monotonicNanos() - start >= 60000000)
    print(said(sendPacket(a, home, "to me")), waitConnections([a], [], 1000) == [a])
    match nextPacket(a, 0)? { Some(p) { print(p.data.asText(), p.sender == home, packetPlace(p.sender) == "127.0.0.1:" + intText(listenerPort(a))) } None { } }
    print(said(sendPacket(a, numericAddress("::1", 9), "x")), "/", said(sendPacket(a, home, bytes(65508))), "/", said(sendPacket(a, "abc", "x")), "/", said(sendPacket(a, numericAddress("127.0.0.1", 0), "x")))
    let door = openListener("127.0.0.1", 0)?
    print(match nextPacket(door, 0) { Ok(_) { "?" } Err(e) { e } }, "/", match acceptConnection(a) { Ok(_) { "?" } Err(e) { e } })
    print(closeConnection(a), said(sendPacket(a, home, "x")), "/", match nextPacket(a, 5) { Ok(_) { "?" } Err(e) { e } })
    print(match openUdp("unix:/tmp/x", 0) { Ok(_) { "?" } Err(e) { e } })
}""".replace("uses net, connect, console", "uses net, connect, console, clock")), "x"),
            ["true true true", "sent true", "to me true true", "no route to this address / a packet has at most 65507 bytes, found 65508 / expected the address of a packet or one from numericAddress / no packet can go to port 0",
             "this connection takes no packets, open one with openDatagrams / this connection is no listener", "true connection is not open / connection is not open",
             'expected an address such as 127.0.0.1, 0.0.0.0, ::1 or ::, found "unix:/tmp/x"'])

    def test_numeric_addresses(self):
        """Every form of an address is read and written as Python does."""
        app = self.build("""fn main() uses input, console {
    while true { match readLine()? { Some(line) { let a = numericAddress(line, 258) print(hexOf(a), addressText(a)) } None { return } } }
}
fn hexOf(data: Bytes) -> Text { var out = "" for b in data { out += intText(b) + "," } return out }""")
        r, texts = random.Random(6), ["", ":", "::", ":::", "1", "1.2.3", "1.2.3.4.5", "01.2.3.4", "::1.2.3.4", "1::1.2.3", "::ffff:255.255.255.255", "::1%lo", "1:2:3:4:5:6:7:8:9", "::1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7::"]
        for _ in range(3000):
            groups = [r.choice(["0", "0", "0", "1", "ffff", "a0b", "0AbC", "00f0"]) for _ in range(r.choice([8, 8, 8, 7, 9, 3]))]
            text = ":".join(groups)
            if r.random() < .5:
                a, b = sorted((r.randrange(9), r.randrange(9)))
                text = ":".join(groups[:a]) + "::" + ":".join(groups[b:])
            if r.random() < .2: text = text.rsplit(":", 1)[0] + ":" + ".".join(str(r.choice([0, 9, 10, 99, 255, 256])) for _ in range(4))
            if r.random() < .2:
                at = r.randrange(len(text) + 1)
                text = text[:at] + r.choice(":.0gx% -1") + text[at + r.randrange(2):]
            if r.random() < .2: text = ".".join(str(r.choice([0, 1, 10, 99, 100, 255, 256, 1000])) for _ in range(r.choice([4, 4, 4, 3, 5])))
            texts.append(text)
        for text, got in zip(texts, subprocess.run([app], input="\n".join(texts) + "\n", capture_output=True, text=True, check=True, timeout=30).stdout.split("\n")[:-1], strict=True):
            try: address = ipaddress.ip_address(text)
            except ValueError: address = None
            if address is None or "%" in text: want = " "
            else:
                raw = b"\x02\0\x01\x02" + address.packed + bytes(8) if address.version == 4 else b"\x0a\0\x01\x02" + bytes(4) + address.packed + bytes(4)
                inside = address.ipv4_mapped if address.version == 6 else None
                want = "".join(f"{b}," for b in raw) + " " + str(inside or address)
            self.assertEqual(got, want, text)

    def test_door_with_too_many_guests(self):
        """The same example with room for few. Who comes too often waits outside, nobody ends the server, and it does not spin."""
        text = (ROOT / "docs/language.md").read_text()
        code = re.search(r"## Servers with their own protocol.*?```duoryn\n(.*?)```", text, re.S)[1].replace("MOST_GUESTS: Int = 900", "MOST_GUESTS: Int = 80")
        server = subprocess.Popen([self.build(code)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (100, 100)))
        try:
            port = int(server.stdout.readline())
            guests = [socket.create_connection(("127.0.0.1", port), timeout=20) for _ in range(150)]
            for s in guests[:80]:
                s.sendall(b"abc\n")
                self.assertEqual(s.recv(2, socket.MSG_WAITALL), b"3\n")
            guests[149].sendall(b"abcd\n")
            time.sleep(.3)
            self.assertIsNone(server.poll())
            self.assertLess(sum(map(int, Path(f"/proc/{server.pid}/stat").read_text().split()[13:15])), 20)
            for s in guests[:80]: s.close()
            self.assertEqual(guests[149].recv(2, socket.MSG_WAITALL), b"4\n")
            for s in guests: s.close()
        finally:
            server.kill()
            server.communicate()

    def test_choice_of_tests(self):
        source = self.source('use other\nfn main() { print(n()) }\ntest "adds two" { assert(n() == 1) }\ntest "adds three" { assert(n() == 2) }\ntest "a \\"quote" { }')
        self.source('fn n() -> Int { return 1 }\ntest "of the module" { }', "other.duo")
        def told(*words, status=0): return sorted(self.cli("test", source, *words, status=status).stdout.decode().splitlines())
        self.assertEqual(told("two"), ["1 passed, 0 failed", "PASS adds two"])
        self.assertEqual(told("adds", status=1), ["1 passed, 1 failed", "FAIL adds three", "PASS adds two"])
        self.assertEqual(told("module"), ["1 passed, 0 failed", "PASS of the module"])
        self.assertEqual(len(told(status=1)), 5)
        self.assertIn(b'has \"nothing\" in its name'.replace(b"\\", b""), self.cli("test", source, "nothing", status=1).stderr)

    def test_locks_and_staging(self):
        src = self.source('use lib\nfn main(){print(f())} test "f" {assert(f()==7)}')
        self.source("fn f()->Int{return 7}", "lib.duo")
        copy = self.dir / "duoryn.lock"
        told = self.cli("lock", src, "--check", status=1).stderr.decode()
        self.assertEqual(told, f"no such file or folder: {copy}, duoryn lock {src} makes it\n")
        self.cli("lock", src)
        self.cli("lock", src, "--check")
        lib = self.source("fn f()->Int{return 8}", "lib.duo")
        other = f"{copy} has another text of {lib}. When the change is right, duoryn lock {src} takes it over\n"
        for command in ["run", "test", "build", "profile", "simulate"]:
            self.assertEqual(self.cli(command, src, status=1).stderr.decode(), other)
        self.cli("lock", src)
        self.assertEqual(self.cli("run", src).stdout, b"8\n")
        self.source('fn f()->Int{return 8}\nfn main(){print(f())} test "f" {assert(f()==8)}')
        told = self.cli("run", src, status=1).stderr.decode()
        self.assertEqual(told, other.replace(f"another text of {lib}", "a file that the program no longer imports"))
        copy.write_text("something else")
        for command in ["run", "lock"]:
            told = self.cli(command, src, status=1).stderr.decode()
            self.assertEqual(told, f"this file is no copy of sources, move it away: {copy}\n")
        self.assertEqual(copy.read_text(), "something else")
        copy.unlink()
        self.source('use lib\nfn main(){print(f())} test "f" {assert(f()==7)}')
        stale = self.source("unrelated", "app.duo.duoryn-tmp.0")
        self.cli("fmt", src)
        self.assertEqual(stale.read_text(), "unrelated")
        self.cli("fmt", src, "--check")

    def test_lines_of_the_project_file(self):
        """A wrong line in duoryn.toml, and a place without a module, are named exactly."""
        app, shop = self.dir / "app", self.dir / "shop/src"
        app.mkdir()
        shop.mkdir(parents=True)
        (shop / "lib.duo").write_text("fn two() -> Int { return 2 }\n")
        (app / "main.duo").write_text("use shop\nfn main() { print(two()) }\n")
        manifest = app / "duoryn.toml"
        def run(text):
            manifest.write_text(text)
            done = subprocess.run([DUO, "run", "main.duo"], cwd=app, capture_output=True, text=True, timeout=30)
            return done.stdout + done.stderr.replace(f"main.duo:1:5  E110  {app}/", "").removesuffix("\n")
        for text in ('[dependencies]\nshop = "../shop"', '# a\n[package]\nname = 5\n[dependencies] # x\n\n  shop="../shop" # y\n[other]\nshop = ??\n'):
            self.assertEqual(run(text), "2\n", text)
        form = 'expected a line such as prices = "../prices" or prices = { path = "../prices", uses = ["files"] }, found '
        for text, told in {
                "[dependencies]\nshop = ../shop\n": 'duoryn.toml:2: ' + form + '"shop = ../shop"', "[dependencies]\n\nshop = '../shop'\n": "duoryn.toml:3: " + form + "\"shop = '../shop'\"",
                '[dependencies]\nshop: "../shop"\n': 'duoryn.toml:2: ' + form + r'"shop: \"../shop\""', '[dependencies]\nshop = ""\n': 'duoryn.toml:2: ' + form + r'"shop = \"\""',
                '[dependencies]\nshop = "../shop" x\n': 'duoryn.toml:2: ' + form + r'"shop = \"../shop\" x"',
                '[dependencies]\nshop = "../shop"\nshop = "../shop"\n': "duoryn.toml:3: shop stands twice in [dependencies]", "[dependencies]\n[dependencies]\n": "duoryn.toml:2: [dependencies] stands twice",
                '[dependencies]\nmy-shop = "../shop"\n': 'duoryn.toml:2: a module has a name of letters, digits and underscores, found "my-shop"',
                '[dependencies]\nhttp = "../shop"\n': "duoryn.toml:2: http is a module of the library, choose another name",
                '[dependencies.shop]\npath = "../shop"\n': 'duoryn.toml:1: expected [dependencies], found "[dependencies.shop]"',
                '[dependencies]\nshop = "../shap"\n': f'duoryn.toml has the place "../shap" for shop, but there is neither a file {self.dir}/shap nor src/lib.duo in it'}.items():
            self.assertEqual(run(text), told, text)
        self.assertEqual(run('shop = "../shop"\n'), f"main.duo:1:5  E110  cannot resolve module shop, there is no {app}/shop.duo")
        def edit(*command, status=0):
            done = subprocess.run([DUO, *command], cwd=app, capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, status, done.stderr)
            return done.stderr
        manifest.write_text("[a]\nb = 1")
        edit("add", "shop", "../shop")
        self.assertEqual(manifest.read_text(), '[a]\nb = 1\n[dependencies]\nshop = "../shop"\n')
        self.assertEqual(edit("add", "shop", "../shop", status=1), "shop stands in duoryn.toml already\n")
        self.assertEqual(edit("remove", "shup", status=1), "there is no shup in duoryn.toml, did you mean shop?\n")
        self.assertEqual(edit("add", "http", "../shop", status=1), "http is a module of the library, choose another name\n")
        edit("remove", "shop")
        self.assertEqual(manifest.read_text(), "[a]\nb = 1\n[dependencies]\n")
        manifest.unlink()
        manifest.mkdir()
        done = subprocess.run([DUO, "check", "main.duo"], cwd=app, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stderr, f"main.duo:1:5  E110  expected a file, found a folder: {manifest}\n")

    def test_limits_of_packages(self):
        """A package uses only what its line allows, whatever way leads to it."""
        app = self.dir / "app"
        for name, text in {"app/main.duo": "use shop\nuse near\nfn main() uses files, clock, console { print(total()) print(own()) }\n",
                           "app/near.duo": "fn own() -> Int uses clock { return min(unixMillis(), 1) }\n",
                           "shop/src/lib.duo": "use parts\nuse deep\nfn total() -> Int { print(\"shop\") return part() + depth() }\nfn spare() -> Bool uses files { return fileInfo(\"/\").isOk() }\n",
                           "shop/src/parts.duo": "fn part() -> Int { return 2 }\n",
                           "shop/duoryn.toml": '[dependencies]\ndeep = { path = "../deep", uses = ["clock", "files"] }\n',
                           "deep/src/lib.duo": "fn depth() -> Int { return 3 }\n"}.items():
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        def run(line, command="run"):
            (app / "duoryn.toml").write_text("[dependencies]\n" + line + "\n")
            done = subprocess.run([DUO, command, "main.duo"], cwd=app, capture_output=True, text=True, timeout=30)
            return done.stdout + done.stderr
        plain = 'shop = "../shop"'
        def allowed(*words): return 'shop = { path = "../shop", uses = [' + ", ".join(f'"{word}"' for word in words) + "] } # why"
        # The function spare is never called, and the program's own files are free.
        for line in plain, allowed(), allowed("files"), 'shop={path="../shop"}': self.assertEqual(run(line), "shop\n5\n1\n", line)
        # Something in a file of the package begins to look at files.
        (self.dir / "shop/src/parts.duo").write_text("fn part() -> Int uses files, clock { return fileInfo(\"/\").getOr([]).len * 0 + min(unixMillis(), 2) }\n")
        (self.dir / "shop/src/lib.duo").write_text("use parts\nuse deep\nfn total() -> Int uses files, clock { return part() + depth() }\n")
        for command in "run", "check", "build":
            told = run(allowed("clock"), command)
            self.assertRegex(told, r"shop/src/(lib|parts)\.duo:\d+:\d+  E307  a package may use only what duoryn.toml allows it, and (total|part) uses files\. When that is right, add it there: ")
            self.assertIn('uses = ["files", "clock"] }', told)
        self.assertIn("E307", run(plain))
        self.assertEqual(run(allowed("files", "clock")), "5\n1\n")
        # A package inside of a package gets no more than both lines allow.
        (self.dir / "shop/src/parts.duo").write_text("fn part() -> Int { return 2 }\n")
        (self.dir / "shop/src/lib.duo").write_text("use parts\nuse deep\nfn total() -> Int uses clock { return part() + depth() }\n")
        (self.dir / "deep/src/lib.duo").write_text("fn depth() -> Int uses clock { return min(unixMillis(), 3) }\n")
        self.assertEqual(run(allowed("clock")), "5\n1\n")
        self.assertIn("E307", run(allowed("files")))
        (self.dir / "shop/duoryn.toml").write_text('[dependencies]\ndeep = "../deep"\n')
        self.assertRegex(run(allowed("clock")), r"deep/src/lib\.duo:1:\d+  E307 .* depth uses clock")
        # The program loads it itself, so what it allows counts too.
        (app / "main.duo").write_text("use shop\nuse deep\nuse near\nfn main() uses files, clock, console { print(total()) print(own() + depth()) }\n")
        self.assertEqual(run(allowed("clock") + '\ndeep = { path = "../deep", uses = ["clock"] }'), "5\n4\n")
        self.assertIn("E307", run(allowed("clock") + '\ndeep = "../deep"'))
        for line, told in {allowed("file"): 'there is no permission "file", did you mean files? The words are console, args', 'shop = { path = "../shop", uses = "files" }': "expected a line such as",
                           'shop = { path = "../shop", uses = ["files" }': "expected a line such as", 'shop = { uses = ["files"] }': "expected a line such as", 'shop = { path = "../shop': "expected a line such as",
                           'shop = { path = "../shop" uses = ["files"] }': "expected a line such as", 'shop = { path = "../shop", uses = ["files",] }': "expected a line such as"}.items():
            self.assertIn("duoryn.toml:2: " + told, run(line), line)
        # Every place where code can stand counts, not only a plain function.
        look = 'fileInfo("/").getOr([]).len'
        for code, use, word in [(f"fn show<T>(x: T) -> Int uses files {{ return {look} }}", "print(show(3))", "files"), (f"const SIZE: Int = {look}", "print(shop.SIZE)", "files"),
                                (f"const SIZE: Int = {look}\nfn size() -> Int {{ return SIZE }}", "print(size())", "files"), (f"record Shop {{ size: Int = {look} }}", "print(Shop {}.size)", "files"),
                                ("fn sizes(x: List<Text>) -> Int uses files { return x.map(p => fileInfo(p).getOr([]).len).len }", 'print(sizes(["/"]))', "files"),
                                (f"fn job() uses files {{ print({look}) }}\nfn begin() uses net {{ runEvery(1000, job) }}", "begin()", "files, net|net|files"),
                                ('use client\nfn get() -> Bool uses connect, clock, random, files { return fetch(FetchRequest { url: "http://127.0.0.1:1/" }).isOk() }', "print(get())", ".*connect.*")]:
            (self.dir / "shop/src/lib.duo").write_text(code + "\n")
            (app / "main.duo").write_text(f"use shop\nfn main() uses files, clock, console, net, connect, random {{ {use} }}\n")
            self.assertRegex(run(plain, "check"), rf"shop/src/lib\.duo:\d+:\d+  E307 .* uses ({word})\. When", code)
            self.assertEqual(run(allowed("files", "net", "connect", "clock", "random"), "check").count("E307"), 0, code)
        (app / "duoryn.toml").unlink()
        for words, status, text in (["shop", "../shop", "clock", "files"], 0, '[dependencies]\nshop = { path = "../shop", uses = ["clock", "files"] }\n'), (["other", "../shop", "clocks"], 1, None):
            done = subprocess.run([DUO, "add", *words], cwd=app, capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, status, done.stderr)
            if text: self.assertEqual((app / "duoryn.toml").read_text(), text)

    # Functions as arguments

    def test_permissions_of_functions_in_packages(self):
        """A package does not use what a function of the program uses that it gets, but what its own functions use."""
        app = self.dir / "app"
        for name in "app", "shop/src": (self.dir / name).mkdir(parents=True)
        (app / "duoryn.toml").write_text('[dependencies]\nshop = { path = "../shop", uses = ["clock"] }\n')
        look = 'fileInfo("/").getOr([]).len * 0'
        def run(shop, uses):
            (self.dir / "shop/src/lib.duo").write_text(shop + "\n")
            (app / "main.duo").write_text(f"use shop\nfn size(n: Int) -> Int uses files {{ return {look} + n }}\nfn main() uses files, clock, console {{ {uses} }}\n")
            done = subprocess.run([DUO, "run", "main.duo"], cwd=app, capture_output=True, text=True, timeout=30)
            return done.stdout + done.stderr
        twice = "fn twice(f: fn(Int) -> Int uses files) -> Int uses files { return f(f(1)) }"
        for shop, uses, told in [(twice, "print(twice(size))", "1\n"), (twice, f"print(twice(n => {look} + n + 1))", "3\n"), (twice, "print(twice(n => size(n)))", "1\n"),
                                 (twice + "\nfn more(f: fn(Int) -> Int uses files) -> Int uses files { return twice(n => f(n) + 1) }", "print(more(size))", "3\n")]:
            self.assertEqual(run(shop, uses), told, shop)
        own = f"fn own(n: Int) -> Int uses files {{ return {look} + n }}\n"
        for shop, uses in [(own + twice + "\nfn go() -> Int uses files { return twice(own) }", "print(go())"), (own + twice + "\nfn go() -> Int uses files { return twice(n => own(n)) }", "print(go())"),
                           (twice + f"\nfn go() -> Int uses files {{ return twice(n => {look}) }}", "print(go())"), (own + "fn both(f: fn(Int) -> Int uses files) -> Int uses files { return own(f(1)) }", "print(both(n => n))"),
                           (own + "fn both(f: fn(Int) -> Int uses files) -> Int uses files { return own(f(1)) }", "print(both(shop.own))"),
                           (own + "fn wide(f: fn(Int) -> Int uses files, clock) -> Int uses files, clock { return f(1) }\nfn go() -> Int uses files, clock { return wide(own) }", "print(go())")]:
            self.assertRegex(run(shop, uses), r"E307  a package may use only what duoryn.toml allows it, and \S.* uses files\. When", shop)

    def test_editor_knows_kept_functions(self):
        code = '''// One page of the program.
record Route { path: Text, handle: fn(Text) -> Text }

fn adder(n: Int) -> fn(Int) -> Int { return x => x + n }

fn call(route: Route, name: Text) -> Text { return route.handle(name) }

fn main() {
    let greeting = "Hello "
    let plus = adder(2)
    let twice: fn(Int) -> Int = number => number * 2
    let route = Route { path: "/", handle: name => greeting + name }
    print(call(route, "Ada"), plus(1), twice(4), [1].map(plus).len, 4.twice())
}
'''
        e = self.editor(main=code)
        self.assertEqual(e.findings("main.duo"), [])
        def hover(mark): return e.at("hover", "main.duo", mark)["contents"]["value"].split("\n")[1]
        for mark, told in [("let |plus", "let plus: fn(Int) -> Int"), (", |plus(1)", "let plus: fn(Int) -> Int"), ("|twice(4)", "let twice: fn(Int) -> Int"), ("=> |number *", "number: Int"),
                           ("route.|handle(name)", "handle: fn(Text) -> Text"), ("=> |greeting", "let greeting: Text"), ("+ |name }", "name: Text"), (".map(|plus)", "let plus: fn(Int) -> Int"), ("x + |n }", "n: Int"), ("4.|twice()", "let twice: fn(Int) -> Int")]:
            with self.subTest(mark): self.assertEqual(hover(mark), told)
        def leads(mark):
            found = e.at("definition", "main.duo", mark)["range"]["start"]
            return found["line"] + 1, found["character"] + 1
        for mark, place in [(", |plus(1)", (10, 9)), ("route.|handle(name)", (2, 28)), ("=> |greeting", (9, 9)), ("x + |n }", (4, 10)), ("=> |x +", (4, 45))]:
            with self.subTest(mark): self.assertEqual(leads(mark), place)
        def renamed(mark, new): return changed(code, e.at("rename", "main.duo", mark, newName=new)["changes"][e.uri("main.duo")])
        for mark, new, want in [("let |plus", "more", code.replace("plus", "more")), ("Text, |handle", "answer", code.replace("handle", "answer")), ("let |greeting", "word", code.replace("greeting", "word")), ("4.|twice()", "double", code.replace("twice", "double"))]:
            with self.subTest(mark): self.assertEqual(renamed(mark, new), want)
        def labels(before, typed):
            e.change("main.duo", code.replace(before, before + typed, 1))
            return [x["label"] for x in sorted(e.at("completion", "main.duo", before + typed + "|")["items"], key=lambda x: x["sortText"])]
        self.assertEqual(labels("let plus = adder(2)\n", "    let y = pl")[0], "plus")
        self.assertEqual(labels("-> Text { ", "route.ha")[0], "handle")
        self.assertEqual(labels("let plus = adder(2)\n", "    let y: fn(Int) -> Int = z => gree")[0], "greeting")

    def test_editor_knows_functions_as_arguments(self):
        code = '''// Calls it for each item.
fn each<T>(items: List<T>, body: fn(T, Int) -> Bool uses clock, console, limit: Int) -> Int uses clock, console {
    var count = 0
    for item in items { if count < limit && body(item, count) { count += 1 } }
    return count
}

fn again(times: Int, body: fn()) {
    for i in 0..times { body() }
    if times > 9 { again(times - 1, body) }
}

fn short(word: Text, at: Int) -> Bool { return word.len < at }

fn main() uses clock, console {
    let most = 3
    var total = 0
    let found = each(["a", "bc"], (word, at) => {
        total += word.len
        at < most
    }, 5)
    again(2, () => print(total))
    print(found + each(["a"], short, 1))
}
'''
        e = self.editor(main=code)
        self.assertEqual(e.findings("main.duo"), [])
        def hover(mark): return e.at("hover", "main.duo", mark)["contents"]["value"].split("\n")[1]
        for mark, told in [("&& |body(item", "body: fn(T, Int) -> Bool uses clock, console"), ("1, |body)", "body: fn()"), ("|word.len\n", "word: Text"), ("|at < most", "at: Int"), ("at < |most", "let most: Int"),
                           ("|total += word", "var total: Int"), ("(|word, at)", "word: Text"), ('"], |short', "fn short(word: Text, at: Int) -> Bool"), ("print(|total))", "var total: Int")]:
            with self.subTest(mark): self.assertEqual(hover(mark), told)
        def leads(mark):
            found = e.at("definition", "main.duo", mark)["range"]["start"]
            return found["line"] + 1, found["character"] + 1
        for mark, place in [("&& |body(item", (2, 28)), ("|body()", (8, 22)), ("|at < most", (18, 42)), ("|total += word", (17, 9)), ('"], |short', (13, 4)), ("+ |each([", (2, 4))]:
            with self.subTest(mark): self.assertEqual(leads(mark), place)
        def renamed(mark, new):
            result = e.at("rename", "main.duo", mark, newName=new)
            return changed(code, result["changes"][e.uri("main.duo")])
        for mark, new, want in [("total |= 0", "", ""), ("(|word, at)", "w", code.replace("(word, at)", "(w, at)").replace("+= word", "+= w")), ("var |total", "sum", code.replace("total", "sum")),
                                ("let |most", "m", code.replace("most", "m")), ("fn |short", "tiny", code.replace("short", "tiny")),
                                ("times: Int, |body", "job", code.replace("times: Int, body", "times: Int, job").replace("body()", "job()").replace("1, body)", "1, job)"))]:
            if new:
                with self.subTest(mark): self.assertEqual(renamed(mark, new), want)
        def ask(kind, before, typed):
            text = code.replace(before, before + typed.replace("|", ""), 1)
            e.change("main.duo", text)
            return e.at(kind, "main.duo", before + typed if "|" in typed else before + typed + "|")
        def labels(before, typed): return [x["label"] for x in sorted(ask("completion", before, typed)["items"], key=lambda x: x["sortText"])]
        self.assertEqual(labels("=> {\n", "        let y = m")[0], "most")
        self.assertEqual(labels("=> {\n", "        let y = w")[0], "word")
        self.assertEqual(labels("=> {\n", "        let y = word.trimS")[0], "trim")
        self.assertEqual(labels("var count = 0\n", "    let y = b")[0], "body")
        self.assertLessEqual({"Int", "Text", "List"}, set(labels("fn short(word: Text, at: Int", ", more: fn(")))
        self.assertLessEqual({"clock", "files"}, set(labels("fn short(word: Text, at: Int", ", more: fn(Int) uses ")))
        def call(before, typed):
            shown = ask("signatureHelp", before, typed)
            return shown and (shown["signatures"][shown["activeSignature"]]["label"], shown["activeParameter"])
        self.assertEqual(call("var count = 0\n", "    let y = body(items[0], |0)\n"), ("body: fn(T, Int) -> Bool uses clock, console", 1))
        form = "fn each<T>(items: List<T>, body: fn(T, Int) -> Bool uses clock, console, limit: Int) -> Int uses clock, console"
        self.assertEqual(call("var total = 0\n", "    let y = each([1], short, |3)\n"), (form, 2))
        e.change("main.duo", code)
        self.assertEqual(len(e.at("signatureHelp", "main.duo", "(|word, at)")["signatures"][0]["parameters"]), 3)
        self.assertEqual(e.ask("textDocument/formatting", {"textDocument": {"uri": e.uri("main.duo")}}), [])
        # An error behind => stands in its line, and the lines around it keep their meaning.
        e.change("main.duo", code.replace("total += word.len", "total += word.size"))
        self.assertEqual([x[0] for x in e.findings("main.duo")], [19])
        self.assertEqual(hover("|at < most"), "at: Int")
        self.assertEqual(e.stop(), (0, b""))

    def test_functions_as_arguments_run(self):
        """All rules of tests/functions.duo, and the memory of a program that uses them is free at its end."""
        told = self.cli("test", ROOT/"tests/functions.duo").stdout.decode()
        self.assertRegex(told, r"(?m)^\d+ passed, 0 failed$")
        code = (ROOT/"tests/functions.duo").read_text()
        names = re.findall(r'^test "([^"]+)" \{$', code, re.M)
        self.assertEqual(len(names), told.count("PASS "))
        for i, name in enumerate(names): code = code.replace(f'test "{name}" {{', f"fn part{i}() {{")
        path = self.source(code + "fn main() {\n    let before = memoryLive()\n" + "".join(f"    part{i}()\n" for i in range(len(names))) + "    print(memoryLive() - before)\n}\n", "parts.duo")
        self.assertEqual(self.cli("run", path).stdout, b"0\n")

    def test_functions_that_are_kept(self):
        """All rules of tests/stored.duo, with a compiler as it is."""
        told = self.cli("test", ROOT/"tests/stored.duo").stdout.decode()
        self.assertRegex(told, r"(?m)^\d+ passed, 0 failed$")

    def test_kept_functions_and_the_compiler(self):
        """A variable with the name of functions in two modules, 16 parameters, the spaces of a call, and a wrong name that costs next to nothing."""
        for name in ("orders", "users"): (self.dir / f"{name}.duo").write_text("fn total(n: Int) -> Int { return n }\n")
        use = "use orders\nuse users\n"
        code = use + "fn ap(total: fn(Int) -> Int) -> Int { return total(4) }\nfn main() {\n    let total: fn(Int) -> Int = x => x * 3\n    print(total(1), ap(x => x + 1))\n}\n"
        self.assertEqual(self.cli("run", self.source(code)).stdout, b"3 5\n")
        self.assertIn(b"E211  total stands in several modules (orders, users)", self.cli("check", self.source(use + "fn main() { print(total(1)) }\n"), status=1).stderr)
        names = [f"a{i}" for i in range(16)]
        types = ", ".join(["Int"] * 16)
        code = f"fn t({', '.join(n + ': Int' for n in names)}) -> Int {{ return a0 }}\nfn main() {{\n    let f: fn({types}) -> Int = t\n    print(f({', '.join('1' * 16)}))\n}}\n"
        self.assertIn(b"E105  a function that is kept as a value has at most 15 parameters", self.cli("check", self.source(code), status=1).stderr)
        path = self.source("fn main() { print(mk (2) (3), l[0] (1)) }\n")
        self.cli("fmt", path)
        self.assertEqual(Path(path).read_text(), "fn main() { print(mk(2)(3), l[0](1)) }\n")
        path = self.source("fn mk() -> fn(Int) -> Int { return x => x }\nfn main() { print(mk()(1) + nope(4)) }\n")
        # The system counts the memory of the process that starts a program as well, so a small one does it.
        code = "import resource, subprocess, sys; subprocess.run(sys.argv[1:]); print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)"
        told = subprocess.run([sys.executable, "-c", code, str(DUO), "check", str(path)], capture_output=True)
        self.assertIn(b"E205  unknown function: nope", told.stderr)
        self.assertLess(int(told.stdout), 200000)

    def test_waiting_for_a_connection_is_no_disk_failure(self):
        """Handlers that wait for a connection are counted, and a file that cannot be saved is noted. Both once stood in one place."""
        code = '''use http
fn handle(req: Request) -> Response uses net, connect, files, clock {
    if req.path == "/hold" {
        let _ = keptConnection("one", 1, 1000)
        sleepMillis(1500)
    }
    if req.path == "/wait" { let _ = keptConnection("one", 1, 1200) }
    return Response { body: match syncFile(1) { Ok(_x) { "synced" } Err(why) { why } } }
}
fn main() uses net, console, connect, files, clock {
    assert(openFile("data", true)? == 1)
    print(listen(0)?)
    serveHttp(handle, 6)
}'''
        (self.dir / "data").write_text("x")
        with self.serving(code) as (port, _), concurrent.futures.ThreadPoolExecutor(8) as many:
            def ask(path):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=20) as r: return r.read()
            hold = many.submit(ask, "/hold")
            time.sleep(.2)
            others = [many.submit(ask, "/wait") for _ in range(3)]
            time.sleep(.2)
            self.assertEqual([ask("/sync") for _ in range(12)], [b"synced"] * 12)
            for one in [hold, *others]: self.assertEqual(one.result(), b"synced")

    def test_connections_of_main_outlive_its_server(self):
        code = '''use http
fn handle(_r: Request) -> Response { return Response { body: "" } }
fn main() uses net, console, connect, clock, args {
    let door = openListener("127.0.0.1", 0)?
    print(listen(0)?)
    serveHttp(handle, 1)
    print(listenerPort(door) > 0, closeConnection(door), closeConnection(door))
}'''
        path = self.source(code, "after.duo")
        self.cli("build", path, "-o", "after")
        process = subprocess.Popen(["./after"], cwd=self.dir, stdout=subprocess.PIPE)
        with process:
            try: urllib.request.urlopen(f"http://127.0.0.1:{int(process.stdout.readline())}/", timeout=10).close()
            finally: process.terminate()
            self.assertEqual(process.stdout.read(), b"true true false\n")

    def test_sockets_of_main_outlive_workers(self):
        """The search for connections that a dead worker has left behind takes none of main, whatever its number is."""
        code = '''use http
fn handle(_r: Request) -> Response { return Response { body: "" } }
fn main() uses net, console, connect, clock, args {
    for i in 0..1100 { let _ = openListener("127.0.0.1", 0)? }
    print(listenerPort(openListener("127.0.0.1", 0)?))
    print(listen(0)?)
    serveHttp(handle, 2)
}'''
        path = self.source(code, "many.duo")
        self.cli("build", path, "-o", "many")
        process = subprocess.Popen(["bash", "-c", "ulimit -n 4096; exec ./many"], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with process:
            try:
                door, port = int(process.stdout.readline()), int(process.stdout.readline())
                until = time.monotonic() + 2.5
                def visit():
                    while time.monotonic() < until:
                        try:
                            with socket.create_connection(("127.0.0.1", port), 1) as c:
                                c.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                                c.recv(200)
                        except OSError: pass
                with concurrent.futures.ThreadPoolExecutor(8) as many:
                    for _ in range(8): many.submit(visit)
                    while time.monotonic() < until:
                        time.sleep(.03)
                        for child in Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()[:1]:
                            with contextlib.suppress(OSError): os.kill(int(child), signal.SIGKILL)
                socket.create_connection(("127.0.0.1", door), 2).close()
            finally: process.terminate()

    def test_kept_functions_in_other_processes(self):
        path = self.source('''use http
use client
record Route { path: Text, handle: fn(Request) -> Response }
fn answer(routes: List<Route>, r: Request) -> Response {
    for route in routes { if route.path == r.path { return route.handle(r) } }
    return Response { status: 404, body: "nothing at " + r.path }
}
fn site(routes: List<Route>) -> Text uses console, net { return testServer(r => answer(routes, r)) }
fn start(handle: fn(Request) -> Response) -> Text uses console, net { return testServer(handle) }
fn adder(n: Int) -> fn(Int) -> Int uses none { return x => x + n }
fn hello(r: Request) -> Response { return Response { body: "hello" } }
test "servers" uses console, net, connect, clock, random, files {
    let name = "Ada"
    let a = site([Route { path: "/a", handle: r => Response { body: "A " + name } }, Route { path: "/h", handle: hello }])
    assert(fetch(FetchRequest { url: a + "/a" })?.body == "A Ada")
    assert(fetch(FetchRequest { url: a + "/h" })?.body == "hello")
    assert(fetch(FetchRequest { url: a + "/x" })?.status == 404)
    let word = "bye"
    assert(fetch(FetchRequest { url: start(r => Response { body: word }) + "/a" })?.body == "bye")
    let kept = Route { path: "/", handle: r => Response { body: word + word } }
    assert(fetch(FetchRequest { url: testServer(kept.handle) + "/a" })?.body == "byebye")
}
test "parallel" {
    let k = 10
    let start = memoryLive()
    for i in 0..3 {
        assert([1, 2, 3].parallelMap(x => x * k + i) == Ok([10 + i, 20 + i, 30 + i]))
        assert([1, 2, 3].parallelMap(adder(i)) == Ok([1 + i, 2 + i, 3 + i]))
        assert(["a", "b"].parallelMap(t => t + intText(k)) == Ok(["a10", "b10"]))
    }
    assert(memoryLive() == start)
}
test "jobs" uses console, net, connect, clock, random, files {
    for name in ["a", "b"] { runEvery(20, () => { let _ = writeFile("ran-" + name, "ran " + name) }) }
    let url = testServer(r => Response { body: "x" })
    assert(fetch(FetchRequest { url: url + "/" })?.body == "x")
    var left = 200
    while left > 0 && (readText("ran-a") != Ok("ran a") || readText("ran-b") != Ok("ran b")) {
        sleepMillis(20)
        left -= 1
    }
    assert(left > 0)
}
''', "kept.duo")
        self.assertIn(b"3 passed, 0 failed", self.cli("test", path, seconds=30).stdout)

    def test_functions_as_arguments_in_other_processes(self):
        path = self.source('''use http
use client
fn square(n: Int) -> Int uses none { return n * n }
fn spread(items: List<Int>, f: fn(Int) -> Int uses none) -> Result<List<Int>> { return items.parallelMap(f) }
fn start(handle: fn(Request) -> Response) -> Text uses console, net { return testServer(handle) }
fn hello(r: Request) -> Response { return jsonResponse(200, "named " + r.path) }
test "processes" uses console, net, connect, clock, random, files {
    assert(spread([1, 2, 3], square) == Ok([1, 4, 9]))
    assert(spread([1, 2, 3], x => x + 1) == Ok([2, 3, 4]))
    assert(fetch(FetchRequest { url: start(r => jsonResponse(200, "hi " + r.path)) + "/a" })?.body == "hi /a")
    assert(fetch(FetchRequest { url: start(hello) + "/b" })?.body == "named /b")
}
''', "p.duo")
        self.assertIn(b"1 passed, 0 failed", self.cli("test", path).stdout)
        head = "fn spread(items: List<Int>, f: fn(Int) -> Int"
        path = self.source(head + " uses none) -> Result<List<Int>> { return items.parallelMap(f) }\nfn main() {\n    let k = 2\n    print(toJson(spread([1], x => x + k).getOr([])))\n}\n", "taken.duo")
        self.assertEqual(self.cli("run", path).stdout, b"[3]\n")
        for code, told in [(head + ") -> Result<List<Int>> { return items.parallelMap(f) }\nfn main() { }\n", "1:29  E305  parallelMap needs a function without permissions, but f can use console, so write uses none behind its type")]:
            path = self.source(code, "wrong.duo")
            self.assertEqual(self.cli("check", path, status=1).stderr.decode(), f"{path}:{told}\n")

    def test_reports_about_functions_as_arguments(self):
        """A function has one entry with its source types, whatever its callers give it."""
        library = '''// Keeps what the test wants.
fn keep(items: List<Int>, test: fn(Int) -> Bool) -> List<Int> {
    var kept: List<Int> = []
    for n in items { if test(n) { kept.push(n) } }
    return kept
}

fn each<T>(items: List<T>, body: fn(T) uses clock) uses clock { for item in items { body(item) } }

fn hot(f: fn(Int) -> Int uses none, n: Int) -> Int uses none noalloc { return f(n) + 1 }
'''
        use = '''
fn even(n: Int) -> Bool { return n % 2 == 0 }

fn main() uses clock, console {
    let limit = 3
    var sum = 0
    each([1, 2], n => { sum += n + min(unixMillis(), 0) })
    print(keep([1, 2, 3], n => n < limit).len + keep([4], even).len + hot(n => n + sum, 2))
}
'''
        first, second = self.source(library, "a.duo"), self.source(library + use, "b.duo")
        told = self.cli("diff", first, second, status=2).stdout.decode()
        self.assertEqual(sorted(line.split("(")[0] for line in told.splitlines()), ["Added   fn even", "Added   fn main"])
        shown = {x["name"]: x for x in json.loads(self.cli("explain", second, "--json").stdout)["functions"]}
        self.assertEqual(list(shown), ["keep", "each", "hot", "even", "main"])
        self.assertEqual({name: (x["signature"], x["effects"], x["may_allocate"]) for name, x in shown.items() if name != "main"},
                         {"keep": ("fn keep(items: List<Int>, test: fn(Int) -> Bool) -> List<Int>", ["console"], True), "each": ("fn each<T>(items: List<T>, body: fn(T) uses clock) uses clock", ["clock"], True),
                          "hot": ("fn hot(f: fn(Int) -> Int uses none, n: Int) -> Int noalloc uses none", [], False), "even": ("fn even(n: Int) -> Bool", [], False)})
        self.assertEqual(sorted(shown["main"]["calls"]), ["each", "hot", "keep"])
        self.assertEqual([x["name"] for x in json.loads(self.cli("doc", first, "--json").stdout)["functions"]], ["keep", "hot"])
        self.assertIn("## fn each<T>(items: List<T>, body: fn(T) uses clock) uses clock\n", self.cli("doc", first).stdout.decode())
        self.assertEqual(self.cli("fmt", second, "--check").stdout, b"")
        self.assertIn(b"OK", self.cli("lint", second).stdout)
        told = self.cli("lint", self.source("private fn once(f: fn(Int) -> Int) -> Int { return f(1) }\nfn main() { }\n", "l.duo"), status=1).stderr.decode()
        self.assertEqual(told.count("unused private function once"), 1)
        path = self.source("fn once(f: fn(Int) -> Int) -> Int { return f(1) }\n", "k.duo")
        self.assertEqual(self.cli("build", path, "--library", status=1).stderr.decode(), f"{path}:1:4  E206  once takes a function, so nobody can call it from outside, write private before fn\n")
        # A function behind => has a name in the tables for other tools.
        long = "\n".join(f"        total = (total * {k} + n) % 1000003" for k in range(3, 60))
        self.cli("build", self.source("fn twice(f: fn(Int)) {\n    f(1)\n    f(2)\n}\nfn main() {\n    var total = 0\n    twice(n => {\n" + long + "\n    })\n    print(total)\n}\n"), "--symbols", "-o", self.dir/"app")
        self.assertIn("=> in main", subprocess.run(["nm", self.dir/"app"], capture_output=True, text=True).stdout)

    def test_noalloc_with_functions_as_arguments(self):
        """The promise holds for each version with its function."""
        head = "fn hot(f: fn(Int) -> Int uses none, n: Int) -> Int uses none noalloc { return f(n) + 1 }\n"
        self.assertEqual(self.cli("run", self.source(head + "fn main() {\n    let k = 4\n    print(hot(n => n + k, 1))\n}\n")).stdout, b"6\n")
        path = self.source(head + "fn main() { print(hot(n => intText(n).len, 1)) }\n")
        self.assertIn("E302  the function hot is noalloc, but it takes memory", self.cli("run", path, status=1).stderr.decode())

    def test_functions_as_arguments_copy_no_buffer(self):
        """A buffer that a function changes comes and goes with its only owner."""
        path = self.source('''fn each(n: Int, body: fn(Int)) { for i in 0..n { body(i) } }
fn main() {
    var data = bytes(1000000)
    var items: List<Text> = []
    each(1000, i => {
        data[i * 900] = i % 200
        items.push("item")
        items[i / 2] = "other"
    })
    let last = data
    each(3, i => print(last[900 * i] + items.len))
}
''')
        done = self.cli("simulate", path, "--json")
        self.assertEqual(done.stdout, b"1000\n1001\n1002\n")
        told = json.loads(done.stderr.decode().strip().split("\n")[-1])
        # The list moves while it grows.
        self.assertLess(told["copied_bytes"], 50000, told)
        self.assertEqual(told["live_bytes"], 0)

    def test_every_error_behind_arrows(self):
        """check --all goes on behind an error in a function without a name, and in functions that nobody calls."""
        path = self.source('''fn each<T>(items: List<T>, body: fn(T, Int) -> Bool) -> Int {
    var count = 0
    for item in items { if body(item, count) { count += 1 } }
    return count
}
fn never(body: fn(Int) -> Int) -> Int { return body("x") + body(2).len }
fn main() {
    let found = each(["a", "bc"], (word, at) => {
        print(word.size)
        print(word.sixe)
        at < mos
    })
    print(found + 1.5)
}
''')
        told = self.cli("check", path, "--all", status=1).stdout.decode() + self.cli("check", path, "--all", status=1).stderr.decode()
        self.assertEqual(re.findall(r":(\d+):\d+  (E\d+)", told), [("6", "E206"), ("9", "E210"), ("10", "E210"), ("11", "E205")])

    def test_death_while_a_program_starts(self):
        """A worker that is killed while it starts a program closes no file of another worker and leaves none behind."""
        (self.dir / "note").write_text("still open")
        app = self.build('''use http
use process
fn handle(r: Request) -> Response uses net, files, process, clock {
    for i in 0..200 {
        if r.path == "/run" { let _ = outputOf("/bin/true", []) } else {
            match fileBytes("note") {
                Ok(file) { for j in 0..60 { if file.slice(6, 10).asText() != "open" { return Response { body: "wrong" } } } }
                Err(reason) { return Response { status: 500, body: reason } }
            }
        }
    }
    return Response { body: "still open" }
}
fn main() uses net, files, process, clock, console {
    print(listen(0)?)
    serveHttp(handle, 12)
}''')
        with subprocess.Popen([app], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            port, stop, wrong, whole = int(proc.stdout.readline()), time.monotonic() + 8, [], []
            def ask(path):
                while time.monotonic() < stop:
                    try:
                        with socket.create_connection(("127.0.0.1", port), 5) as s:
                            s.sendall(f"GET /{path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                            got = s.makefile("rb").read()
                    except OSError: continue
                    if path == "hold" and got.startswith(b"HTTP/1.1 200"): (whole if got.endswith(b"still open") else wrong).append(got)
            said = []
            threads = [threading.Thread(target=ask, args=[path]) for path in 8 * ["run"] + 4 * ["hold"]] + [threading.Thread(target=lambda: said.append(proc.stderr.read()))]
            for t in threads: t.start()
            children = Path(f"/proc/{proc.pid}/task/{proc.pid}/children")
            while time.monotonic() < stop:
                time.sleep(.002)
                workers = children.read_text().split()
                if workers:
                    with contextlib.suppress(ProcessLookupError): os.kill(int(random.choice(workers)), signal.SIGKILL)
            for t in threads[:-1]: t.join()
            # A handler whose client has given up can still run programs for a while. Behind that nobody needs their descriptors.
            left, end = [None], time.monotonic() + 15
            while left and time.monotonic() < end:
                time.sleep(.1)
                left = [name for name in map(os.readlink, Path(f"/proc/{proc.pid}/fd").iterdir()) if "pidfd" in name]
            proc.terminate()
            self.assertEqual(proc.wait(timeout=15), 0)
            threads[-1].join()
        self.assertNotIn(b"error 9", said[0])
        self.assertLess(len(left), 3)
        self.assertEqual(wrong, [])
        self.assertGreater(len(whole), 0)

    def test_messages_of_typical_mistakes(self):
        """tests/messages.txt has programs with one mistake each, and behind each the whole message."""
        blocks = re.findall(r"(.*?)\n=> (\d+:\d+) (E\d+) ([^\n]*)\n\n?", (ROOT/"tests/messages.txt").read_text(encoding="utf8"), re.S)
        self.assertGreater(len(blocks), 80)
        def ask(i):
            path = self.source(blocks[i][0] + "\n", f"m{i}.duo")
            return self.cli("check", path, status=1).stderr.decode().removeprefix(f"{path}:").replace(f"{self.dir}/", "")
        with concurrent.futures.ThreadPoolExecutor(8) as pool: told = list(pool.map(ask, range(len(blocks))))
        for (code, place, number, message), got in zip(blocks, told):
            with self.subTest(code): self.assertEqual(got, f"{place}  {number}  {message}\n")

    def test_values_that_were_taken_without_a_word(self):
        """An empty key, no rounds, an unknown format and an empty list end the program with the reason."""
        for modules, line, reason in (
            ("use crypto", 'print(signToken("{}", ""))', "the key for the tokens is empty"),
            ("use crypto", 'print(hexText(pbkdf2Sha256("a", "b", 0)))', "expected at least one round"),
            ("use crypto", 'print(hexText(argon2id("a", "b", 64, 1, 1, 32)))', "expected a salt of at least 8 bytes"),
            ("use crypto", 'print(hexText(argon2id("a", "12345678", 15, 1, 2, 32)))', "expected at least 8 KiB for each lane"),
            ("use crypto", 'print(hexText(blake2b("a", 65)))', "expected a digest of 1 to 64 bytes"),
            ("use compress", 'print(compress("zip", "abc").len)', "expected gzip, br or an empty text, found zip"),
            ("", "var a = [1] a.dropLast() a.dropLast() print(a.len)", "dropLast needs a list with an item, this one is empty"),
        ):
            with self.subTest(line):
                r = self.cli("run", self.source(f"{modules}\nfn main() {{ {line} }}\n"), status=1)
                self.assertIn(reason, r.stderr.decode())
        self.assertEqual(self.cli("run", self.source('use compress\nfn main() { print(compress("", "abc").len) }\n')).stdout, b"3\n")

    def test_a_range_that_counts_down(self):
        told = self.cli("lint", self.source("fn main() {\n    for i in 3..0 { print(i) }\n    for i in 0..0 { print(i) }\n    for i in 2..3 { print(i) }\n}\n"), status=1)
        said = (told.stdout + told.stderr).decode()
        self.assertEqual(said.count("E504"), 1, said)
        self.assertIn("2:14  E504  3..0 has no numbers, to count down write for i in 0..3 and use 3 - 1 - i", said)

    def test_group_names_that_a_pattern_does_not_have(self):
        """A wrong name stops the program and shows the right ones. In a replacement it stays empty, because that text can come from outside."""
        for groups, name, said in [("(?<word>[a-z]+)-(?<n>[0-9]+)", "wrod", 'no group "wrod", its names are word, n'), ("([a-z]+)-[0-9]+", "", 'no group "", a group with a name is written (?<year>\\d+)')]:
            done = self.cli("run", self.source(f"""use pattern
fn main() {{
    let p = pattern("{groups}")
    print(replaceMatches(p, "ab-12", "[$<word>$<none>]"))
    match firstMatch(p, "ab-12") {{ Some(found) {{ print(namedGroup(p, found, "{name}")) }} None {{ }} }}
}}
"""), status=1)
            self.assertEqual(done.stdout.decode(), "[ab]\n" if name else "[]\n")
            self.assertIn("app.duo:5: the pattern has " + said, done.stderr.decode())

    def test_lines_that_seem_to_do_something_else(self):
        """lint tells a value that a variable has already, a condition asked twice and a fraction lost before toFloat, and nothing that is only close to them."""
        found = self.cli("lint", self.source("""record P { x: Int, y: Int }
fn main() {
    var p = P { x: 1, y: 2 }
    var n = [3, 4]
    var other = 5
    p.x = p.x
    n[0] = n[0]
    other = other
    if other > 3 { print(1) } else if other > 4 { print(2) } else if other > 3 { print(3) }
    print(toFloat(other / 2), toFloat(other / p.y), toFloat(n[0] / 2 + 1))
}
"""), status=1).stderr.decode()
        self.assertEqual(re.findall(r":(\d+:\d+)  E505  ([^\n]*)", found), [
            ("6:5", "p.x gets the value that it has already"), ("7:5", "n[0] gets the value that it has already"), ("8:5", "other gets the value that it has already"),
            ("9:70", "the if in line 9 asks this already, so this part never runs"),
            ("10:25", "this / of two Ints drops the fraction before toFloat sees it, write toFloat(other) / 2.0, or give the quotient a name when the fraction may go"),
            ("10:45", "this / of two Ints drops the fraction before toFloat sees it, write toFloat around both sides of the /, or give the quotient a name when the fraction may go"),
            ("10:66", "this / of two Ints drops the fraction before toFloat sees it, write toFloat around both sides of the /, or give the quotient a name when the fraction may go")])
        fine = self.cli("lint", self.source("""use pattern
record P { x: Int, y: Int }
fn next(n: Int) -> Int { print(n) return n }
fn main() {
    var p = P { x: 1, y: 2 }
    var x = 4
    p.x = p.y
    p.y = x
    x = x + 1
    let q = P { x: x, y: p.x }
    if next(1) == 2 { print(1) } else if next(1) == 2 { print(2) }
    if x > 3 { print(1) } else { if x > 3 { print(2) } }
    if x == 3 { print("a") } else if x == 30 { print("b") }
    let whole = x / 2
    print(toFloat(whole), toFloat(next(x / 2)), toFloat(x) / 2.0, q.x, p.y)
}
"""))
        self.assertNotIn(b"E505", fine.stderr + fine.stdout)

    def test_decimals_from_floats(self):
        source = """use decimal
fn main() {
    for x in [0.1, 0.1 + 0.2, -2.5, 1e21, 5e-7, 0.0, 9007199254740993.0] { print(decimalOfFloat(x)?.decimalText()) }
    print(decimalOfFloat(0.1)?.plus(decimalOfFloat(0.2)?).decimalText())
    let none = 0.0
    print(decimalOfFloat(1.0 / none).isOk())
    print(decimalOfFloat(none / none).isOk())
}
"""
        self.assertEqual(self.cli("run", self.source(source)).stdout.decode().split(), ["0.1", "0.30000000000000004", "-2.5", "1000000000000000000000", "0.0000005", "0", "9007199254740992", "0.3", "false", "false"])

    def test_json_of_unknown_form_leaves_nothing(self):
        """What fromJson has read is free again, also behind a mistake and inside of a record."""
        self.cli("run", self.source("""use json
record Event { data: Json, at: Int }
fn memory() -> Int uses files {
    let text = readText("/proc/self/status").getOr("")
    return parseInt(text.slice(text.indexOf("VmRSS:") + 6).split("kB")[0].trim()).getOr(0)
}
fn read(rounds: Int) {
    for i in 0..rounds {
        assert(fromJson<Json>("[1, \\"abc\\", {\\"a\\": [2.5, {}]}]").isOk())
        assert(!fromJson<Json>("[\\"abc\\", {\\"a\\": [2.5, {}]}, x]").isOk())
        assert(fromJson<Event>("{\\"data\\": {\\"a\\": [\\"b\\"]}, \\"at\\": 5}").isOk())
        assert(!fromJson<Event>("{\\"data\\": {\\"a\\": [\\"b\\"]}, \\"at\\": true}").isOk())
    }
}
fn main() uses files {
    read(1000)
    let before = memory()
    read(50000)
    assert(memory() < before + 1000, "the memory has grown from " + intText(before) + " to " + intText(memory()) + " KiB")
}
"""))

    def test_json_of_unknown_form(self):
        """The type Json reads and refuses the same texts as Python, and writes what it has read."""
        source = """use json
fn main() uses args, files, console {
    for line in readFile(arg(0))?.asText().split("\\n") {
        match fromJson<Json>(line) {
            Ok(value) {
                assert(toJson(fromJson<Json>(toJson(value))?) == toJson(value))
                print(toJson(value))
            }
            Err(_reason) { print("no") }
        }
    }
}
"""
        rng = random.Random(18)
        def made(depth):
            kind = rng.randrange(9 if depth < 4 else 6)
            if kind == 0: return None
            if kind == 1: return rng.random() < .5
            if kind == 2: return rng.choice([0, -1, 7, (1 << 63) - 1, -(1 << 63), rng.randrange(-10**9, 10**9)])
            if kind == 3: return rng.choice([0.5, -1.25, 1e300, 5e-324, rng.random()])
            if kind < 6: return "".join(rng.choice('ab"\\/\u00e9\U0001f600\t\x01') for _ in range(rng.randrange(6)))
            if kind == 6: return [made(depth + 1) for _ in range(rng.randrange(4))]
            return {"".join(rng.choice('xyz~/\u00e9') for _ in range(rng.randrange(4))): made(depth + 1) for _ in range(rng.randrange(4))}
        lines = ["1" + "0" * 19, "-0", "1.0", "01", "+1", "1.", ".5", "NaN", "Infinity", "'a'", "[1,]", "{}", " [ ] ", "tru", "nullx", '{"a":1,"a":2}']
        for _ in range(6000):
            line = json.dumps(made(0), ensure_ascii=rng.random() < .5, separators=rng.choice([(",", ":"), (" , ", " : ")]))
            if rng.random() < .4 and line:
                at = rng.randrange(len(line))
                line = line[:at] + rng.choice(["", rng.choice('{}[],:"0-e.tn '), line[at] * 2]) + line[at + 1:]
            lines.append(line)
        def pairs(items):
            if len(dict(items)) < len(items): raise ValueError("twice")
            return dict(items)
        def refuse(_word): raise ValueError("no number")
        def whole(digits): return int(digits) if -(1 << 63) <= int(digits) < 1 << 63 else float(digits)
        texts = Path(self.dir) / "texts"
        texts.write_text("\n".join(lines))
        got = self.cli("run", self.source(source), "--", str(texts)).stdout.decode().split("\n")
        self.assertEqual(got.pop(), "")
        refused = 0
        for line, shown in zip(lines, got, strict=True):
            try:
                want = json.loads(line, object_pairs_hook=pairs, parse_constant=refuse, parse_int=whole)
                if "inf" in repr(want): raise ValueError("too large")
                # Half a character is no text.
                json.dumps(want, ensure_ascii=False).encode()
            except ValueError:
                refused += 1
                self.assertEqual(shown, "no", line)
                continue
            self.assertNotEqual(shown, "no", line)
            self.assertEqual(json.loads(shown, parse_int=whole), want, line)
            self.assertEqual(shown, json.dumps(json.loads(shown), ensure_ascii=False, separators=(",", ":")) if "." not in shown and "e" not in shown and "\\" not in shown else shown)
        self.assertGreater(refused, 500)

    def test_units_of_16_bits(self):
        """The module utf16 counts, cuts and orders texts like UTF-16 in Python."""
        source = """use utf16
record Case { a: Text, b: Text, from: Int, to: Int }
fn main() uses args, files, console {
    for c in fromJson<List<Case>>(readFile(arg(0))?.asText())? {
        assert(utf16Text(utf16Units(c.a)) == c.a)
        let x = utf16Key(c.a)
        let y = utf16Key(c.b)
        assert(utf16Compare(c.a, c.b) == if x < y { -1 } else if x == y { 0 } else { 1 })
        print(utf16Length(c.a), utf16Compare(c.a, c.b), utf16At(c.a, c.from).getOr(-1), utf16Position(c.a, c.a.len), utf16Units(c.a).len, jsonQuote(utf16Slice(c.a, c.from, c.to)))
        assert(c.a.isAscii() == c.a.asBytes().isAscii(), "text and bytes")
        print(c.a.isAscii(), (c.a + c.b).isAscii(), match tryUtf16Slice(c.a, c.from, c.to) { Ok(part) { jsonQuote(part) } Err(why) { "!" + why } })
    }
    print(utf16Text([55357, 97, 56832, 55357, 56832, 233]))
}
"""
        rng = random.Random(19)
        some = [*"ab\x7f\u0080\u07ff\u0800\u4e2d\ud7ff\ue000\uffff\U00010000\U0001f600\U0010ffff"]
        # Eight bytes are read at once, so some texts are longer than that, and some are all of one kind.
        text = lambda: "".join(rng.choices(rng.choice([some, some, "ab", "\u4e2d", "a\U0001f600"]), k=rng.choice([rng.randrange(7), rng.randrange(40)])))
        cases = []
        for _ in range(5000):
            a = text()
            cases.append({"a": a, "b": rng.choice([a, a + text(), a[:2] + text(), text()]), "from": rng.choice([rng.randrange(-2, 9), rng.randrange(80)]), "to": rng.choice([rng.randrange(-2, 11), rng.randrange(90)])})
        path = Path(self.dir) / "cases"
        path.write_text(json.dumps(cases))
        units = lambda text: list(struct.unpack(f"<{len(text.encode('utf-16-le')) // 2}H", text.encode("utf-16-le")))
        *lines, last, end = self.cli("run", self.source(source), "--", str(path)).stdout.decode().split("\n")
        self.assertEqual((last, end), ("\ufffda\ufffd\U0001f600\u00e9", ""))
        for case, line, more in zip(cases, lines[::2], lines[1::2], strict=True):
            a, b, first = units(case["a"]), units(case["b"]), max(case["from"], 0)
            length, order, unit, place, count, part = line.split(" ", 5)
            cut = a[first:max(case["to"], first)]
            want = struct.pack(f"<{len(cut)}H", *cut).decode("utf-16-le", "surrogatepass")
            half = lambda place: 0 < place < len(a) and 55296 <= a[place - 1] < 56320
            wrong = [place for place in (first, case["to"]) if case["to"] > first and half(place)]
            self.assertEqual(more, f"{str(case['a'].isascii()).lower()} {str((case['a'] + case['b']).isascii()).lower()} " + (f"!the position {wrong[0]} is in the middle of a character" if wrong else more.split(" ", 2)[2]), case)
            if not wrong: self.assertEqual(json.loads(more.split(" ", 2)[2]), want, case)
            want = re.sub("[\ud800-\udfff]", "\ufffd", want)
            self.assertEqual((int(length), int(order), int(unit), int(place), int(count), json.loads(part)),
                (len(a), (a > b) - (a < b), a[case["from"]] if 0 <= case["from"] < len(a) else -1, len(a), len(a), want), case)

    def test_limits_tell_who_refused(self):
        """A line on standard error names the limit, once for many requests, and more than 16 jobs run beside the workers."""
        jobs = "".join(f'fn job{i}() uses net, clock {{ addCounter("job {i}", 1) wakeOn("w{i}") }}\n' for i in range(40))
        code = "use http\nuse web\n" + jobs + """fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/wake" { return Response { body: if wake("w39") { "yes" } else { "no" } } }
    if req.path == "/ws" { return Response { status: if openSocket(req, "") { 200 } else { 503 } } }
    return Response { body: readCounters().sorted().join(",") }
}
fn message(_m: Message) {}
fn main() uses net, console, clock {
    bodyLimit(1000)
    headerLimit(1024)
    messageLimit(200)
    uploadLimit(1)
""" + "".join(f"    runEvery(60000, job{i})\n" for i in range(40)) + """    print(listen(0)?)
    serveHttp(handle, 2, 5, message)
}"""
        with self.serving(code, errors=subprocess.PIPE) as (port, proc):
            def ask(data):
                with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                    client.sendall(data)
                    return client.makefile("rb").read()
            end = time.monotonic() + 10
            while (seen := ask(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n").split(b"\r\n\r\n")[1].decode().split(",")) != sorted(f"job {i} 1" for i in range(40)) and time.monotonic() < end: time.sleep(.05)
            self.assertEqual(seen, sorted(f"job {i} 1" for i in range(40)))
            self.assertTrue(ask(b"GET /wake HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n").endswith(b"yes"))
            for _ in range(5):
                self.assertIn(b" 413 ", ask(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 1001\r\n\r\n")[:20])
                self.assertIn(b" 431 ", ask(b"GET / HTTP/1.1\r\nHost: a\r\nX: " + b"x" * 1100 + b"\r\n\r\n")[:20])
            self.assertIn(b" 408 ", ask(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 100\r\n\r\nabc")[:20])
            client, stream, _ = self.join(port, "")
            client.sendall(self.frame(1, b"x" * 300))
            self.assertEqual(self.next_frame(stream)[1][:2], (1009).to_bytes(2, "big"))
            client.close()
            self.assertIn(b"job 39 2", ask(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"))
            proc.terminate()
            told = proc.stderr.read().decode().splitlines()
        self.assertEqual(sorted(told), ["a WebSocket was closed with 1009, because a message of the client is larger than messageLimit(200)",
                                        "a request was refused with 408, because its body took longer than uploadLimit(1)",
                                        "a request was refused with 413, because its body is larger than bodyLimit(1000)",
                                        "a request was refused with 431, because its headers are larger than headerLimit(1024)"])

    def test_time_and_content_of_one_file(self):
        """fileInfo of opened bytes tells about their file, also when another one has its path by now."""
        (self.dir / "a.txt").write_text("first")
        (self.dir / "empty.txt").write_text("")
        os.utime(self.dir / "a.txt", (1000, 1000))
        source = """fn main() uses files, console {
    let data = fileBytes("a.txt")?
    writeFile("a.txt", "another one".asBytes())?
    print(toJson(fileInfo(data)?), fileInfo("a.txt")?[0], data.asText(), fileBytes("a.txt", 2, 3)?.len, fileInfo(fileBytes("a.txt", 2, 3)?)?[0])
    deleteFile("a.txt")?
    for other in [data, fileBytes("empty.txt")?, "text".asBytes(), bytes(0)] { match fileInfo(other) { Ok(info) { print("open", info[1]) } Err(why) { print(why) } } }
}
"""
        no = "these bytes do not stand in a file that fileBytes has opened\n"
        self.assertEqual(self.cli("run", self.source(source)).stdout.decode(), "[5,1000000,0] 11 first 3 11\n" + no * 4)

    def test_rest_of_floats(self):
        """x % y is exact, also for the smallest and the largest numbers, against the C library."""
        source = """fn main() uses args, files, console {
    let data = readFile(arg(0))?
    var out = bytes(data.len / 2)
    var at = 0
    while at < data.len {
        let a = floatFromBits(data.intAt(at))
        var c = a
        c %= floatFromBits(data.intAt(at + 8))
        assert(floatBits(c) == floatBits(a % floatFromBits(data.intAt(at + 8))))
        out = out.putInt(at / 2, floatBits(c))
        at += 16
    }
    writeFile(arg(1), out)?
    print(5.5 % 2.0, -5.5 % 2.0, 0.3 % 0.1, 1.0 % 0.0)
}
"""
        rng = random.Random(15)
        edge = [0, 1, 2, 3, (1 << 52) - 1, 1 << 52, (1 << 52) + 1, 2 << 52, 0x3ff0000000000000, 0x3fb999999999999a, 0x7fefffffffffffff, 0x7ff0000000000000, 0x7ff8000000000000]
        edge += [e | 1 << 63 for e in edge]
        pairs = [(a, b) for a in edge for b in edge]
        for _ in range(20000):
            a = rng.getrandbits(64)
            pairs.append((a, rng.choice([rng.getrandbits(64), max(0, min((1 << 64) - 1, a + rng.randrange(-20 << 52, 20 << 52))), rng.getrandbits(50)])))
        numbers, rests = Path(self.dir) / "numbers", Path(self.dir) / "rests"
        numbers.write_bytes(b"".join(struct.pack("<QQ", *pair) for pair in pairs))
        done = self.cli("run", self.source(source), "--", str(numbers), str(rests))
        self.assertEqual(done.stdout, b"1.5 -1.5 0.09999999999999998 NaN\n")
        for pair, got in zip(pairs, struct.iter_unpack("<d", rests.read_bytes()), strict=True):
            a, b = struct.unpack("<2d", struct.pack("<QQ", *pair))
            want = math.nan if math.isnan(a) or math.isnan(b) or math.isinf(a) or b == 0 else math.fmod(a, b)
            if math.isnan(want): self.assertTrue(math.isnan(got[0]), (a, b))
            else: self.assertEqual(struct.pack("<d", got[0]), struct.pack("<d", want), (a, b))

    def test_upper_and_lower_case(self):
        """Letters of all scripts, those that become two or three, the sigma at the end of a word, and only A to Z."""
        source = """fn main() uses args, files, console {
    let text = readFile(arg(0))?.asText()
    writeFile(arg(1), (text.upper() + "\\n" + text.lower()).asBytes())?
    print("Straße é".upper(), "Straße É".asciiUpper(), "\u212aelvin É".asciiLower(), "\u212aelvin".lower(), "İ".lower().len, "".upper().len)
    print("abcdefgé".upper(), "abcdefghé".upper(), "abcdefghijklmnopqé".upper())
}
"""
        # Letters whose rules are the same in every version of Unicode that Python may have.
        known = [chr(c) for r in (range(1, 0x180), range(0x370, 0x530), range(0x531, 0x588), range(0x10a0, 0x1100), range(0x1e00, 0x2000), range(0xfb00, 0xfb18), range(0xff21, 0xff5b), range(0x10400, 0x10450), range(0x4e00, 0x4e40)) for c in r if unicodedata.category(chr(c)) != "Cn" and c != 10]
        rng = random.Random(16)
        some = [*"aZ.' Σσς-İıßŉéÉ1\u0301\u00adᾳᾼǅǆДжﬃ😀𐐀𐐨:_"]
        lines = known + [f"a{c}Σ aΣ{c}b" for c in known] + ["".join(rng.choice(some) for _ in range(rng.randrange(12))) for _ in range(20000)]
        words, cased = Path(self.dir) / "words", Path(self.dir) / "cased"
        words.write_bytes("\n".join(lines).encode())
        done = self.cli("run", self.source(source), "--", str(words), str(cased))
        self.assertEqual(done.stdout.decode().split("\n"), ["STRASSE É STRAßE É \u212aelvin É kelvin 3 0", "ABCDEFGÉ ABCDEFGHÉ ABCDEFGHIJKLMNOPQÉ", ""])
        for line, got in zip([line.upper() for line in lines] + [line.lower() for line in lines], cased.read_bytes().decode().split("\n"), strict=True):
            self.assertEqual(got, line)

    def test_adding_to_an_empty_text_at_the_end_of_a_page(self):
        """The room of a short text stands in its block. Behind the last block of an area there can be no memory."""
        source = """fn main() {
    var large: List<Bytes> = []
    var small: List<Bytes> = []
    for i in 0..200000 {
        if i % 2000 == 0 { large.push(bytes(30000000)) }
        small.push(bytes(0))
    }
    print(large.len)
    large = []
    for i in 0..small.len { small[i] += bytes(1) }
    print(small.len)
}
"""
        for _ in range(3): self.assertEqual(self.cli("run", self.source(source)).stdout, b"100\n200000\n")

    def test_a_missing_option_is_worked_out(self):
        """Behind getOr of a Result with an Option stands any expression of that type, whatever its first word is."""
        source = """fn main() {
    let list = [None<Text>()]
    let one: Option<Text> = Some("one")
    let no = list.len == 0
    print(tryGet(list, 7).getOr(if no { None<Text>() } else { one }).getOr("last"))
    print(tryGet(list, 7).getOr(match one { Some(v) { Some(v + "!") } None { one } }).getOr("last"))
    print(tryGet(list, 7).getOr([one, None<Text>()][1]).getOr("last"))
    print(tryGet(list, 7).getOr("a one".split(" ").find(w => w.len > 1)).getOr("last"))
    print(tryGet(list, 0).getOr(if no { None<Text>() } else { one }).getOr("last"))
}
"""
        self.assertEqual(self.cli("run", self.source(source)).stdout, b"one\none!\nlast\none\nlast\n")

    def test_mistakes_that_need_no_server(self):
        """Wrong ports, codes and schedules are told before anything is connected."""
        source = """use client
use pgjobs
use postgres
use web
fn main() uses net, connect, files, clock, random, console {
    for port in [-1, 65536, 70000] {
        print(numericAddress("127.0.0.1", port).len)
        match dial("127.0.0.1", port, "", monotonicNanos() + 1000000000) { Ok(id) { print(id) } Err(reason) { print(reason) } }
        match addresses("::1", port, monotonicNanos() + 1000000000) { Ok(found) { print(found.len) } Err(reason) { print(reason) } }
    }
    print(numericAddress("127.0.0.1", 0).len + numericAddress("127.0.0.1", 65535).len)
    for code in [1000, 1001, 1008, 1011, 3000, 4999] { assert(!closeSocket(1, code)) }
    print(headerHas("Cache-Control", ""))
    let queue = JobQueue { db: postgresAt("postgres://a@127.0.0.1:1/a")?, name: "mail" }
    for cron in ["every day", "0 0 30 2 *", "0 3 * * *"] {
        match scheduleJob(queue, cron, "UTC", Job { payload: "{}" }) { Ok(_) { print("added") } Err(reason) { print(reason) } }
    }
}
"""
        lines = self.cli("run", self.source(source)).stdout.decode().splitlines()
        self.assertEqual(lines[:9], [line for port in (-1, 65536, 70000) for line in ("0", f"expected a port from 0 to 65535, found {port}: 127.0.0.1", f"expected a port from 0 to 65535, found {port}: ::1")])
        self.assertEqual(lines[10], "false")
        self.assertRegex(lines[11], "every day")
        self.assertEqual(lines[12], "this schedule never comes up: 0 0 30 2 *")
        self.assertRegex(lines[13], "refused")
        refused = self.cli("run", self.source("fn main() uses net { closeSocket(1, 1005) }"), status=1).stderr.decode()
        self.assertIn("expected a code from 1000 to 1003, 1007 to 1014 or 3000 to 4999 for the end of a WebSocket, found 1005", refused)

    def test_a_module_blames_the_line_of_the_program(self):
        """What a standard module refuses is a mistake of the program, so its line stands in front."""
        for name, source, told in (
            ("app", "use decimal\nfn half(a: Decimal) -> Decimal { return a.dividedBy(0, 2, Rounding.HalfUp) }\nfn main() {\n    print(half(3))\n}", "app.duo:2: division by zero\n  called from app.duo:4\n"),
            # One module uses another one.
            ("app", "use web\nfn main() uses net { setCookie(\"\", \"a\", 5) }", "app.duo:2: a cookie needs a name\n"),
            # Without another line the one of the module has to do.
            ("math", "use math\nfn main() { print(mean([])) }", "math.duo:2: mean needs a value\n"),
            ("app", "fn main() {\n    assert(1 > 2, \"too small\")\n}", "app.duo:2: assertion failed: too small (1 > 2)\n"),
        ):
            with self.subTest(told):
                error = self.cli("run", self.source(source, name + ".duo"), status=1).stderr.decode()
                if name == "math":
                    self.assertIn("mean needs a value", error)
                    self.assertIn("math.duo:", error)
                else: self.assertEqual(error, told)

    def test_values_at_the_edges(self):
        """Faults that the edge cases of the reference have shown."""
        source = """use crypto
use math
use metrics
fn main() uses random, clock, net, files, console {
    var both = [false, false]
    for _ in 0..200 {
        let n = randomInt(-9223372036854775807 - 1, 9223372036854775807)
        both[if n < 0 { 0 } else { 1 }] = true
        assert(randomInt(0, 9223372036854775807) >= 0)
        assert(randomInt(-9223372036854775807 - 1, -1) < 0)
    }
    print(both[0] && both[1])
    let nan = 0.0 / 0.0
    print(argmax([nan, 2.0, 1.0, nan, 3.0]) * 100 + argmax([nan, nan]) * 10 + argmax([1.0, nan]))
    print(relu(nan))
    print(relu(-0.0) + relu(-2.0) + relu(2.5))
    print(rsaStrong(bytes(257)))
    print(rsaStrong(bytes(1) + bytes(1, 128) + bytes(255)))
    print(rsaStrong(bytes(1) + bytes(1, 127) + bytes(255)))
    print(rsaStrong(bytes(0)))
    match publicJson(PrivateKey { algorithm: "HS256", secret: bytes(32, 7) }, "mine") { Ok(key) { print(key) } Err(reason) { print(reason) } }
    print(publicJson(PrivateKey { algorithm: "EdDSA", secret: bytes(32, 7) }, "")?.startsWith("{\\"use\\":"))
    addCounter("tea sold", 3)
    addCounter("cups{kind=\\"a b\\"}", 4)
    observe("my query", "", monotonicNanos())
    for line in metricsText().split("\\n") { if !line.contains("_bucket") && !line.contains("_sum") && line != "" { print(line) } }
    createDir("app")?
    createDir("app/v1")?
    for slot in ["v1", "v9", "current", "v1"] { match activateSlot("app", slot) { Ok(_) { print("switched") } Err(reason) { print(reason) } } }
}
"""
        lines = self.cli("run", self.source(source)).stdout.decode().splitlines()
        self.assertEqual(lines, ["true", "400", "NaN", "2.5", "false", "true", "false", "false", 'expected the algorithm RS256, ES256 or EdDSA, found "HS256"', "true",
                                 "# TYPE cups gauge", 'cups{kind="a b"} 4', "# TYPE my_query histogram", "my_query_count 1", "# TYPE tea_sold gauge", "tea_sold 3",
                                 "switched", "no such file or folder: app/v9", "current is the link itself, expected the name of a version", "switched"])
        self.assertEqual(os.readlink(self.dir / "app/current"), "v1")
        self.assertIn('expected labels such as table="tea", found table=tea', self.cli("run", self.source('use metrics\nfn main() uses net, clock { observe("a", "table=tea", 0) }'), status=1).stderr.decode())
        for status in (256, -1, 300):
            self.assertIn(f"expected a status from 0 to 255, found {status}", self.cli("run", self.source(f"fn main() {{ exitProgram({status}) }}"), status=1).stderr.decode())
        self.cli("run", self.source("fn main() { exitProgram(255) }"), status=255)

    def test_every_message_has_a_code(self):
        """The first word of every message of the compiler is its code."""
        for path in sorted((ROOT/"src").glob("*.duo")):
            if path.name in ("standard.duo", "manual.duo", "machine.duo", "ciphers.duo"): continue
            for i, line in enumerate(path.read_text(encoding="utf8").split("\n"), 1):
                for text in re.findall(r'\b(?:stop|problem|warn|expected|badToken|tooLarge)\((?:if .*? \{ )?"(.{5})', line):
                    self.assertRegex(text, r"^E[1-6]\d\d", f"{path.name}:{i}")

    def test_errors_in_the_documents(self):
        """docs/errors.md has a chapter for every code that the compiler uses, and guide prints it."""
        used = set()
        for path in (ROOT/"src").glob("*.duo"):
            if path.name not in ("standard.duo", "manual.duo", "machine.duo", "ciphers.duo"):
                used |= set(re.findall(r'"(E[1-6]\d\d)[ "]', path.read_text(encoding="utf8")))
        page = (ROOT/"docs/errors.md").read_text(encoding="utf8")
        heads = [set(re.findall(r"E\d\d\d", line)) for line in page.splitlines() if line.startswith("## ")]
        self.assertEqual(set().union(*heads), used)
        self.assertEqual(sum(map(len, heads)), len(used))
        for code in sorted(used):
            self.assertRegex(self.cli("guide", code.lower()).stdout.decode(), rf"^## .*{code}.*\n\n")
        self.assertEqual(self.cli("guide", "errors").stdout.decode().strip(), page.strip())
        self.assertIn(b"there is no error E999", self.cli("guide", "E999", status=1).stderr)

    def test_parallel_work(self):
        """Every kind of item and answer, for one processor and for all, and a reason that names the item."""
        source = self.source("""record Page { title: Text, lines: List<Text> = [] }
fn square(n: Int) -> Int { return n * n }
fn half(n: Int) -> Float { return n.toFloat() / 2.0 }
fn even(n: Int) -> Bool { return n % 2 == 0 }
fn spelled(n: Int) -> Text { return "\u00e4".repeat(n % 7) + intText(n) }
fn filled(n: Int) -> Bytes { return bytes(n * 1000, n % 256) }
fn size(page: Page) -> Int { return page.title.len + page.lines.map(line => line.len).sum() }
fn written(page: Page) -> Text { return toJson(page) }
fn nested(n: Int) -> Int { return [n, n + 1].parallelMap(square).getOr([]).sum() }
fn uneven(n: Int) -> Int {
    var sum = 0
    for i in 0..n * 20000 { sum = (sum + i) % 1000 }
    return sum
}
fn third(n: Int) -> Int { return 12 / (n - 3) }
fn endless(n: Int) -> Int { return if n < 0 { 0 } else { endless(n + 1) + 1 } }
fn main() uses console {
    var numbers: List<Int> = []
    for i in 0..1000 { numbers.push(i) }
    print(numbers.parallelMap(square)? == numbers.map(n => n * n))
    print(numbers.parallelMap(half)? == numbers.map(n => n.toFloat() / 2.0))
    print(numbers.parallelMap(even)? == numbers.map(n => n % 2 == 0))
    print(numbers.parallelMap(spelled)? == numbers.map(n => spelled(n)))
    print(parallelMap(numbers.slice(0, 300), filled)?.map(data => data.len + data.indexOf(1)).sum())
    let pages = [Page { title: "a", lines: ["one", "two"] }, Page { title: "bcd" }]
    print(toJson(pages.parallelMap(size)?) + pages.parallelMap(written)?.join(" "))
    print(toJson([3, 4].parallelMap(nested, 5000)?))
    print(numbers.slice(0, 60).parallelMap(uneven)? == numbers.slice(0, 60).map(n => uneven(n)))
    print(emptyList<Int>().parallelMap(square)?.len + parallelMap([], written)?.len)
    match numbers.parallelMap(third) { Ok(x) { print("impossible") } Err(reason) { print(reason) } }
    match [5].parallelMap(endless) { Ok(x) { print("impossible") } Err(reason) { print(reason) } }
    match [5].parallelMap(square, 0) { Ok(x) { print("impossible") } Err(reason) { print(reason) } }
    numbers = []
    assert(memoryLive() < 2000, intText(memoryLive()))
}""")
        total = sum(1000 * n + (0 if n % 256 == 1 else 1000 * n) for n in range(300))
        want = ["true", "true", "true", "true", str(total), '[7,3]{"title":"a","lines":["one","two"]} {"title":"bcd","lines":[]}', "[25,41]", "true", "0",
                "item 3 of parallelMap failed: app.duo:15: division by zero", "item 0 of parallelMap failed: app.duo:16: stack overflow", "expected a time limit of 1 to 86400000 ms, found 0"]
        app = self.dir / "app"
        self.cli("build", source, "-o", app)
        for processors in [os.sched_getaffinity(0), {min(os.sched_getaffinity(0))}]:
            done = subprocess.run([app], capture_output=True, text=True, timeout=30, preexec_fn=lambda: os.sched_setaffinity(0, processors))
            self.assertEqual((done.stdout.split("\n")[:-1], done.stderr), (want, ""))
        for code, message in [
            ("fn f(n: Int) -> Int uses console { print(n) return n }\nfn main() { print([1].parallelMap(f)?.len) }", "E305  parallelMap needs a function without permissions, but f uses console"),
            ("fn f(n: Int) { }\nfn main() { print([1].parallelMap(f)?.len) }", "E206  parallelMap needs a function from Int with a result, its name or x => ..., got fn f(n: Int)"),
            ("fn f(n: Int) -> Int { return n }\nfn main() { print(5.parallelMap(f)?.len) }", "E206  parallelMap needs a list, got Int"),
            ("fn f(n: Int) -> Text noalloc { return intText(n) }\nfn main() { print(f(1)) }", "E302  the function f is noalloc, but it takes memory"),
            ("fn f(n: Int) -> Int noalloc uses clock { return monotonicNanos() }\nfn main() uses clock, console { print(f(1)) }", "E302  the function f is noalloc, but it uses clock"),
        ]: self.assertIn(message, self.cli("check", self.source(code), status=1).stderr.decode())

    def test_unnamed_certificates_need_an_own_authority(self):
        """Anybody has a certificate of a public authority, so without a name it proves nothing."""
        app = self.build("""use client
use tls
fn main() uses console, files, net, random, clock, connect {
    let door = openListener("127.0.0.1", 0)?
    let end = clientEnd(2000)?
    let id = dial("127.0.0.1", listenerPort(door), "", end)?
    match tlsStartUnnamed(id, "127.0.0.1", "", "", end) { Ok(_) { print("?") } Err(e) { print(e) } }
    print(closeConnection(id))
}""")
        self.assertEqual(self.run_app(app), ["verify-ca needs the PEM file of an authority of your own, because everybody can get a certificate from the public ones", "false"])

    def test_parallel_work_with_records(self):
        """Values of any type come back, and one that nests too deeply says so. tests/parallel_fuzz.py has all types."""
        app = self.build("""record Order { id: Int, notes: List<Text>, parts: Map<Text, Float> }
record Chain { next: List<Chain> }
enum Event { Sale(type: Text, count: Int) as "x" Rest as "x" }
record Same { a: Int as "n", b: Text as "n" }
fn event(n: Int) -> Event { return if n == 1 { Event.Sale("s", n) } else { Event.Rest } }
fn same(n: Int) -> Same { return Same { a: n, b: "b" + intText(n) } }
fn order(n: Int) -> Result<Order> { return if n == 3 { Err("no order 3") } else { Ok(Order { id: n, notes: ["a", intText(n)], parts: emptyMap<Text, Float>().put("x", toFloat(n) / 2.0) }) } }
fn chain(n: Int) -> Chain { var c = Chain { next: [] } for _i in 0..n { c = Chain { next: [c] } } return c }
fn depth(c: Chain) -> Int { return if c.next.len == 0 { 0 } else { 1 + depth(c.next[0]) } }
fn main() {
    for result in [1, 2, 3].parallelMap(order)? { match result { Ok(o) { print(toJson(o)) } Err(e) { print(e) } } }
    print(toJson([7, 300].parallelMap(chain)?.map(c => depth(c))))
    // The names in JSON do not matter here.
    print([1, 2].parallelMap(event)?.map(e => match e { Sale(kind, count) { kind + intText(count) } Rest { "rest" } }).join(" "), [1, 2].parallelMap(same)?.map(s => intText(s.a) + s.b).join(" "))
    print(match [2000].parallelMap(chain) { Ok(_) { "?" } Err(e) { e } })
}""")
        self.assertEqual(self.run_app(app), ['{"id":1,"notes":["a","1"],"parts":{"x":0.5}}', '{"id":2,"notes":["a","2"],"parts":{"x":1}}', "no order 3", "[7,300]", "s1 rest 1b1 2b2",
                                             "item 0 of parallelMap failed: app.duo:15: a result of parallelMap nests deeper than 1000 levels"])

    def test_names_that_are_no_text(self):
        app = self.build("""fn main() uses files, console {
    match listDir("names") { Ok(names) { print(names.sorted().join(" ")) } Err(reason) { print(reason) } }
}""")
        (self.dir / "names").mkdir()
        (self.dir / "names/fine \u00e4").write_text("")
        self.assertEqual(self.run_app(app), ["fine \u00e4"])
        open(self.dir.as_posix().encode() + b"/names/caf\xe9 1.txt", "w").close()
        self.assertEqual(self.run_app(app), ['the name "caf\\xe9 1.txt" is not valid UTF-8, rename this file in names'])

    def test_workers_and_deep_data(self):
        source = self.source("""fn spin(n:Int)->Int uses none {while true {}}
fn main(){match parallelMap([1,2],spin,25){Ok(items){assert(false)} Err(e){print(e)}}}""")
        self.assertIn(b"timed out", self.cli("run", source).stdout)
        src = self.source("""record Node { v:Int, children:List<Node> }
fn main(){var n=Node{v:0,children:emptyList<Node>()}
for i in 0..200000{n=Node{v:i,children:[n]}} print(n.v)}""")
        self.assertEqual(self.cli("run", src).stdout, b"199999\n")
        deep = self.source("fn f(n:Int)->Int{if n<1{return n} return f(n-1)} fn main(){print(f(5000000))}")
        self.assertIn(b"stack overflow", self.cli("run", deep, status=1).stderr)

        proc = subprocess.run([DUO, "run", deep], cwd=self.dir, env={"PADDING": "x" * 110000},
                              timeout=10, capture_output=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn(b"stack overflow", proc.stderr)

    def test_partial_create_and_retry(self):
        # Force a partial write followed by EFBIG without filling the host filesystem.
        app = self.build("""fn main() uses files {
    match createFile("fresh", bytes(16384, 7)) {
        Ok(done) {assert(false)}
        Err(msg) {assert(msg=="the file would be too large: fresh")}
    }
    match createFile("fresh", "ok".asBytes()) {
        Ok(done) {assert(done)}
        Err(msg) {assert(false)}
    }
    match createFile("fresh", "late".asBytes()) {
        Ok(done) {assert(false)}
        Err(msg) {assert(msg=="it exists already: fresh")}
    }
}""")
        child = """import os, resource, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))
os.execl(sys.argv[1], sys.argv[1])"""
        proc = subprocess.run([sys.executable, "-c", child, app], cwd=self.dir, timeout=10,
                              capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.dir / "fresh").read_bytes(), b"ok")

    def test_io(self):
        pipe = self.source("""fn main() uses files, console {
    match readFile("/dev/stdin", 131072) {
        Ok(buf) {writeBytes(buf)}
        Err(msg) {eprint(msg) assert(false)}
    }
}""")
        payload = bytes(range(256)) * 379
        self.assertEqual(self.cli("run", pipe, data=payload).stdout, payload)

        src = self.source("""fn main() uses input, console {
for i in 0..5 {match readLine(){Ok(v){match v{Some(s){print(s.len)} None{print("EOF")}}} Err(e){print(e)}}}}""")
        data = b"\nabc\r\n"+b"x"*55000+b"\ntail"
        self.assertEqual(self.cli("run", src, data=data).stdout, b"0\n3\n55000\n4\nEOF\n")
        src = self.source("""fn main() uses files, console {
match appendFile("out","abc".asBytes()){Ok(ok){assert(ok)}Err(e){assert(false)}}
match readRange("out",1,10){Ok(b){assert(b.indexOf(99,0)==1) writeBytes(b)}Err(e){assert(false)}}
let fresh = bytes(3, 7)
let prior = fresh
match readRangeInto("out",0,fresh) {Ok(data){assert(data.asText()=="abc" && prior[0]==7)} Err(e){assert(false)}}
match readRangeInto("out",2,bytes(10,7)) {Ok(data){assert(data.asText()=="c")} Err(e){assert(false)}}
match readRangeInto("out",3,bytes(1,7)) {Ok(data){assert(data.len==0)} Err(e){assert(false)}}
match readRangeInto("out",-1,bytes(4)) {Ok(data){assert(false)} Err(e){assert(e.len>0)}}
match deleteFile("out"){Ok(ok){assert(ok)}Err(e){assert(false)}}}""")
        self.assertEqual(self.cli("run", src).stdout, b"bc")
        self.assertFalse((self.dir/"out").exists())

    def test_atomic_database(self):
        app = self.build("""
fn main() uses args, database, console {
    let path=arg(0)
    let op=arg(1)
    if op=="get" {
        match dbGet(path,arg(2)) {Ok(v){print(v.getOr("no such key"))} Err(e){print(e)}}
    } else if op=="put" {
        match dbPut(path,arg(2),arg(3)) {Ok(ok){print(ok)} Err(e){print(e)}}
    } else if op=="batch" {
        match dbBatch(path,["one","two","one"],["first","second","latest"]) {Ok(ok){print(ok)} Err(e){print(e)}}
    } else if op=="bad" {
        match dbBatch(path,["one"],["x","y"]) {Ok(ok){assert(false)} Err(e){print(e)}}
    } else if op=="delete" {
        match dbDelete(path,arg(2)) {Ok(ok){print(ok)} Err(e){print(e)}}
    } else if op=="move" {
        // Many processes take entries from one list and put them into another.
        var moved = 0
        while true {
            let keys = dbKeys(path, "from/", "", 3).getOr([])
            if keys.len == 0 { print(moved) return }
            for key in keys {
                match dbGet(path, key)? {
                    Some(text) { if dbChange(path, key, Some(text), [key, "to/" + arg(2) + key.slice(5, key.len)], [None, Some(text)])? { moved += 1 } }
                    None {}
                }
            }
        }
    } else if op=="increment" {
        var count=0
        while count<1000 {
            let current = dbGet(path, "counter")?.getOr("missing")
            if dbReplace(path, "counter", current, intText(parseInt(current)? + 1))? { count += 1 }
        }
    }
}""")
        db = self.dir/"counter.db"
        def call(*args):
            return subprocess.check_output([app,db,*args],timeout=60).strip()
        db.touch()
        self.assertIn(b"empty",call("put","counter","0"))
        self.assertEqual(db.read_bytes(),b"")
        db.unlink()
        self.assertEqual(call("put","counter","0"), b"true")
        self.assertTrue(db.read_bytes().startswith(b"DUORYNDB"))
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(call, ["increment"] * 4)), [b""]*4)
        self.assertEqual(call("get","counter"),b"4000")
        before = db.read_bytes()
        self.assertIn(b"equal",call("bad"))
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(call("batch"), b"true")
        committed = db.read_bytes()
        tail = committed[len(before):]
        for limit in [0,1,40,len(tail)-1,len(tail)]:
            db.write_bytes(before+tail[:limit])
            self.assertEqual(call("get","one"), b"no such key")
            self.assertEqual(call("get","two"), b"no such key")
        db.write_bytes(committed)
        self.assertEqual(call("get","one"), b"latest")
        self.assertEqual(call("get","two"), b"second")
        self.assertEqual(call("delete","one"), b"true")
        self.assertEqual(call("delete","one"), b"false")
        self.assertEqual(call("get","one"), b"no such key")
        target = self.dir / "copy"
        self.cli("db", "backup", db, target)
        self.assertLess(target.stat().st_size, db.stat().st_size)
        self.assertEqual(self.run_app(app, target, "get", "one"), ["no such key"])
        self.assertEqual(self.run_app(app, target, "get", "two"), ["second"])
        self.assertEqual(self.run_app(app, target, "get", "counter"), ["4000"])
        self.assertEqual(call("put","one","new"), b"true")
        self.assertEqual(call("get","one"), b"new")
        # Each entry moves once, whoever asks first.
        for i in range(100): call("put", f"from/{i}", f"entry {i}")
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(int(n) for n in pool.map(lambda i: call("move", f"{i}/"), range(6))), 100)
        app_keys = self.build('fn main() uses args, database, console { for key in dbKeys(arg(0), "", "", 1000).getOr([]) { print(key) } }')
        keys = self.run_app(app_keys, db)
        self.assertEqual(sorted(int(key.split("/")[2]) for key in keys if key.startswith("to/")), list(range(100)))
        self.assertFalse([key for key in keys if key.startswith("from/")])

    def test_recovery(self):
        app = self.dir / "client"
        self.cli("build", ROOT / "examples/storage.duo", "-o", app)
        store, out = self.dir / "store", self.dir / "out"
        def write(text): self.assertEqual(self.run_app(app, store, "put", text), ["saved"])
        write("old")
        old = store.read_bytes()
        write("new")
        clean = store.read_bytes()
        self.assertIn(b"no damage in", self.cli("db", "verify", store).stdout)
        # The first commit page holds the state before the last change, and the second one the last.
        for offset in [0, 8, 16, 24, 32, 4096, 4104, 4112, 4120, 4128, len(old) + 24]:
            damaged = bytearray(clean)
            damaged[offset] ^= 1
            store.write_bytes(damaged)
            self.assertIn(b"the store is damaged, duoryn db recover saves what is left of it in a new file", self.cli("db", "verify", store, status=1).stderr)
            self.assertIn(b"the store is damaged", self.cli("db", "backup", store, out, status=1).stderr)
            report = self.cli("db", "recover", store, out)
            self.assertTrue(report.stderr)
            self.assertIn(b"compare it with a backup", report.stdout)
            self.cli("db", "verify", out)
            self.assertEqual(self.run_app(app, out, "get"), ["old" if offset >= 4096 else "new"], offset)
            self.assertEqual(store.read_bytes(), damaged)
            out.unlink()
        # One damaged number in the head of an entry is no loss, since the others tell it.
        for offset in (0, 1, 7, 8, 15, 16, 23):
            damaged = bytearray(clean)
            damaged[len(old) + offset] ^= 129
            store.write_bytes(damaged)
            self.assertIn(f"repaired the lengths of the entry at {len(old)}", self.cli("db", "recover", store, out).stderr.decode())
            self.assertEqual(self.run_app(app, out, "get"), ["new"], offset)
            out.unlink()
        # Without a proof of the last commit, its data stay out.
        store.write_bytes(old + clean[len(old):])
        report = self.cli("db", "recover", store, out).stderr.decode()
        self.assertIn(f"left out {len(clean) - len(old)} bytes behind the last commit", report)
        self.assertEqual(self.run_app(app, out, "get"), ["old"])
        # An existing file stays as it is, and other files are no stores.
        self.assertIn(b"exists already", self.cli("db", "recover", store, out, status=1).stderr)
        (self.dir / "text").write_bytes(b"something else" * 1000)
        self.assertIn(b"nothing in this file shows that it was a store", self.cli("db", "recover", self.dir / "text", self.dir / "no", status=1).stderr)
        self.assertIn(b"this file is no store", self.cli("db", "verify", self.dir / "text", status=1).stderr)
        self.assertIn(b"no such file", self.cli("db", "verify", self.dir / "missing", status=1).stderr)

    def test_store_of_an_old_version(self):
        """docs/versions.md promises that the format has stayed the same since 0.5.0. This store comes from 0.5.2."""
        (self.dir / "t.db").write_bytes(zlib.decompress(base64.b64decode("eNpzCfUPivRzcWJjgIA9UFr6TdSas0bPGabOF05gGAWjYBSMglEwCkbBKBgFo2AUjIJRMApGwZAGLtD+PyuUPxut/++xfBL3aCiNglEwCkbBKBgFo2AUjIJRMApGwSgYBcOj/88I5TNDaRYGBgEQnZifl7p+w28mEBuXmqSS8vwTx5hZkNVwQGlOmDklGUWpqQqHl0QnPNREVgijmWCG/V96xlsAWYYBoRIsnpwWfs0GxAAAYsUmnQ==")))
        self.assertIn(b"no damage in ", self.cli("db", "verify", self.dir / "t.db").stdout)
        self.source("""fn main() uses database, console {
    print(toJson(dbKeys("t.db", "", "", 10)?), dbGet("t.db", "a")?.getOr("-"), dbGet("t.db", "b")?.getOr("-"), dbGet("t.db", "c")?.getOr("-") + "|")
    dbPut("t.db", "d", "new")?
    print(toJson(dbKeys("t.db", "", "", 10)?))
}""")
        done = subprocess.run([DUO, "run", "app.duo"], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual((done.stdout, done.stderr), ('["a","c"] three ä - |\n["a","c","d"]\n', ""))

    def test_recovery_and_values_like_entries(self):
        """A value can look like entries. When it comes to light, the notes say so, and many such places cost little time."""
        app = self.build("""fn main() uses args, database, files, console {
    if arg(0) == "get" { print(dbGet(arg(1), "admin")?.getOr("none")) return }
    for i in 0..argCount() / 2 { dbPut("store", arg(2 * i), readText(arg(2 * i + 1), 100000000)?)? }
}""")
        def frame(key, value):
            data = struct.pack("<qqq", len(key), len(value), len(key) * 268435457 + len(value)) + key + value
            total = 17
            for byte in data: total = (total * 257 + byte) % 2147483647
            return data + struct.pack("<q", total)
        # The checksum has to be text as well, so some values do not work.
        forged = next(f for i in range(10000) if (f := frame(b"admin", b"mine%d" % i)) and not f.decode(errors="replace").count("\ufffd"))
        heads = struct.pack("<qqq", 5, 65793, 5 * 268435457 + 65793)
        self.assertNotIn("\ufffd", heads.decode(errors="replace"))
        for name, data in (("ada", b"ada"), ("note", b"hello " + forged + b" bye"), ("many", heads * 80000), ("x", b"x")): (self.dir / name).write_bytes(data)
        self.run_app(app, "admin", "ada", "note", "note", "last", "x", "many", "many", "end", "x")
        store, out = self.dir / "store", self.dir / "out"
        clean = store.read_bytes()
        def recover(*places):
            damaged = bytearray(clean)
            for place in places: damaged[place] ^= 1
            store.write_bytes(damaged)
            out.unlink(missing_ok=True)
            started = time.monotonic()
            notes = self.cli("db", "recover", store, out).stderr.decode()
            self.assertLess(time.monotonic() - started, 5)
            self.cli("db", "verify", out)
            return notes, self.run_app(app, "get", out)[0]
        at, many = clean.index(b"note") - 24, clean.index(b"many") - 24
        self.assertEqual(recover(at + 16)[1], "ada")
        notes, value = recover(at, at + 8, at + 16)
        self.assertIn(f'what stands at {clean.index(forged)} may be a part of a damaged value and no change of its own, so check "admin"', notes)
        self.assertTrue(value.startswith("mine"))
        notes, value = recover(many, many + 8, many + 16)
        self.assertEqual((value, notes.count("left out"), "may be a part" in notes), ("ada", 1, False))

    def test_unfinished_and_damaged_stores(self):
        app = self.build("""fn main() uses args, console, database {
    if arg(1) == "put" { match dbPut(arg(0), "greeting", arg(2)) { Ok(_) { print("saved") } Err(reason) { print(reason) } } return }
    match dbGet(arg(0), "greeting") { Ok(found) { print(found.getOr("none")) } Err(reason) { print(reason) } }
}""")
        store = self.dir / "demo"
        def ask(*args): return self.run_app(app, store, *args)
        self.assertEqual(ask("get"), ["none"])
        self.assertFalse(store.exists())
        self.assertEqual(ask("put", "old"), ["saved"])
        good = store.read_bytes()
        ask("put", "new")
        frame = store.read_bytes()[len(good):]
        # A write that ended early counts for nothing, and the next one goes over it.
        for n in range(1, len(frame) + 1):
            store.write_bytes(good + frame[:n])
            self.assertEqual(ask("get"), ["old"])
            self.assertEqual(ask("put", "last"), ["saved"])
            self.assertEqual(ask("get"), ["last"])
        with store.open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertIn("the store is busy, somebody holds its lock for too long", ask("get")[0])
        for index in [0, 8, 16, 24, 32, 4096, 4096 + 24, 8192, -1]:
            damaged = bytearray(good)
            damaged[index] ^= 1
            store.write_bytes(damaged)
            self.cli("db", "verify", store, status=1)
            self.assertIn("the store is damaged", ask("put", "overwrite")[0])
            self.assertIn("the store is damaged", ask("get")[0])
            self.assertEqual(store.read_bytes(), damaged)

    def test_http_uploads(self):
        app = self.dir / "uploads"
        self.cli("build", ROOT / "examples/server.duo", "-o", app)
        with subprocess.Popen([app, "0"], stdout=subprocess.PIPE) as proc:
            try:
                port = int(proc.stdout.readline())
                def ask(headers, body):
                    with socket.create_connection(("127.0.0.1", port), timeout=4) as client:
                        client.sendall(b"POST /hello HTTP/1.1\r\nHost: local\r\nConnection: close\r\n" + headers + b"\r\n")
                        if b"Expect:" in headers:
                            self.assertEqual(client.recv(4096), b"HTTP/1.1 100 Continue\r\n\r\n")
                        client.sendall(body)
                        with client.makefile("rb") as f:
                            return f.read()
                chunked = b"Transfer-Encoding: chunked\r\n"
                valid = b'8\r\n{"name":\r\n6\r\n"Ada"}\r\n0\r\n\r\n'
                self.assertTrue(ask(chunked, valid).endswith(b'{"message":"Hello, Ada"}'))
                self.assertIn(b" 200 ", ask(chunked+b"Expect: 100-continue\r\n", valid))
                # In HTTP/1.0 an expectation counts for nothing.
                with socket.create_connection(("127.0.0.1", port), timeout=4) as client, client.makefile("rb") as f:
                    client.sendall(b'POST /hello HTTP/1.0\r\nExpect: 100-continue\r\nContent-Length: 14\r\n\r\n{"name":"Ada"}')
                    answer = f.read()
                    self.assertTrue(answer.startswith(b"HTTP/1.1 200 ") and answer.endswith(b'{"message":"Hello, Ada"}'), answer)
                self.assertIn(b" 400 ", ask(chunked+b"Content-Length: 3\r\n", valid))
                self.assertIn(b" 400 ", ask(chunked, b"G\r\n"))
                self.assertIn(b" 413 ", ask(chunked, b"100001\r\n"))
                for payload in [b'{"name":42}', b'{"name":null}', b'{"name":"A","name":"B"}']:
                    self.assertIn(b" 400 ", ask(f"Content-Length: {len(payload)}\r\n".encode(), payload))
            finally:
                proc.terminate()
                self.assertEqual(proc.wait(timeout=5),0)

    def test_a_crash_closes_every_file(self):
        """A handler can have more files open than any fixed list has places. Its crash closes them all, also a copy and one that it writes, and none that belongs to somebody else."""
        for name in ("a.txt", "b.txt"):
            (self.dir / name).write_bytes(b"x" * 100000)
        with self.serving("""use http
fn answer(request: Request) -> Response uses files {
    if request.path == "/fine" { return Response { contentType: "text/plain", body: fileBytes("b.txt").getOr(bytes(0)) } }
    var parts: List<Bytes> = []
    for i in 0..20 { parts.push(fileBytes("a.txt").getOr(bytes(0))) }
    let half = parts[0].slice(10, 5000)
    let _ = lockFile("lock", true)
    assert(parts.len + half.len < 0)
    return Response { status: 204 }
}
fn main() uses files, net, console {
    let kept = openFile("b.txt", false)?
    print(listenOn("127.0.0.1", 0)?)
    serveHttp(answer, 2, 30)
    print(readAt(kept, 0, 3)?.len)
}
""") as (port, proc):
            def ask(path):
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    client.request("GET", path)
                    answer = client.getresponse()
                    return answer.status, len(answer.read())
                finally: client.close()
            def files():
                found = []
                for link in Path(f"/proc/{proc.pid}/fd").iterdir():
                    with contextlib.suppress(OSError): found.append(os.path.basename(os.readlink(link)))
                return sorted(name for name in found if name in ("a.txt", "b.txt", "lock"))
            self.assertEqual(ask("/fine"), (200, 100000))
            for _ in range(20): self.assertEqual(ask("/crash")[0], 500)
            end = time.monotonic() + 10
            while files() != ["b.txt"] and time.monotonic() < end: time.sleep(.02)
            self.assertEqual(files(), ["b.txt"])
            self.assertEqual(ask("/fine"), (200, 100000))

    def test_server_starts_again_at_once(self):
        """The last workers of a killed server do not stand in the way of the next one, but a living server does."""
        app = self.build("""use http
fn handle(r: Request) -> Response { return Response { body: "a" } }
fn main() uses net, args, console { print(listenOn(arg(0), parseInt(arg(1))?)?) serveHttp(handle, 8) }""")
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        for place in (("127.0.0.1", str(port)), (f"unix:{self.dir}/again", "0")):
            with self.subTest(place=place):
                for i in range(60):
                    with subprocess.Popen([app, *place], stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as proc:
                        line = proc.stdout.readline()
                        self.assertEqual(line, f"{place[1]}\n".encode(), proc.stderr.read() if not line else i)
                        if i == 30:
                            start = time.monotonic()
                            second = subprocess.run([app, *place], capture_output=True, timeout=15)
                            self.assertIn(b"another program uses this", second.stderr)
                            self.assertGreater(time.monotonic() - start, .9)
                        os.killpg(proc.pid, signal.SIGKILL)

    def test_servers_on_ipv6(self):
        """:: takes both kinds of visitors, ::1 only its own, and the address of the visitor is right."""
        code = """use http
fn handle(r: Request) -> Response uses net { return Response { body: requestAddress() } }
fn main() uses net, args, console { print(listenOn(arg(1), 0)?) serveHttp(handle, 2) }"""
        for host, visitors in (("::", ["127.0.0.1", "::1"]), ("::1", ["::1"]), ("0.0.0.0", ["127.0.0.1"])):
            with self.serving(code, host) as (port, _proc):
                for visitor in ("127.0.0.1", "::1"):
                    if visitor in visitors:
                        for _ in range(20):
                            link = http.client.HTTPConnection(visitor, port, timeout=20)
                            link.request("GET", "/")
                            self.assertEqual(link.getresponse().read(), visitor.encode())
                            link.close()
                    else:
                        with self.assertRaises(ConnectionRefusedError): socket.create_connection((visitor, port), timeout=5)
        with socket.socket(socket.AF_INET6) as busy:
            busy.bind(("::1", 0))
            busy.listen()
            port = busy.getsockname()[1]
            for place, reason in ((f'"::1", {port}', f"[::1]:{port}: another program uses this port"), ('"2001:db8::1", 0', "[2001:db8::1]:0: this machine does not have this address")):
                told = self.cli("run", self.source(f"use http\nfn main() uses net {{ let _ = listenOn({place})? }}"), status=1).stderr
                self.assertIn(("cannot listen on " + reason).encode(), told)

    def test_server_on_a_local_socket(self):
        app = self.build("""use http
use web
fn handle(r: Request) -> Response uses net {
    if r.path == "/ws" { openSocket(r, "a") }
    if r.path == "/large" { return Response { body: bytes(33554432, 97) } }
    return Response { body: r.path + "[" + requestAddress() + "]" }
}
fn received(m: Message) uses net { sendSocket(m.socket, "got " + m.data.asText()) }
fn main() uses net, args, console { print(listenOn(arg(0), parseInt(arg(1)).getOr(-1))?) serveHttp(handle, 2, 20, received) }""")
        with tempfile.TemporaryDirectory() as tmp:
            place, other = Path(tmp) / "app.sock", Path(tmp) / "text"
            other.write_text("keep")

            def refused(address, port="0"):
                result = subprocess.run([app, address, port], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                return result.stderr.strip()
            self.assertIn("a local socket has no port, expected 0, found 5", refused(f"unix:{place}", "5"))
            for path in ["", "/" + "a" * 107]: self.assertIn("expected a path of 1 to 107 bytes behind unix:, found ", refused("unix:" + path))
            self.assertIn(f"cannot listen on unix:{tmp}/no/app.sock: no such file or folder", refused(f"unix:{tmp}/no/app.sock"))
            self.assertIn(f"cannot listen on unix:{other}: a file that is no socket stands there", refused(f"unix:{other}"))
            self.assertEqual(other.read_text(), "keep")

            def connect():
                link = socket.socket(socket.AF_UNIX)
                link.settimeout(20)
                link.connect(str(place))
                return link

            def ask(path, slowly=False):
                with connect() as link:
                    link.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                    got = bytearray()
                    while data := link.recv(1 << 20):
                        got += data
                        if slowly and len(got) < 1 << 22: time.sleep(.02)
                    return bytes(got).split(b"\r\n\r\n", 1)[1]

            # The second server finds the file of one that was killed, the third that of one that stopped.
            for end in (signal.SIGKILL, signal.SIGTERM, signal.SIGTERM):
                with subprocess.Popen([app, f"unix:{place}", "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, umask=0o077) as proc:
                    try:
                        self.assertEqual(proc.stdout.readline(), b"0\n")
                        self.assertEqual(place.stat().st_mode & 0o777, 0o700)
                        self.assertIn("another program uses this socket", refused(f"unix:{place}"))
                        with concurrent.futures.ThreadPoolExecutor(20) as pool:
                            self.assertEqual(set(pool.map(ask, ["/a"] * 200)), {b"/a[]"})
                        self.assertEqual(ask("/large", True), b"a" * 33554432)
                        with connect() as link:
                            link.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
                            with link.makefile("rb") as stream:
                                head = b""
                                while not head.endswith(b"\r\n\r\n"): head += stream.readline()
                                self.assertIn(b" 101 ", head)
                                self.assertEqual(stream.read(7), bytes([129, 5]) + b"/ws[]")
                                for text in (b"one", b"two"):
                                    link.sendall(bytes([129, 128 + len(text)]) + bytes(4) + text)
                                    self.assertEqual(stream.read(9), bytes([129, 7]) + b"got " + text)
                    finally:
                        if end == signal.SIGKILL: os.killpg(proc.pid, end)
                        else: proc.send_signal(end)
                        self.assertEqual(proc.wait(timeout=15), 0 if end == signal.SIGTERM else -9)
                self.assertTrue(place.is_socket())

    def test_files_that_stay_open(self):
        out = self.run_app(self.build("""fn say(r: Result<Bool>) { match r { Ok(x) { print(x) } Err(e) { print(e) } } }
fn number(r: Result<Int>) { match r { Ok(x) { print(x) } Err(e) { print(e) } } }
fn main() uses files, console {
    let f = openFile("data", true)?
    number(openSize(f))
    say(writeAt(f, 5, "hello".asBytes()))
    say(writeAt(f, 0, "abc".asBytes() + bytes(2, 46)))
    say(syncFile(f))
    print(readAt(f, 0, 100)?.asText())
    print(readAt(f, 8, 1)?.asText())
    print(readAt(f, 10, 5)?.len)
    print(readAt(f, 1000, 5)?.len)
    say(resizeFile(f, 7))
    number(openSize(f))
    say(resizeFile(f, 9))
    print(readAt(f, 5, 9)? == "he".asBytes() + bytes(2))
    let r = openFile("data", false)?
    say(writeAt(r, 0, bytes(1)))
    say(resizeFile(r, 0))
    print(readAt(r, 0, 3)?.asText())
    say(closeFile(f))
    say(closeFile(f))
    say(writeAt(f, 0, bytes(1)))
    for wrong in [0, -1, 3, 33, 9223372036854775807, -9223372036854775807] { say(syncFile(wrong)) }
    match readAt(r, -1, 5) { Ok(x) {} Err(e) { print(e) } }
    match readAt(r, 0, 2000000000) { Ok(x) {} Err(e) { print(e) } }
    say(writeAt(r, -1, bytes(1)))
    number(openFile("none", false))
    number(openFile(".", false))
    number(openFile("/dev/zero/x", true))
    var last = 0
    for i in 0..31 { last = openFile("data", false)? }
    print(last)
    number(openFile("data", false))
    say(closeFile(7))
    print(openFile("data", true)?)
}"""))
        self.assertEqual(out, ["0", "true", "true", "true", "abc..hello", "l", "0", "0", "true", "7", "true", "true",
                               "this file is open for reading only, number 2", "this file is open for reading only, number 2", "abc", "true",
                               "no file is open with the number 1", "no file is open with the number 1", *[f"no file is open with the number {n}" for n in (0, -1, 3, 33, 2**63 - 1, 1 - 2**63)],
                               "expected a start from 0 and a length of 0 to 1 GiB", "expected a start from 0 and a length of 0 to 1 GiB", "expected a place from 0",
                               "no such file or folder: none", "expected a file with places that can be read, not a pipe or a folder: .", "a file stands where a folder should be: /dev/zero/x",
                               "32", "32 files are open already, close one before data", "true", "7"])

    def test_items_far_behind(self):
        """An item more than 512 MiB behind the start of its list changes like any other one."""
        self.assertEqual(self.run_app(self.build("""fn numbers(j: Int) -> Int {
    var xs = filledList(80000005, 0)
    var sum = 0
    for i in 0..5 {
        xs[i + 80000000] = 7
        xs[j] = 5
        sum = sum * 10 + xs[i + 80000000]
    }
    return sum
}
fn main() uses console, args { print(numbers(80000002 + argCount())) }""")), ["77577"])

    def test_places_that_no_file_has(self):
        """A pipe without anybody at its other end does not hold up openFile, and a place too far away is no wrong name."""
        os.mkfifo(self.dir / "pipe")
        self.assertEqual(self.run_app(self.build("""fn told(r: Result<Int>) { match r { Ok(x) { print(x) } Err(e) { print(e) } } }
fn main() uses files, console {
    told(openFile("pipe", false))
    told(openFile("pipe", true))
    let f = openFile("data", true)?
    match writeAt(f, 9223372036854775807, bytes(9)) { Ok(_) { } Err(e) { print(e) } }
    told(openSize(f))
}""")), ["expected a file with places that can be read, not a pipe or a folder: pipe"] * 2 + ["the system does not know this place or cannot do this with open file 1", "0"])

    def test_shared_cells(self):
        out = self.run_app(self.build("""fn main() uses workspace, console {
    print(workAdd(3, 5)) print(workAdd(3, -7)) print(workGet(3))
    print(workSwap(3, -2, 9)) print(workSwap(3, -2, 10)) print(workGet(3))
    workStore(100, "abcdefghij".asBytes())
    print(workBytes(100, 10).asText()) print(workGet(100)) print(workGet(101))
    print(workBytes(101, 3) == bytes(2, 105) + bytes(1)) print(workBytes(101, 0).len)
    workStore(8388607, bytes(8, 1)) print(workGet(8388607))
    print(workWait(3, 8, 0)) print(workWait(3, 9, 20)) workWake(3)
}"""))
        self.assertEqual(out, ["5", "-2", "-2", "true", "false", "9", "abcdefghij", "7523094288207667809", "27241", "false", "0", "72340172838076673", "true", "false"])
        for code, message in (("workStore(8388607, bytes(9))", "workspace index 8388608 outside range"), ("print(workBytes(-1, 1).len)", "workspace index -1 outside range"),
                              ("print(workBytes(0, 9223372036854775807).len)", "outside range"), ("print(workBytes(0, -1).len)", "expected a number of bytes from 0"),
                              ("print(workAdd(8388608, 1))", "workspace index 8388608 outside range"), ("workSet(1, 9223372036854775807) print(workAdd(1, 1))", "integer overflow"),
                              ("workSet(1, -9223372036854775807) print(workAdd(1, -2))", "integer overflow"), ("print(workWait(1, 0, -1))", "expected 0 to 86400000 milliseconds")):
            with self.subTest(code=code):
                self.assertIn(message, self.cli("run", self.source(f"fn main() uses workspace, console {{ {code} }}"), status=1).stderr.decode())

    def test_workers_share_cells_and_open_files(self):
        """A lock in shared cells protects a file that all workers write, while others end."""
        app = self.build("""use http
fn lock() uses workspace {
    while !workSwap(0, 0, 1) { workWait(0, 1, 1000) }
}
fn unlock() uses workspace { workSet(0, 0) workWake(0) }
fn handle(r: Request) -> Response uses net, workspace, files {
    if r.path == "/late" { return Response { body: match openFile("numbers", false) { Ok(n) { intText(n) } Err(e) { e } } } }
    if r.path == "/close" { return Response { body: match closeFile(workGet(5)) { Ok(n) { "closed" } Err(e) { e } } } }
    lock()
    let n = workGet(1) + 1
    workSet(1, n)
    let ok = writeAt(workGet(5), 8 * (n - 1), bytes(8, 48 + n % 10))
    unlock()
    workAdd(2, 1)
    if ok.isErr() { return Response { status: 500 } }
    return Response { body: intText(n) }
}
fn main() uses net, workspace, files, console {
    shareWork(0, 512)
    workSet(5, openFile("numbers", true)?)
    print(listen(0)?)
    serveHttp(handle, 8)
}""")
        server = subprocess.Popen([app], stdout=subprocess.PIPE, cwd=self.dir)
        try:
            port = int(server.stdout.readline())
            def ask(path="/"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as answer:
                    return answer.read()
            with concurrent.futures.ThreadPoolExecutor(16) as pool:
                numbers = sorted(int(x) for x in pool.map(lambda _: ask(), range(800)))
            self.assertEqual(numbers, list(range(1, 801)))
            self.assertEqual((self.dir / "numbers").read_bytes(), b"".join(bytes([48 + n % 10]) * 8 for n in range(1, 801)))
            self.assertEqual(ask("/late"), b"open this file before serveHttp, then all workers can use it: numbers")
            self.assertEqual(ask("/close"), b"the other workers still use this file, so it stays open until the server ends")
            for worker in Path(f"/proc/{server.pid}/task/{server.pid}/children").read_text().split():
                os.kill(int(worker), signal.SIGKILL)
            time.sleep(.5)
            self.assertEqual(ask(), b"801")
        finally:
            server.terminate()
            self.assertEqual(server.wait(10), 0)
            server.stdout.close()

    def test_nobody_sleeps_through_a_change(self):
        """Two processes hand a number over and back. A wake that gets lost would cost a tenth of a second. Some waiters are killed, and two cells count together."""
        app = self.build("""use http
fn echo() uses workspace {
    var seen = 0
    while true {
        workWait(0, seen, 1000)
        seen = workGet(0)
        workSet(512, seen)
        workWake(512)
    }
}
fn ask() uses workspace, console, clock {
    var slow = 0
    for i in 1..60001 {
        let start = monotonicNanos()
        workSet(0, i)
        workWake(0)
        while !workWait(512, i - 1, 1000) { }
        if monotonicNanos() - start > 90000000 { slow += 1 }
    }
    print(slow)
    for i in 1..200 { workAdd(3, 1) workWake(3) sleepMillis(5) }
    let start = monotonicNanos()
    for _ in 0..1000 { workWake(700) }
    print(monotonicNanos() - start < 100000000)
    sleepMillis(100000)
}
fn wait() uses workspace { while true { workWait(3, workGet(3), 60000) workAdd(4, 1) assert(workGet(4) % 7 != 0) } }
fn handle(_r: Request) -> Response { return Response { } }
fn main() uses workspace, console, net, clock {
    shareWork(0, 1024)
    runEvery(1, echo)
    runEvery(1, ask)
    runEvery(1, wait)
    listen(0)?
    serveHttp(handle, 1)
}""")
        with tempfile.TemporaryFile() as errors:
            server = subprocess.Popen([app], stdout=subprocess.PIPE, stderr=errors, text=True)
            try:
                # A machine with too much to do can keep a process waiting as well.
                self.assertLess(int(server.stdout.readline()), 20)
                self.assertEqual(server.stdout.readline(), "true\n")
            finally:
                server.kill()
                server.wait()
                server.stdout.close()

    def test_shared_memory(self):
        out = self.run_app(self.build("""fn told(r: Result<Bool>) -> Text { match r { Ok(x) { return "yes" } Err(e) { return e } } }
fn main() uses workspace, files, console {
    print(told(shareMemory(100000))) print(told(shareMemory(5)))
    // A size that stands there as a number is read without a call.
    for at in 99900..99994 {
        let one = at / at
        setSharedNumber(at, 7, at * 720575940379)
        assert(sharedNumber(at, 1) == sharedNumber(at, 1 * one) && sharedNumber(at, 2) == sharedNumber(at, 2 * one) && sharedNumber(at, 3) == sharedNumber(at, 3 * one) && sharedNumber(at, 4) == sharedNumber(at, 4 * one) && sharedNumber(at, 5) == sharedNumber(at, 5 * one) && sharedNumber(at, 6) == sharedNumber(at, 6 * one) && sharedNumber(at, 7) == sharedNumber(at, 7 * one))
        setSharedNumber(at, 7, 0)
    }
    print(largePages(0, 100000))
    print(sharedInt(99992)) setSharedInt(3, -5) print(sharedInt(3)) print(sharedNumber(3, 1)) print(sharedNumber(3, 7))
    setSharedNumber(99999, 1, 255) print(sharedNumber(99999, 1)) setSharedNumber(50, 7, 72057594037927935) print(sharedNumber(56, 2))
    setSharedBytes(1000, "hello world".asBytes()) print(sharedBytes(1006, 5).asText()) print(sharedBytes(100000, 0).len)
    print(compareShared(1000, 5, "hello".asBytes())) print(compareShared(1000, 5, "help".asBytes())) print(compareShared(1000, 5, "hell".asBytes()))
    print(compareShared(1000, 0, "".asBytes())) print(compareShared(1000, 4, "hello".asBytes())) print(compareShared(1000, 1, bytes(1, 200)))
    moveShared(1000, 1003, 11) print(sharedBytes(1000, 14).asText()) moveShared(1003, 1000, 11) print(sharedBytes(1000, 14).asText())
    let f = openFile("data", true)?
    print(told(writeShared(f, 2, 1000, 5))) print(readShared(f, 0, 2000, 50)?) print(sharedBytes(2002, 5).asText())
    sealMemory(4096, 8192) sealMemory(4096, 8192) setSharedInt(4088, 1) setSharedInt(12288, 1) print(sharedInt(4096))
}"""))
        self.assertEqual(out, ["yes", "this program has its shared memory already", "false", "0", "-5", "251", str(2**56 - 5), "255", "255", "world", "0",
                               "0", "-1", "1", "0", "-1", "-1", "helhello world", "hello worldrld", "yes", "7", "hello", "0"])
        begin = 'shareMemory(8192)? '
        for code, message in (("print(sharedInt(0))", "call shareMemory first"), (begin + "print(sharedInt(8185))", "8 bytes of shared memory from 8185"), (begin + "print(sharedInt(-1))", "shared memory from -1"),
                              (begin + "print(sharedInt(9223372036854775807))", "shared memory from 9223372036854775807"), (begin + "print(sharedBytes(1, 9223372036854775807).len)", "of shared memory from 1"),
                              (begin + "print(sharedBytes(1, -1).len)", "expected a number of bytes from 0"), (begin + "print(sharedNumber(0, 8))", "expected 1 to 7 bytes"), (begin + "print(sharedNumber(0, 0))", "expected 1 to 7 bytes"),
                              (begin + "setSharedNumber(0, 1, 256)", "256 does not fit into 1"), (begin + "setSharedNumber(0, 7, -1)", "-1 does not fit into 7"), (begin + "setSharedBytes(8190, bytes(3))", "3 bytes of shared memory from 8190"),
                              (begin + "moveShared(0, 8000, 200)", "200 bytes of shared memory from 8000"), (begin + "moveShared(8000, 0, 200)", "200 bytes of shared memory from 8000"),
                              (begin + "sealMemory(0, 4096) setSharedInt(4095, 1)", "can only read the shared memory at 4095"), (begin + "sealMemory(4096, 4096) setSharedInt(4089, 1)", "can only read the shared memory at 4089"),
                              (begin + "sealMemory(0, 4096) sealMemory(4096, 4096) setSharedInt(4092, 1)", "can only read the shared memory at 4092"), ("shareMemory(4096 * 514)? for i in 0..257 { sealMemory(8192 * i, 4096) }", "a process can seal 256 separate parts"), (begin + "sealMemory(1, 4096)", "expected a multiple of 4096"), (begin + "sealMemory(0, 12288)", "12288 bytes of shared memory from 0"),
                              ("print(shareMemory(0).isOk())", "expected 1 to 1099511627776 bytes"), (begin + "print(largePages(1, 8192))", "8192 bytes of shared memory from 1"),
                              *((begin + f"print(sharedNumber({at}, {size}))", f"{size} bytes of shared memory from {at}") for size in range(1, 8) for at in (-8, -size, -1, 8193 - size, 9223372036854775807)),
                              *((begin + f"{does}", f"8 bytes of shared memory from {at}") for at in (*range(-8, 0), 8185, 8192, -9223372036854775807, 9223372036854775800, 9223372036854775807) for does in (f"print(sharedInt({at}))", f"setSharedInt({at}, 1)")),
                              ("setSharedInt(0, 1)", "call shareMemory first")):
            with self.subTest(code=code):
                self.assertIn(message, self.cli("run", self.source(f"fn main() uses workspace, console {{ {code} }}"), status=1).stderr.decode())

    def test_shared_number_as_index(self):
        """A number at the start of the shared memory can be any one, so no check for its use may go."""
        app = self.build("""fn main() uses workspace, console, args {
    shareMemory(4096)?
    setSharedInt(0, parseInt(arg(0))?)
    var items = [10, 20, 30]
    let i = sharedInt(0)
    if argCount() == 1 { print(i + 9) print(i >= 0) print(i % 8) return }
    if i < items.len { items[i] = 5 }
    if i < items.len { print(items[i]) } else { print("none") }
}""")
        self.assertEqual(self.run_app(app, 1, "x"), ["5"])
        self.assertEqual(self.run_app(app, 3, "x"), ["none"])
        self.assertEqual(self.run_app(app, -3), ["6", "false", "-3"])
        for n in (-1, -3, -5, -10 ** 6, -2 ** 63):
            done = subprocess.run([app, str(n), "x"], capture_output=True, text=True, timeout=15)
            self.assertEqual((done.returncode, done.stdout), (1, ""), n)
            self.assertIn(f"list index {n} outside range", done.stderr)
        done = subprocess.run([app, str(2 ** 63 - 1)], capture_output=True, text=True, timeout=15)
        self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)

    def test_reads_of_shared_numbers_keep_their_order(self):
        """Who sees a new number sees what was written before it, and a second look at a number is one."""
        app = self.build("""use http

fn writes() uses workspace {
    var k = 0
    while true {
        k += 1
        setSharedInt(0, 2 * k - 1) setSharedInt(64, k) setSharedInt(128, k) setSharedInt(0, 2 * k) setSharedInt(192, k)
        workSet(0, 2 * k - 1) workSet(8, k) workSet(16, k) workSet(0, 2 * k) workSet(24, k)
        for i in 0..20 { workSet(600 + i, k) }
    }
}

fn reads() uses workspace, console, clock {
    while sharedInt(0) == 0 || workGet(0) == 0 { }
    var late = 0
    var torn = 0
    var whole = 0
    for _ in 0..4000000 {
        let round = sharedInt(192)
        let value = sharedInt(64)
        if value < round { late += 1 }
        let first = sharedInt(0)
        let a = sharedInt(64)
        let b = sharedInt(128)
        if first % 2 == 0 && sharedInt(0) == first { whole += 1 if a != b { torn += 1 } }
    }
    print(intText(late) + " late, " + intText(torn) + " torn, " + if whole > 0 { "some whole" } else { "none whole" })
    late = 0
    torn = 0
    whole = 0
    for _ in 0..4000000 {
        let round = workGet(24)
        let value = workGet(8)
        if value < round { late += 1 }
        let first = workGet(0)
        let a = workGet(8)
        let b = workGet(16)
        if first % 2 == 0 && workGet(0) == first { whole += 1 if a != b { torn += 1 } }
    }
    print(intText(late) + " late, " + intText(torn) + " torn, " + if whole > 0 { "some whole" } else { "none whole" })
    sleepMillis(100000)
}

fn handle(_request: Request) -> Response { return Response { } }

fn main() uses workspace, console, net, clock {
    shareWork(0, 512)
    shareMemory(4096)?
    runEvery(1, writes)
    runEvery(1, reads)
    listen(0)?
    serveHttp(handle, 1)
}""")
        server = subprocess.Popen([app], stdout=subprocess.PIPE, text=True)
        try: self.assertEqual([server.stdout.readline().strip() for _ in range(2)], ["0 late, 0 torn, some whole"] * 2)
        finally:
            server.kill()
            server.wait()
            server.stdout.close()

    def test_comparing_what_another_process_changes(self):
        """Parts that are at no moment equal never count as equal, also when a byte changes between two looks at it."""
        app = self.build("""use http

fn writes() uses workspace { while true { setSharedNumber(0, 1, 97) setSharedNumber(0, 1, 98) } }

fn reads() uses workspace, console, clock {
    while sharedNumber(0, 1) == 0 { }
    var same = 0
    for _ in 0..5000000 { if compareShared(0, 2, "aY".asBytes()) == 0 { same += 1 } }
    print(same)
    sleepMillis(100000)
}

fn handle(_request: Request) -> Response { return Response { } }

fn main() uses workspace, console, net, clock {
    shareMemory(4096)?
    setSharedNumber(1, 1, 88)
    runEvery(1, writes)
    runEvery(1, reads)
    listen(0)?
    serveHttp(handle, 1)
}""")
        server = subprocess.Popen([app], stdout=subprocess.PIPE, text=True)
        try: self.assertEqual(server.stdout.readline(), "0\n")
        finally:
            server.kill()
            server.wait()
            server.stdout.close()

    def test_sealed_parts_of_shared_memory(self):
        """Whatever parts are sealed in whatever order, exactly the writes into them are refused."""
        app = self.build("""fn main() uses workspace, console, args {
    shareMemory(4096 * 24)?
    let n = argCount() - 2
    for i in 0..n / 2 { sealMemory(4096 * parseInt(arg(2 * i))?, 4096 * parseInt(arg(2 * i + 1))?) }
    if arg(n + 1) == "8" { setSharedInt(parseInt(arg(n))?, 7) } else { setSharedBytes(parseInt(arg(n))?, bytes(parseInt(arg(n + 1))?, 7)) }
    print("written")
}""")
        rng, refused = random.Random(31), 0
        for _ in range(400):
            parts = [(at := rng.randrange(24), rng.randrange(1, min(5, 25 - at))) for _ in range(rng.randrange(7))]
            at = max(0, 4096 * rng.randrange(24) + rng.randrange(-3, 4))
            size = min(rng.choice([0, 1, 3, 8, 4096, 9000]), 4096 * 24 - at)
            sealed = {page for first, count in parts for page in range(first, first + count)}
            wrong = size > 0 and any(page in sealed for page in range(at // 4096, (at + size - 1) // 4096 + 1))
            done = subprocess.run([app, *(str(n) for part in parts for n in part), str(at), str(size)], capture_output=True, timeout=15)
            with self.subTest(parts=parts, at=at, size=size):
                self.assertEqual(done.stdout, b"" if wrong else b"written\n")
                self.assertEqual(f"can only read the shared memory at {at}\n" in done.stderr.decode(), wrong)
            refused += wrong
        self.assertTrue(60 < refused < 340, refused)

    def test_crc32c(self):
        """Against the values of RFC 3720 and a plain loop, for all short lengths, in parts and in shared memory."""
        def plain(data, state=0):
            state ^= 0xffffffff
            for b in data:
                state ^= b
                for _ in range(8): state = state >> 1 ^ (0x82f63b78 if state & 1 else 0)
            return state ^ 0xffffffff
        rng = random.Random(7)
        data = rng.randbytes(700)
        (self.dir / "data").write_bytes(data)
        out = self.run_app(self.build("""fn main() uses files, workspace, console {
    let data = readFile("data")?
    print(crc32c(bytes(32))) print(crc32c(bytes(32, 255))) print(crc32c("123456789".asBytes())) print(crc32c(bytes(0)))
    shareMemory(700)? setSharedBytes(0, data)
    for n in 0..80 { print(crc32c(data.slice(n % 9, n % 9 + n))) print(sharedCrc32c(n % 9, n)) }
    for n in 0..80 { print(crc32c(data.slice(8 * n, 700), crc32c(data.slice(0, 8 * n)))) }
    print(crc32c(data.slice(5, 300) + data.slice(17, 600) + bytes(3)))
}"""), "x")
        want = [0x8a9136aa, 0x62a8ab43, 0xe3069283, 0]
        for n in range(80): want += 2 * [plain(data[n % 9:n % 9 + n])]
        want += 80 * [plain(data)] + [plain(data[5:300] + data[17:600] + bytes(3))]
        self.assertEqual(out, [str(n) for n in want])
        self.assertIn(b"expected a CRC-32C of 0 to 4294967295", self.cli("run", self.source("fn main() { print(crc32c(bytes(1), -1)) }"), status=1).stderr)

    def test_tools_for_own_files(self):
        """Swapped bytes, sums that go on, zeros, pages that go back, room on the disk and a lock that does not wait."""
        rng = random.Random(12)
        numbers = [0, 1, -1, 255, 2 ** 63 - 1, -2 ** 63, *(rng.getrandbits(64) - 2 ** 63 for _ in range(200))]
        out = self.run_app(self.build("fn main() uses console, args { for line in arg(0).split(\" \") { let n = parseInt(line)? print(swapBytes(n)) assert(swapBytes(swapBytes(n)) == n) } assert(swapBytes(1) == 72057594037927936 && swapBytes(-2) == -72057594037927937 && swapBytes(128) == -9223372036854775807 - 1) }"), " ".join(map(str, numbers)))
        self.assertEqual(out, [str(int.from_bytes(n.to_bytes(8, "little", signed=True), "big", signed=True)) for n in numbers])
        self.assertEqual(self.cli("run", self.source("fn pick(n: Int) -> Int { return match n { 0 { swapBytes(3) } 1 { 7 } else { swapBytes(n) } } }\nfn main() { print(pick(0)) print(pick(1)) print(pick(256)) }")).stdout, b"216172782113783808\n7\n281474976710656\n")
        out = self.run_app(self.build("""fn memory() -> Int uses files {
    for line in readText("/proc/self/status").getOr("").lines() { if line.startsWith("RssShmem:") { return parseInt(line.slice(9, line.len - 3).trim()).getOr(-1) } }
    return -1
}
fn main() uses workspace, files, console {
    let size = 8 * 1048576
    shareMemory(size)?
    for at in 0..size / 8 { setSharedInt(8 * at, -1) }
    print(sharedCrc32c(0, 5000) == sharedCrc32c(1234, 3766, sharedCrc32c(0, 1234)))
    clearShared(3, 0) print(sharedInt(0))
    clearShared(4093, 9000)
    print(sharedNumber(4092, 2)) print(sharedInt(13085)) print(sharedNumber(13092, 2)) print(sharedInt(13093))
    var zeros = true
    for at in 4093..13093 { if sharedNumber(at, 1) != 0 { zeros = false } }
    print(zeros)
    let before = memory()
    dropShared(1048576, 4 * 1048576) dropShared(0, 0)
    print(before - memory())
    print(sharedInt(1048568)) print(sharedInt(1048576)) print(sharedInt(5 * 1048576 - 8)) print(sharedInt(5 * 1048576))
    setSharedInt(1048576, 7) print(sharedInt(1048576))
}"""))
        self.assertEqual(out, ["true", "-1", "255", "0", str(0xff00), "-1", "true", "4096", "-1", "0", "0", "-1", "7"])
        begin = "shareMemory(8192)? "
        for code, message in (("dropShared(1, 4096)", "expected a multiple of 4096 as the start"), ("dropShared(0, 100)", "expected a multiple of 4096 as the number"), ("dropShared(4096, 8192)", "8192 bytes of shared memory from 4096"),
                              ("sealMemory(0, 4096) dropShared(0, 8192)", "can only read the shared memory at 0"), ("sealMemory(0, 4096) clearShared(4095, 2)", "can only read the shared memory at 4095"),
                              ("clearShared(8000, 193)", "193 bytes of shared memory from 8000"), ("print(sharedCrc32c(0, 1, 4294967296))", "expected a CRC-32C of 0 to 4294967295")):
            with self.subTest(code=code):
                self.assertIn(message, self.cli("run", self.source(f"fn main() uses workspace, console {{ {begin}{code} }}"), status=1).stderr.decode())
        room = self.build("""fn say(r: Result<Bool>) { match r { Ok(x) { print(x) } Err(e) { print(e) } } }
fn main() uses files, console {
    let f = openFile("room", true)?
    writeAt(f, 0, "abc".asBytes())?
    say(reserveFile(f, 1000000)) print(openSize(f)?) print(readAt(f, 0, 5)? == "abc".asBytes() + bytes(2))
    say(reserveFile(f, 10)) print(openSize(f)?)
    say(reserveFile(f, 0)) say(reserveFile(openFile("room", false)?, 5)) say(reserveFile(9, 5))
    say(reserveFile(f, 9223372036854775807))
}""")
        out = self.run_app(room)
        self.assertEqual(out[:6], ["true", "1000000", "true", "true", "1000000", "expected a size from 1"])
        self.assertEqual(out[6:8], ["this file is open for reading only, number 2", "no file is open with the number 9"])
        self.assertTrue(len(out) == 9 and out[8].endswith("open file 1"), out)
        self.assertGreaterEqual((self.dir / "room").stat().st_blocks * 512, 1000000)
        lock = self.build("""fn say(r: Result<Bool>) { match r { Ok(x) { print(x) } Err(e) { print(e) } } }
fn main() uses files, console {
    say(tryLockFile("kept", true)) say(tryLockFile("kept", false))
    say(tryLockFile("free", true)) say(tryLockFile("free", true)) unlockFile()
    say(tryLockFile("free", true)) unlockFile()
    say(tryLockFile("none/x", true))
}""")
        with open(self.dir / "kept", "w") as kept:
            for mode, shared in ((fcntl.LOCK_EX, "false"), (fcntl.LOCK_SH, "true")):
                fcntl.flock(kept, mode)
                start = time.monotonic()
                out = self.run_app(lock)
                self.assertLess(time.monotonic() - start, 5)
                self.assertEqual(out[:2], ["false", shared])
                if shared == "false":
                    self.assertEqual(out[2:5], ["true", "this process holds a lock already, so it cannot lock free", "true"])
                    self.assertIn("none/x", out[5])

    def test_numbers_in_bytes(self):
        """Random numbers and parts at random places, against the same steps in Python, in buffers of every kind."""
        steps, rng = [], random.Random(11)
        for size in (24, 1000, 5000, 300000):
            for _ in range(150):
                kind = rng.randrange(3)
                width = 8 if kind == 0 else rng.randint(1, 7) if kind == 1 else rng.choice([0, 1, 9, 20])
                at = rng.choice([0, size - width, rng.randint(0, size - width), min(size - width, 4096 - rng.randint(0, 8))])
                value = rng.choice([0, 1, -1, 2 ** 63 - 1, -2 ** 63, rng.getrandbits(63)]) if kind == 0 else rng.getrandbits(8 * width) if kind == 1 else rng.randrange(256)
                steps.append((size, kind, at, width, value))
        (self.dir / "steps").write_text("\n".join(" ".join(map(str, s)) for s in steps))
        out = self.run_app(self.build("""record Page { data: Bytes, n: Int }
fn main() uses files, console {
    var data = bytes(0)
    var page = Page { data: bytes(0), n: 0 }
    var old = data
    for line in readText("steps")?.lines() {
        var s = emptyList<Int>()
        for x in line.split(" ") { s.push(parseInt(x)?) }
        if s[0] != data.len {
            data = bytes(s[0]) page.data = bytes(s[0]) old = data
        }
        let copy = data
        let sum = crc32c(copy)
        // One change of a single byte splits a large buffer into spans.
        if s[0] > 1000 { data[s[2] / 2] = data[s[2] / 2] }
        if s[1] == 0 { data.putInt(s[2], s[4]) page.data.putInt(s[2], s[4]) print(data.intAt(s[2])) }
        if s[1] == 1 { data.putNumber(s[2], s[3], s[4]) page.data.putNumber(s[2], s[3], s[4]) print(data.numberAt(s[2], s[3])) }
        if s[1] == 2 { data.put(s[2], bytes(s[3], s[4])) page.data = page.data.put(s[2], bytes(s[3], s[4])) print(s[4]) }
        assert(crc32c(copy) == sum && page.data == data)
        print(crc32c(data))
    }
    assert(old == bytes(old.len))
}"""), "x")
        table = [0] * 256
        for i in range(256):
            state = i
            for _ in range(8): state = state >> 1 ^ (0x82f63b78 if state & 1 else 0)
            table[i] = state
        def crc(data):
            state = 0xffffffff
            for b in data: state = state >> 8 ^ table[(state ^ b) & 255]
            return state ^ 0xffffffff
        want, data = [], bytearray()
        for size, kind, at, width, value in steps:
            if len(data) != size: data = bytearray(size)
            data[at:at + width] = (value % 2 ** (8 * width)).to_bytes(width, "little") if kind < 2 else bytes([value]) * width
            want += [str(value), str(crc(data))]
        self.assertEqual(out, want)
        for code, message in [("print(bytes(8).intAt(1))", b"8 bytes from 1 outside range, the buffer has 8 bytes"), ("print(bytes(8).intAt(-1))", b"8 bytes from -1 outside range"),
                              ("print(bytes(3).intAt(0))", b"8 bytes from 0 outside range"), ("print(bytes(8).numberAt(6, 3))", b"3 bytes from 6 outside range"),
                              ("print(bytes(8).numberAt(0, 0))", b"expected 1 to 7 bytes for a number"), ("print(bytes(8).putNumber(0, 8, 1).len)", b"expected 1 to 7 bytes for a number"),
                              ("print(bytes(8).putNumber(0, 1, 256).len)", b"256 does not fit into 1 byte"), ("print(bytes(8).putNumber(0, 7, -1).len)", b"-1 does not fit into 7 bytes without a sign"),
                              ("print(bytes(8).putInt(9223372036854775807, 1).len)", b"outside range"), ("print(bytes(8).put(1, bytes(8)).len)", b"8 bytes from 1 outside range")]:
            self.assertIn(message, self.cli("run", self.source("fn main() { " + code + " }"), status=1).stderr)

    def test_order_of_bytes(self):
        rng = random.Random(5)
        values = [b"", b"\0", b"\xff", b"a", b"ab", b"b"] + [rng.randbytes(rng.choice([1, 7, 8, 9, 40])) for _ in range(20)]
        values += [v + b"\x80" for v in values[-6:]] + [v[:-1] + b"\xff" for v in values[-6:]]
        for i, v in enumerate(values): (self.dir / str(i)).write_bytes(v)
        out = self.run_app(self.build("""fn main() uses files, console {
    var all = emptyList<Bytes>()
    for i in 0..COUNT { all.push(readFile(intText(i))?) }
    for a in all { for b in all {
        assert((a < b) == !(a >= b) && (a > b) == !(a <= b) && (a < b) == (b > a))
        print(if a < b { "<" } else if a > b { ">" } else { "=" })
    } }
}""".replace("COUNT", str(len(values)))), "x")
        self.assertEqual(out, ["<" if a < b else ">" if a > b else "=" for a in values for b in values])

    def test_words_without_a_check(self):
        """wrapAdd, wrapSub, wrapMul, mulHigh and shiftRightSigned with variables and with constants, against Python."""
        most, least = 2 ** 63 - 1, -2 ** 63
        numbers = [0, 1, -1, 2, 3, -7, 63, 64, 65, most, least, least + 1, 2 ** 32, 6074001000, -6074001001, 0x123456789abcdef]
        wrapped = lambda n: (n + 2 ** 63) % 2 ** 64 - 2 ** 63
        work = {"wrapAdd": lambda a, b: wrapped(a + b), "wrapSub": lambda a, b: wrapped(a - b), "wrapMul": lambda a, b: wrapped(a * b),
                "mulHigh": lambda a, b: a * b >> 64, "shiftRightSigned": lambda a, b: a >> (b if 0 <= b < 64 else 63)}
        written = lambda n: "(-9223372036854775807 - 1)" if n == least else str(n)
        code = ["fn main() uses console, args {", "    let shift = parseInt(arg(0))?", "    let numbers = [" + ", ".join(written(n) + " + shift" for n in numbers) + "]"]
        want = []
        for name, f in work.items():
            code.append(f"    for a in numbers {{ for b in numbers {{ print({name}(a, b)) }} }}")
            want += [f(a, b) for a in numbers for b in numbers]
            for b in numbers:
                code.append(f"    for a in numbers {{ print({name}(a, {written(b)})) print({name}({written(b)}, a)) }}")
                for a in numbers: want += [f(a, b), f(b, a)]
        out = self.run_app(self.build("\n".join(code + ["}"])), "0")
        self.assertEqual(out, [str(n) for n in want])

    def test_numbers_in_base_16(self):
        out = self.run_app(self.build("""const MASK = 0xff
fn main() uses console {
    print(0x0) print(MASK) print(0xDEAD_beef) print(0x7fffffffffffffff) print(-0x10) print(0x10 * 2) print([5, 6][0x1])
    print(match 16 { 0x10 { "sixteen" } else { "other" } })
    print(bytes(0x4).len)
}"""), "x")
        self.assertEqual(out, ["0", "255", "3735928559", str(2 ** 63 - 1), "-16", "32", "6", "sixteen", "4"])
        for code, message in [("print(0x8000000000000000)", b"E108"), ("print(0x)", b"E107  a number in base 16 needs digits"), ("print(0x_1)", b"E107"), ("print(0xfg)", b"E1"), ("print(0Xff)", b"E")]:
            self.assertIn(message, self.cli("run", self.source("fn main() { " + code + " }"), status=1).stderr)

    def test_one_writer_and_many_readers(self):
        """One process writes pages that all workers read in place. A worker cannot change them, and a new writer goes on after a crash."""
        app = self.build("""use http
const PAGES: Int = 64
// Cell 0 has the newest page, cells 1 to 64 how often it was written.
fn write() uses net, workspace, clock, console {
    workAdd(100, 1)
    while !stopping() {
        let n = workGet(0) + 1
        let at = 4096 * (n % PAGES)
        for i in 0..512 { setSharedInt(at + 8 * i, n) }
        workSet(0, n)
        workWake(0)
        sleepMillis(1)
    }
}
fn handle(r: Request) -> Response uses net, workspace {
    sealMemory(0, 4096 * PAGES)
    if r.path == "/write" { setSharedInt(0, 5) }
    if r.path == "/writer" { return Response { body: intText(workGet(100)) } }
    let n = workGet(0)
    workWait(0, n, 1000)
    let seen = workGet(0)
    for i in 0..512 { if sharedInt(4096 * (seen % PAGES) + 8 * i) != seen { return Response { status: 500, body: "torn" } } }
    return Response { body: intText(seen) }
}
fn main() uses net, workspace, console, clock {
    shareWork(0, 512)
    shareMemory(4096 * PAGES)?
    runEvery(1, write)
    print(listen(0)?)
    serveHttp(handle, 6)
}""")
        server = subprocess.Popen([app], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.dir)
        try:
            port = int(server.stdout.readline())
            def ask(path="/"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as answer:
                    return int(answer.read())
            with concurrent.futures.ThreadPoolExecutor(12) as pool:
                numbers = list(pool.map(lambda _: ask(), range(600)))
            self.assertGreater(max(numbers), 20)
            with self.assertRaises((urllib.error.URLError, http.client.HTTPException, ConnectionError)):
                ask("/write")
            first, before = ask("/writer"), ask()
            for child in Path(f"/proc/{server.pid}/task/{server.pid}/children").read_text().split():
                os.kill(int(child), signal.SIGKILL)
            end = time.monotonic() + 10
            while ask("/writer") == first and time.monotonic() < end: time.sleep(.05)
            self.assertEqual(ask("/writer"), first + 1)
            self.assertGreater(ask(), before)
        finally:
            server.terminate()
            said = server.communicate(timeout=10)[1].decode()
        self.assertIn("this process can only read the shared memory at 0", said)

    def test_library_that_answers_calls(self):
        source = self.source("""use decimal
record Order { cents: List<Int>, percent: Int as "p" = 19, note: Option<Text> }
enum Shape as "kind" { Circle(r: Float) as "circle" Dot }
enum Level { Low as "low" High }
fn total(order: Order) -> Result<Int> {
    var net = 0
    for c in order.cents { net += c }
    if net < 0 { return Err("less than\\nnothing") }
    return Ok(net + net * order.percent / 100)
}
fn area(shapes: Map<Text, List<Shape>>, level: Level) -> Float { return if level == Level.Low { 0.5 } else { 1.0 } }
fn at(items: List<Int>, i: Int) -> Int { return items[i] }
fn first<T>(items: List<T>) -> T { return items[0] }
fn load(name: Text) -> Result<Text> uses files { return Ok(readText(name)?) }
fn say(word: Text) { print("hello " + word) }
private fn hidden(data: Bytes) {}
""".replace("fn first<T>", "private fn first<T>"))
        app = self.dir / "answers"
        self.cli("build", source, "--library", "-o", app)
        (self.dir / "note").write_text("found")
        lines = ["total", '{"cents":[100,200]}', "total", '{"cents":[-1]}', "total", '{"cents":3}', "area", '{"a":[{"kind":"circle","r":2},{"kind":"Dot"}]}', '"low"',
                 "load", json.dumps(str(self.dir / "note")), "say", '"x"', "hidden", "at", "[1,2]", "5", "at"]
        done = subprocess.run([app], input="\n".join(lines).encode(), capture_output=True)
        self.assertEqual(done.stdout.decode().split("\n"), ["", "=357", "", '!"less than\\nnothing"', "", '!"order: expected a list at /cents, found another number"', "", "=0.5", "", '="found"',
                         "hello x", "", "=null", "", '!"this library has no function hidden"', ""])
        self.assertEqual((done.returncode, done.stderr.split(b"\n")[0]), (1, source.name.encode() + b":12: list index 5 outside range, the list has 2 items"))
        done = subprocess.run([app], input=b"at\n[1]", capture_output=True)
        self.assertEqual((done.returncode, done.stdout), (0, b'\n!"the value of i is missing"\n'))
        api = json.loads(self.cli("doc", source, "--json").stdout)
        self.assertEqual([(f["name"], [p["type"] for p in f["parameters"]], f["result"], f["effects"], f["line"]) for f in api["functions"]],
                         [("total", ["Order"], "Result<Int>", [], 5), ("area", ["Map<Text, List<Shape>>", "Level"], "Float", [], 11), ("at", ["List<Int>", "Int"], "Int", [], 12),
                          ("load", ["Text"], "Result<Text>", ["files"], 14), ("say", ["Text"], None, ["console"], 15)])
        self.assertEqual([(t["name"], t["kind"], t.get("tag")) for t in api["types"]], [("Order", "record", None), ("Shape", "enum", "kind"), ("Level", "enum", None)])
        self.assertEqual([(f["name"], f["json"], f["optional"]) for f in api["types"][0]["fields"]], [("cents", "cents", False), ("percent", "p", True), ("note", "note", True)])
        self.assertEqual([(v["name"], v["json"], [f["type"] for f in v["fields"]]) for v in api["types"][1]["variants"]], [("Circle", "circle", ["Float"]), ("Dot", "Dot", [])])
        for code, message in (("fn main() {}\nfn f() {}\n", ":1:4  E113  a library has no fn main(), other programs call its functions"),
                              ("private fn f() {}\n", "E113  this library has no function that others can call"),
                              ("fn f(a: Int, b: List<Bytes>) {}\n", ":1:4  E206  the parameter b of f is List<Bytes>, which has no JSON form for calls from outside, use a Text such as base64(data)"),
                              ("fn f() -> Bytes { return bytes(1) }\n", ":1:4  E206  the result of f is Bytes"),
                              ("fn f<T>(a: T) {}\n", ":1:4  E206  f has a type parameter, so nobody can call it from outside, write private before fn"),
                              ("fn f() uses none { x }\n", ":1:20  ")):
            with self.subTest(code=code):
                self.assertIn(message, self.cli("build", self.source(code), "--library", "-o", self.dir / "no", status=1).stderr.decode())

    def test_http_binary_and_deadline(self):
        app = self.build("""use http
fn handle(req:Request) -> Response uses net, clock {
    if req.path == "/delay" {sleepMillis(3000)}
    if req.path == "/empty" {return Response { status: 405, contentType: "" }}
    let fields = requestHeaders("X-ITEM")
    assert(fields.len == 3 && fields[0] == "first".asBytes())
    assert(fields[1].len == 0 && fields[2][0] == 255)
    assert(requestHeaders("missing").len == 0)
    return Response { contentType: "application/octet-stream", body: bytes(5,255) }
}
fn main() uses net, args, console, clock {print(listenOn(arg(0),0)?) serveHttp(handle,1,1)}""")
        for addr in ["", "localhost", "127.0.0", "127.0.0.", "127.00.0.1", "127.0.0.256", "127.0.0.1:80"]:
            self.assertEqual(subprocess.run([app, addr], capture_output=True, timeout=2).returncode, 1)
        with subprocess.Popen([app,"127.0.0.1"], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                port = int(proc.stdout.readline())
                def fetch(path, method="GET"):
                    conn = http.client.HTTPConnection("127.0.0.1",port,timeout=3)
                    try:
                        conn.putrequest(method, path)
                        for value in [b"first", b"", b"\xff"]:
                            conn.putheader("x-item", value)
                        conn.endheaders()
                        res = conn.getresponse()
                        return res.status, res.getheader("Content-Type"), res.getheader("Content-Length"), res.read()
                    finally:
                        conn.close()

                self.assertEqual(fetch("/empty"), (405, None, "0", b""))
                self.assertEqual(fetch("/delay")[0], 504)
                self.assertEqual(fetch("/", "HEAD"), (200, "application/octet-stream", "5", b""))
                self.assertEqual(fetch("/"), (200, "application/octet-stream", "5", b"\xff" * 5))
            finally:
                proc.terminate()
                self.assertEqual(proc.wait(timeout=5), 0)

    def test_http_pool(self):
        app = self.build("""use http
fn handler(req: Request) -> Response uses net {
    if req.path == "/crash" {assert(false)}
    if req.path == "/header" {responseHeader("X-Test","caf\u00e9")}
    assert(tryResponseHeader("Content-Length","500") == Err("the server itself sends the header Content-Length"))
    assert(tryResponseHeader("X-Test","bad\\r\\nvalue") == Err("the header X-Test cannot hold the byte 13 at 3"))
    responseHeader("X-Title","Smoke")
    assert(tryResponseHeader("X-Test","caf\u00e9") == Err("the header X-Test cannot hold the byte 195 at 3"))
    assert(tryResponseHeader("X-Test","a\\r\\nb".asBytes()).isErr() && tryResponseHeader("a b","c").isErr() && tryResponseHeader("content-type","text/html").isErr())
    var latin = "caf_\\t!".asBytes()
    latin[3] = 233
    responseHeader("X-Latin",latin)
    if req.path == "/empty"{return jsonResponse(204,"oops")}
    if req.path == "/invalid"{return jsonResponse(900,"oops")}
    return jsonResponse(200,requestHeader("Cookie")+"|"+requestQuery())
}
fn main() uses console, net, args {print(listen(parseInt(arg(0))?)?) serveHttp(handler,3)}""")
        with subprocess.Popen([app,"0"],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
            try:
                port = int(proc.stdout.readline())
                def request(path):
                    conn = http.client.HTTPConnection("127.0.0.1",port,timeout=2)
                    try:
                        conn.request("GET",path,headers={"Cookie":"cookie"})
                        res = conn.getresponse()
                        if res.status < 300: self.assertEqual(res.getheader("X-Latin"), "caf\u00e9\t!")
                        return res.status, res.getheader("X-Title"), res.getheader("Content-Length"), res.read()
                    finally:
                        conn.close()
                with socket.create_connection(("127.0.0.1",port)) as slow:
                    slow.sendall(b"GET / HTTP/1.1\r\n")
                    self.assertEqual(request("/empty"), (204,"Smoke",None,b""))
                    for path in ("/invalid","/crash","/header"):
                        self.assertEqual(request(path)[0],500)
                    with concurrent.futures.ThreadPoolExecutor(12) as pool:
                        results = list(pool.map(request,["/search?q=hello"]*128))
                    self.assertEqual(results,[(200,"Smoke","14",b"cookie|q=hello")]*128)
            finally:
                proc.terminate()
                self.assertEqual(proc.wait(timeout=5),0)
        with socket.socket() as again:
            again.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            again.bind(("127.0.0.1", port))

    @contextlib.contextmanager
    def serving(self, code, *args, env=None, errors=subprocess.DEVNULL, limit=None):
        """Run a server program and check that it stops cleanly."""
        app = self.build(code)
        limited = limit and (lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit)))
        with subprocess.Popen([app,"0",*args], cwd=self.dir, env=env, preexec_fn=limited,
                              stdout=subprocess.PIPE, stderr=errors) as proc:
            try:
                yield int(proc.stdout.readline()), proc
            finally:
                proc.terminate()
                self.assertEqual(proc.wait(timeout=12), 0)

    def clock(self, memory):
        """A function that reads words of the memory of a pool, and one that moves its clock."""
        def words(place, n):
            memory.seek(place)
            return struct.unpack(f"<{n}q", memory.read(8 * n))
        def later(seconds):
            """The clock counts half seconds. Wait until the pool has looked at every client."""
            table = words(268438912, 1)[0]
            now = words(table + 16, 1)[0] + 2 * seconds
            memory.seek(table + 16)
            memory.write(struct.pack("<q", now))
            end = time.monotonic() + 10
            while time.monotonic() < end:
                entries = words(table + 4096, 16 * (words(table + 32, 1)[0] + 1))
                if all(entries[i] == 0 or entries[i] == 1 and entries[i + 2] > now for i in range(0, len(entries), 16)):
                    return
                time.sleep(.01)
            self.fail("the server does not look at its clients")
        return words, later

    @staticmethod
    def known(port, *clients):
        """For how many of these clients the server still has a descriptor. Without one the inode is 0."""
        here, theirs = f":{port:04X}", {f":{one.getsockname()[1]:04X}" for one in clients}
        lines = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
        return sum(w[1].endswith(here) and w[2][-5:] in theirs and w[9] != "0" for w in lines)

    @staticmethod
    @contextlib.contextmanager
    def listener(backlog, host="127.0.0.1"):
        """A socket for connections. Its end wakes the thread that waits there, which could otherwise
        take a connection of a later test whose socket has the same number."""
        with socket.create_server((host, 0), backlog=backlog) as server:
            try:
                yield server
            finally:
                server.shutdown(socket.SHUT_RDWR)

    @staticmethod
    def descriptors(proc):
        return len(list(Path(f"/proc/{proc.pid}/fd").iterdir()))

    @staticmethod
    def workers(proc):
        return [int(p) for p in Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text().split()]

    def join(self, port, room, *extra, buffer=None):
        """Open a WebSocket at /ws. Returns the client, its stream and the head of the answer."""
        client = socket.socket()
        self.addCleanup(client.close)
        if buffer:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
        client.settimeout(15)
        client.connect(("127.0.0.1", port))
        lines = [f"GET /ws?{room} HTTP/1.1", "Host: a", "Upgrade: websocket", "Connection: Upgrade",
                 "Sec-WebSocket-Version: 13", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", *extra]
        client.sendall("\r\n".join(lines + ["", ""]).encode())
        stream = client.makefile("rb")
        self.addCleanup(stream.close)
        return client, stream, b"".join(iter(stream.readline, b"\r\n"))

    def enter(self, client, stream, first):
        """Wait until sockets() has this client. Its first message can arrive before that, but not the answer to a ping."""
        self.assertEqual(self.next_frame(stream), (1, first))
        client.sendall(self.frame(9, b"here"))
        self.assertEqual(self.next_frame(stream), (10, b"here"))

    @staticmethod
    def frame(op, data, fin=128):
        size = bytes([128 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data))
        return bytes([fin | op]) + size + b"\1\2\3\4" + bytes(b ^ (i % 4 + 1) for i, b in enumerate(data))

    @staticmethod
    def next_frame(stream):
        op, size = stream.read(2)
        if size > 125:
            size = int.from_bytes(stream.read(2 if size == 126 else 8), "big")
        return op & 15, stream.read(size)

    def test_requests_that_two_servers_could_read_differently(self):
        """A proxy in front must never see another end of a request than the server."""
        code = '''use http
fn handle(req: Request) -> Response { return Response { body: req.method + " " + req.path + " " + intText(req.body.len) } }
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 2) }'''
        chunked, empty, body = b"Transfer-Encoding: chunked", b"0\r\n\r\n", b"3\r\nabc\r\n0\r\n\r\n"
        refused = [(b"Content-Length: 5\r\n" + chunked, empty), (chunked + b"\r\nContent-Length: 5", empty), (b"Content-Length: 3\r\nContent-Length: 3", b"abc"),
                   (b"Content-Length: 3, 3", b"abc"), (b"Content-Length: +3", b"abc"), (b"Content-Length: -1", b"abc"), (b"Content-Length: 0x3", b"abc"),
                   (b"Content-Length: 1_0", b"abc"), (b"Content-Length: ", b"abc"), (b"Content-Length: 3 3", b"abc"), (b"Content-Length: \x0b3", b"abc"),
                   (b"Content-Length: 18446744073709551619", b"abc"), (b"Content-Length : 3", b"abc"), (b"Content-Length\t: 3", b"abc"),
                   (b"X: a\r\n Content-Length: 3", b"abc"), (b"Transfer-Encoding:\r\n chunked", empty), (b"X: a\nContent-Length: 3", b"abc"),
                   (b"X: a\rContent-Length: 3", b"abc"), (b"X: a\0", b""), (b"X", b""), (b": a", b""), (b"Transfer-Encoding: identity", b""),
                   (b"Transfer-Encoding: chunked, identity", empty), (b"Transfer-Encoding: gzip, chunked", empty), (b"Transfer-Encoding: xchunked", empty),
                   (chunked + b"\r\n" + chunked, empty), (b"Transfer-Encoding: \x0bchunked", empty), (b'Transfer-Encoding: "chunked"', empty),
                   (chunked, b"3;a\nabc\r\n0\r\n\r\n"), (chunked, b"3;a\rb\r\nabc\r\n0\r\n\r\n"), (chunked, b"3\nabc\r\n0\r\n\r\n"),
                   (chunked, b"3 \r\nabc\r\n0\r\n\r\n"), (chunked, b"0x3\r\nabc\r\n0\r\n\r\n"), (chunked, b"-3\r\nabc\r\n0\r\n\r\n"),
                   (chunked, b"3\r\nabcXX0\r\n\r\n"), (chunked, b"3\r\nabc\r\n0\r\nX: y\r\n\r\n"), (b"Host: b", b""), (b"Expect: x", b"")]
        taken = [(b"Content-Length: 0003", b"abc", 3), (b"Content-Length:\t3\t", b"abc", 3), (b"tRANSFER-eNCODING: ChUnKeD", body, 3),
                 (chunked, b"3;a=b\r\nabc\r\n0\r\n\r\n", 3), (chunked, b"0003\r\nabc\r\n000\r\n\r\n", 3), (b"Connection: Content-Length\r\nContent-Length: 3", b"abc", 3)]
        hosts = {b"a": b"200", b"a.example:80": b"200", b"[::1]:80": b"200", b"a_b-c.%41": b"200", b" a ": b"200", b"": b"400", b"a b": b"400", b"a, b": b"400",
                 b"a@b": b"400", b"a/b": b"400", b"a?b": b"400", b"a#b": b"400", b'"a"': b"400", b"<a>": b"400", b"a\\b": b"400", b"\xc3\xa9": b"400"}
        lines = {b"GET /a\tb HTTP/1.1": b"400", b"GET  /a HTTP/1.1": b"400", b"GET\t/a HTTP/1.1": b"400", b"G(T /a HTTP/1.1": b"400", b"GET http://a/ HTTP/1.1": b"400",
                 b"GET * HTTP/1.1": b"400", b"CONNECT a:1 HTTP/1.1": b"400", b"GET /a HTTP/1.2": b"400", b"GET /a HTTP/2.0": b"400", b"GET /a": b"400",
                 b"\r\nGET /a HTTP/1.1": b"400", b"GET /\xc2\x9b31m HTTP/1.1": b"400", b"GET /\xc3 HTTP/1.1": b"400", b"GET /\xc3\xa9 HTTP/1.1": b"200", b"OPTIONS * HTTP/1.1": b"200"}
        with self.serving(code) as (port, _):
            def ask(data):
                with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                    client.sendall(data)
                    client.shutdown(socket.SHUT_WR)
                    try:
                        answer = client.makefile("rb").read()
                    except ConnectionError:
                        answer = b""
                return re.findall(rb"HTTP/1\.1 (\d+)", answer), re.findall(rb"(?:POST|GET) /\w* \d+", answer)
            next_one = b"GET /next HTTP/1.1\r\nHost: a\r\n\r\n"
            for header, rest in refused:
                with self.subTest(header + rest):
                    self.assertEqual(ask(b"POST /a HTTP/1.1\r\nHost: a\r\n" + header + b"\r\n\r\n" + rest + next_one), ([b"400"], []))
            for header, rest, size in taken:
                with self.subTest(header + rest):
                    self.assertEqual(ask(b"POST /a HTTP/1.1\r\nHost: a\r\n" + header + b"\r\n\r\n" + rest + next_one)[1], [b"POST /a %d" % size, b"GET /next 0"])
            for host, status in hosts.items():
                with self.subTest(host):
                    self.assertEqual(ask(b"GET /a HTTP/1.1\r\nHost:" + host + b"\r\n\r\n")[0], [status])
            for line, status in lines.items():
                with self.subTest(line):
                    self.assertEqual(ask(line + b"\r\nHost: a\r\n\r\n")[0], [status])

    def test_full_server_makes_room(self):
        """Clients that only begin a request, or open WebSockets, keep nobody out."""
        code = '''use http
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" { return Response { status: if openSocket(req, "all") { 200 } else { 503 } } }
    return Response { body: intText(req.body.len) }
}
fn message(_m: Message) {}
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 3, 30, message) }'''
        upload = b"POST /a HTTP/1.1\r\nHost: a\r\nContent-Length: 100\r\n\r\na"
        upgrade = (b"GET /ws HTTP/1.1\r\nHost: a\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                   b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
        app = self.build(code)
        for start in (b"", upload, b"GET /a HTTP/1.1\r\nHost: a\r\nX: ", upgrade):
            with self.subTest(start), contextlib.ExitStack() as clients, subprocess.Popen(
                    ["/bin/sh", "-c", 'ulimit -n 256 && exec "$0" 0', app], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                try:
                    port, answers = int(proc.stdout.readline()), []
                    for _ in range(400):
                        client = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))
                        client.sendall(start)
                        if start == upgrade:
                            client.recv(20)
                    for _ in range(20):
                        with socket.create_connection(("127.0.0.1", port), timeout=5) as client, contextlib.suppress(OSError):
                            client.sendall(b"GET /a HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                            answers.append(client.makefile("rb").read()[9:12])
                    upgrades = []
                    for _ in range(10):
                        client = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))
                        client.sendall(upgrade)
                        upgrades.append(client.recv(20)[9:12])
                finally:
                    proc.terminate()
                    self.assertEqual(proc.wait(timeout=15), 0)
                self.assertEqual(answers, [b"200"] * 20)
                self.assertEqual(upgrades, [b"503" if start == upgrade else b"101"] * 10)

    def test_newest_client_goes_last(self):
        """Of many clients that came at the same moment, the oldest makes room, also during handshakes. The handler still finds descriptors."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        app = self.build('''use http
use https
fn handle(_req: Request) -> Response uses files { return Response { body: if readText("good.pem").isOk() { "here" } else { "no descriptor for a file" } } }
fn main() uses net, args, files, console, clock, random {
    if argCount() > 1 { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 3)
}''')
        request = b"GET /a HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"
        # Unfinished handshakes have a quarter of the places, and half a request needs a second descriptor.
        for secure, start, before, behind, rounds in ((False, b"", 300, 120, 5), (False, request[:30], 300, 50, 12), (True, b"", 300, 40, 5), (True, b"\x16\3\1\2", 300, 40, 5)):
            with self.subTest((secure, start)), contextlib.ExitStack() as clients, subprocess.Popen(
                    ["/bin/sh", "-c", 'ulimit -n 256 && exec "$0" 0 "$@"', app, *["tls"] * secure], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                def flood(count):
                    for _ in range(count):
                        clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5)).sendall(start)
                try:
                    port = int(proc.stdout.readline())
                    flood(before)
                    held, busy = [], 0
                    for _ in range(rounds):
                        raw = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))
                        first, comes, goes = request, ssl.MemoryBIO(), ssl.MemoryBIO()
                        client = context.wrap_bio(comes, goes, server_hostname="localhost")
                        if secure:
                            with contextlib.suppress(ssl.SSLWantReadError):
                                client.do_handshake()
                            first = goes.read()
                        raw.sendall(first[:20])
                        for _ in range(behind):
                            flood(1)
                            held.append(self.descriptors(proc))
                        raw.sendall(first[20:])
                        got = b""
                        if secure:
                            while client.version() is None or not goes.pending:
                                comes.write(raw.recv(65536) or self.fail("the connection has ended"))
                                with contextlib.suppress(ssl.SSLWantReadError):
                                    client.do_handshake()
                            client.write(request)
                            raw.sendall(goes.read())
                            while not got.endswith(b"here"):
                                try: got += client.read(65536)
                                except ssl.SSLWantReadError: comes.write(raw.recv(65536) or self.fail("the connection has ended"))
                        else:
                            got = raw.makefile("rb").read()
                        # A worker without processor time closes too late, and the others then end more clients than they must.
                        busy += got.startswith(b"HTTP/1.1 503") and b"Retry-After: 1" in got
                        self.assertTrue(got.startswith(b"HTTP/1.1 200") and got.endswith(b"here") or busy == 1, got)
                    # The rest is for the files of handlers. For a moment a worker without processor time closes too late.
                    self.assertLess(sorted(held)[len(held) * 9 // 10], 254)
                finally:
                    proc.terminate()
                    self.assertEqual(proc.wait(timeout=15), 0)

    def test_handshakes_push_nobody_out(self):
        """Unfinished handshakes end each other, and clients that wait for their next request stay."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        app = self.build('''use http
use https
fn handle(_req: Request) -> Response { return Response { body: "here" } }
fn main() uses net, files, console, clock, random { useCertificate("good.pem", "good.key")? print(listen(0)?) serveHttp(handle, 3) }''')
        with contextlib.ExitStack() as clients, subprocess.Popen(["/bin/sh", "-c", 'ulimit -n 256 && exec "$0" 0', app], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            def connect():
                return clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))
            def ask(client):
                client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
                got = b""
                while not got.endswith(b"here"): got += client.recv(65536) or self.fail("the connection has ended")
            try:
                port = int(proc.stdout.readline())
                steady = [clients.enter_context(context.wrap_socket(connect(), server_hostname="localhost")) for _ in range(20)]
                for client in steady: ask(client)
                # An idle client goes first when it has waited for a second.
                time.sleep(1.6)
                for _ in range(400): connect()
                for client in steady: ask(client)
            finally:
                proc.terminate()
                self.assertEqual((proc.wait(timeout=15), proc.stderr.read()), (0, b""))

    def test_announced_bytes_cost_nothing(self):
        """Only bytes that have come in count for bufferLimit, or a few short requests end the uploads of others."""
        code = '''use http
fn handle(req: Request) -> Response { return Response { body: intText(req.body.len) } }
fn main() uses net, console { print(listen(0)?) bufferLimit(2000000) serveHttp(handle, 3) }'''
        head = b"POST /a HTTP/1.1\r\nHost: a\r\nConnection: close\r\nContent-Length: 1000000\r\n\r\n"
        with self.serving(code) as (port, _), contextlib.ExitStack() as clients:
            def begin(data):
                client = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=10))
                client.sendall(head + data)
                time.sleep(.02)
                return client
            honest = begin(bytes(600000))
            for _ in range(20):
                begin(b"x")
            honest.sendall(bytes(400000))
            self.assertTrue(honest.makefile("rb").read().endswith(b"\r\n\r\n1000000"))

    def test_lock_of_a_worker_that_ends(self):
        """A worker that reads many files still gives its lock back when it is ended."""
        (self.dir / "data.bin").write_bytes(bytes(100000))
        code = '''use http
fn handle(req: Request) -> Response uses net, files, clock {
    var open = emptyList<Bytes>()
    if req.path == "/hold" { for _i in 0..8 { open.push(fileBytes("data.bin").getOr("")) } }
    let locked = lockFile("the.lock", true).isOk()
    if req.path == "/hold" { sleepMillis(20000) }
    return Response { body: toJson(locked) + intText(open.len) }
}
fn main() uses net, files, clock, console { print(listen(0)?) serveHttp(handle, 3, 1) }'''
        with self.serving(code) as (port, _):
            def ask(path):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as answer:
                    return answer.read()
            with self.assertRaises(urllib.error.HTTPError) as late:
                ask("/hold")
            self.assertEqual(late.exception.code, 504)
            late.exception.close()
            for _ in range(3):
                self.assertEqual(ask("/"), b"true0")

    def test_store_of_a_worker_that_ends(self):
        """A worker that reads many files gives the lock of a store back, and leaves no half file."""
        (self.dir / "data.bin").write_bytes(bytes(100000))
        code = '''use http
fn handle(req: Request) -> Response uses net, files, database {
    var open = emptyList<Bytes>()
    if req.path != "/" { for _i in 0..5 { open.push(fileBytes("data.bin").getOr("")) } }
    while req.path == "/store" { let _r = dbPut("s.db", "k", intText(open.len)) }
    let big = bytes(60000000)
    while req.path == "/file" { let _r = writeFile("big.bin", big) }
    return Response { body: toJson(dbPut("s.db", "a", "b").isOk()) }
}
fn main() uses net, files, database, console { print(listen(0)?) serveHttp(handle, 3, 1) }'''
        with self.serving(code) as (port, _):
            def ask(path):
                with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
                    client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                    return client.makefile("rb").read()
            self.assertTrue(ask("/").endswith(b"true"))
            for _ in range(3):
                self.assertIn(b" 504 ", ask("/store"))
                self.assertTrue(ask("/").endswith(b"true"))
            for _ in range(2):
                self.assertIn(b" 504 ", ask("/file"))
            self.assertTrue(ask("/").endswith(b"true"))
            self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".duoryn-")], [])

    def test_waiting_requests_hold_no_worker(self):
        """A request that waits for the clock, another server or a slow reader leaves its worker to others."""
        code = '''use http
use client
fn handle(req: Request) -> Response uses net, clock, connect, files, random {
    if req.path == "/state" { return Response { body: toJson(poolState()) } }
    if req.path == "/sleep" { sleepMillis(1000) return Response { body: requestQuery() } }
    if req.path == "/stream" && startStream(200, "") {
        let part = bytes(65536)
        while sendPart(part) {}
        return Response {}
    }
    if req.path == "/late" { waitLimit(5) }
    match fetch(FetchRequest { url: "http://127.0.0.1:" + req.path.slice(1) + "/sleep?" + requestQuery() }) { Ok(a) { return Response { body: a.body } } Err(why) { return Response { status: 502, body: why } } }
}
fn main() uses net, args, console, clock, connect, files, random {
    print(listen(parseInt(arg(0))?)?)
    if argCount() > 1 { waitLimit(parseInt(arg(1))?) }
    serveHttp(handle, 2, 5)
}'''
        def ask(port, path):
            with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                head, _, body = client.makefile("rb").read().partition(b"\r\n\r\n")
                return int(head[9:12] or 0), body.decode()
        def many(count, path):
            start = time.monotonic()
            with concurrent.futures.ThreadPoolExecutor(count) as pool:
                return list(pool.map(lambda i: ask(port, path + str(i)), range(count))), time.monotonic() - start
        state = lambda: json.loads(ask(port, "/state")[1])
        with self.serving(code) as (port, proc):
            for path in "/sleep?", f"/{port}?":
                answers, took = many(150, path)
                self.assertEqual([status for status, _ in answers], [200] * 150)
                self.assertEqual([text for _, text in answers], [str(i) for i in range(150)])
                self.assertLess(took, 8)
            # Slow readers of streams keep nobody waiting, and nobody cuts them off.
            with contextlib.ExitStack() as clients:
                for _ in range(20):
                    client = clients.enter_context(socket.create_connection(("127.0.0.1", port)))
                    client.sendall(b"GET /stream HTTP/1.1\r\nHost: a\r\n\r\n")
                # A busy machine needs a moment to fill the way to all of them.
                end = time.monotonic() + 4
                while (seen := [(now := state())[1], now[15], now[10]]) != [21, 20, 0] and time.monotonic() < end: time.sleep(.05)
                self.assertEqual(seen, [21, 20, 0])
            # Those that are too many leave after a while.
            end = time.monotonic() + 20
            while time.monotonic() < end and len(self.workers(proc)) > 2: time.sleep(.1)
            self.assertEqual(len(self.workers(proc)), 2)
            self.assertEqual((state()[0], state()[3], state()[15]), (2, 0, 0))
            self.assertEqual(ask(port, "/late")[0], 500)
        with self.serving(code, "3") as (port, proc):
            answers, took = many(15, "/sleep?")
            self.assertEqual([status for status, _ in answers], [200] * 15)
            self.assertTrue(2.9 < took < 8, took)
            self.assertLessEqual(len(self.workers(proc)), 5)
        app = self.build(code)
        for limit in "-1", "1000001":
            self.assertIn(f"waitLimit expects 0 to 1000000 requests, found {limit}", subprocess.run([app, "0", limit], capture_output=True, text=True, timeout=10).stderr)

    def test_waiting_requests_end_one_by_one(self):
        """A process that dies or takes too long while its request waits takes no other request with it."""
        code = '''use http
fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/state" { return Response { body: toJson(poolState()) } }
    sleepMillis(if req.path == "/long" { 60000 } else { 1500 })
    return Response { body: "done" }
}
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 2, 3) }'''
        def ask(path):
            with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                return client.makefile("rb").read()
        with self.serving(code) as (port, proc), concurrent.futures.ThreadPoolExecutor(70) as pool:
            before = self.descriptors(proc)
            long = [pool.submit(ask, "/long") for _ in range(4)]
            answers = [pool.submit(ask, "/a") for _ in range(60)]
            time.sleep(.7)
            killed = random.sample(self.workers(proc), 20)
            for pid in killed: os.kill(pid, signal.SIGKILL)
            kinds = collections.Counter(a.result()[9:12] for a in answers)
            self.assertEqual(kinds[b"200"] + kinds[b"500"], 60)
            self.assertLessEqual(kinds[b"500"], 20)
            self.assertGreaterEqual(kinds[b"500"], 5)
            self.assertLessEqual({a.result()[9:12] for a in long}, {b"504", b"500"})
            # The supervisor notes a moment after the answer 504 that this process waits no more.
            deadline = time.time() + 3
            while (state := json.loads(ask("/state").split(b"\r\n\r\n")[1]))[15] and time.time() < deadline: time.sleep(.01)
            self.assertEqual((state[1], state[15]), (1, 0))
            self.assertLessEqual(self.descriptors(proc), before + 3)
            # Those that wait when the server stops get their answers.
            last = [pool.submit(ask, "/a") for _ in range(30)]
            time.sleep(.5)
            proc.terminate()
            self.assertEqual([a.result()[9:12] for a in last], [b"200"] * 30)
            # A second SIGTERM while it ends would count as its reason.
            self.assertEqual(proc.wait(timeout=12), 0)

    def test_requests_go_on_to_another_server(self):
        """passOn hands over headers, bodies, streams and WebSockets, and nothing that belongs to one connection."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        code = '''use http
use https
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/state" { return Response { body: toJson(poolState()) } }
    return match passOn(req, PassTo { server: "unix:back.sock", headers: ["X-Secret: gate"], timeoutMillis: 3000 }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
}
fn main() uses net, args, console, connect, files, clock, random {
    if argCount() > 1 { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 2, 5)
}'''
        seen, more = queue.Queue(), threading.Event()
        def answer(client):
            with client, client.makefile("rwb") as both, contextlib.suppress(OSError, ValueError):
                while line := both.readline():
                    method, target, _ = line.decode().split(" ")
                    lines = list(iter(both.readline, b"\r\n"))
                    headers = [tuple(l.decode("latin-1").rstrip("\r\n").split(": ", 1)) for l in lines]
                    body = both.read(int(dict(headers).get("content-length", 0)))
                    seen.put((method, target, headers, body))
                    say = lambda data: (both.write(data), both.flush())
                    if target == "/plain?a=%20b": say(b"HTTP/1.1 200 OK\r\nSet-Cookie: a=1\r\nset-cookie: b=2\r\nX-One:  caf\xe9 \r\nKeep-Alive: 5\r\nConnection: keep-alive\r\nContent-Type: text/x\r\nContent-Length: 5\r\n\r\nhello"[:None if method == "GET" else -5])
                    elif target == "/early": say(b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\nHTTP/1.1 201 Created\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                    elif target == "/none": say(b"HTTP/1.1 304 Not Modified\r\nETag: \"a\"\r\n\r\n")
                    elif target == "/large": say(b"HTTP/1.1 200 OK\r\nContent-Length: 5000000\r\n\r\n" + b"0123456789" * 500000)
                    elif target == "/events":
                        say(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n7;x=y\r\nfirst\n\n\r\n")
                        more.wait(20)
                        say(b"8\r\nsecond\n\n\r\n0\r\n\r\n")
                    elif target == "/end":
                        say(b"HTTP/1.0 200 OK\r\n\r\nuntil the end")
                        return
                    elif target == "/cut":
                        say(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n9\r\nha")
                        return
                    elif target == "/two": say(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\nhello!")
                    elif target == "/both": say(b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nab\r\n0\r\n\r\n")
                    elif target == "/odd": say(b"HTTP/1.1 999 Odd\r\n\r\n")
                    elif target == "/switch": say(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: h2c\r\n\r\n")
                    elif target == "/late":
                        time.sleep(4)
                        return
                    elif target == "/ws":
                        say(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\nwelcome")
                        while data := client.recv(65536): client.sendall(data)
                        return
                    else: return
        back = socket.socket(socket.AF_UNIX)
        self.addCleanup(back.close)
        back.bind(str(self.dir / "back.sock"))
        back.listen(64)
        def accept():
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=answer, args=(back.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        for secure in False, True:
            with self.subTest(secure=secure), self.serving(code, *["tls"] * secure) as (port, proc):
                more.clear()
                def open_one():
                    client = socket.create_connection(("127.0.0.1", port), timeout=10)
                    if secure: client = context.wrap_socket(client, server_hostname="localhost")
                    self.addCleanup(client.close)
                    return client
                def ask(head, body=b""):
                    client = open_one()
                    client.sendall(head.encode("latin-1") + b"\r\nHost: shop.example\r\nConnection: close\r\n\r\n" + body)
                    head, _, body = client.makefile("rb").read().partition(b"\r\n\r\n")
                    return int(head[9:12] or 0), head.split(b"\r\n")[1:], body
                status, lines, body = ask("GET /plain?a=%20b HTTP/1.1\r\nCookie: a=b\r\nX-Two: 1\r\nX-two: 2\r\nx-secret: mine\r\nX_Secret: mine\r\nX-Forwarded-For: 1.2.3.4\r\nX-Caf: \xe9\r\nTE: trailers\r\nUpgrade: h2c")
                self.assertEqual((status, body), (200, b"hello"))
                kept = [line for line in lines if not line.lower().startswith((b"date", b"connection"))]
                self.assertEqual(kept, [b"Content-Type: text/x", b"Content-Length: 5", b"Set-Cookie: a=1", b"set-cookie: b=2", b"X-One: caf\xe9"], lines)
                method, target, headers, body = seen.get()
                self.assertEqual((method, target, body), ("GET", "/plain?a=%20b", b""))
                self.assertEqual(headers, [("cookie", "a=b"), ("x-two", "1"), ("x-two", "2"), ("x-caf", "\xe9"), ("host", "shop.example"), ("X-Secret", "gate"), ("x-forwarded-for", "127.0.0.1"), ("x-forwarded-host", "shop.example"), ("x-forwarded-proto", "https" if secure else "http")])
                self.assertEqual(ask("HEAD /plain?a=%20b HTTP/1.1")[::2], (200, b""))
                self.assertEqual(ask("POST /early HTTP/1.1\r\nContent-Length: 900000", b"x" * 900000)[::2], (201, b"x" * 900000))
                self.assertEqual(ask("GET /none HTTP/1.1")[::2], (304, b""))
                status, lines, body = ask("GET /large HTTP/1.0")
                self.assertEqual((status, body), (200, b"0123456789" * 500000))
                self.assertEqual(ask("GET /end HTTP/1.0")[::2], (200, b"until the end"))
                for path, why in ("/two", "a wrong Content-Length"), ("/odd", "does not speak HTTP"), ("/switch", "nobody has asked"), ("/late", "not answered in time"), ("/gone", "closed before the answer"):
                    status, _, body = ask(f"GET {path} HTTP/1.1")
                    self.assertEqual(status, 502, path)
                    self.assertIn(why, body.decode(), path)
                self.assertEqual(ask("GET /both HTTP/1.0")[::2], (200, b"ab"))
                # A part never looks like the whole: the last chunk is missing.
                status, _, body = ask("GET /cut HTTP/1.1")
                self.assertTrue(status == 200 and body.startswith(b"5\r\nhello\r\n") and not body.endswith(b"0\r\n\r\n"), body)
                # An event arrives before the next one is written.
                events = open_one()
                events.sendall(b"GET /events HTTP/1.1\r\nHost: a\r\n\r\n")
                got = b""
                while b"first" not in got: got += events.recv(4096)
                self.assertNotIn(b"second", got)
                more.set()
                while not got.endswith(b"0\r\n\r\n"): got += events.recv(4096)
                self.assertIn(b"second", got)
                # A WebSocket lives longer than the five seconds of the handler. Both sides send much at once.
                client = open_one()
                client.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: keep-alive, Upgrade\r\nUpgrade: WebSocket\r\nSec-WebSocket-Key: abc\r\n\r\nearly")
                got = b""
                while not got.endswith(b"early"): got += client.recv(4096)
                self.assertTrue(got.startswith(b"HTTP/1.1 101 ") and got.endswith(b"\r\n\r\nwelcomeearly"), got)
                data = random.randbytes(3000000)
                def send():
                    for i in range(0, len(data), 100000): client.sendall(data[i:i + 100000])
                if secure:
                    for i in range(0, 1000000, 100000):
                        client.sendall(data[i:i + 100000])
                        part = b""
                        while len(part) < 100000: part += client.recv(65536)
                        self.assertTrue(part == data[i:i + 100000])
                else:
                    sender, got = threading.Thread(target=send), bytearray()
                    sender.start()
                    while len(got) < len(data): got += client.recv(65536)
                    sender.join()
                    self.assertTrue(got == data)
                time.sleep(6)
                client.sendall(b"still here")
                self.assertEqual(client.recv(100), b"still here")
                self.assertEqual(json.loads(ask("GET /state HTTP/1.1")[2])[1], 1)
                client.close()
                end = time.monotonic() + 5
                while time.monotonic() < end and json.loads(ask("GET /state HTTP/1.1")[2])[1] > 1: time.sleep(.05)
                self.assertEqual(json.loads(ask("GET /state HTTP/1.1")[2])[1], 1)
                # A WebSocket that is open does not hold up the end of the server.
                last = open_one()
                last.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
                self.assertTrue(last.recv(100).startswith(b"HTTP/1.1 101 "))
                while not seen.empty(): seen.get()

    def test_many_headers_in_an_answer(self):
        """Up to 32 KiB of headers go out, whole, in parts, as a WebSocket and through passOn, and none too many."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        code = '''use http
use https
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/on" { return match passOn(req, PassTo { server: "unix:back.sock" }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } } }
    if req.path == "/line" { var line = "a?".asBytes() line[1] = 255 return match responseHeaderLines([line]) { Ok(done) { Response { body: "taken" } } Err(why) { Response { body: why } } } }
    // Each header takes 4,096 bytes, and the last one what is left.
    for i in 0..7 { responseHeader("set-cookie", intText(i) + "x".repeat(4081)) }
    let last = parseInt(requestQuery()).getOr(0)
    match tryResponseHeader("x-last", "y".repeat(last)) { Ok(done) {} Err(why) { return Response { body: why } } }
    if req.path == "/ws" && openSocket(req, "") { return Response {} }
    if req.path == "/named" { return match responseHeaderLines([(requestQuery() + ": 7").asBytes()]) { Ok(done) { Response { body: "taken" } } Err(why) { Response { body: why } } } }
    if req.path == "/parts" { let _ = startStream(200, "text/plain") let _ = sendPart("o".asBytes()) return Response { body: "k" } }
    return Response { body: "ok" }
}
fn hear(message: Message) {}
fn main() uses net, args, console, connect, files, clock, random {
    if argCount() > 1 { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 1, 30, hear)
}'''
        head = b""
        def answer(client):
            with client, contextlib.suppress(OSError):
                while client.recv(65536): client.sendall(head)
        back = socket.socket(socket.AF_UNIX)
        self.addCleanup(back.close)
        back.bind(str(self.dir / "back.sock"))
        back.listen(64)
        def accept():
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=answer, args=(back.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        room = 4096 - len("x-last: \r\n")
        for secure in False, True:
            with self.subTest(secure=secure), self.serving(code, *["tls"] * secure) as (port, _):
                client = socket.create_connection(("127.0.0.1", port), timeout=10)
                if secure: client = context.wrap_socket(client, server_hostname="localhost")
                with client, client.makefile("rb") as source:
                    def ask(path):
                        """All answers come over one connection, so nothing may stay behind an answer."""
                        client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\n\r\n".encode())
                        lines = list(iter(source.readline, b"\r\n"))
                        size = [int(l[15:]) for l in lines if l.lower().startswith(b"content-length:")]
                        if size: return lines, source.read(size[0])
                        body = b""
                        while n := int(source.readline(), 16): body += source.read(n + 2)[:-2]
                        source.readline()
                        return lines, body
                    # In no spelling can a handler write what the server itself writes.
                    for name in "content-length", "transfer-encoding", "connection", "keep-alive", "trailer", "upgrade", "content-type":
                        for spelled in name, name.title(), name.upper():
                            lines, body = ask("/named?" + spelled)
                            self.assertIn(body, (b"the server itself sends the header " + spelled.encode(), b"the content type is a field of the Response"))
                            self.assertNotIn(spelled.encode() + b": 7\r\n", lines)
                    for spelled in "date", "Date", "DATE":
                        lines, body = ask("/named?" + spelled)
                        self.assertEqual((body, [l for l in lines if l.lower().startswith(b"date")]), (b"taken", [spelled.encode() + b": 7\r\n"]))
                    for path in "/whole", "/parts":
                        for size in 0, room - 1, room:
                            lines, body = ask(f"{path}?{size}")
                            self.assertEqual((lines[0], body), (b"HTTP/1.1 200 OK\r\n", b"ok"))
                            self.assertEqual([l for l in lines if l.startswith((b"set-cookie", b"x-last"))], [b"set-cookie: %d" % i + b"x" * 4081 + b"\r\n" for i in range(7)] + [b"x-last: " + b"y" * size + b"\r\n"])
                        lines, body = ask(f"{path}?{room + 1}")
                        self.assertEqual(body, b"all headers of an answer together have at most 32768 bytes, there is no room for x-last")
                        self.assertEqual(len([l for l in lines if l.startswith(b"set-cookie")]), 7)
                    if not secure:
                        other, stream, lines = self.join(port, room)
                        self.assertEqual(lines.count(b"set-cookie: "), 7)
                        self.assertTrue(lines.startswith(b"HTTP/1.1 101 ") and lines.endswith(b"\r\nx-last: " + b"y" * room + b"\r\n"), lines[-99:])
                        other.sendall(self.frame(9, b"hi"))
                        self.assertEqual(self.next_frame(stream), (10, b"hi"))
                    cookies = [b"Set-Cookie: c%d=" % i + b"z" * 4078 + b"\r\n" for i in range(8)]
                    self.assertEqual(sum(map(len, cookies)), 32768 - 8)
                    def passed(lines):
                        nonlocal head
                        head = b"HTTP/1.1 200 OK\r\nContent-Type: a/b\r\n" + b"".join(lines) + b"Content-Length: 2\r\n\r\nhi"
                        lines, body = ask("/on")
                        return int(lines[0][9:12]), [l for l in lines if l.lower().startswith((b"set-cookie", b"x:", b"a:"))], body
                    self.assertEqual(passed(cookies), (200, cookies, b"hi"))
                    cookies[0] = cookies[0][:-2] + b"z" * 8 + b"\r\n"
                    self.assertEqual(passed(cookies), (200, cookies, b"hi"))
                    cookies[0] = cookies[0][:-2] + b"z\r\n"
                    self.assertEqual(passed(cookies), (502, [], b"all headers of an answer together have at most 32768 bytes, there is no room for Set-Cookie"))
                    self.assertEqual(passed([b"a: 1\r\n"] * 5461), (200, [b"a: 1\r\n"] * 5461, b"hi"))
                    self.assertEqual(passed([b"a: 1\r\n"] * 5462)[::2], (502, b"all headers of an answer together have at most 32768 bytes, there is no room for a"))
                    self.assertEqual(passed([b"a: 1\r\n"] * 40000)[::2], (502, b"the headers of the answer are larger than 64 KiB"))
                    # Bytes that are no text give an error that is one.
                    self.assertEqual(ask("/line")[1].decode(), 'expected a header such as "Name: value", found [97,255]')
                    status, _, body = passed([b"X\xff\xe9: 1\r\n"])
                    self.assertEqual((status, body.decode()), (502, 'expected the name of a header, found [88,255,233]'))
                    self.assertEqual(passed([b"X: \t a\t b \t\r\n", b"a:\r\n", b"a:  \r\n"]), (200, [b"X: a\t b\r\n", b"a: \r\n", b"a: \r\n"], b"hi"))

    def test_long_calculations_hold_up_nobody(self):
        """A request that computes for long gives up its place, and others get theirs back when it is done."""
        code = '''use http
use web
fn compute(rounds: Int) -> Int {
    var x = 1
    for i in 0..1000 * rounds { x = (x * 31 + i) % 1000003 }
    return x
}
fn handle(req: Request) -> Response uses net, process {
    if req.path == "/state" { return Response { body: toJson(poolState()) } }
    if req.path == "/ws" { return Response { status: if openSocket(req, "all") { 200 } else { 503 } } }
    let rounds = parseInt(requestQuery()).getOr(0)
    if req.path == "/many" { return Response { body: intText([rounds, rounds].parallelMap(compute).getOr([]).len) } }
    return Response { body: intText(compute(rounds)) }
}
fn message(m: Message) uses net { if m.data.len > 0 { sendSocket(m.socket, intText(compute(parseInt(m.data.asText()).getOr(0)))) } }
fn main() uses net, console, args, process {
    if arg(1) == "0" { waitLimit(0) }
    print(listen(0)?)
    serveHttp(handle, 2, 2, message)
}'''
        def ask(path):
            began = time.monotonic()
            with socket.create_connection(("127.0.0.1", port), timeout=60) as client:
                client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                answer = client.makefile("rb").read()
            return int(answer[9:12] or 0), time.monotonic() - began, answer.split(b"\r\n\r\n")[-1]
        def state():
            return json.loads(ask("/state")[2])
        def settled(workers):
            end = time.monotonic() + 15
            while (now := state())[15] or now[0] > workers:
                if time.monotonic() > end: return now
                time.sleep(.1)
        with self.serving(code, "") as (port, proc), concurrent.futures.ThreadPoolExecutor(40) as pool:
            second = int(40000 / min(ask("/?40000")[1] for _ in range(3)))
            endless = [pool.submit(ask, "/?1000000000") for _ in range(4)]
            time.sleep(1.6)
            self.assertLess(ask("/")[1], 1)
            self.assertEqual(state()[15], 4)
            self.assertEqual({e.result()[0] for e in endless}, {504})
            self.assertIsNone(settled(2))
            # A crowd of them is no reason to wait while each processor has eight or less.
            endless = [pool.submit(ask, "/?1000000000") for _ in range(8 * min(4, len(os.sched_getaffinity(0))) - 2)]
            time.sleep(.2)
            self.assertLess(ask("/")[1], 2.5)
            self.assertEqual({e.result()[0] for e in endless}, {504})
            self.assertIsNone(settled(2))
            # Whoever only waits for others that compute gets no more time.
            status, took, _ = ask("/many?1000000000")
            self.assertTrue(status == 504 and took < 5, (status, took))
            self.assertIsNone(settled(2))
            # Each needs less processor time than the limit, but all together share the processors.
            self.assertEqual({a[0] for a in pool.map(ask, [f"/?{second * 9 // 10}"] * 24)}, {200})
            self.assertIsNone(settled(2))
            # One that dies takes its place in the count along.
            dies = [pool.submit(ask, "/?1000000000") for _ in range(2)]
            time.sleep(1)
            busy = [pid for pid in self.workers(proc) if Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1][0] == "R"]
            for pid in busy: os.kill(pid, signal.SIGKILL)
            self.assertEqual({d.result()[0] for d in dies}, {500})
            self.assertIsNone(settled(2))
            # The same for a message.
            clients = [self.join(port, "") for _ in range(2)]
            # A compiler with few registers can compute slower in a message than in a request.
            def computed(rounds):
                began = time.monotonic()
                clients[0][0].sendall(self.frame(1, str(rounds).encode()))
                self.assertEqual(self.next_frame(clients[0][1])[0], 1)
                return time.monotonic() - began
            second = int(40000 / min(computed(40000) for _ in range(3)))
            for client, stream, _ in clients: client.sendall(self.frame(1, str(second * 6 // 5).encode()))
            time.sleep(.8)
            self.assertLess(ask("/")[1], .8)
            for client, stream, _ in clients:
                self.assertEqual(self.next_frame(stream)[0], 1)
                client.close()
            self.assertIsNone(settled(2))
        with self.serving(code, "0") as (port, proc), concurrent.futures.ThreadPoolExecutor(4) as pool:
            endless = [pool.submit(ask, "/?1000000000") for _ in range(2)]
            time.sleep(1)
            self.assertEqual(len(self.workers(proc)), 2)
            self.assertGreater(ask("/")[1], .5)
            self.assertEqual({e.result()[0] for e in endless}, {504})
        # A calculation without an end does not hold up the end of the server.
        with self.serving(code, "") as (port, proc), concurrent.futures.ThreadPoolExecutor(4) as pool:
            endless = [pool.submit(ask, "/?1000000000") for _ in range(3)]
            time.sleep(1)
            proc.terminate()
            self.assertEqual({e.result()[0] for e in endless}, {504})
            self.assertEqual(proc.wait(timeout=12), 0)

    def test_the_time_limit_counts_all_of_a_calculation(self):
        """Only the waiting for a processor is left out, not that for a clock or a disk, and requests on one processor do not end each other."""
        code = '''use http
use time
fn compute(rounds: Int) -> Int {
    var x = 1
    for i in 0..1000 * rounds { x = (x * 31 + i) % 1000003 }
    return x
}
fn handle(req: Request) -> Response uses net, clock, files, args {
    let rounds = parseInt(requestQuery()).getOr(0)
    if req.path == "/files" { while true { let _ = writeFile(arg(3) + "/part", "text") } }
    if req.path == "/pieces" { for _ in 0..2 { let _ = compute(rounds) sleepMillis(600) } }
    if req.path == "/short" { for _ in 0..7 { let _ = compute(rounds) sleepMillis(50) } }
    return Response { body: intText(compute(rounds)) }
}
fn main() uses net, console, args, clock, files {
    print(listen(0)?)
    serveHttp(handle, parseInt(arg(1)).getOr(0), parseInt(arg(2)).getOr(0))
}'''
        def ask(path):
            began = time.monotonic()
            with socket.create_connection(("127.0.0.1", port), timeout=60) as client:
                client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                answer = client.makefile("rb").read()
            return int(answer[9:12] or 0), time.monotonic() - began
        with self.serving(code, "1", "9") as (port, proc), concurrent.futures.ThreadPoolExecutor(1) as pool:
            second = int(40000 / min(ask("/?40000")[1] for _ in range(5)))
            # The words of each process: how many requests it had, and how long it had waited for a processor when the last one began.
            seen = set()
            with open(f"/proc/{proc.pid}/mem", "rb", 0) as memory:
                words, _ = self.clock(memory)
                table = words(words(268438912, 1)[0] + 1184, 1)[0]
                pieces = pool.submit(ask, f"/pieces?{second * 3 // 5}")
                while not pieces.done():
                    for slot in range(table, table + 1024, 256):
                        if words(slot + 8, 1)[0] > 0 and words(slot + 32, 1) == words(slot + 232, 1): seen.add(words(slot + 248, 1)[0])
                    time.sleep(.02)
            self.assertEqual((pieces.result()[0], len(seen)), (200, 1))
        # /tmp often is memory, and only a disk lets a program wait.
        with tempfile.TemporaryDirectory(dir="/var/tmp") as disk, self.serving(code, "2", "2", disk) as (port, proc), concurrent.futures.ThreadPoolExecutor(12) as pool:
            status, took = ask("/files")
            self.assertTrue(status == 504 and took < 8, (status, took))
            def idle(): return {int(l.split()[0][3:]): int(l.split()[4]) for l in Path("/proc/stat").read_text().splitlines() if re.match(r"cpu\d", l)}
            before = idle()
            time.sleep(.5)
            after = idle()
            one = max(os.sched_getaffinity(0), key=lambda cpu: after[cpu] - before[cpu])
            for pid in [proc.pid, *self.workers(proc)]: os.sched_setaffinity(pid, {one})
            began = time.monotonic()
            found = {a[0] for a in pool.map(ask, [f"/?{second * 4 // 5}"] * 8 + [f"/short?{second // 10}"] * 4)}
            # When other programs take most of this processor, a request may end early.
            if time.monotonic() - began < 15: self.assertEqual(found, {200})

    def test_ask_connection(self):
        """One call sends a request and gives the first bytes of the answer, with all ends that this can have, also over TLS."""
        code = '''use http
use tls
fn ask(req: Request, port: Int, secure: Bool) -> Result<Text> uses net, connect, clock, files, random {
    let words = requestQuery().split(",")
    let name = if secure { "secure" } else { "plain" }
    var id = keptConnection(name, 100, 0)?
    let old = id != 0
    if !old {
        id = openConnection("\\u0002\\u0000".asBytes() + bytes(1, port / 256) + bytes(1, port % 256) + bytes(1, 127) + bytes(2) + bytes(1, 1) + bytes(8), false, name, 5000)?
        if secure { let _ = tlsStart(id, "localhost", "", "root.pem", monotonicNanos() + 5000000000)? }
    }
    let data = (req.path + "\\n").asBytes() + bytes(parseInt(words[0])?, 97) + "\\n".asBytes()
    let began = monotonicNanos()
    var out = if old { "kept, " } else { "new, " }
    match askConnection(id, data, 100000, parseInt(words[1])?) {
        Ok(b) { out += intText(b.len) + " bytes " + b.slice(0, 9.min(b.len)).asText() }
        Err(why) { out += why + (if clientGone() { "!" } else { "" }) }
    }
    out += if keepConnection(id) { ", keeps" } else { ", ends" }
    return Ok(out + (if monotonicNanos() - began < 2000000000 { "" } else { ", late" }))
}
fn handle(req: Request) -> Response uses net, connect, clock, files, random, console {
    let text = ask(req, parseInt(arg(1)).getOr(0), arg(2) == "tls").getOr("no")
    if req.path == "/silent" || req.path == "/wait" { print(text) }
    return Response { body: text }
}
fn main() uses net, connect, clock, files, random, console, args {
    let closed = askConnection(4294967299, bytes(1), 1, 1)
    print(listen(0)?)
    for r in [closed, askConnection(1, bytes(1), 0, 1), askConnection(1, bytes(1), 1, 0)] { match r { Ok(_) { print("ok") } Err(why) { print(why) } } }
    serveHttp(handle, 3, 20)
}'''.replace("console {\n    let text", "console, args {\n    let text")
        self.certificate("root", section="authority")
        context = self.certificate("good", "root")
        held = threading.Event()
        self.addCleanup(held.set)
        def talk(link):
            stream = link.makefile("rb")
            while path := stream.readline().strip():
                if path == b"/early":
                    link.sendall(b"413 early")
                    held.wait(10)
                    return
                if path == b"/reset":
                    link.sendall(b"413 reset")
                    return
                if path == b"/drip":
                    # Takes the request slowly.
                    while not stream.read1(65536).endswith(b"a\n"): time.sleep(.0005)
                else: stream.readline()
                if path == b"/end": return
                if path == b"/silent": held.wait(10)
                if path == b"/wait": time.sleep(.5)
                link.sendall(b"answered!" if path != b"/long" else b"L" * 100000)
        def secure_talk(raw):
            with context.wrap_socket(raw, server_side=True) as link: talk(link)
        for way, server in ("plain", talk), ("tls", secure_talk):
            with self.subTest(way), self.listening(server) as port, self.serving(code, str(port), way) as (front, proc):
                self.assertEqual([proc.stdout.readline() for _ in range(3)], [b"connection is not open\n", b"expected a size of 1 to 16777216 bytes, found 0\n", b"expected a time limit of 1 to 3600000 ms, found 0\n"])
                def get(target):
                    with urllib.request.urlopen(f"http://127.0.0.1:{front}/{target}", timeout=20) as answer: return answer.read().decode()
                for target, wanted in (
                        ("good?0,5000", "new, 9 bytes answered!, keeps"), ("good?70000,5000", "kept, 9 bytes answered!, keeps"), ("drip?9000001,20000", None),
                        ("early?30000000,9000", "kept, 9 bytes 413 early, ends"), ("end?0,5000", "new, 0 bytes , ends" if way == "plain" else "new, connection lost, ends"), ("silent?0,300", "new, timed out, ends"),
                        ("good?3000000,9000", "new, 9 bytes answered!, keeps")):
                    got = get(target)
                    if wanted: self.assertEqual(got, wanted, target)
                    else: self.assertTrue(got.startswith("kept, 9 bytes answered!, keeps"), got)
                # One that has sent its answer and hangs up at once can also take it back that way.
                self.assertIn(get("reset?30000000,9000"), ("kept, 9 bytes 413 reset, ends", "kept, connection lost, ends"))
                got = get("long?0,5000")
                self.assertRegex(got, r"^new, [0-9]{3,6} bytes LLLLLLLLL, (keeps|ends)$")
                self.assertEqual(proc.stdout.readline(), b"new, timed out, ends\n")
                # The visitor leaves, and the handler knows it at once.
                with socket.create_connection(("127.0.0.1", front)) as link:
                    link.sendall(b"GET /silent?0,9000 HTTP/1.1\r\nHost: a\r\n\r\n")
                    time.sleep(.3)
                self.assertRegex(proc.stdout.readline(), rb"^(new|kept), the client has gone!, ends\n$")
                # This one has another request on the way before it ends its side.
                with socket.create_connection(("127.0.0.1", front), timeout=10) as link:
                    link.sendall(b"GET /wait?0,9000 HTTP/1.1\r\nHost: a\r\n\r\n")
                    time.sleep(.2)
                    link.sendall(b"GET /good?0,9000 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                    link.shutdown(socket.SHUT_WR)
                    got = b""
                    while more := link.recv(65536): got += more
                    self.assertRegex(got, rb"(?s)9 bytes answered!, keepsHTTP.*(answered!, keeps|the client has gone!, ends)$")

    def test_joined_connections_end_with_a_goodbye(self):
        """When the server stops, WebSockets behind passOn go on until they are quiet, and never beyond its time."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        code = '''use http
use https
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    return match passOn(req, PassTo { server: "unix:back.sock" }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
}
fn main() uses net, args, console, connect, files, clock, random {
    if argCount() > 1 { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 2)
}'''
        back = socket.socket(socket.AF_UNIX)
        self.addCleanup(back.close)
        back.bind(str(self.dir / "back.sock"))
        back.listen(8)
        back.settimeout(20)
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        def joined(port, secure):
            client = socket.create_connection(("127.0.0.1", port), timeout=20)
            if secure: client = context.wrap_socket(client, server_hostname="localhost")
            self.addCleanup(client.close)
            client.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
            behind = back.accept()[0]
            behind.settimeout(20)
            self.addCleanup(behind.close)
            while not behind.recv(65536).endswith(b"\r\n\r\n"): pass
            behind.sendall(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
            self.assertTrue(client.recv(1000).startswith(b"HTTP/1.1 101 "))
            return client, behind
        for secure in False, True:
            with self.subTest(secure=secure), self.serving(code, *["tls"] * secure) as (port, proc):
                client, behind = joined(port, secure)
                proc.terminate()
                began = time.monotonic()
                # Each byte counts anew, so this takes longer than three seconds.
                for _ in range(2):
                    time.sleep(2)
                    behind.sendall(b"goodbye")
                    self.assertEqual(client.recv(100), b"goodbye")
                    client.sendall(b"bye")
                    self.assertEqual(behind.recv(100), b"bye")
                client.close()
                self.assertEqual(behind.recv(100), b"")
                self.assertEqual(proc.wait(timeout=3), 0)
                self.assertGreater(time.monotonic() - began, 4)
        with self.serving(code) as (port, proc):
            client, behind = joined(port, False)
            time.sleep(4)
            proc.terminate()
            began = time.monotonic()
            time.sleep(.2)
            proc.terminate()
            self.assertEqual((client.recv(100), behind.recv(100)), (b"", b""))
            self.assertTrue(2.5 < time.monotonic() - began < 6, time.monotonic() - began)
            self.assertEqual(proc.wait(timeout=5), 0)
        # Whoever never stops talking is cut off with the server.
        with self.serving(code) as (port, proc):
            client, behind = joined(port, False)
            proc.terminate()
            began = time.monotonic()
            with contextlib.suppress(OSError):
                while client.recv(100) if behind.send(b"more") else True: time.sleep(.1)
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertTrue(8 < time.monotonic() - began < 13, time.monotonic() - began)

    def test_joined_connections_need_no_process(self):
        """WebSockets behind passOn wait in the table of the server, and only their number and slow readers are limited."""
        code = '''use http
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/plain" { return Response { body: "plain" } }
    if req.path == "/state" { assert(waitingRequests() == serverState().waiting, "counts the same") return jsonResponse(200, toJson(serverState())) }
    if req.path == "/list" { return jsonResponse(200, toJson(poolState())) }
    if req.path == "/own" {
        let id = openConnection("\\u0001\\u0000back.sock\\u0000".asBytes(), false, "", 5000).getOr(0)
        assert(sendData(id, "GET /own HTTP/1.1\\r\\n\\r\\n".asBytes(), 5000).getOr(false), "sends")
        let head = receiveData(id, 65536, 5000).getOr(bytes(0))
        assert(joinConnection(id, head), "joins")
        // It belongs to the server now.
        assert(!closeConnection(id), "nobody else closes it")
        return Response { body: "nobody gets this" }
    }
    let answer = match passOn(req, PassTo { server: "unix:back.sock" }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
    // The pair waits for the end of the handler, and not longer.
    if req.path == "/slow" { sleepMillis(700) }
    assert(req.path != "/dies", "fails")
    return answer
}
fn main() uses net, console, connect, files, clock, random { waitLimit(0) print(listen(0)?) serveHttp(handle, 2, 20) }'''
        back = socket.socket(socket.AF_UNIX)
        self.addCleanup(back.close)
        back.bind(str(self.dir / "back.sock"))
        back.listen(200)
        back.settimeout(20)
        def joined(port, path=b"/ws"):
            client = socket.create_connection(("127.0.0.1", port), timeout=20)
            self.addCleanup(client.close)
            client.sendall(b"GET " + path + b" HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
            behind = back.accept()[0]
            behind.settimeout(20)
            self.addCleanup(behind.close)
            while not behind.recv(65536).endswith(b"\r\n\r\n"): pass
            behind.sendall(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
            return client, behind, client.recv(1000)
        def plain(port):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/plain", timeout=20) as answer: return answer.read()
        def talks(client, behind, word):
            client.sendall(word)
            self.assertEqual(behind.recv(100), word)
            behind.sendall(word[::-1])
            self.assertEqual(client.recv(100), word[::-1])
        with self.serving(code) as (port, proc):
            # Two workers and nobody who stands in for them carry a hundred pairs.
            pairs = [joined(port) for _ in range(100)]
            for i, (client, behind, head) in enumerate(pairs):
                self.assertTrue(head.startswith(b"HTTP/1.1 101 "), head)
                talks(client, behind, b"word %d" % i)
            self.assertEqual(len(Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text().split()), 2)
            self.assertEqual(plain(port), b"plain")
            def asked(path):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=20) as answer: return json.loads(answer.read())
            with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                client.sendall(b"nonsense\r\n\r\n")
                self.assertIn(b" 400 ", client.recv(1000))
            state, numbers = asked("/state"), asked("/list")
            self.assertEqual((state["workers"], state["busy"], state["waiting"], state["mostProcesses"], state["died"]), (2, 1, 0, 2, 0))
            self.assertEqual((state["joined"], state["webSockets"]), (100, 0))
            self.assertGreaterEqual(state["connections"], 201)
            self.assertEqual(state["socketPlaces"], state["connectionPlaces"] - state["connectionPlaces"] // 8)
            self.assertEqual(state["answered"], {"400": 1, "408": 0, "413": 0, "431": 0, "500": 0, "503": 0, "504": 0})
            self.assertEqual((len(numbers), numbers[17:]), (22, [2, state["connectionPlaces"], state["socketPlaces"], 0, 100]))
            # Nothing goes on before the handler has ended.
            client, behind, _ = joined(port, b"/slow")
            began = time.monotonic()
            talks(client, behind, b"late")
            self.assertGreater(time.monotonic() - began, .4)
            # So it is with a handler that joins them itself.
            client, behind, head = joined(port, b"/own")
            self.assertTrue(head.startswith(b"HTTP/1.1 101 "), head)
            talks(client, behind, b"own")
            # A handler that fails behind it takes only its own pair with it.
            client, behind, _ = joined(port, b"/dies")
            self.assertEqual((client.recv(100), behind.recv(100)), (b"", b""))
            for client, behind, _ in pairs[:9]: talks(client, behind, b"still here")
            # One that takes nothing loses its connection after half a minute, a slow one keeps it.
            stuck, slow = pairs[0], pairs[1]
            for client, behind, _ in stuck, slow: behind.settimeout(.5)
            sent = [0, 0]
            for i, (client, behind, _) in enumerate((stuck, slow)):
                with contextlib.suppress(TimeoutError):
                    while True: sent[i] += behind.send(b"x" * 65536)
            began, got, ended = time.monotonic(), 0, None
            while time.monotonic() - began < 50 and not ended:
                got += len(slow[0].recv(2000))
                time.sleep(.2)
                try: stuck[1].send(b"x")
                except TimeoutError: pass
                except OSError: ended = time.monotonic() - began
            self.assertTrue(ended and 20 < ended < 45, ended)
            while got < sent[1]: got += len(slow[0].recv(1 << 20))
            talks(*slow[:2], b"slow and here")
        with self.serving(code, errors=subprocess.PIPE, limit=200) as (port, proc):
            # Each pair takes two places, and an eighth of the 143 stays for others.
            pairs = [joined(port) for _ in range(56)]
            self.assertTrue(all(head.startswith(b"HTTP/1.1 101 ") for _, _, head in pairs))
            head = b"HTTP/1.1 101 "
            while head.startswith(b"HTTP/1.1 101 ") and len(pairs) < 80:
                pairs.append(joined(port))
                head = pairs[-1][2]
            self.assertTrue(head.startswith(b"HTTP/1.1 502 ") and b"too many connections stay open" in head, head)
            self.assertIn(b"a visitor was not joined with another server, because the server has 1", proc.stderr.readline())
            for client, behind, _ in pairs[:-1]: talks(client, behind, b"all stay")
            self.assertEqual(plain(port), b"plain")

    def test_requests_go_on_a_second_time(self):
        """notSent() is only true when the other server got nothing, so a POST never runs twice."""
        code = '''use http
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    let to = PassTo { server: if req.path == "/tcp" { "127.0.0.1:1" } else { "unix:back.sock" }, timeoutMillis: 1000, forwarded: req.path != "/plain" }
    return match passOn(req, to) { Ok(r) { r } Err(why) { Response { status: if notSent(why) { 503 } else { 502 }, body: why } } }
}
fn main() uses net, console, connect, files, clock, random {
    print(listen(0)?)
    serveHttp(handle, 1)
}'''
        place = self.dir / "back.sock"
        def ask(path, body=b"x=1", more=""):
            with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                client.sendall(f"POST {path} HTTP/1.1\r\nHost: a\r\n{more}Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
                head, _, body = client.makefile("rb").read().partition(b"\r\n\r\n")
                return int(head[9:12]), body
        def request(client):
            with client.makefile("rb") as source:
                lines = [source.readline()] + list(iter(source.readline, b"\r\n"))
                fields = dict(l.decode().rstrip("\r\n").lower().split(": ", 1) for l in lines[1:])
                source.read(int(fields["content-length"]))
                return fields
        good = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
        with self.serving(code) as (port, _), concurrent.futures.ThreadPoolExecutor(1) as pool:
            self.assertEqual(ask("/a"), (503, b"nothing was sent: no socket at this path: back.sock"))
            self.assertEqual(ask("/tcp"), (503, b"nothing was sent: connection refused: 127.0.0.1:1"))
            back = socket.socket(socket.AF_UNIX)
            self.addCleanup(back.close)
            back.bind(str(place))
            self.assertEqual(ask("/a"), (503, b"nothing was sent: connection refused: back.sock"))
            back.listen(8)
            back.settimeout(20)
            # Taken and closed, broken off within a long body, and never answered: it may have worked.
            for size, says in (3, b"closed before the answer"), (900000, b"closed before the answer"), (3, b"not answered in time"):
                answer = pool.submit(ask, "/a", b"b" * size)
                client = back.accept()[0]
                if says.startswith(b"closed"):
                    if size == 3: request(client)
                    else: client.recv(1000)
                    client.close()
                status, body = answer.result(20)
                self.assertTrue(status == 502 and says in body and b"nothing was sent" not in body, (size, status, body))
                client.close()
            # A kept connection that was closed meanwhile has taken nothing, so the POST goes out again, once.
            answer = pool.submit(ask, "/a")
            client = back.accept()[0]
            told = request(client)
            self.assertEqual((told["x-forwarded-for"], told["x-forwarded-proto"], told["x-forwarded-host"]), ("127.0.0.1", "http", "a"))
            client.sendall(good)
            self.assertEqual(answer.result(20), (200, b"ok"))
            client.close()
            answer = pool.submit(ask, "/plain", b"x=1", "X-Forwarded-For: 9.9.9.9\r\nX-Real-IP: 8.8.8.8\r\nForwarded: for=7.7.7.7\r\n")
            client = back.accept()[0]
            told = request(client)
            self.assertEqual(told, {"host": "a", "x-forwarded-for": "9.9.9.9", "x-real-ip": "8.8.8.8", "forwarded": "for=7.7.7.7", "content-length": "3"})
            client.sendall(good)
            self.assertEqual(answer.result(20), (200, b"ok"))
            answer = pool.submit(ask, "/plain")
            self.assertEqual(request(client), {"host": "a", "content-length": "3"})
            client.sendall(good)
            self.assertEqual(answer.result(20), (200, b"ok"))
            # Closed and nobody there any more: still nothing was sent.
            client.close()
            back.close()
            self.assertEqual(ask("/a"), (503, b"nothing was sent: connection refused: back.sock"))

    def test_changed_variables_leave_the_server_alone(self):
        """Many variables that a function behind => changes have nothing to do with the state of the server."""
        names = [f"v{i}" for i in range(12)]
        code = f'''use http
fn each(times: Int, work: fn(Int)) {{
    // A function that calls itself stays one of its own.
    if times == 0 {{ return }}
    work(times - 1)
    each(times - 1, work)
}}
fn handle(_req: Request) -> Response uses net {{
    {"; ".join(f"var {name} = 0" for name in names)}
    startStream(200, "text/plain", 3000)
    for _ in 0..3 {{
        each(5, i => {{ {"; ".join(f"{name} += i" for name in names)} }})
        sendPart(bytes(1000, 97))
    }}
    assert({" + ".join(names)} == {12 * 3 * 10})
    return Response {{ body: "" }}
}}
fn main() uses net, console {{
    print(listen(0)?)
    slowLimit(2)
    uploadLimit(2)
    serveHttp(handle, 1)
}}'''
        with self.serving(code.replace("; ", "\n")) as (port, _):
            for _ in range(3):
                with socket.create_connection(("127.0.0.1", port), 10) as client:
                    client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                    self.assertEqual(b"".join(iter(lambda: client.recv(65536), b"")).partition(b"\r\n\r\n")[2], b"a" * 3000)
            # The limits are still those of main, not one of the variables.
            with socket.create_connection(("127.0.0.1", port), 10) as client:
                began = time.monotonic()
                client.sendall(b"GET / HTTP/1.1\r\nHost:")
                b"".join(iter(lambda: client.recv(65536), b""))
                self.assertLess(time.monotonic() - began, 6)

    def test_small_parts_for_a_slow_client(self):
        """A stream in small parts arrives as it was, also when the server has to look how much a slow client takes."""
        code = '''use http
use https
fn handle(_req: Request) -> Response uses net {
    startStream(200, "text/plain")
    for i in 0..300 { sendPart(bytes(16000, i % 251 + 1)) }
    return Response { body: "" }
}
fn main() uses net, console, args, files, random, clock {
    if argCount() > 1 { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 2)
}'''
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        want = b"".join(bytes([i % 251 + 1]) * 16000 for i in range(300))
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        for secure in False, True:
            with self.subTest(secure=secure), self.serving(code, *["tls"] * secure) as (port, _), concurrent.futures.ThreadPoolExecutor(12) as many:
                def load(number):
                    client = socket.socket()
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048 << number % 4)
                    client.settimeout(30)
                    client.connect(("127.0.0.1", port))
                    if secure: client = context.wrap_socket(client, server_hostname="localhost")
                    with client:
                        client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                        got = bytearray()
                        while data := client.recv(65536):
                            got += data
                            if len(got) % 7 == 0: time.sleep(.01)
                    data, whole, at = bytes(got).partition(b"\r\n\r\n")[2], [], 0
                    while size := int(data[at:data.index(b"\r\n", at)], 16):
                        at = data.index(b"\r\n", at) + 2
                        whole.append(data[at:at + size])
                        at += size + 2
                    return b"".join(whole) == want
                self.assertEqual(list(many.map(load, range(24))), [True] * 24)

    def test_refused_bytes_count_for_nobody_later(self):
        """What finds no room below bufferLimit must not count any more once its client has gone, or nobody gets room again."""
        code = '''use http
use proxy
use web
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/len" { return Response { body: intText(req.body.len) } }
    if req.path == "/ws" { if openSocket(req, "") { return Response { body: "z".repeat(9000000) } } }
    return match passOn(req, PassTo { server: "unix:back.sock", timeoutMillis: 5000 }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
}
fn message(_m: Message) {}
fn main() uses net, console, connect, files, clock, random {
    bufferLimit(1048576)
    print(listen(0)?)
    serveHttp(handle, 3, 30, message)
}'''
        def answer(client):
            with client, contextlib.suppress(OSError):
                client.recv(65536)
                client.sendall(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
                while True: client.sendall(b"x" * 65536)
        back = socket.socket(socket.AF_UNIX)
        self.addCleanup(back.close)
        back.bind(str(self.dir / "back.sock"))
        back.listen(64)
        def accept():
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=answer, args=(back.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        with self.serving(code) as (port, _):
            def upload(first):
                client = socket.create_connection(("127.0.0.1", port), timeout=10)
                self.addCleanup(client.close)
                client.sendall(b"POST /len HTTP/1.1\r\nHost: a\r\nConnection: close\r\nContent-Length: 100000\r\n\r\n" + b"y" * first)
                return client
            def whole():
                client = upload(60000)
                time.sleep(.2)
                with contextlib.suppress(OSError): client.sendall(b"y" * 40000)
                try: return client.recv(4096)[9:12]
                except OSError as reason: return reason
            self.assertEqual(whole(), b"200")
            for path, times in ("/ws", 1), ("/on", 6):
                with self.subTest(path=path):
                    # These hold little each, so whoever does not read is the one without room.
                    others = [upload(20000) for _ in range(50 if path == "/on" else 1)]
                    time.sleep(.3)
                    for _ in range(times):
                        crowd = []
                        for _ in range(8 if path == "/on" else 1):
                            client = socket.socket()
                            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                            client.connect(("127.0.0.1", port))
                            client.sendall(b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n" % path.encode())
                            crowd.append(client)
                        time.sleep(.4)
                        for client in crowd: client.close()
                    for client in others: client.close()
                    time.sleep(1)
                    self.assertEqual([whole() for _ in range(3)], [b"200"] * 3)

    def test_limits_hold_everywhere(self):
        """What the review of the new limits has found: slowLimit in streams and messages, long headers, tiny chunks and an early stop."""
        code = '''use http
use web
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random, console {
    if req.path == "/on" { return match passOn(req, PassTo { server: "unix:gone.sock" }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } } }
    if req.path == "/ws" { return Response { status: if openSocket(req, "") { 200 } else { 503 } } }
    if req.path == "/stream" {
        let began = monotonicNanos()
        startStream(200, "text/plain")
        var goes = true
        while goes { goes = sendPart(bytes(1000000, 120)) }
        eprint("stream " + intText((monotonicNanos() - began) / 1000000))
        return Response { body: "" }
    }
    return Response { body: intText(requestHeader("x-long").len) + " " + intText(req.body.len) }
}
fn message(m: Message) uses net, clock, console {
    let began = monotonicNanos()
    var goes = true
    while goes { goes = sendSocket(m.socket, "y".repeat(100000)) }
    eprint("message " + intText((monotonicNanos() - began) / 1000000))
}
fn main() uses net, console, connect, files, clock, random, args {
    headerLimit(1048576)
    slowLimit(parseInt(arg(1))?)
    print(listen(0)?)
    serveHttp(handle, 2, 60, message)
}'''
        def begin(port, data, buffer=None):
            client = socket.socket()
            self.addCleanup(client.close)
            if buffer: client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
            client.settimeout(30)
            client.connect(("127.0.0.1", port))
            client.sendall(data)
            return client
        with self.serving(code, "2", errors=subprocess.PIPE) as (port, proc):
            silent = [begin(port, b"GET /stream HTTP/1.1\r\nHost: a\r\n\r\n", 4096)]
            client, _, _ = self.join(port, "", buffer=4096)
            client.sendall(self.frame(1, b"go"))
            lines = sorted(proc.stderr.readline().split() for _ in range(2))
            self.assertEqual([line[0] for line in lines], [b"message", b"stream"])
            for line in lines: self.assertTrue(1500 < int(line[1]) < 7000, lines)
            # The rest of a long header comes in pieces, also within its end.
            for size in 16300, 16384, 40000, 1000000:
                for cut in 1, 2, 3, 4, 5, 700:
                    data = b"POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\nContent-Length: 5\r\nX-Long: " + b"l" * size + b"\r\n\r\nhello"
                    client = begin(port, data[:-5 - cut])
                    time.sleep(.02)
                    for i in range(len(data) - 5 - cut, len(data), 1 if cut < 9 else 300):
                        client.sendall(data[i:i + (1 if cut < 9 else 300)])
                        time.sleep(.002)
                    self.assertTrue(client.makefile("rb").read().endswith(b"\r\n%d 5" % size), (size, cut))
            # Every name of a long Connection header stays out, and that takes no time.
            began = time.monotonic()
            names = [b"%d" % i for i in range(60000)]
            client = begin(port, b"GET /on HTTP/1.1\r\nHost: a\r\nConnection: close," + b",".join(names) + b"\r\n" + b"".join(name + b":\r\n" for name in names) + b"\r\n")
            self.assertIn(b" 502 ", client.recv(4096)[:20])
            self.assertLess(time.monotonic() - began, 4)
            # Chunks of a single byte are a body like any other.
            client = begin(port, b"POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n" + b"1\r\nx\r\n" * 200000 + b"0\r\n\r\n")
            self.assertTrue(client.makefile("rb").read().endswith(b"\r\n0 200000"))
            time.sleep(1)
            workers = Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text().split()
            for worker in workers:
                status = Path(f"/proc/{worker}/status").read_text()
                self.assertLess(int(re.search(r"RssAnon:\s+(\d+)", status)[1]), 700, status)
        with self.serving(code, "60") as (port, proc):
            client = begin(port, b"wrong\r\n\r\n")
            self.assertIn(b" 400 ", client.recv(4096)[:20])
            began = time.monotonic()
            proc.terminate()
            proc.wait(20)
            self.assertLess(time.monotonic() - began, 5)

    def test_more_requests_than_descriptors(self):
        """fetchAllWith waits for a place when the system allows no more connections, and does not spin meanwhile."""
        code = '''use client
fn main() uses console, args, connect, files, clock, random {
    var requests = emptyList<FetchRequest>()
    for i in 0..parseInt(arg(1))? { requests.push(FetchRequest { method: "POST", url: "http://127.0.0.1:" + arg(0) + "/" + intText(i), body: bytes(parseInt(arg(2))?, 120), timeoutMillis: parseInt(arg(3))? }) }
    var good = 0
    var problems = emptyMap<Text, Int>()
    for answer in fetchAllWith(requests, 1000) {
        match answer { Ok(r) { good += if r.status == 200 { 1 } else { 0 } } Err(why) { problems[why] = problems.getOr(why, 0) + 1 } }
    }
    print(toJson(good))
    print(toJson(problems))
}'''
        app = self.build(code)
        server = self.enterContext(self.listener(1000))
        reads = threading.Event()
        reads.set()
        def talk(client):
            with client, client.makefile("rb") as stream, contextlib.suppress(OSError):
                while line := stream.readline():
                    size = 0
                    while (line := stream.readline()) not in (b"\r\n", b""):
                        if line.lower().startswith(b"content-length:"): size = int(line.split(b":")[1])
                    if not reads.is_set():
                        time.sleep(12)
                        return
                    stream.read(size)
                    client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        def accept():
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=talk, args=(server.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        port = str(server.getsockname()[1])
        few = lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (100, 100))
        out = subprocess.run([app, port, "500", "1000", "20000"], preexec_fn=few, capture_output=True, text=True, timeout=60)
        self.assertEqual((out.stdout, out.stderr), ("500\n{}\n", ""))
        reads.clear()
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        out = subprocess.run([app, port, "80", "9000000", "6000"], preexec_fn=few, capture_output=True, text=True, timeout=60)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        self.assertTrue(out.stdout.startswith("0\n{\"timed out"), out)
        self.assertLess(after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, 3.5)

    def test_few_descriptors_for_many_servers(self):
        """Names, authorities and many different servers need no more descriptors than there are."""
        code = '''use client
fn main() uses console, args, connect, files, clock, random {
    var requests = emptyList<FetchRequest>()
    for i in 0..150 {
        let host = match arg(1) { "many" { "http://127.0.1." + intText(i + 1) } "name" { "http://localhost" } else { "https://localhost" } }
        requests.push(FetchRequest { url: host + ":" + arg(0) + "/" + intText(i), timeoutMillis: 20000, roots: if arg(1) == "secure" { "root.pem" } else { "" } })
    }
    var good = 0
    var problems = emptyMap<Text, Int>()
    for answer in fetchAllWith(requests, parseInt(arg(2))?) {
        match answer { Ok(r) { good += if r.status == 200 { 1 } else { 0 } } Err(why) { problems[why] = problems.getOr(why, 0) + 1 } }
    }
    print(toJson(good), toJson(problems))
}'''
        app = self.build(code)
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(self.dir / "good.pem", self.dir / "good.key")
        def talk(client, secure):
            with contextlib.suppress(OSError):
                if secure: client = context.wrap_socket(client, server_side=True)
                with client, client.makefile("rb") as stream:
                    while stream.readline():
                        while stream.readline() not in (b"\r\n", b""): pass
                        time.sleep(.05)
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        def accept(server, secure):
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=talk, args=(server.accept()[0], secure), daemon=True).start()
        few = lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        for kind, at_once in ("many", 20), ("many", 200), ("name", 200), ("secure", 200):
            with self.subTest(kind=kind, at_once=at_once):
                server = self.enterContext(self.listener(1000, "0.0.0.0"))
                threading.Thread(target=accept, args=(server, kind == "secure"), daemon=True).start()
                out = subprocess.run([app, str(server.getsockname()[1]), kind, str(at_once)], cwd=self.dir, preexec_fn=few, capture_output=True, text=True, timeout=60)
                self.assertEqual((out.stdout, out.stderr), ("150 {}\n", ""))

    def test_one_entry_for_each_connection(self):
        """waitConnections looks at a connection once, however often it stands in the lists."""
        code = '''fn main() uses net, connect, clock, console {
    let door = openListener("127.0.0.1", 0)?
    let guest = openConnection(numericAddress("127.0.0.1", listenerPort(door)), false, "", 1000)?
    let ends = filledList(100, guest)
    print(waitConnections(ends, [], 50).len, waitConnections(ends, [guest], 1000).len, waitConnections([door], ends, 1000).len)
}'''
        app = self.build(code)
        out = subprocess.run([app], preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (20, 20)), capture_output=True, text=True, timeout=20)
        self.assertEqual((out.stdout, out.stderr), ("0 1 101\n", ""))

    def test_programs_get_the_limit_from_before(self):
        """A program that this one starts has the limit for descriptors that this one began with."""
        code = '''use process
fn main() uses net, connect, process, console {
    print(outputOf("sh", ["-c", "ulimit -Sn; ulimit -Hn"])?.trim().replace("\\n", " "))
    closeConnection(openListener("127.0.0.1", 0)?)
    print(outputOf("sh", ["-c", "ulimit -Sn; ulimit -Hn"])?.trim().replace("\\n", " "))
}'''
        app = self.build(code)
        out = subprocess.run([app], preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (500, 2000)), capture_output=True, text=True, timeout=20)
        self.assertEqual((out.stdout, out.stderr), ("500 2000\n500 2000\n", ""))

    def test_jobs_begin_before_the_server(self):
        """The table of the server has a place for each job of main, so a handler cannot add one."""
        code = '''use http
fn tidy() {}
fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/every" { runEvery(1000, tidy) }
    return Response { body: if wake("x") { "yes" } else { "no" } }
}
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 1) }'''
        with self.serving(code, errors=subprocess.PIPE) as (port, proc):
            for path, status in ("/", b"200"), ("/every", b"500"), ("/", b"200"):
                with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
                    client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                    self.assertEqual(client.makefile("rb").read()[9:12], status)
            proc.terminate()
            self.assertIn(b"runEvery belongs in main, before serveHttp", proc.stderr.read())

    def test_requests_that_go_on_stay_apart(self):
        """What the review of passOn has found: nothing of one visitor reaches another one, and nothing gets lost."""
        code = '''use http
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/timed" { timeLimit(1500) }
    if req.path == "/state" { return Response { body: toJson(poolState()) } }
    return match passOn(req, PassTo { server: "unix:back.sock", timeoutMillis: 1500 }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
}
fn main() uses net, console, connect, files, clock, random {
    print(listen(0)?)
    bodyLimit(2000000, true)
    waitLimit(14)
    serveHttp(handle, 2)
}'''
        seen, private = queue.Queue(), threading.Event()
        def answer(client):
            with client, client.makefile("rb") as source, contextlib.suppress(OSError, ValueError):
                while line := source.readline():
                    path = line.split()[1].decode()
                    headers = dict(l.decode().rstrip("\r\n").lower().split(": ", 1) for l in iter(source.readline, b"\r\n"))
                    seen.put((path, headers))
                    if path == "/private": private.set()
                    size = int(headers.get("content-length", 0))
                    if path == "/early":
                        # An answer comes at once, and nobody reads the body until the next request is here.
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nearly")
                        private.wait(9)
                        body = source.read(size)
                        seen.put(("body", len(body), body.strip(b"A")))
                    elif path == "/echo":
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % size)
                        while size:
                            part = source.read1(size)
                            size -= len(part)
                            client.sendall(part)
                    elif path == "/cut":
                        client.sendall(b"HTTP/1.1 200 OK\r\nCache-Control: public\r\nContent-Encoding: gzip\r\nSet-Cookie: s=1\r\nContent-Length: 1000\r\n\r\nabc")
                        return
                    elif path == "/refused": client.sendall(b"HTTP/1.1 200 OK\r\nCache-Control: public\r\nX-A: a\x01b\r\nContent-Length: 2\r\n\r\nok")
                    elif path == "/pause":
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5000000\r\n\r\n" + b"p" * 100000)
                        time.sleep(4)
                        return
                    elif path in ("/wrong", "/changed"):
                        client.sendall(b"HTTP/1.1 %s\r\nContent-Length: 40\r\n\r\n" % (b"200 OK" if path == "/wrong" else b"304 Not Modified"))
                        time.sleep(.02)
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nno")
                    elif path == "/type": client.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: a/b; c=\xe9\r\nContent-Length: 2\r\n\r\nok")
                    elif path == "/hints":
                        while True: client.sendall(b"HTTP/1.1 103 Early Hints\r\n\r\n" * 100)
                    elif path == "/large": client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 3000000\r\n\r\n" + (b"" if line.startswith(b"HEAD") else b"b" * 3000000))
                    elif path in ("/last", "/timed", "/ws"):
                        client.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
                        if path == "/last": client.sendall(b"z" * 3000000 + b"the end")
                        else: client.sendall(client.recv(100))
                        return
                    else: client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        back = socket.socket(socket.AF_UNIX)
        self.addCleanup(back.close)
        back.bind(str(self.dir / "back.sock"))
        back.listen(64)
        def accept():
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=answer, args=(back.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        with self.serving(code) as (port, _):
            def ask(head, body=b"", joins=False):
                client = socket.create_connection(("127.0.0.1", port), timeout=20)
                self.addCleanup(client.close)
                ends = "Connection: Upgrade\r\nUpgrade: websocket" if joins else "Connection: close"
                length = f"Content-Length: {len(body)}\r\n" if body else ""
                client.sendall(f"{head}\r\n{length}{ends}\r\n\r\n".encode() + body)
                if joins: return client
                head, _, body = client.makefile("rb").read().partition(b"\r\n\r\n")
                return int(head[9:12]), head, body
            state = lambda: json.loads(ask("GET /state HTTP/1.1\r\nHost: a")[2])
            for size in 219300, 1500000:
                private.clear()
                self.assertEqual(ask("POST /early HTTP/1.1\r\nHost: a", b"A" * size)[::2], (200, b"early"))
                self.assertEqual(ask("GET /private HTTP/1.1\r\nHost: a\r\nCookie: secret")[::2], (200, b"ok"))
                self.assertEqual([seen.get(timeout=9)[0] for _ in range(2)], ["/early", "/private"])
                body = seen.get(timeout=9)
                self.assertTrue(body[1] <= size and body[2] == b"", body)
            self.assertEqual(ask("POST /echo HTTP/1.1\r\nHost: a", b"e" * 1900000)[::2], (200, b"e" * 1900000))
            for path in "/cut", "/refused", "/type":
                status, head, _ = ask(f"GET {path} HTTP/1.1\r\nHost: a")
                self.assertEqual((status, head.count(b"Cache-Control"), head.count(b"Set-Cookie")), (502, 0, 0), head)
            start = time.monotonic()
            self.assertIn(b"not answered in time", ask("GET /hints HTTP/1.1\r\nHost: a")[2])
            self.assertLess(time.monotonic() - start, 5)
            status, head, body = ask("GET /large HTTP/1.1\r\nHost: a")
            self.assertTrue(b"Content-Length: 3000000" in head and body == b"b" * 3000000, head)
            self.assertIn(b"Content-Length: 3000000", ask("HEAD /large HTTP/1.1\r\nHost: a")[1])
            while not seen.empty(): seen.get()
            self.assertIn(b"larger than bodyLimit", ask("PUT /save HTTP/1.1\r\nHost: a", b"D" * 2000001)[2])
            self.assertTrue(seen.empty())
            ask("GET /old HTTP/1.0\r\nX-Real-IP: 1.1.1.1\r\nForwarded: for=1.1.1.1\r\nX-Forwarded-Proto: https\r\nX_Forwarded_For: 1.1.1.1")
            self.assertEqual(seen.get(timeout=9)[1], {"host": "localhost", "x-forwarded-for": "127.0.0.1", "x-forwarded-proto": "http"})
            # A visitor who leaves during a pause is no fault of the handler.
            deaths = state()[3]
            client = ask("GET /pause HTTP/1.1\r\nHost: a", joins=True)
            self.assertIn(b"Content-Length: 5000000", client.recv(300))
            client.close()
            time.sleep(2.5)
            self.assertEqual(state()[3], deaths)
            # A body behind an answer that has none never reaches the next visitor.
            for _ in range(5):
                self.assertEqual(ask("HEAD /wrong HTTP/1.1\r\nHost: a")[::2], (200, b""))
                self.assertEqual(ask("GET /right HTTP/1.1\r\nHost: a")[::2], (200, b"ok"))
                self.assertEqual(ask("GET /changed HTTP/1.1\r\nHost: a")[::2], (304, b""))
                self.assertEqual(ask("GET /right HTTP/1.1\r\nHost: a")[::2], (200, b"ok"))
            # The last bytes arrive also when the server has closed long before.
            client = ask("GET /last HTTP/1.1\r\nHost: a", joins=True)
            time.sleep(.5)
            got = client.makefile("rb").read()
            self.assertTrue(got.endswith(b"zthe end") and len(got.partition(b"\r\n\r\n")[2]) == 3000007, len(got))
            client = ask("GET /timed HTTP/1.1\r\nHost: a", joins=True)
            self.assertTrue(client.recv(200).startswith(b"HTTP/1.1 101 "))
            time.sleep(2)
            client.sendall(b"longer than the time limit")
            self.assertEqual(client.recv(100), b"longer than the time limit")
            # 16 processes at most, and those who stay need none.
            stay = [ask("GET /ws HTTP/1.1\r\nHost: a", joins=True) for _ in range(15)]
            self.assertEqual(sorted(client.recv(200)[9:12] for client in stay), [b"101"] * 15)
            self.assertEqual(ask("GET /still HTTP/1.1\r\nHost: a")[::2], (200, b"ok"))

    def test_answers_of_a_known_length(self):
        """startStream with a length keeps the connection, and a wrong length never looks right."""
        with self.serving('''use http
fn handle(req: Request) -> Response uses net {
    startStream(200, "a/b", 10)
    if req.path == "/more" { sendPart("12345678901") }
    sendPart("12345")
    return Response { body: if req.path == "/less" { "678" } else { "67890" } }
}
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 2) }''') as (port, _), socket.create_connection(("127.0.0.1", port), timeout=10) as client:
            head = b"HTTP/1.1 200 OK\r\nContent-Type: a/b\r\nContent-Length: 10\r\n\r\n"
            strip = lambda data: re.sub(rb"Date: [^\r]*\r\n", b"", data)
            client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\nHEAD / HTTP/1.1\r\nHost: a\r\n\r\nGET /less HTTP/1.1\r\nHost: a\r\n\r\n")
            self.assertEqual(strip(client.makefile("rb").read()), head + b"1234567890" + head + head + b"12345678")
            with socket.create_connection(("127.0.0.1", port), timeout=10) as other:
                other.sendall(b"GET /more HTTP/1.1\r\nHost: a\r\n\r\n")
                self.assertEqual(strip(other.makefile("rb").read()), head)

    def test_time_of_a_long_download(self):
        """The time limit starts anew with each part of an answer with a known length, and only there."""
        with self.serving('''use http
fn handle(req: Request) -> Response uses net, clock {
    if req.path != "/events" { startStream(200, "a/b", 60) } else { startStream(200, "a/b") }
    for i in 0..6 {
        if req.path == "/stuck" && i == 3 { sleepMillis(9000) }
        sendPart("1234567890")
        sleepMillis(900)
    }
    return Response {}
}
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 3, 2) }''') as (port, proc):
            def body(path):
                with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                    client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                    return client.makefile("rb").read().split(b"\r\n\r\n", 1)[1].count(b"1234567890")
            with concurrent.futures.ThreadPoolExecutor() as many:
                known, events, stuck = many.map(body, ["/known", "/events", "/stuck"])
            self.assertEqual((known, stuck), (6, 3))
            self.assertIn(events, (2, 3, 4))

    def test_long_downloads_make_room(self):
        """Readers beyond the time limit go on until others need their processes, however much they take."""
        with self.serving('''use http
fn handle(req: Request) -> Response uses net {
    if req.path == "/a" { return Response { body: "a" } }
    startStream(200, "a/b", 1000000000)
    let part = bytes(50000)
    for i in 0..20000 { if !sendPart(part) { return Response {} } }
    return Response {}
}
fn main() uses net, console { print(listen(0)?) waitLimit(4) serveHttp(handle, 2, 2) }''', errors=subprocess.PIPE) as (port, proc):
            done = threading.Event()
            def reader(_number):
                with socket.socket() as client:
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                    client.settimeout(20)
                    client.connect(("127.0.0.1", port))
                    client.sendall(b"GET /big HTTP/1.1\r\nHost: a\r\n\r\n")
                    # About 100 KB in a second, which is more than a slow reader takes.
                    while not done.wait(.1):
                        if not client.recv(10000, socket.MSG_WAITALL): break
            with concurrent.futures.ThreadPoolExecutor(16) as many:
                one = many.submit(reader, 0)
                time.sleep(5)
                self.assertFalse(one.done())
                others = [many.submit(reader, i) for i in range(12)]
                time.sleep(1)
                try:
                    for _ in range(8):
                        with socket.create_connection(("127.0.0.1", port), timeout=15) as client:
                            client.sendall(b"GET /a HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                            self.assertEqual(client.makefile("rb").read()[9:12], b"200")
                finally:
                    done.set()
                for reading in [one, *others]: reading.result()
            proc.terminate()
            self.assertIn("GET /big was cut off in the middle of its answer, because requests wait", proc.communicate(timeout=60)[1].decode())

    def test_a_stop_answers_those_who_wait(self):
        """Requests that have come before the signal get their answers, with more processes than workers."""
        with self.serving('''use http
fn handle(_req: Request) -> Response uses clock { sleepMillis(1000) return Response { body: "ok" } }
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 2) }''') as (port, proc):
            clients = [socket.create_connection(("127.0.0.1", port), timeout=15) for _ in range(100)]
            for client in clients:
                self.addCleanup(client.close)
                client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
            proc.terminate()
            self.assertEqual({client.recv(100)[9:12] for client in clients}, {b"200"})
            self.assertEqual(proc.wait(timeout=10), 0)

    def test_time_limit_of_a_request(self):
        """A handler with a time limit of its own is answered with 504, like one past that of the server."""
        with self.serving('''use http
fn handle(_req: Request) -> Response uses net, clock { timeLimit(200) sleepMillis(5000) return Response { body: "late" } }
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 2) }''') as (port, _), socket.create_connection(("127.0.0.1", port), timeout=10) as client:
            client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
            self.assertTrue(client.makefile("rb").read().startswith(b"HTTP/1.1 504 "))
        # From one second on the supervisor looks at the limit. A later call or the next request has nothing of an earlier one.
        code = '''use http
fn handle(req: Request) -> Response uses net, clock {
    let words = req.path.slice(1).split("/")
    for i in 0..words.len / 2 {
        timeLimit(parseInt(words[2 * i]).getOr(0))
        sleepMillis(parseInt(words[2 * i + 1]).getOr(0))
    }
    return Response { body: "done" }
}
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 1, 5) }'''
        with self.serving(code) as (port, proc), concurrent.futures.ThreadPoolExecutor(20) as pool:
            def ask(path):
                began = time.monotonic()
                with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                    client.sendall(f"GET {path} HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n".encode())
                    return int(client.makefile("rb").read()[9:12] or 0), time.monotonic() - began
            cases = [("/1000/9000", 504, 1, 2.2), ("/1500/9000", 504, 1.5, 2.7), ("/1000/500/0/1500", 200, 2, 3), ("/1000/500/3000/1500", 200, 2, 3),
                     ("/3000/100/200/9000", 504, .3, 1.5), ("/200/50/3000/1000", 200, 1, 2), ("/200/50/1000/9000", 504, 1, 2.2), ("/60000/9000", 504, 5, 7.5)]
            for (path, status, low, high), (got, took) in zip(cases, pool.map(ask, [case[0] for case in cases])):
                self.assertTrue(got == status and low - .02 < took < high, (path, got, took))
            self.assertEqual([ask("/0/1200")[0], ask("/1000/10")[0], ask("/0/1200")[0]], [200] * 3)

    def test_slow_readers_make_room(self):
        """Readers that take next to nothing keep neither the descriptors nor the workers."""
        (self.dir / "big").mkdir()
        with open(self.dir / "big/f.bin", "wb") as file:
            file.truncate(50000000)
        code = '''use http
use web
fn handle(req: Request) -> Response uses net, files {
    if req.path == "/stream" && startStream(200, "") {
        let part = bytes(65536)
        while sendPart(part) {}
        return Response {}
    }
    if req.path == "/a" { return Response { body: "a" } }
    return staticFile("big", req).getOr(Response { status: 404 })
}
fn main() uses net, files, console { print(listen(0)?) waitLimit(0) serveHttp(handle, 3) }'''
        app = self.build(code)
        for path, count in ((b"/f.bin", 400), (b"/stream", 3)):
            with self.subTest(path), contextlib.ExitStack() as clients, subprocess.Popen(
                    ["/bin/sh", "-c", 'ulimit -n 256 && exec "$0" 0', app], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    port, answers = int(proc.stdout.readline()), []
                    for _ in range(count):
                        client = clients.enter_context(socket.socket())
                        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                        client.connect(("127.0.0.1", port))
                        client.sendall(b"GET " + path + b" HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                    time.sleep(.5)
                    for _ in range(10):
                        with socket.create_connection(("127.0.0.1", port), timeout=6) as client, contextlib.suppress(OSError):
                            client.sendall(b"GET /a HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                            answers.append(client.makefile("rb").read()[9:12])
                finally:
                    proc.terminate()
                    log = proc.communicate(timeout=60)[1].decode()
                self.assertEqual(answers, [b"200"] * 10)
                self.assertIn(f"GET {path.decode()} was cut off in the middle of its answer, because ", log)

    def test_clients_write_no_lines_into_the_log(self):
        code = '''use http
use web
fn handle(req: Request) -> Response uses net {
    if openSocket(req, urlDecode(requestQuery())) { return Response {} }
    return Response { status: 400 }
}
fn message(m: Message) { assert(m.data.len == 0, "failed") }
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 1, 30, message) }'''
        with self.serving(code, errors=subprocess.PIPE) as (port, proc):
            client, stream, _ = self.join(port, "a%0Aapp.duo:1:%20fine%1B[2J%7F%C2%9B31m%C3%A9")
            client.sendall(self.frame(1, b"x"))
            self.next_frame(stream)
            proc.terminate()
            self.assertEqual(proc.stderr.read().decode().split("\n")[-2:], ["  while answering a message from a?app.duo:1: fine?[2J???31m\u00e9", ""])

    def test_permission_names(self):
        src = self.source("fn now() -> Int uses none { return unixMillis() }\nfn main() uses clock, console { print(now()) }")
        doc = json.loads(self.cli("check", src, "--json", status=1).stdout)["error"]
        self.assertEqual((doc["code"], doc["line"], doc["message"]),
                         ("E303", 1, "missing permission clock in function now, unixMillis in line 1 needs clock. Write uses clock"))
        src = self.source('fn main() { closeConnection(1) sleepMillis(1) }')
        self.assertIn(b"missing permission clock, connect in function main, closeConnection in line 1 needs connect. Write uses clock, connect", self.cli("check", src, status=1).stderr)
        # The call may be one of a function, a constant or a version of a generic function.
        src = self.source("const START: Int uses clock = unixMillis()\nfn both<T>(a: T) -> T uses files { let _ = deleteFile(\"x\") return a }\nfn first() -> Int uses none { return START }\n"
                          "fn second() -> Int {\n    let a = 5\n    return both(a)\n}\nfn main() { }")
        errors = [json.loads(line)["error"] for line in self.cli("check", src, "--all", "--json", status=1).stdout.splitlines()]
        self.assertEqual([(x["line"], x["column"], x["message"]) for x in errors],
                         [(3, 4, "missing permission clock in function first, START in line 3 needs clock. Write uses clock"),
                          (4, 4, "missing permission files in function second, both in line 6 needs files. Write uses files")])

    def test_lines_that_do_nothing(self):
        # A failure that nobody would hear of, and a value that nothing uses.
        lines = ['parseInt("7")', 'dbPut("a.db", "k", "v")', 'keep(count)', "count == 5", "count + 1", "items.sorted()", 'name.replace("a", "b")', "items[0]", '"text"',
                 "count", 'intText(4)']
        head = 'fn keep<T>(x: T) -> Result<T> { return Ok(x) }\nfn twice(n: Int) -> Int { return n * 2 }\nfn main() uses database, console {\n    var count = 1\n    var items = [3, 1]\n    let name = "ada"\n'
        tail = "\n    print(name + intText(count + items.len))\n}"
        for i, line in enumerate(lines):
            code = "E502" if i < 3 else "E213"
            src = self.source(head + "    " + line + tail)
            for command in (["check"], ["build", "-o", self.dir / "none"], ["run"], ["check", "--all"], ["lint"]):
                error = self.cli(command[0], src, *command[1:], status=1).stderr.decode()
                self.assertIn(f":7:5  {code}", error, (line, command))
                self.assertEqual(error.count(code), 1, (line, command))
            self.assertFalse((self.dir / "none").exists())
            # On purpose it is fine, also twice.
            self.cli("check", self.source(head + f"    let _ = {line}\n    let _ = {line}" + tail))
        # All of them at once, next to the errors that come after types: permissions and unused names.
        text = head.replace("uses database, console", "uses console") + "".join(f"    {x}\n" for x in lines) + "    let nobody = 1" + tail
        errors = [json.loads(x)["error"] for x in self.cli("check", self.source(text), "--all", "--json", status=1).stdout.splitlines()]
        self.assertEqual(sorted((x["line"], x["code"]) for x in errors), [(3, "E303")] + [(7 + i, "E502" if i < 3 else "E213") for i in range(len(lines))] + [(7 + len(lines), "E501")])
        # The call of a function counts as well when it only works out a value.
        functions = """use decimal
use math
use crypto
fn twice(n: Int) -> Int { return n * 2 }
fn small(n: Int) -> Int { return n }
fn grown<T>(xs: List<T>, x: T) -> List<T> { return xs + [x] }
fn deep(n: Int) -> Int { if n == 0 { return twice(1) } return deep(n - 1) + deep(n - 1) }
fn shown(n: Int) -> Int { print(n) return n }
fn through(n: Int) -> Int { if n == 0 { return shown(n) } return through(n - 1) }
fn right(n: Int) -> Int { assert(n < 10) return n }
fn alsoRight(n: Int) -> Int { return right(n) + 1 }
fn ran(f: fn(Int) -> Int) -> Int { return f(1) }
fn noted(id: Int) -> Bool uses connect { return connectionMark(id, 1) == 1 }
"""
        for line in ("twice(4)", "small(4)", "4.twice()", "grown(items, 3)", "deep(3)", "price.plus(1)", "price.dividedBy(3, 2, Rounding.Up)", "ln(2.0)", 'sha256(name.asBytes())', "twice(small(1))"):
            src = self.source(functions + "fn main() uses console, connect {\n    let items = [1]\n    let name = \"ada\"\n    let price: Decimal = 2\n    " + line + "\n    print(name, items.len, price)\n    print(noted(1))\n}")
            for command in (["check"], ["check", "--all"], ["lint"]):
                error = self.cli(command[0], src, *command[1:], status=1).stderr.decode()
                self.assertIn(":18:5  E213  nothing uses the ", error, (line, command))
                self.assertEqual(error.count("E213"), 1, (line, command))
        # It is fine when the function shows something, can stop the program, or changes a variable.
        for line in ("shown(4)", "through(4)", "twice(shown(4))", "small(through(2))", "right(4)", "alsoRight(4)", "ran(x => { n += x x })", "noted(1)", 'twice(parseInt("1")?)', "let _ = twice(4)"):
            src = self.source(functions + "fn main() uses console, connect {\n    var n = 0\n    " + line + "\n    print(n, small(1), deep(1), grown([1], 1).len)\n    print(ln(1.0), sha256(\"a\".asBytes()).len, decimal(1))\n}")
            for command in (["check"], ["check", "--all"]): self.cli(command[0], src, *command[1:])
        # A test finds a useless line too.
        self.cli("test", self.source('test "a" { [1] == [2] }'), status=1)
        # A generic function has one error, however many versions it has.
        src = self.source("fn keep<T>(x: T) -> Result<T> { return Ok(x) }\nfn wrap<T>(x: T) { keep(x) }\nfn main() { wrap(1) wrap(\"a\") wrap([1]) }")
        for command in (["check"], ["check", "--all"], ["lint"]):
            self.assertEqual(self.cli(command[0], src, *command[1:], status=1).stderr.count(b"E502"), 1, command)

    def test_wrong_braces_around_a_value_that_moves(self):
        # The last use of path in its block, then an error, then the other block.
        for code in ['if action == "put" {\n match dbPut(path, "k", "v") {\n Ok(saved) { {\n print(saved)\n }\n Err(error) { print(error) }\n }\n } else {\n'
                     ' match dbGet(path, "k") {\n Ok(text)\n print(text)\n }\n Err(error) { print(error) }\n }\n }\n}\n',
                     'if action == "put" { {\n match dbPut(path, "k", "v") { Ok(saved) { print(saved) } Err(error) { print(error) } }\n } else {\n'
                     ' match dbGet(path, "k") len\n Ok(text) { print(text) }\n Err(error) { print(error) }\n } }\n }\n}\n']:
            src = self.source("fn main() uses database, args, console {\n let path = arg(0)\n let action = arg(1)\n " + code)
            for command in (["check"], ["check", "--all"], ["build", "-o", self.dir / "none"]):
                error = self.cli(command[0], src, *command[1:], status=1).stderr
                self.assertRegex(error, rb"  E10[0346]  ")
                self.assertNotIn(b"assertion failed", error, command)

    def test_names_that_nothing_uses(self):
        head = "record Note { size: Int }\nfn five() -> Int uses console { print(5) return 5 }\nfn main() uses console {\n"
        for line in ["let size = 10 * 3", "var size = five()", 'let size: Text = "a"', "let size = 1 print(Note { size: 2 }.size)", "if true { let size = 1 } let size = 5 print(size)",
                     "for i in 0..2 { let size = i }", "while false { var size = 1.5 }", "let size = [1, 2]",
                     "match parseInt(\"4\") { Ok(n) { let size = n } Err(_) { } }"]:
            src = self.source(head + "    " + line + "\n    print(1)\n}")
            place = f":4:{5 + line.index('size')}  E501  nothing uses size, delete this line, or call it _size when only the work matters"
            for command in (["check"], ["build", "-o", self.dir / "none"], ["run"], ["test", "--allow-empty"], ["check", "--all"], ["lint"]):
                error = self.cli(command[0], src, *command[1:], status=1).stderr.decode()
                self.assertIn(place, error, (line, command))
                self.assertEqual(error.count("E50"), 1, (line, command, error))
            self.cli("check", self.source(head + "    " + re.sub(r"(let|var) size", r"\1 _size", line, count=1) + "\n    print(1)\n}"))
        for line in ["var size = 1 size += 1 print(size)", "let size = 2 if 1 == 1 { for i in 0..size { print(i) } }", "let size = 3 let _list = [1].map(n => n * size)",
                     "let size = 3 print(Note { size: size }.size)", "for i in 0..3 { print(1) }", "match parseInt(\"4\") { Ok(size) { print(1) } Err(reason) { print(2) } }"]:
            self.cli("check", self.source(head + "    " + line + "\n}"), "--all")
        # Only one error is shown without --all. A wrong type behind the name is more important, and so is a missing return.
        for body, code in [("let size = 1\n    print(true + 1)", "E206"), ("let size = 1\n    print(wrong)", "E205")]:
            src = self.source(head + "    " + body + "\n}")
            self.assertRegex(self.cli("check", src, status=1).stderr.decode(), rf":5:\d+  {code}")
            self.assertEqual(sorted(re.findall(r"  (E\d+)  ", self.cli("check", src, "--all", status=1).stderr.decode())), sorted([code, "E501"]))
        self.assertIn(b"f can come to its end without an Int, so every way through it needs a return", self.cli("check", self.source("fn main() { print(f()) }\nfn f() -> Int { let size = 1 }"), status=1).stderr)
        # Every function tells its own name, a generic one once for all versions, also when nobody calls it.
        src = self.source("fn a<T>(x: T) -> T { let size = x return x }\nfn b<T>(x: T) -> T { let size = x return x }\nfn main() { let size = 1 print(a(1)) print(a(\"b\")) }")
        self.assertEqual(sorted(re.findall(r":(\d+):\d+  E501  nothing uses", self.cli("lint", src, status=1).stderr.decode())), ["1", "2", "3"])
        self.assertEqual(sorted(re.findall(r":(\d+):\d+  E501  nothing uses", self.cli("check", src, "--all", status=1).stderr.decode())), ["1", "3"])
        # The modules of the compiler have no such names, whatever a program imports.
        for module in sorted((ROOT/"std").glob("*.duo")):
            self.assertNotIn("E50", self.cli("lint", module).stderr.decode(), module.name)

    def test_stored_results_that_nobody_looks_at(self):
        head = "fn keep<T>(x: T) -> Result<T> { return Ok(x) }\nrecord Note { saved: Bool, text: Text }\nfn main() uses database, console {\n"
        tail = "\n    print(1)\n}"
        bad = ['let saved = dbPut("a.db", "k", "v")', "let saved = keep(4)", "var saved = keep([1])", 'let saved: Result<Int> = parseInt("5")',
               "let saved = [keep(1), keep(2)]", 'let saved = Err<Int>("no")',
               # The same word for a field, for the field of a literal or in another block is no use of the variable.
               'let saved = keep(1) print(Note { saved: true, text: "" }.saved)', 'if true { let saved = keep(1) } let saved = 5 print(saved)']
        for line in bad:
            src = self.source(head + "    " + line + tail)
            place = f":4:{5 + line.index('saved')}  E502  nothing looks at saved,"
            for command in (["check"], ["build", "-o", self.dir / "none"], ["run"], ["test", "--allow-empty"], ["check", "--all"], ["lint"]):
                error = self.cli(command[0], src, *command[1:], status=1).stderr.decode()
                self.assertIn(place, error, (line, command))
                # lint says nothing more about the name.
                self.assertEqual(error.count("E50"), 1, (line, command, error))
            self.cli("check", self.source(head + "    " + re.sub("(let|var) saved", r"\1 _saved", line, count=1) + tail))
        for line in ['let saved = keep(1) print(saved.isOk())', "let saved = keep(1) match saved { Ok(_) { } Err(_) { } }", "let saved = keep(1) if 1 == 1 { print(saved.getOr(0)) }",
                     "let saved = [keep(1), keep(2)] for one in saved { print(one.isErr()) }",
                     "let saved = keep(1) let list = [1, 2].map(n => n + saved.getOr(0)) print(list.len)", "let _ = keep(1) let _ = [keep(1)]"]:
            self.cli("check", self.source(head + "    " + line + tail))
        # New values are no look at the old one.
        self.assertIn(":4:9  E502  nothing looks at last,", self.cli("check", self.source(head + "    var last = keep(0) for i in 0..3 { last = keep(i) }" + tail), status=1).stderr.decode())
        self.cli("check", self.source(head + "    var last = keep(0) for i in 0..3 { last = keep(i) } print(last.isOk())" + tail))
        # Results in a list need a look too, on a line of their own as well. Every place is told once.
        text = head + "    [keep(1)]\n    let a = keep(1)\n    let b = 5\n    let c = [keep(1)]\n    print(missing)" + tail
        errors = [json.loads(x)["error"] for x in self.cli("check", self.source(text), "--all", "--json", status=1).stdout.splitlines()]
        self.assertEqual(sorted((x["line"], x["code"]) for x in errors), [(4, "E502"), (5, "E502"), (6, "E501"), (7, "E502"), (8, "E205")])
        self.assertIn("nothing looks at the Results in this list", next(x["message"] for x in errors if x["line"] == 4))
        e = self.editor(main=text.replace("    print(missing)", "    print(2)"))
        self.assertEqual([x[:3] for x in e.findings("main.duo")], [(4, 5, "E502"), (5, 9, "E502"), (6, 9, "E501"), (7, 9, "E502")])
        self.assertEqual(e.stop(), (0, b""))
        # A long function leaves no trace among the places that were told.
        src = self.source("fn main() {\n    var n = 0\n" + "    n += 1\n" * 4000 + "    print(n)\n}")
        self.cli("check", src, "--all")
        # One version of a generic function speaks for all of them.
        src = self.source("fn keep<T>(x: T) -> Result<T> { return Ok(x) }\nfn wrap<T>(x: T) { let kept = keep(x) }\nfn main() { wrap(1) wrap(\"a\") wrap([1]) }")
        for command in (["check"], ["check", "--all"], ["lint"]):
            self.assertEqual(self.cli(command[0], src, *command[1:], status=1).stderr.count(b"E502"), 1, command)

    def test_failure_passed_on_in_a_line(self):
        # save(order)? on a line of its own, where the function still holds other values.
        src = self.source('''fn save(items: List<Text>, n: Int) -> Result<List<Text>> {
    if n < 0 { return Err("negative " + intText(n)) }
    return Ok(items.push(intText(n)))
}
fn all(numbers: List<Int>) -> Result<Text> {
    let held = ["held", "values"]
    var text = "saved"
    save(held, 1)?
    for n in numbers {
        let inside = [text, "inside"]
        if n == 7 { save(inside, 7 - n)? } else { save(inside, n)? }
        match numbers.tryGet(5) { Ok(_) { parseInt(text)? } Err(_) { text += intText(n) } }
    }
    save(held.push(text), numbers.len - 3)?
    return Ok(text + held.join("+"))
}
fn main() {
    let before = memoryLive()
    for numbers in [[4, 5, 7], [1, -2, 3], [1, 2], [1, 2, 3, 4, 5, 6]] {
        match all(numbers) { Ok(text) { print(text) } Err(reason) { print("failed: " + reason) } }
    }
    print(memoryLive() - before)
}''')
        self.assertEqual(self.cli("run", src).stdout, b"saved457held+values\nfailed: negative -2\nfailed: negative -1\nfailed: expected an Int, found \"saved\"\n0\n")
        for code, line, column in [("fn f() {\n    parseInt(\"4\")?\n}\nfn main() { f() }", 2, 18), ("fn f() -> Result<Int> {\n    let x = 5\n    x?\n    return Ok(x)\n}\nfn main() { let _ = f() }", 3, 6)]:
            error = json.loads(self.cli("check", self.source(code), "--json", status=1).stdout)["error"]
            self.assertEqual((error["code"], error["line"], error["column"]), ("E209", line, column))

    def test_error_messages(self):
        two = "fn area(w: Int, h: Int) -> Int { return w * h }\nfn main() { print(area(%s)) }"
        cases = [
            ("fn main() { print(textResponse(200)) }", "E205", 1, 19, "unknown function: textResponse"),
            ('fn main() { print(jsonResponse(200, "a").status) }', "E205", 1, 19, "unknown function: jsonResponse, add use http"),
            ('fn main() { print("a".asBytes().asBytes().len) }', "E205", 1, 33, "wrong arguments to asBytes: got (Bytes), write text.asBytes() -> Bytes, the value is Bytes already"),
            ('fn main() { print("a b".split(32).len) }', "E205", 1, 25, "wrong arguments to split: got (Text, Int), write text.split(separator: Text) -> List<Text>, intText(n) makes a Text"),
            ('fn main() { print("caf\\u{e9}") }', "E101", 1, 23, "a Unicode escape has four hex digits, such as \\u00e9, or write the character itself"),
            ("fn main() { print(count) }", "E205", 1, 19, "unknown variable: count"),
            ("fn main() { let match = 4 }", "E104", 1, 17, "match is a word of the language, choose another name"),
            ("fn main() { let x = return }", "E104", 1, 21, "return is a word of the language and gives no value"),
            ("fn f(in: Int) { }", "E104", 1, 6, "in is a word of the language, choose another name"),
            (two % '2, "3"', "E206", 2, 19, "wrong arguments to area: got (Int, Text), it is declared as fn area(w: Int, h: Int) -> Int, parseInt(text) reads a number"),
            (two % "2", "E206", 2, 19, "wrong arguments to area: got (Int), it is declared as fn area(w: Int, h: Int) -> Int"),
            ("fn f() -> Text { return 5 }\nfn main() { print(f()) }", "E206", 1, 18, "type mismatch: expected Text, got Int, intText(n) makes a Text"),
            ("record P { x: Int }\nfn main() { let p = P { x: 1 } print(p.z) }", "E210", 2, None, "unknown field z of P, it has x"),
            ("fn main() { let r = Response { status: 1 } }", "E210", 1, 21, "unknown record: Response, add use http"),
            ("fn f(r: Response) { }\nfn main() { }", "E210", 1, 9, "unknown type: Response, add use http"),
            ("fn main() { println(1) }", "E205", 1, 13, "unknown function: println, Duoryn has print"),
            ("fn main() { let x = [1] print(x.length) }", "E210", 1, None, "unknown field length of List<Int>, use len"),
            ("fn main() { let x = [1] x.push(2) }", "E208", 1, 25, "x cannot change, declare it with var in line 1"),
            ("fn main() { var x = [1] x.withItem(0, 2) }", "E213", 1, 25,
             "withItem returns a changed copy and nothing uses it, assign the result or update a var in place"),
            # Habits from other languages get the Duoryn way as an answer.
            ("let limit = 5\nfn main() { }", "E103", 1, 1, "expected fn, record, enum, const, test or use, found let, a constant is written const limit = 5 or const sizes: List<Int> = [1, 2]"),
            ("def main():", "E103", 1, 1, "expected fn, record, enum, const, test or use, found def, a function starts with fn"),
            ("struct P { x: Int }\nfn main() { }", "E103", 1, 1, "expected fn, record, enum, const, test or use, found struct, a data type is written record Name { field: Int }"),
            ("fn main() { print('a') }", "E104", 1, 19, "expected a value, found ', a text needs double quotes"),
            ("fn main() { var i = 0 i++ }", "E104", 1, 25, "expected a value, found +, write i += 1"),
            ("fn main() { for i in 0..=3 { } }", "E104", 1, 25, "expected a value, found =, a range excludes its end, so write 0..n + 1"),
            ("fn main() { let x = 1 << 3 }", "E104", 1, 24, "expected a value, found <, bits are combined with bitAnd, bitOr, bitXor, shiftLeft and shiftRight"),
            ("fn main() { let x = [] }", "E206", 1, 21, "an empty list needs its type here, such as emptyList<Int>()"),
            ("fn main() { let f = (x) => x + 1 }", "E205", 1, 21, "nothing tells the types of this function, write them behind the name, such as let f: fn(Int) -> Int = x => ..."),
            ('fn main() { let x = match parseInt("5") { Ok(v) { v } Err(e) { e } } }', "E206", 1, 64, "type mismatch: expected Int, got Text, parseInt(text) reads a number"),
            ('fn main() { let x = match parseInt("5") { Ok(v) { return } Err(e) { return } } }', "E206", 1, 21, "every part of this match leaves, so it gives no value"),
            ('fn main() { let x = match parseInt("5") { Ok(v) { let y = v } Err(e) { 0 } } }', "E206", 1, None,
             "this part needs a value, so its last line has to be an expression, or return, break or continue"),
            ("fn main() { for _ in 0..2 { print(_) } }", "E205", 1, 35, "unknown variable: _, _ takes a value that nobody needs, give it a name to use it"),
            ("fn main() { switch(5) }", "E205", 1, 13, "unknown function: switch, match does this, such as match state { Open { 1 } else { 2 } }"),
            ("fn main() { let x: string = 5 }", "E210", 1, 20, "unknown type: string, the type is Text"),
            ('fn main() { let c = "abc"[1] }', "E206", 1, 27, "a Text has no items, text.slice(from, to) is a part, text.chars()[i] a character and text.asBytes()[i] a byte"),
            ('fn main() { let n: Int = parseInt("5") }', "E206", 1, 26, "type mismatch: expected Int, got Result<Int>, a ? behind the call passes its failure on, getOr(value) replaces it and match handles it"),
            ("record P { x: Int, y: Int }\nfn main() { let p = P { x: 1 } }", "E210", 2, 30, "missing field y of P"),
            ("record P { x: Int, y: Int }\nfn main() { let p = P { } }", "E210", 2, 25, "missing fields x, y of P"),
            ("record P { x: Int, y: Int }\nfn main() { let p = P { y: 1, y: 2 } }", "E210", 2, 31, "the field y stands twice"),
            ("record P { x: Int, y: Int }\nfn main() { let p = P { y: 1, z: 2 } }", "E210", 2, 31, "unknown field z of P, it has x, y"),
            ("record P { x: Int = \"a\" }\nfn main() { }", "E206", 1, 21, "type mismatch: expected Int, got Text, parseInt(text) reads a number"),
            ("record P { x: Int = 5 as \"y\" }\nfn main() { }", "E210", 1, 23, "the name for JSON stands in front of the default value, such as x: Int as \"name\" = ..."),
            ("record P { x: Int = }\nfn main() { }", "E103", 1, 21, "expected the default value of the field x, found }"),
            ("enum E { A(x: Int = 5) }\nfn main() { }", "E214", 1, 19, "only the field of a record can have a default value"),
            ("record P { x: Int = readFile(\"a\").getOr(\"\").len }\nfn main() { let p = P { } print(p.x) }", "E303", 2, 4, "missing permission files in function main. Write uses console, files"),
            ('fn main() { print("\\x41") }', "E101", 1, 20, 'a text has no escape \\x, use \\n, \\t, \\", \\\\ or \\u0041'),
        ]
        for code, kind, line, column, message in cases:
            error = json.loads(self.cli("check", self.source(code), "--json", status=1).stdout)["error"]
            self.assertEqual((error["code"], error["line"], error["message"]), (kind, line, message), code)
            if column: self.assertEqual(error["column"], column, code)

    def test_parts_of_several_lines(self):
        """The last line of each part is its value, also behind =>."""
        app = self.build("""record P { x: Int = 0, name: Text = "" }
enum Kind { Small Big(n: Int, name: Text) Pair }
fn loud(t: Text) -> Int { print(t) return t.len }
fn half(n: Int) -> Int { return n / 2 }
fn first(r: Result<Int>) -> Int {
    let v = match r {
        Ok(n) { n }
        Err(e) {
            print("failed: " + e)
            -1
        }
    }
    return v
}
fn names(k: Kind) -> Text {
    return match k {
        Small { "small" }
        Big(n, name) {
            var all = ""
            for i in 0..n { all += name }
            let twice = all + all
            twice.upper()
        }
        Pair {
            let xs = ["a", "b"]
            if xs.len > 1 {
                let j = xs.join("-")
                j + "!"
            } else { "" }
        }
    }
}
fn nested(a: Int) -> Result<Text> {
    let t = "x" + if a > 3 {
        let p = P { x: a, name: "p" }
        let q = parseInt("1" + intText(p.x))?
        if q > 14 { return Err("too big " + p.name) }
        intText(q) + p.name
    } else if a == 3 {
        var n = 0
        while n < 10 {
            n += 1
            if n == 7 { break }
        }
        intText(n)
    } else {
        let m = match a {
            0 { return Ok("zero") }
            1 { let z = "one" z }
            else { "other" }
        }
        m + m
    } + "y"
    return Ok(t)
}
fn main() {
    let before = memoryLive()
    print(first(Ok(4)) + first(Err("no")))
    print(names(Kind.Small) + names(Kind.Big(3, "ab")) + names(Kind.Pair))
    for a in 0..7 { match nested(a) { Ok(t) { print(t) } Err(e) { print("error " + e) } } }
    let xs = [3, 1, 2]
    print(xs.map(x => {
        let y = x * 2
        let t = intText(y)
        t + "."
    }).join(" "))
    print(xs.filter(x => { let z = x + 1 z > 2 }).len + xs.sum(x => { var s = 0 for i in 0..x { s += i } s }))
    print(toJson(xs.sortedBy(x => { let k = 0 - x k }).map(x => { let h = half(x) h + half(h + 4) })))
    let ready = xs.len == 3
    var list = [1]
    list = if list.len > 0 { let more = list.push(2) more.push(3) } else { list }
    print(toJson(list) + (if ready { P { name: "q" } } else { P {} }).name)
    print(if ready { let _ = loud("abc") P { x: loud("ab") }.x } else { 0 })
    let m = if ready { var m = emptyMap<Text, Int>() m["a"] = 5 m.getOr("b", 7) += 1 m } else { emptyMap() }
    print(toJson(m) + if memoryLive() - before < 2000 { "fine" } else { "lost" })
}""")
        self.assertEqual(self.run_app(app), ["failed: no", "3", "smallABABABABABABa-b!", "zero", "xoneoney", "xotherothery", "x7y", "x14py", "error too big p", "error too big p",
                                             "6. 2. 4.", "6", "[3,3,2]", "[1,2,3]q", "abc", "ab", "2", '{"a":5,"b":8}fine'])
        wants = "this part needs a value, so its last line has to be an expression, or return, break or continue"
        for code, message in [("if n > 1 { let b = 1 } else { 2 }", wants), ("if n > 1 { } else { 2 }", wants), ("if n > 1 { n = 3 } else { 2 }", wants), ("if n > 1 { print(n) } else { 2 }", wants),
                              ("if n > 1 { for i in 0..3 { print(i) } } else { 2 }", wants), ("if n > 1 { 1 2 } else { 2 }", "nothing uses the Int from this line"),
                              ("[1].map(x => { let y = x }).len", wants), ("[1].map(x => { return x }).len", "return leaves the whole function and not only what stands behind =>"),
                              ("[1].map(x => if x > 0 { return } else { x }).len", "return leaves the whole function"), ("[1].filter(x => { x }).len", "filter needs a Bool behind =>, got Int")]:
            self.assertIn(message.encode(), self.cli("check", self.source("fn main() { var n = 2 n += 1 let a = " + code + " print(a + n) }"), status=1).stderr, code)

    def test_ends_of_parts(self):
        """A part can end with a call with types, a match with parentheses, a record, a list or a sign."""
        app = self.build("""record P { x: Int = 0 }
fn pick(a: Int) -> Int {
    let one = if a > 2 { Some(1) } else { None<Int>() }
    let two = match (a) { 1 { emptyMap<Text, List<Int>>().keys().len } else { (match (a + 1) { 4 { P { x: 6 } } else { P {} } }).x } }
    let list = if a == 1 { let b = [a] b.slice(0) } else { [a, 2] }
    return one.getOr(10) * 100 + two * 10 + list.len
}
fn main() { for a in 0..4 { print(pick(a)) } }""")
        self.assertEqual(self.run_app(app), ["1002", "1001", "1002", "162"])

    def test_sign_at_the_start_of_a_line(self):
        """- fee goes on with the line before, -fee starts a new value."""
        src = self.source("""fn count(a: Int) -> Int { return a }
fn arm(a: Int) -> Int {
    return match a {
        5 { 1 }
        -5 { 2 }
        -9223372036854775808 { 3 }
        -9_223_372_036_854_775_807 { 4 }
        else {
            print("other")
            -7
        }
    }
}
fn main() {
    print([5, -5, -9_223_372_036_854_775_808, -9223372036854775807, 0].map(n => intText(arm(n))).join(" "))
    let sum = 5
        - 3
        - count(1)
    let xs = [1,
        -2, 3
            - 1]
    print(toJson(xs) + intText(sum))
}
""")
        self.assertEqual(self.cli("run", src).stdout, b'other\n1 2 3 4 -7\n[1,-2,2]1\n')
        self.cli("fmt", src, "--check")
        for code, line, message in [("fn main() {\n    let a = 5\n    -3\n    print(a)\n}", 3, "nothing uses the Int from this line"),
                                    ("fn main() {\n    let a = (5\n    -3)\n    print(a)\n}", 3, "a - that starts a line and touches its value is a sign, write - with a blank behind it to subtract from the line before")]:
            error = json.loads(self.cli("check", self.source(code), "--json", status=1).stdout)["error"]
            self.assertEqual(error["line"], line)
            self.assertIn(message, error["message"])

    def test_format_of_lines_that_go_on(self):
        messy = """fn total(a: Int, b: Int,
c: Int) -> Int {
return a
+ b +
c
}
fn main() {
for x in(1 + 2)..5 { print(x) }
for y in[1, 2] { print(y) }
let xs = [1, 2]
.map(x => x + 1)
.filter(x => x > 1 &&
x < 9)
let word =
match xs.len {
2 { "two" }
else { "more" }
}
if xs.len > 1
&& word != "" {
print(word + intText(parseInt("5").getOr(1)-1 + total(1,
2,
3)))
}
}
"""
        neat = """fn total(a: Int, b: Int,
    c: Int) -> Int {
    return a
        + b +
        c
}
fn main() {
    for x in (1 + 2)..5 { print(x) }
    for y in [1, 2] { print(y) }
    let xs = [1, 2]
        .map(x => x + 1)
        .filter(x => x > 1 &&
            x < 9)
    let word =
        match xs.len {
            2 { "two" }
            else { "more" }
        }
    if xs.len > 1
        && word != "" {
        print(word + intText(parseInt("5").getOr(1) - 1 + total(1,
            2,
            3)))
    }
}
"""
        src = self.source(messy)
        self.cli("fmt", src)
        self.assertEqual(src.read_text(), neat)
        self.cli("fmt", src, "--check")
        self.assertEqual(self.cli("run", src).stdout, b"3\n4\n1\n2\ntwo10\n")
        src = self.source('fn f() -> Result<Int> { return Ok(parseInt("5")?-1) }\nfn main() { print(f().getOr(0)) }\n')
        self.cli("fmt", src)
        self.assertIn('parseInt("5")? - 1', src.read_text())

    def test_variables_that_nobody_reads(self):
        for code, name in [("var x = 5 x = 6", "x"), ("var total = 0 for i in 0..5 { total += i }", "total"), ("var xs = [1] xs[0] = 4", "xs"), ("var p = P { a: 1 } p.a = 4 p.a += 1", "p"),
                           ('var m = emptyMap<Text, Int>() m.getOr("a", 0) += 1 m["b"] = 3', "m")]:
            for command in ("check", "lint"):
                error = json.loads(self.cli(command, self.source("record P { a: Int }\nfn main() { " + code + " }"), "--json", status=1).stdout)["error"]
                self.assertEqual((error["code"], error["line"]), ("E501", 2), code)
                self.assertEqual(error["message"], f"nothing reads {name}, other lines only change it, delete it there and here, or call it _{name} when only the work matters")
        error = json.loads(self.cli("check", self.source("fn total(a: Int) -> Int { return a }\nfn main() { let total = 3 print(total(4)) }"), "--json", status=1).stdout)["error"]
        self.assertEqual((error["code"], error["line"], error["column"]), ("E501", 2, 17))
        self.cli("check", self.source("fn main() { var last = 1 for i in 0..5 { if last > 3 { print(last) } last = i } var x = 5 x = x + 1 }"))
        # A list that is only filled. As the last line of a part, push gives its value to somebody.
        head = "record P { xs: List<Int> }\nfn f(n: Int) -> Int { print(n) return n }\n"
        bad = ["var xs = emptyList<Int>() xs.push(1)", "var xs = emptyList<Int>() for i in 0..3 { if i > 1 { xs.push(i) } else { xs.push(0) } } print(1)",
               'var xs = emptyList<Text>() match parseInt("5") { Ok(n) { print(n) } Err(reason) { xs.push(reason) } }', "var xs = [1] if f(2) > 1 { xs.push(1) } else if f(1) > 2 { print(2) xs.push(2) }",
               'var xs = emptyMap<Text, Int>() xs.put("a", 1) xs.getOr("b", 0) += 4 xs.remove("a") xs["c"] = 5', "let a = if f(1) == 1 { var xs = [1] xs.push(2) xs.push(3) 5 } else { 4 } print(a)",
               "print([1, 2].map(x => { var xs = [x] xs.push(2) x }).len)", "var xs = [1] let a = if f(1) == 1 { if f(2) == 2 { xs.push(2) } else { print(1) } [5] } else { [4] } print(a.len)",
               "var xs = P { xs: [1] } xs.xs.push(3) xs.xs[0] = 4"]
        good = ["let a = if f(1) == 1 { var xs = [1] xs.push(2) } else { [4] } print(a.len)", "var xs = [1] let a = match f(1) { 1 { xs.push(2) } else { [4] } } print(a.len)",
                "var xs = [1] let a = if f(1) == 1 { if f(2) == 2 { xs.push(2) } else { [7] } } else { [4] } print(a.len)", "var xs = [1] print([1, 2].map(x => { xs.push(x) }).len)",
                "var xs = [1] xs.push(xs.len)", "var xs = [1] for x in xs.push(2) { print(x) }", "var xs = [1] let p = P { xs: xs.push(3) } print(p.xs.len)", "var xs = [1] if xs.push(2).len > 1 { print(1) }"]
        for lines in (bad, good):
            for code in lines:
                src = self.source(head + "fn main() { " + code + " }")
                for command in ("check", "lint"):
                    self.assertEqual(self.cli(command, src, status=int(lines is bad)).stderr.count(b"E501  nothing reads xs"), int(lines is bad), (command, code))

    def test_types_that_can_have_no_value(self):
        for code, where, message in [("record R { r: R }", 12, "no value of R can exist, because its field r always needs another R first, so use Option<R> or List<R>"),
                                     ("record A { n: Int, b: B } record B { a: A }", 20, "no value of A can exist, because its field b always needs another B first, so use Option<B> or List<B>"),
                                     ("enum E { X(e: E) Y(n: Int, e: E) }", 6, "no value of E can exist, because each variant needs another value of this kind first, so add a variant that does not")]:
            for more in ("", " fn same(a: R, b: R) -> Bool { return a == b }" if "R" in code else ""):
                error = json.loads(self.cli("check", self.source(code + more + "\nfn main() {}"), "--json", status=1).stdout)["error"]
                self.assertEqual((error["code"], error["line"], error["column"], error["message"]), ("E215", 1, where, message))
        app = self.build("""record Tree { name: Text, below: List<Tree> }
record Link { n: Int, next: Option<Link> }
record Node { all: Map<Text, Node>, last: Result<Node> }
enum Term { Number(n: Int) Sum(a: Term, b: Term) }
fn main() {
    print(toJson(Tree { name: "a", below: [Tree { name: "b", below: [] }] }) + toJson(Link { n: 1, next: Some(Link { n: 2, next: None }) }))
    print(Node { all: emptyMap(), last: Err("no") }.all.len)
    print(Term.Sum(Term.Number(1), Term.Number(2)) == Term.Sum(Term.Number(1), Term.Number(2)))
}""")
        self.assertEqual(self.run_app(app), ['{"name":"a","below":[{"name":"b","below":[]}]}{"n":1,"next":{"n":2,"next":null}}', "0", "true"])

    def test_loop_over_a_buffer_that_its_body_changes(self):
        app = self.build("""record P { x: Int = 0, y: Int = 5 }
fn main() {
    var b = bytes(4)
    for i in 0..4 { b[i] = i + 1 }
    var at = 3
    for x in b { b[at] = x at -= 1 }
    print(toJson([b[0], b[1], b[2], b[3]]))
    for x in b {
        for y in b { b[x - 1] = y + 10 if y == 2 { break } }
        b[0] = x
    }
    print(toJson([b[0], b[1], b[2], b[3]]))
    // A record can stand in every condition.
    var i = 0
    let xs = [1, 2]
    while P { x: i, y: xs.sum(x => x) }.x < 3 { i += 1 }
    while P {}.x + i < 6 { i += 1 }
    while i < P {}.y + 5 { i += 1 }
    if P {}.x == 0 { print(i) }
}""")
        self.assertEqual(self.run_app(app), ["[4,3,2,1]", "[1,22,12,12]", "10"])

    def test_equal_arms_and_empty_values(self):
        error = json.loads(self.cli("check", self.source('fn main() { print(match arg(0) { "a" { 1 } "\\u0061" { 2 } else { 3 } }) }'), "--json", status=1).stdout)["error"]
        self.assertEqual((error["code"], error["message"]), ("E214", 'second arm for "a"'))
        app = self.build("""fn count(n: Int) -> Int { return n }
fn size(data: Bytes) -> Int { return data.len }
fn main() uses console, connect, process, database, files, args {
    print(waitConnections([], [], 5).len + parallelMap([], count)?.len + parallelMap([], size)?.len)
    print(runProgram(["true"], [], "", "", 5000, 100)?.len > 0)
    print(dbBatch(arg(0), ["a"], ["b"])?)
    print(dbChange(arg(0), "a", Some("b"), ["a", "c"], [None, Some("d")])?)
    print(dbGet(arg(0), "a")?.isNone() && dbGet(arg(0), "c")? == Some("d"))
}""")
        self.assertEqual(self.run_app(app, self.dir / "empty.db"), ["0", "true", "true", "true", "true"])

    def test_last_arguments_can_be_missing(self):
        app = self.build("""fn main() {
    let t = "h\u00e4user am see"
    print(t.slice(3) + "," + t.slice(t.indexOf("am")) + "," + intText(t.indexOf("e")) + "," + intText(t.indexOf("e", 6)))
    let data = t.asBytes()
    print(data.indexOf(32) + data.indexOf("see") + data.slice(10).len + if t.indexOf("zz") == t.len { 100 } else { 0 })
    let xs = [1, 2, 3, 4]
    print(toJson(xs.slice(2)) + toJson(xs.slice(4)) + toJson(xs.trySlice(1).getOr([])) + if xs.trySlice(9).isErr() { "outside" } else { "" })
    print("[" + "ab".padEnd(5) + "]" + "[" + "7".padStart(3) + "]" + "7".padStart(3, "0"))
    print(["ab", "cde"].map(name => name.slice(1).padEnd(3)).join("|"))
}""")
        self.assertEqual(self.run_app(app), ["user am see,am see,5,12", "122", "[3,4][][2,3,4]outside", "[ab   ][  7]007", "b  |de "])

    def test_names_that_look_alike(self):
        head = "record User { name: Text, age: Int }\nenum Color { Red Green }\nconst LIMIT = 5\nfn count_words(t: Text) -> Int { return t.len }\nfn main() { let total = LIMIT let u = User { name: \"\", age: total } print(count_words(u.name) + u.age) "
        for code, message in [('pritn("x")', "unknown function: pritn, did you mean print?"), ("print(totl)", "unknown variable: totl, did you mean total?"), ("print(LIMT)", "unknown variable: LIMT, did you mean LIMIT?"),
                              ('print(countWords("x"))', "unknown function: countWords, did you mean count_words?"), ('print("x".to_upper())', "unknown function: to_upper, Duoryn has upper"),
                              ("print(u.nmae)", "unknown field nmae of User, did you mean name? It has name, age"), ("print(u.size)", "unknown field size of User, it has name, age"),
                              ("let v = Usr { name: \"\", age: 1 }", "unknown record: Usr, did you mean User?"), ("let v: Colr = Color.Red", "unknown type: Colr, did you mean Color?"),
                              ("retrun", "unknown variable: retrun, did you mean return?"), ("whle true { }", "unknown variable: whle, did you mean while?"), ("print([1].reversd().len)", "unknown function: reversd, did you mean reversed?"),
                              ("print([1].lenght)", "unknown field lenght of List<Int>, use len"), ("print(xyzzy)", "unknown variable: xyzzy")]:
            error = json.loads(self.cli("check", self.source(head + code + " }"), "--json", status=1).stdout)["error"]
            self.assertEqual((error["line"], error["message"]), (5, message), code)
        error = json.loads(self.cli("check", self.source('use web\nfn main() { print(web.queryValu("a")) }'), "--json", status=1).stdout)["error"]
        self.assertEqual(error["message"], "the module web has no queryValu, did you mean queryValue?")
        self.assertIn(b"there is no permission consle, did you mean console? The words are console, args, files, ", self.cli("check", self.source("fn main() uses consle { }"), status=1).stderr)

    def test_declared_permissions_in_doc_and_diff(self):
        old = """/// Settings of the shop.
record Shop {
    name: Text = "tea"
    home: Text = place()
}
fn place() -> Text uses none { return "here" }
/// Loads any value.
fn load<T>(path: Text) -> Result<T> uses files { return fromJson<T>(readText(path)?) }
fn plain(n: Int) -> Int uses none { return n + 1 }
const HOME: Text uses env = environment("HOME").getOr("")
fn main() { print(plain(1)) }
"""
        new = old.replace('uses none { return "here" }', 'uses env { return environment("HOME").getOr("") }').replace("uses files {", "uses files, net {").replace("Int uses none", "Int")
        new = "\n".join(line for line in new.split("\n") if not line.startswith("const")) + "fn extra() {}\n"
        before, after = self.source(old, "before.duo"), self.source(new, "after.duo")
        text = self.cli("doc", before).stdout.decode()
        for line in ("## fn place() -> Text uses none", "## fn load<T>(path: Text) -> Result<T> uses files", "## const HOME: Text uses env", "- home: Text = place()"): self.assertIn(line + "\n", text)
        self.assertEqual(self.cli("diff", before, after, status=2).stdout.decode().split("\n")[:-1], [
            "Changed fn place() -> Text uses none, the result keeps at most 4 bytes", "     to fn place() -> Text uses env, its body needs env",
            "Changed fn load<T>(path: Text) -> Result<T> uses files", "     to fn load<T>(path: Text) -> Result<T> uses files, net",
            "Changed fn plain(n: Int) -> Int uses none", "     to fn plain(n: Int) -> Int", "Removed const HOME: Text uses env, its body needs env",
            'Changed record Shop { name: Text = "tea", home: Text = place() }', '     to record Shop { name: Text = "tea", home: Text = place() uses env }', "Added   fn extra()"])
        changes = json.loads(self.cli("diff", before, after, "--json", status=2).stdout)["changes"]
        self.assertEqual([c["name"] for c in changes], ["place", "load", "plain", "HOME", "Shop", "extra"])
        self.assertEqual((changes[3]["after"], changes[5]["before"]), (None, None))
        self.assertEqual(self.cli("diff", before, before).stdout, b"")

    def test_children_end_with_the_command(self):
        """Who ends a long check leaves nothing behind that goes on with it."""
        path = self.source("".join(f"fn f{i}(a: Int) -> Int {{ var s = 0 for j in 0..a {{ s += j * {i} }} return s }}\n" for i in range(9000)) + "fn main() {}\n", "many.duo")
        def left():
            found = []
            for pid in filter(str.isdigit, os.listdir("/proc")):
                try:
                    if str(path) in Path(f"/proc/{pid}/cmdline").read_text() and Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z": found.append(pid)
                except OSError: pass
            return found
        seen = 0
        for wait in (0.01, 0.02, 0.04, 0.06):
            process = subprocess.Popen([DUO, "check", "--all", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(wait)
            seen = max(seen, len(left()))
            process.kill()
            process.wait()
            until = time.monotonic() + 5
            while left() and time.monotonic() < until: time.sleep(0.01)
            self.assertEqual(left(), [])
        self.assertGreater(seen, 1)

    def test_commands_and_their_help(self):
        text = self.cli("--help").stdout.decode()
        self.assertEqual(self.cli().stdout.decode(), text)
        self.assertLess(text.index("  run [FILE]"), text.index("  lsp "))
        for command in ("new", "run", "test", "check", "lint", "fmt", "build", "guide", "doc", "explain", "diff", "simulate", "profile", "add", "remove", "tree", "lock", "db", "lsp", "install", "rollback", "verify", "bootstrap"):
            one = self.cli(command, "--help").stdout.decode()
            self.assertTrue(one.startswith("duoryn " + command), command)
            self.assertLess(len(one), 700)
            self.assertEqual(self.cli("help", command).stdout.decode(), one)
        self.assertIn("--all          every error at once, one line for each\n", self.cli("check", "--help").stdout.decode())
        for args, message in [(["buld", "x"], "unknown command buld, did you mean build? duoryn --help shows all of them"), (["frobnicate"], "unknown command frobnicate, duoryn --help shows all of them"),
                              (["check", "a", "b"], "E601  unexpected argument b, write duoryn check [FILE] [--all] [--json]"), (["new"], "write duoryn new PATH"), (["add", "x"], "write duoryn add NAME PATH [PERMISSION...]"),
                              (["db", "x"], "write duoryn db verify STORE or duoryn db backup STORE NEW_FILE or duoryn db recover STORE NEW_FILE"), (["diff", "x"], "write duoryn diff FILE FILE [--json]"),
                              (["install", self.dir / "x", "a b"], "the name of an installation has up to 64 letters, digits, dots, minus signs and underscores, starts with no dot and is not current: a b")]:
            self.assertEqual(self.cli(*args, status=1).stderr.decode(), message + "\n")

    def test_installation_is_complete(self):
        self.cli("install", self.dir / "home", "trial")
        slot = self.dir / "home/current"
        modules = {p.name: p.read_bytes() for p in (ROOT / "std").glob("*.duo")}
        self.assertEqual({p.name: p.read_bytes() for p in (slot / "std").iterdir()}, modules)
        program = self.source("".join(f"use {name[:-4]}\n" for name in sorted(modules)) + 'fn main() { print("all loaded") }')
        self.assertEqual(subprocess.check_output([slot / "duoryn", "run", program], cwd=self.dir, text=True), "all loaded\n")

    def test_documentation_examples(self):
        # A fragment needs a function of its full example. Another shows a mistake.
        expected = [("README.md", "unknown function: checksum"),
                    ("memory.md", "another variable may hold the same Bytes, so nothing of them can go, write retains in front of the second name")]
        problems, count = [], 0
        for path in [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md")), *sorted((ROOT / "portable").glob("*.md"))]:
            for code in re.findall(r"^```duoryn\n(.*?)^```", path.read_text(), re.MULTILINE | re.DOTALL):
                count += 1
                if "fn main(" not in code:
                    code += "\nfn main() { }\n"
                result = subprocess.run([DUO, "check", self.source(code)], capture_output=True, text=True)
                if result.returncode:
                    problems.append((path.name, result.stderr.strip().split("  ")[-1]))
        self.assertEqual(problems, expected)
        self.assertGreater(count, 10)
        service = (ROOT / "examples/service.duo").read_text()
        self.assertIn("```duoryn\n" + service[service.index("use http"):] + "```\n", (ROOT / "README.md").read_text())

    def test_updates_in_place(self):
        # Every other holder of a value keeps its old contents.
        head = """record St { items: List<Int>, count: Int }
record One { names: List<Text> }
fn grow(s: St, v: Int) -> St { return St { items: s.items.push(v), count: s.count + 1 } }
fn text(l: List<Int>) -> Text { var out = "" for x in l { out += intText(x) + "," } return out }
fn main() uses console {
 var xs = [1, 2, 3] var s = St { items: xs, count: 0 } var q = [s, s] var o = One { names: ["a"] } var b = bytes(3)
 let xs0 = xs let s0 = s let q0 = q let o0 = o let b0 = b
"""
        tail = """
 print(text(xs) + " " + intText(s.count) + ":" + text(s.items) + " " + intText(q[0].count) + ":" + text(q[0].items) + " " + intText(q[1].count) + ":" + text(q[1].items) + " " + o.names[0] + intText(o.names.len) + " " + intText(b[1]))
 print(text(xs0) + text(s0.items) + text(q0[0].items) + text(q0[1].items) + intText(s0.count + q0[0].count + q0[1].count) + o0.names[0] + intText(o0.names.len + b0[1]))
}"""
        same = ["1,2,3,", "0:1,2,3,", "0:1,2,3,", "0:1,2,3,", "a1", "0"]
        cases = [
            ("xs.push(4)", {0: "1,2,3,4,"}), ("xs[0] = 5", {0: "5,2,3,"}), ("xs[xs.len - 1] += 6", {0: "1,2,9,"}),
            ("xs.push(xs.len) xs.push(xs[3])", {0: "1,2,3,3,3,"}), ("s.count += 2 s.count *= 3", {1: "6:1,2,3,"}),
            ("s.items.push(9) s.items[0] -= 5", {1: "0:-4,2,3,9,"}), ("s.items = s.items.push(8)", {1: "0:1,2,3,8,"}),
            ("q[0].items.push(9) q[1].count = 7", {2: "0:1,2,3,9,", 3: "7:1,2,3,"}), ("q[1] = grow(q[1], 4)", {3: "1:1,2,3,4,"}),
            ("q = q.withItem(0, grow(q[0], 4))", {2: "1:1,2,3,4,"}), ("q[0] = q[1] q[1].items[2] = 0", {3: "0:1,2,0,"}),
            ("for i in 0..5 { q[i % q.len].items[i % 3] = i }", {2: "0:0,4,2,", 3: "0:3,1,3,"}),
            ('o.names[0] += "b" o.names.push("c")', {4: "ab2"}), ("b[1] = 200 b[1] += 5", {5: "205"}),
            ("s = q[0] s.items.push(5) q[0].count = s.items.len", {1: "0:1,2,3,5,", 2: "4:1,2,3,"}),
        ]
        for body, changes in cases:
            want = [changes.get(i, part) for i, part in enumerate(same)]
            out = self.run_app(self.build(head + body + tail))
            self.assertEqual(out[:2], [" ".join(want), "1,2,3," * 4 + "0a1"], body)

    def test_store_cleans_itself(self):
        # Old versions must not fill the file, whoever writes and reads it.
        app = self.build("""fn text(n: Int) -> Text { return bytes(24000, 97 + n % 26).asText() + intText(n) }
fn put(db: Text, key: Text, value: Text) uses database { match dbPut(db, key, value) { Ok(v) { } Err(e) { assert(false) } } }
fn main() uses args, console, database {
    let db = arg(0)
    if arg(1) == "first" { put(db, "still", "here") put(db, "gone", "x") match dbDelete(db, "gone") { Ok(v) { } Err(e) { print(e) } } }
    for i in 0..parseInt(arg(2))? {
        put(db, "own" + arg(1), text(i))
        if dbGet(db, "own" + arg(1))? != Some(text(i)) { print("wrong value") }
        var done = false
        while !done {
            match dbGet(db, "count")? {
                Some(now) { done = dbReplace(db, "count", now, intText(parseInt(now)? + 1))? }
                None { put(db, "count", "0") }
            }
        }
    }
    for key in ["still", "gone", "count"] { print(dbGet(db, key)?.getOr("no such key")) }
}""")
        store = self.dir / "busy.db"
        self.assertEqual(self.run_app(app, store, "first", "1"), ["here", "no such key", "1"])
        store.chmod(0o640)
        writers = [subprocess.Popen([app, store, str(k), "100"], stdout=subprocess.PIPE, text=True) for k in range(4)]
        for p in writers: self.assertEqual(p.communicate(timeout=90)[0].split("\n")[:2], ["here", "no such key"])
        self.assertEqual(self.run_app(app, store, "last", "1")[2], "402")
        self.assertLess(store.stat().st_size, 1200000)
        self.assertEqual(store.stat().st_mode & 0o777, 0o640)
        self.assertEqual([p.name for p in self.dir.iterdir() if "tidy" in p.name], [])
        self.cli("db", "verify", store)
        # A second name would keep the old contents, so the file then stays.
        os.link(store, self.dir / "second.db")
        self.run_app(app, store, "linked", "90")
        self.assertGreater(store.stat().st_size, 2000000)
        self.assertEqual(store.stat().st_nlink, 2)

    def test_store_shared_by_processes(self):
        # Readers that overlap must not lock a writer out, and a foreign change must not cost a full scan.
        app = self.build("""fn main() uses args, console, database, clock {
    let db = arg(0)
    let pad = bytes(1000, 46).asText()
    let keys = 10000
    if arg(1) == "fill" {
        var names = emptyList<Text>() var values = emptyList<Text>()
        for i in 0..keys { names.push(intText(i)) values.push(intText(i) + pad) }
        match dbBatch(db, names, values) { Ok(v) { } Err(e) { print(e) } }
        return
    }
    var errors = 0
    for i in 0..parseInt(arg(2))? {
        if arg(1) == "write" || arg(1) == "both" && i % 5 == 0 {
            match dbPut(db, intText(i * 7919 % keys), intText(i) + pad) { Ok(v) { } Err(e) { errors += 1 } }
        } else {
            if !dbGet(db, intText(i * 104729 % keys)).getOr(None).isSome() { errors += 1 }
        }
        if arg(1) == "write" { sleepMillis(5) }
    }
    print(errors)
}""")
        store = self.dir / "shared.db"
        self.run_app(app, store, "fill")
        workers = [subprocess.Popen([app, store, "both", "1000"], stdout=subprocess.PIPE, text=True) for _ in range(4)]
        for p in workers:
            self.assertEqual(p.stdout.read(), "0\n")
            p.stdout.close()
            # Processor time shows a scan of the whole file, however slow the disk is today.
            _, p.returncode, used = os.wait4(p.pid, 0)
            self.assertLess(used.ru_utime + used.ru_stime, 1.5)
        readers = [subprocess.Popen([app, store, "read", "100000000"], stdout=subprocess.DEVNULL) for _ in range(5)]
        try: self.assertEqual(self.run_app(app, store, "write", "100"), ["0"])
        finally:
            for p in readers: p.kill(); p.wait()

    def test_several_stores(self):
        # Each store keeps its own index. Without that, every change of the store reads a whole file.
        app = self.build("""fn main() uses args, console, database, clock {
    var keys = emptyList<Text>() var values = emptyList<Text>()
    for i in 0..20000 { keys.push(intText(i)) values.push("value" + intText(i)) }
    for k in 0..3 { match dbBatch(arg(k), keys, values) { Ok(v) { } Err(e) { print(e) } } }
    var from = 0
    for i in 0..3 + 300 {
        if i == 3 { from = monotonicNanos() }
        assert(dbGet(arg(i % 3), intText(i))? == Some("value" + intText(i)))
    }
    print((monotonicNanos() - from) / 1000000)
}""")
        self.assertLess(int(self.run_app(app, *[self.dir / f"{k}.db" for k in "abc"])[0]), 1000)

    def test_bits_and_files(self):
        rng = random.Random(41)
        rows = []
        for _ in range(200):
            a, b, n = rng.getrandbits(64)-2**63, rng.getrandbits(64)-2**63, rng.randrange(0,70)
            u = a % 2**64
            signed = lambda x: (x + 2**63) % 2**64 - 2**63
            left = signed(u << n) if n < 64 else 0
            right = signed(u >> n) if n < 64 else 0
            rows.append((a, b, n, [a & b, a | b, a ^ b, left, right]))
        code = "fn main() uses console, args, files {\n let a = parseInt(arg(0))? let b = parseInt(arg(1))? let n = parseInt(arg(2))?\n"
        code += " print(bitAnd(a,b)) print(bitOr(a,b)) print(bitXor(a,b)) print(shiftLeft(a,n)) print(shiftRight(a,n))\n"
        code += ''' let xs = filledList(100000, a)
 print(xs.len) print(xs[0] == a && xs[99999] == a)
 match fileInfo("some.txt") { Ok(f) { print(f[0]) print(f[2]) } Err(e) { print(e) } }
 match fileInfo("missing") { Ok(f) { print(f[0]) } Err(e) { print(e) } }
}'''
        app = self.build(code)
        (self.dir / "some.txt").write_bytes(b"12345")
        for a, b, n, want in rows:
            out = self.run_app(app, a, b, n)
            self.assertEqual(list(map(int, out[:5])), want, (a, b, n))
        self.assertEqual(out[5:9], ["100000", "true", "5", "0"])
        self.assertEqual(out[9], "no such file or folder: missing")

    def test_masks_of_all_sizes(self):
        # One bit, all bits below it, those from there on and all others, for a number that
        # only the program knows, one that has a known range, and a constant.
        signed = lambda x: (x + 2 ** 63) % 2 ** 64 - 2 ** 63
        masks = sorted({signed(m) for k in range(64) for m in (2 ** k, 2 ** k - 1, -2 ** k, ~2 ** k)})
        code = "fn main() uses console, args {\n let x = parseInt(arg(0))?\n let low = bitAnd(x, 1023)\n"
        code += "".join(f" print(bitAnd(x, {m})) print(bitOr({m}, x)) print(bitXor(x, {m})) print(bitAnd({m}, low)) print(bitAnd({m}, 1234567890123456789))\n" for m in masks)
        app = self.build(code + "}")
        for x in [0, 1, -1, 1023, 2 ** 63 - 1, -2 ** 63, 81985529216486895, -81985529216486896]:
            want = [n for m in masks for n in (x & m, x | m, x ^ m, x & 1023 & m, 1234567890123456789 & m)]
            self.assertEqual([int(line) for line in self.run_app(app, x)], want, x)

    def test_file_lock(self):
        app = self.build('''use http
fn count(file: Text) -> Result<Int> uses files, database {
    let locked = lockFile("lock", true)?
    if !locked { return Err<Int>("not locked") }
    match lockFile("other", true) { Ok(second) { return Err<Int>("a second lock") } Err(reason) {} }
    let n = parseInt(dbGet(file, "n")?.getOr("0"))?
    dbPut(file, "n", intText(n + 1))?
    unlockFile()
    unlockFile()
    return Ok(n + 1)
}
fn handle(req: Request) -> Response uses files, database, net {
    if req.path == "/trap" {
        match lockFile("lock", true) { Ok(done) { assert(false) } Err(reason) {} }
    }
    match count("s.db") { Ok(n) { return jsonResponse(200, intText(n)) } Err(reason) { return jsonResponse(500, reason) } }
}
fn main() uses net, args, console, files, database { print(listen(0)?) serveHttp(handle, 6) }''')
        with subprocess.Popen([app], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
            try:
                port = int(server.stdout.readline())
                def ask(path):
                    link = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                    link.request("GET", path)
                    answer = link.getresponse()
                    text = answer.read()
                    link.close()
                    return answer.status, text
                with concurrent.futures.ThreadPoolExecutor(12) as pool:
                    # Workers that end while they hold the lock must not stop the others.
                    jobs = [pool.submit(ask, "/trap" if i % 40 == 39 else "/") for i in range(400)]
                    seen = [job.result() for job in jobs]
                numbers = sorted(int(text) for status, text in seen if status == 200)
                self.assertEqual(numbers, list(range(1, 391)))
                self.assertEqual(sum(status == 500 for status, _ in seen), 10)
            finally:
                server.terminate()
                server.wait(15)

    def test_shared_slots(self):
        app = self.build('''use http
fn handle(req: Request) -> Response uses files, workspace, net {
    match lockFile("lock", true) { Ok(done) {} Err(reason) { return jsonResponse(500, reason) } }
    let n = workGet(512) + 1
    workSet(512, n)
    workSet(1023, workGet(1023) + n)
    workSet(1024, workGet(1024) + 1)
    if req.path == "/trap" { assert(false) }
    let text = intText(n) + " " + intText(workGet(1023)) + " " + intText(workGet(1024) - 7)
    unlockFile()
    return jsonResponse(200, text)
}
fn main() uses net, args, console, files, workspace {
    if argCount() == 2 { shareWork(parseInt(arg(0))?, parseInt(arg(1))?) return }
    shareWork(8388096, 512)
    workSet(8388607, 5)
    assert(workGet(8388607) == 5)
    workSet(1024, 7)
    shareWork(512, 512)
    assert(workGet(512) == 0)
    print(listen(0)?)
    serveHttp(handle, 6)
}''')
        for given, told in [((100, 512), "expected a multiple of 512 as the first cell, found 100"), ((-512, 512), "expected a multiple of 512 as the first cell, found -512"),
                            ((512, 0), "expected a multiple of 512 as the number of cells, found 0"), ((512, 700), "expected a multiple of 512 as the number of cells, found 700"),
                            ((8388096, 1024), "workspace index 8389119 outside range, the workspace has 8388608 cells"), ((2 ** 63 - 512, 512), "integer overflow")]:
            ran = subprocess.run([app, *map(str, given)], capture_output=True, text=True, timeout=20)
            self.assertEqual((ran.returncode, ran.stdout), (1, ""), given)
            self.assertIn(told, ran.stderr)
        with subprocess.Popen([app], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
            try:
                port = int(server.stdout.readline())
                def ask(path):
                    link = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                    link.request("GET", path)
                    answer = link.getresponse()
                    text = answer.read()
                    link.close()
                    return answer.status, text
                with concurrent.futures.ThreadPoolExecutor(12) as pool:
                    jobs = [pool.submit(ask, "/trap" if i % 40 == 39 else "/") for i in range(400)]
                    seen = [job.result() for job in jobs]
                self.assertEqual(sum(status == 500 for status, _ in seen), 10)
                rows = sorted([int(x) for x in text.split()] for status, text in seen if status == 200)
                # Every request counts once, also those that end their worker, and the sum belongs to its number.
                self.assertEqual(len({n for n, _, _ in rows}), 390)
                self.assertTrue(all(total == n * (n + 1) // 2 for n, total, _ in rows))
                self.assertGreaterEqual(rows[-1][0], 390)
                # The next slot belongs to each worker alone.
                self.assertLess(max(own for _, _, own in rows), 390)
            finally:
                server.terminate()
                server.wait(15)

    def test_body_limit_and_target(self):
        app = self.build('''use http
fn handle(req: Request) -> Response uses net {
    if req.method == "GET" { return jsonResponse(200, req.path + " " + requestQuery() + " " + requestTarget()) }
    if bodyTooLarge() { return jsonResponse(413, "over " + req.path + "?" + requestQuery() + " " + intText(req.body.len)) }
    var sum = 0
    for c in req.body { sum += c }
    return jsonResponse(200, intText(req.body.len) + " " + intText(sum))
}
fn main() uses net, args, console { print(listen(0)?) bodyLimit(parseInt(arg(0))?, true) serveHttp(handle, 2) }''')
        for limit in [1000, 5000000]:
            with subprocess.Popen([app, str(limit)], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
                try:
                    port = int(server.stdout.readline())
                    for target, path, query in [("/a", "/a", ""), ("/a?", "/a", ""), ("/a?b=%20?c", "/a", "b=%20?c"), ("/", "/", "")]:
                        link = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                        link.request("GET", target)
                        self.assertEqual(link.getresponse().read().decode(), f"{path} {query} {target}")
                        link.close()
                    for size in [0, 999, 1000, 1001, 60000, limit - 1, limit, limit + 1, 2 * limit]:
                        for chunked in [False, True]:
                            link = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                            body = bytes(i % 251 for i in range(size))
                            try:
                                if chunked:
                                    link.request("POST", "/a?b", iter([body[i:i + 70000] for i in range(0, size, 70000)]), encode_chunked=True, headers={"Transfer-Encoding": "chunked"})
                                else:
                                    link.request("POST", "/a?b", body)
                            except (BrokenPipeError, ConnectionResetError):
                                self.assertGreater(size, limit)
                            answer = link.getresponse()
                            text = answer.read().decode()
                            if size <= limit:
                                self.assertEqual((answer.status, text), (200, f"{size} {sum(body)}"))
                                self.assertIsNone(answer.getheader("Connection"))
                            else:
                                self.assertEqual((answer.status, text), (413, "over /a?b 0"))
                                self.assertEqual(answer.getheader("Connection"), "close")
                            link.close()
                finally:
                    server.terminate()
                    server.wait(15)

    def run_app(self, app, *args):
        done = subprocess.run([app, *map(str, args)], cwd=self.dir, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr[:500])
        return done.stdout.splitlines()

    def test_small_functions(self):
        """They stand in the place of their calls. A failure still shows each line, and the code does not multiply."""
        self.assertEqual(self.cli("run", ROOT / "tests/small.duo").stdout, b"small functions agree\n")
        src = self.source('''fn share(total: Int, people: Int) -> Int { return total / people }
fn perPerson(total: Int, people: Int) -> Int {
    let all = people - 2
    return share(total, all) + 1
}
fn main() {
    print(perPerson(10, 5))
    print(perPerson(10, 2))
}''')
        done = self.cli("run", src, status=1)
        self.assertEqual(done.stdout, b"4\n")
        self.assertEqual(done.stderr.decode(), f"{src.name}:1: division by zero\n"
                         f"  called from {src.name}:4\n  called from {src.name}:8\n")
        src = self.source('''fn down(n: Int) -> Int {
    if n == 0 { return 1 / n }
    return down(n - 1) + down(n)
}
fn main() { print(down(9)) }''')
        self.assertEqual(self.cli("run", src, status=1).stderr.decode(), f"{src.name}:2: division by zero\n"
                         f"  called from {src.name}:3\n  called from {src.name}:5\n")
        text = "fn f0(x: Int) -> Int { return x + 1 }\n"
        for i in range(1, 8): text += f"fn f{i}(x: Int) -> Int {{ return " + " + ".join([f"f{i - 1}(x)"] * 8) + " }\n"
        app = self.build(text + "fn main() uses console, args { print(f7(arg(0).len)) }")
        self.assertEqual(self.run_app(app, "ab"), [str(3 * 8 ** 7)])
        self.assertLess(app.stat().st_size, 400000)

    def test_passwords(self):
        """Stored passwords in the usual text form, also from other programs."""
        app = self.build('''use crypto
fn main() uses args, random, console {
    match passwordHash(arg(0)) {
        Ok(stored) {
            print(stored)
            print(passwordMatches(arg(0), stored))
            print(passwordMatches(arg(0) + " ", stored) || passwordOutdated(stored) || !passwordOutdated("") || !passwordOutdated("$pbkdf2-sha256$i=600000$A$A"))
        }
        Err(reason) { print(reason) }
    }
    for i in 1..argCount() { print(passwordMatches(arg(0), arg(i))) }
}''')
        def stored(password, rounds, salt, more=""):
            text = lambda data: base64.b64encode(data).decode().rstrip("=")
            return f"$pbkdf2-sha256$i={rounds}{more}${text(salt)}${text(hashlib.pbkdf2_hmac('sha256', password.encode(), salt, rounds))}"
        password, salt = "pässword ✓", b"\xff\xef\xbe" * 6
        right = [stored(password, 1, bytes(8)), stored(password, 1000, salt), stored(password, 2000, salt, ",l=32")]
        text = right[1]
        damaged = ["", text[:-1], text + "=", text.replace("i=1000", "i=01000"), text.replace("i=1000", "i=99999999999"),
                   text.replace("sha256", "sha512"), text.replace("/", "_"), stored(password, 1000, b"short")]
        # Made by OpenSSL. tests/password_fuzz.py asks it again with random numbers.
        long = base64.b64encode(salt).decode().rstrip("=")
        argon = [f"$argon2id$v=19$m=19456,t=2,p=1${long}$BRR+N1uTH0SXuFCiBZGVB+bO9kSQPFeAPgHZQ67Ux9c",
                 "$argon2id$v=19$m=8,t=1,p=1$AAAAAAAAAAA$4pt7DsEJqnCi1JcjMt6AmA",
                 f"$argon2id$v=19$m=4099,t=3,p=4${long}$alpRbKO0WRTAoozbtuTdAXklVzx2kT0+E9hMQQvkRwO2A+xZFellPWSSRi2LUnukbLVrqDZsgEfc2NfmrMjovw"]
        small = argon[1]
        broken = [small.replace(a, b) for a, b in (("v=19", "v=16"), ("$v=19", ""), ("argon2id", "argon2i"), ("m=8", "m=7"), ("m=8", "m=08"), ("m=8", "m=4194305"), ("m=8,t=1", "m=1048576,t=5"),
                                                   ("t=1", "t=0"), ("p=1", "p=2"), ("p=1", "p=1,x=1"), (",p=1", ""), ("m=8,t=1", "t=1,m=8"), ("$AAAAAAAAAAA", "$AAAAAAAA"))] + [small[:-1], small + "=", small + "$"]
        self.assertNotIn(small, broken)
        answers = self.run_app(app, password, *right, *argon, stored("other", 1000, salt), *damaged, *broken)
        self.assertRegex(answers[0], r"^\$argon2id\$v=19\$m=19456,t=2,p=1\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}$")
        self.assertEqual(answers[1:], ["true", "false"] + ["true"] * 6 + ["false"] * (1 + len(damaged) + len(broken)))
        self.assertNotEqual(self.run_app(app, password)[0], answers[0])

    def test_crypto_module(self):
        app = self.build('''use crypto
fn main() uses args, console {
    let key = arg(0).asBytes() let data = arg(1).asBytes()
    print(hexText(sha256(data))) print(hexText(sha1(data))) print(hexText(hmacSha256(key, data)))
    print(base64(data)) print(base64Url(data)) print(hexText(pbkdf2Sha256(key, data, 7)))
    match fromBase64(arg(2)) { Ok(v) { print(hexText(v)) } Err(e) { print(e) } }
    print(sameSecret(key, data)) print(sameSecret(data, data))
}''')
        rng = random.Random(5)
        for size in [0, 1, 55, 56, 63, 64, 65, 119, 120, 1000, *(rng.randrange(400) for _ in range(20))]:
            text = "".join(rng.choice("aZ9 é€") for _ in range(size))
            key = "k" * rng.choice([1, 63, 64, 65, 130])
            k, d, code = key.encode(), text.encode(), base64.urlsafe_b64encode(text.encode()).decode()
            self.assertEqual(self.run_app(app, key, text, code), [
                hashlib.sha256(d).hexdigest(), hashlib.sha1(d).hexdigest(), hmac.new(k, d, "sha256").hexdigest(),
                base64.b64encode(d).decode(), code.rstrip("="), hashlib.pbkdf2_hmac("sha256", k, d, 7).hex(),
                d.hex(), "false" if k != d else "true", "true"])
        for text, reason in (("AB=C", "another character at position 2"), ("ABCDE", "the impossible length of 5 characters"), ("AA", ""), ("AB", "an end in the middle of a byte")):
            self.assertEqual(self.run_app(app, "k", "d", text)[6], "expected base64, found " + reason if reason else "00", text)

    def test_compression_module(self):
        app = self.build('''use compress
fn main() uses args, files, console {
    let data = readFile(arg(0))?
    if arg(1) == "info" { print(crc32(data)) print(encodingFor(arg(2))) return }
    if arg(1) == "whole" { writeBytes(compress("gzip", data)) return }
    var c = compressStart("gzip")
    var out = c.data
    var at = 0
    while at < data.len {
        let end = at + parseInt(arg(1))?
        var stop = end
        if stop > data.len { stop = data.len }
        c = compressPart(c, data.slice(at, stop))
        out = out + c.data
        at = stop
    }
    writeBytes(out + compressEnd(c).data)
}''')
        rng = random.Random(6)
        words = [bytes(rng.randrange(97,123) for _ in range(rng.randrange(1,9))) for _ in range(200)]
        for i, size in enumerate([0, 1, 5, 300, 70000]):
            data = b" ".join(rng.choice(words) for _ in range(size)) if i % 2 == 0 else rng.randbytes(size)
            (self.dir / "in").write_bytes(data)
            accept, want = [("gzip, br", "br"), ("gzip", "gzip"), ("br;q=0, gzip;q=0.1", "gzip"), ("", ""), ("*", "br")][i]
            self.assertEqual((self.run_app(app, "in", "info", accept) + [""])[:2], [str(zlib.crc32(data)), want])
            for mode in ("whole", "1000", "70000"):
                packed = subprocess.run([app, "in", mode], cwd=self.dir, capture_output=True, timeout=30).stdout
                self.assertEqual(gzip.decompress(packed), data)

    def test_database_first_writers(self):
        app = self.build('''fn main() uses args, console, clock, database {
    if arg(0) == "count" {
        var found = 0
        for i in 0..10 { if dbGet(arg(1), "k" + intText(i))?.isSome() { found += 1 } }
        print(found)
        return
    }
    let at = parseInt(arg(0))?
    while unixMillis() < at { }
    match dbPut(arg(1), arg(2), "v" + arg(2)) { Ok(done) { print("ok") } Err(e) { print(e) } }
}''')
        for i in range(30):
            at = str(int(time.time() * 1000) + 40)
            ps = [subprocess.Popen([app, at, f"{i}.db", f"k{j}"], cwd=self.dir, stdout=subprocess.PIPE, text=True) for j in range(10)]
            self.assertEqual([p.communicate(timeout=10)[0] for p in ps], ["ok\n"] * 10)
            self.assertEqual(self.run_app(app, "count", f"{i}.db"), ["10"])
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".duoryn")], [])

    def test_http_reuse_and_streams(self):
        code = '''use http
fn text(body: Text) -> Response { return Response { status: 200, contentType: "text/plain", body: body } }
fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/stream" {
        if startStream(200, "text/plain") { for i in 0..parseInt(requestQuery()).getOr(0) { sendPart("part " + intText(i) + ";") } }
        return text("end")
    }
    if req.path == "/count" { addCounter("seen", 2) return text("") }
    if req.path == "/total" { var out = "" for line in readCounters() { out = out + line } return text(out) }
    return text(req.method + " " + req.path + " " + intText(req.body.len) + ";")
}
fn main() uses net, args, console, clock { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 3) }'''
        with self.serving(code) as (port, proc):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.connect()
            first = conn.sock
            for i in range(40):
                conn.request("POST", f"/{i}", b"x" * i * 997)
                self.assertEqual(conn.getresponse().read(), f"POST /{i} {i*997};".encode())
                conn.request("GET", f"/stream?{i}")
                want = "".join(f"part {n};" for n in range(i)) + "end"
                self.assertEqual(conn.getresponse().read(), want.encode())
                conn.request("GET", "/count")
                conn.getresponse().read()
            self.assertIs(conn.sock, first)
            conn.request("GET", "/total")
            self.assertEqual(conn.getresponse().read(), b"seen 80")
            conn.close()
            many = b"".join(b"GET /%d HTTP/1.1\r\nHost: a\r\n\r\n" % i for i in range(50))
            with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                client.sendall(many + b"GET /last HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                answers = re.findall(rb"\r\n\r\nGET /(\w+) 0;", client.makefile("rb").read())
            self.assertEqual(answers, [b"%d" % i for i in range(50)] + [b"last"])

    def test_http_slow_clients(self):
        # A client may take its answer slowly. One that takes nothing is closed.
        code = '''use http
fn handle(req: Request) -> Response uses net {
    var part = "0123456789abcdef"
    for i in 0..12 { part = part + part }
    var half = part
    for i in 0..7 { half = half + half }
    if req.path == "/stream" && startStream(200, "text/plain") {
        for i in 0..256 { if !sendPart(part) { return jsonResponse(500, "") } }
        return Response { status: 200, contentType: "text/plain", body: "" }
    }
    return Response { status: 200, contentType: "text/plain", body: half + half }
}
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 4) }'''
        with self.serving(code) as (port, proc):
            def client(path, step):
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
                    sock.settimeout(20)
                    sock.connect(("127.0.0.1", port))
                    sock.sendall(b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % path)
                    count, end = 0, time.monotonic() + 13
                    while time.monotonic() < end:
                        if step:
                            count += len(sock.recv(step))
                        time.sleep(.5)
                    with contextlib.suppress(ConnectionError):
                        while data := sock.recv(1 << 20):
                            count += len(data)
                    return count >= 1 << 24
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                paths = [b"/whole", b"/stream", b"/whole", b"/stream"]
                self.assertEqual(list(pool.map(client, paths, [32768, 32768, 0, 0])), [True, True, False, False])

    def test_bytes_that_stay_in_their_file(self):
        app = self.build(r"""use crypto
fn show(r: Result<Bytes>) -> Text { match r { Ok(b) { return intText(b.len) } Err(reason) { return reason } } }
fn opened() -> Int uses files { return listDir("/proc/self/fd").getOr([]).len }
fn work() -> Result<Bool> uses files, console {
    writeFile("a.txt", "0123456789")?
    let whole = fileBytes("a.txt")?
    print(whole.len)
    let part = whole.slice(2, 8)
    print(part.asText() + " " + part.slice(1, 3).asText() + " " + whole.slice(9).asText())
    print(whole == "0123456789".asBytes() && whole[9] == 57)
    var changed = fileBytes("a.txt", 3, 100)?
    changed[0] = 65
    print(changed.asText())
    for b in fileBytes("a.txt", 8, 2)? { print(b) }
    let list = [fileBytes("a.txt")?, fileBytes("a.txt", 1, 2)?]
    print(list[1].asText() + textOf(list[0]))
    // Empty parts, from the file and from a view of it, once with another owner.
    let none = [fileBytes("a.txt", 4, 0)?, whole.slice(5, 5), fileBytes("a.txt")?.slice(10)]
    print(none.map(textOf).join("|") + intText("abc".asBytes().indexOf(none[0])) + intText("abc".asBytes().indexOf(none[2], 1)))
    for r in [fileBytes("a.txt", 10, 5), fileBytes("a.txt", 20, 5), fileBytes("a.txt", -1, 5), fileBytes("none"), fileBytes("/"), fileBytes("/dev/null", 0, 1)] { print(show(r)) }
    print(fileBytes("/proc/self/stat")?.len > 10)
    writeFile("big", randomLike(3000000))?
    let big = fileBytes("big")?
    print(sha256(big.slice(1000001, 2999999)) == sha256(readRange("big", 1000001, 1999998)?))
    writeFile("copy", big)?
    print(sha256(readFile("copy", 4000000)?) == sha256(readFile("big", 4000000)?))
    print("<" + fileBytes("a.txt")?.asText() + ">")
    return Ok(true)
}
fn textOf(b: Bytes) -> Text { return b.asText() }
fn randomLike(n: Int) -> Bytes {
    var out = bytes(n)
    var x = 7
    for i in 0..n {
        x = (x * 1103515245 + 12345) % 2147483648
        out[i] = x / 65536 % 256
    }
    return out
}
fn main() uses files, console, input {
    let before = opened()
    work()?
    print(opened() - before)
    let late = fileBytes("a.txt")?
    print("ready")
    readLine()?
    print(late.asText())
}""")
        with subprocess.Popen([app], cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            lines = iter(proc.stdout.readline, "ready\n")
            self.assertEqual([line[:-1] for line in lines], ["10", "234567 34 9", "true", "A456789", "56", "57", "120123456789", "||01", "0", "0",
                "expected a start and a length from 0 for a.txt", "no such file or folder: none", "expected a file, found a folder: /",
                "only a file has parts that can be read, not a pipe: /dev/null", "true", "true", "true", "<0123456789>", "0"])
            os.truncate(Path(self.dir) / "a.txt", 4)
            out, err = proc.communicate("\n", timeout=10)
            self.assertEqual((proc.returncode, out), (1, ""))
            self.assertRegex(err, r"^app\.duo:\d+: the file became shorter while it was read: a\.txt\n$")

    def test_files_go_to_slow_clients(self):
        # 24 clients take 12 MiB each, far more than the server may keep for all of them together.
        site = Path(self.dir) / "site"
        site.mkdir()
        big = random.Random(5).randbytes(12 << 20)
        (site / "big.bin").write_bytes(big)
        (site / "small.txt").write_bytes(b"small")
        with open(site / "huge.bin", "wb") as huge:
            huge.truncate(3 << 30)
            huge.seek(-5, 2)
            huge.write(b"ends!")
        code = '''use http
use web
fn handle(req: Request) -> Response uses files, net {
    if req.path == "/state" { return jsonResponse(200, toJson(poolState())) }
    if req.path == "/twice" {
        let part = fileBytes("site/big.bin", 1, 5000000).getOr("")
        let kept = [part, part]
        return Response { body: kept[1] }
    }
    return staticFile("site", req).getOr(Response { status: 404, body: "none" })
}
fn main() uses net, files, console { print(listen(0)?) bufferLimit(1048576) serveHttp(handle, 3) }'''
        with self.serving(code) as (port, proc):
            def ask(*lines, slow=0, buffer=16384):
                with socket.socket() as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
                    sock.settimeout(20)
                    sock.connect(("127.0.0.1", port))
                    sock.sendall(b"".join(line.encode() + b"\r\nHost: a\r\n" + (b"Connection: close\r\n\r\n" if line is lines[-1] else b"\r\n") for line in lines))
                    data = bytearray()
                    end = time.monotonic() + slow
                    while time.monotonic() < end:
                        data += sock.recv(20000)
                        time.sleep(.05)
                    while part := sock.recv(1 << 20): data += part
                return bytes(data)
            time.sleep(.1)
            before = self.descriptors(proc)
            with concurrent.futures.ThreadPoolExecutor(32) as pool:
                whole = [pool.submit(ask, "GET /big.bin HTTP/1.1", slow=3) for _ in range(20)]
                # The next request arrives while the file still waits for the client.
                chain = [pool.submit(ask, "GET /big.bin HTTP/1.1", "GET /small.txt HTTP/1.1", "HEAD /big.bin HTTP/1.1", "GET /big.bin HTTP/1.1\r\nRange: bytes=1000000-9999999", slow=1) for _ in range(4)]
                twice = pool.submit(ask, "GET /twice HTTP/1.1", slow=1)
                time.sleep(1)
                state = json.loads(ask("GET /state HTTP/1.1").split(b"\r\n\r\n")[1])
                self.assertGreater(state[2], 20)
                for one in whole:
                    head, body = one.result().split(b"\r\n\r\n", 1)
                    self.assertIn(b"Content-Length: 12582912", head)
                    self.assertTrue(body == big, f"{len(body)} bytes")
                for one in chain:
                    data = one.result()
                    self.assertTrue(data.startswith(b"HTTP/1.1 200 OK\r\n"))
                    at = data.index(b"\r\n\r\n") + 4
                    self.assertTrue(data[at:at + len(big)] == big)
                    small, body, head, last, part = data[at + len(big):].split(b"\r\n\r\n", 3)[0], *data[at + len(big):].split(b"\r\n\r\n", 3)[1:], None
                    self.assertTrue(small.startswith(b"HTTP/1.1 200 OK\r\n") and body.startswith(b"smallHTTP/1.1 200 OK\r\n") and b"Content-Length: 12582912" in body)
                    self.assertTrue(head.startswith(b"HTTP/1.1 206 ") and b"Content-Range: bytes 1000000-9999999/12582912" in head)
                    self.assertTrue(last == big[1000000:10000000])
                self.assertTrue(twice.result().split(b"\r\n\r\n", 1)[1] == big[1:5000001])
            state = json.loads(ask("GET /state HTTP/1.1").split(b"\r\n\r\n")[1])
            self.assertEqual((state[4:17], state[20:]), ([0] * 13, [0, 0]))
            self.assertIn(b"Content-Length: 3221225472\r\n", ask("HEAD /huge.bin HTTP/1.1"))
            self.assertTrue(ask("GET /huge.bin HTTP/1.1\r\nRange: bytes=-5").endswith(b"\r\n\r\nends!"))
            # Somebody cuts the file while a client takes it. The answer ends, and the server goes on.
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                cut = pool.submit(ask, "GET /big.bin HTTP/1.1", slow=1)
                time.sleep(.5)
                os.truncate(site / "big.bin", 4 << 20)
                self.assertLess(len(cut.result()), 12 << 20)
            self.assertTrue(ask("GET /small.txt HTTP/1.1").endswith(b"small"))
            time.sleep(.3)
            self.assertEqual(self.descriptors(proc), before)

    def test_server_tells_what_it_did_itself(self):
        code = '''use http
fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/state" { return jsonResponse(200, toJson(poolState())) }
    if req.path == "/slow" { sleepMillis(20000) }
    if req.path == "/limit" {
        timeLimit(50)
        sleepMillis(20000)
    }
    if req.path == "/twice" && startStream(200, "text/plain") { startStream(200, "text/plain") }
    if req.path == "/early" { sendPart("x") }
    if req.path == "/large" { return Response { body: bytes(6000000, 65) } }
    if req.path == "/kind" { return Response { contentType: "a\\nb", body: "x" } }
    return Response { status: if req.path == "/status" { 99 } else { 200 }, body: "x" }
}
fn main() uses net, clock, console { print(listen(0)?) bufferLimit(2000000) serveHttp(handle, 3, 1) }'''
        with self.serving(code, errors=subprocess.PIPE) as (port, proc):
            def ask(path):
                with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                    client.sendall(b"GET %s?secret=1 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % path.encode())
                    return client.makefile("rb").read()
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                answers = list(pool.map(ask, ["/slow", "/status", "/kind", "/twice", "/early", "/limit"]))
            self.assertEqual([answer[9:12] for answer in answers], [b"504", b"500", b"500", b"200", b"500", b"504"])
            silent = []
            for _ in range(2):
                client = socket.socket()
                self.addCleanup(client.close)
                client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                client.connect(("127.0.0.1", port))
                client.sendall(b"GET /large HTTP/1.1\r\nHost: a\r\n\r\n")
                silent.append(client)
                time.sleep(.2)
            state = json.loads(ask("/state").split(b"\r\n\r\n")[1])
            self.assertEqual((state[3:10], state[11]), ([4, 0, 0, 0, 3, 0, 2], 1))
            os.kill(self.workers(proc)[0], signal.SIGKILL)
            time.sleep(.2)
            proc.terminate()
            errors = proc.stderr.read().decode()
        for line in ["GET /slow took longer than 1 s and was ended with the answer 504\n",
                     "app.duo:15: expected an answer with a status from 200 to 599, found 99\n  while answering GET /status\n",
                     'app.duo:15: a content type has only characters from the space to the ~, found "a\\nb"\n  while answering GET /kind\n',
                     "app.duo:9: this answer has started already\n  called from app.duo:15\n  while answering GET /twice\n",
                     "app.duo:10: sendPart needs startStream before it\n  called from app.duo:15\n  while answering GET /early\n",
                     "time limit over while running GET /limit\n",
                     "GET /large was cut off in the middle of its answer, because more than 2000000 bytes waited for slow clients, see bufferLimit\n",
                     "a worker without a request was ended from outside, perhaps because the system had no memory left\n"]:
            self.assertEqual(errors.count(line), 1, (line, errors))

    def test_http_dead_workers(self):
        code = '''use http
fn handle(req: Request) -> Response uses net { return jsonResponse(200, "true") }
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 6) }'''
        with self.serving(code) as (port, proc):
            time.sleep(.1)
            before, answers = self.descriptors(proc), collections.Counter()
            def flood(_):
                return [socket.create_connection(("127.0.0.1", port), timeout=5) for _ in range(60)]
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                for _ in range(40):
                    # Kill workers while they accept clients as fast as they can.
                    bursts = [pool.submit(flood, i) for i in range(4)]
                    while not all(burst.done() for burst in bursts):
                        for pid in self.workers(proc)[:2]:
                            with contextlib.suppress(ProcessLookupError):
                                os.kill(pid, signal.SIGKILL)
                    clients = [client for burst in bursts for client in burst.result()]
                    for client in clients:
                        with contextlib.suppress(ConnectionError):
                            client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
                    for client in clients:
                        # Nobody may wait in vain for a worker that has died.
                        with client, client.makefile("rb") as stream, contextlib.suppress(ConnectionError):
                            answers[stream.read()[9:12]] += 1
            self.assertGreater(answers[b"200"], 9000)
            time.sleep(.3)
            self.assertEqual(self.descriptors(proc), before)

    def test_supervisor_keeps_no_memory(self):
        """Every worker that ends leaves a line and nothing in the memory of the supervisor."""
        code = '''use http
fn handle(req: Request) -> Response { return Response { body: "x" } }
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 32) }'''
        for ending in (signal.SIGKILL, signal.SIGALRM):
            with self.subTest(ending), self.serving(code) as (_, proc):
                def held():
                    text = Path(f"/proc/{proc.pid}/smaps_rollup").read_text()
                    return int(re.search(r"Anonymous:\s+(\d+)", text)[1])
                ended = set()
                def end(count):
                    limit = len(ended) + count
                    while len(ended) < limit:
                        for pid in set(self.workers(proc)) - ended:
                            os.kill(pid, ending)
                            ended.add(pid)
                        time.sleep(.01)
                end(100)
                before = held()
                end(1000)
                self.assertLess(held() - before, 32)

    def test_websocket_ping(self):
        """The server asks a quiet client after 30 seconds and drops it 10 seconds later, unless it answers."""
        code = '''use http
use web
fn handle(req: Request) -> Response uses net {
    if openSocket(req, "a") { return Response { status: 200, contentType: "", body: "" } }
    return Response { status: 403 }
}
fn message(m: Message) uses net { sendSocket(m.socket, m.data) }
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 2, 5, message) }'''
        with self.serving(code) as (port, proc), open(f"/proc/{proc.pid}/mem", "r+b", 0) as memory:
            def words(place, n):
                memory.seek(place)
                return struct.unpack(f"<{n}q", memory.read(8 * n))
            # The memory that all processes of the pool share, with 16 words for each connection.
            def settled(asked):
                """Wait until both clients wait, so many of them for the answer to a ping."""
                end = time.monotonic() + 10
                while time.monotonic() < end:
                    entries = words(table + 4096, 16 * (words(table + 32, 1)[0] + 1))
                    if [entries[i + 9] != 0 for i in range(0, len(entries), 16) if entries[i] == 1 and entries[i + 3] == 6].count(True) == asked and entries[::16].count(1) == 2:
                        return
                    time.sleep(.01)
                self.fail("the server does not come to rest")
            def later(seconds):
                # The clock of the pool counts half seconds.
                now = words(table + 16, 1)[0]
                memory.seek(table + 16)
                memory.write(struct.pack("<q", now + 2 * seconds))
            (dumb, quiet, _), (good, answers, _) = self.join(port, "a"), self.join(port, "a")
            table = words(268438912, 1)[0]
            for client in dumb, good:
                client.settimeout(10)
            settled(0)
            later(31)
            self.assertEqual(self.next_frame(quiet), (9, b""))
            self.assertEqual(self.next_frame(answers), (9, b""))
            good.sendall(self.frame(10, b""))
            settled(1)
            later(11)
            self.assertEqual(quiet.read(), b"")
            good.sendall(self.frame(2, b"still here"))
            self.assertEqual(self.next_frame(answers), (2, b"still here"))
            dumb.close()
            good.close()

    def test_the_global_area_has_one_name_for_each_word(self):
        """Each address of the global area has one name, which some file uses, and stands under the file that owns it."""
        code = {file.name: re.sub(r"(?m)^\s*//.*", "", file.read_text()) for file in runtime.files()}
        table = (ROOT / "src/core/globals.duo").read_text()
        del code["globals.duo"]
        addresses = []
        for part in table.split("\n\n")[1:]:
            owner, *words = part.strip().split("\n")
            for word in words:
                name, address = re.fullmatch(r"const (__[A-Z_]+) = (\d+) // .+", word).groups()
                users = [file for file, text in code.items() if re.search(rf"\b{name}\b", text)]
                with self.subTest(name=name):
                    if owner == "// Several files": self.assertGreater(len(users), 1)
                    else: self.assertEqual(["// " + user for user in users], [owner])
                addresses.append(address)
        self.assertEqual(len(addresses), len(set(addresses)))
        # The compiler has its own words behind them, for the variables that a function behind => changes.
        last = max(re.findall(r"= (\d+) // (?:([\d,]+) bytes)?", table), key=lambda word: int(word[0]))
        handed = int(re.search(r"const HANDED_WORDS = (\d+)", (ROOT / "src/given.duo").read_text())[1])
        self.assertLessEqual(int(last[0]) + int((last[1] or "8").replace(",", "")), handed)
        # The same numbers also stand for sizes, such as 256 MiB, but never behind these words.
        for file, text in code.items():
            self.assertNotRegex(text, r"__(?:word|store|bump)\(26[89]\d{6}\b", file)

    def test_places_in_the_files_of_the_runtime(self):
        """An error in the runtime names its file and the line there, and a missing file is one too."""
        shutil.copytree(ROOT / "src", self.dir / "src")
        maps = self.dir / "src/core/maps.duo"
        good = maps.read_text()
        def error():
            return subprocess.run([DUO, "bootstrap", "src/compiler.duo", "src/core", "-o", "next"], cwd=self.dir, capture_output=True, text=True).stderr
        maps.write_text(good.replace("__word(", "__wort(", 1))
        row = good[:good.index("__word(")].count("\n") + 1
        self.assertRegex(error(), rf"^src/core/maps.duo:{row}:\d+  E205  the runtime has no operation __wort")
        maps.unlink()
        self.assertEqual(error(), "src/core/maps.duo:1:1  E112  cannot open source, no such file or folder\n")

    def test_death_while_a_client_comes_in(self):
        """A worker that dies while it takes in the client with the highest number leaves no connection behind."""
        root = Path(DUO).parent
        core = runtime.source(root)
        begin = core.index("fn __httpAdmit(")
        at = core.index("two owners", begin)
        at = core.index("\n", at) + 1
        self.assertLess(at, core.index("\n}\n", begin))
        folder = Path(self.dir)
        # In this runtime a worker rests for a moment as soon as it owns the connection.
        (folder / "core.duo").write_text(core[:at] + "    __pause(500000000)\n" + core[at:])
        subprocess.run([DUO, "bootstrap", "src/compiler.duo", folder / "core.duo", "-o", folder / "duo"], cwd=root, check=True, stdout=subprocess.DEVNULL, timeout=60)
        (folder / "app.duo").write_text('''use http
fn handle(req: Request) -> Response { return Response { status: 200, contentType: "", body: "x" } }
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 2) }''')
        subprocess.run([folder / "duo", "build", folder / "app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL, timeout=60)
        with subprocess.Popen([folder / "app", "0"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            port = int(proc.stdout.readline())
            with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
                time.sleep(.2)
                for pid in self.workers(proc): os.kill(pid, signal.SIGKILL)
                with contextlib.suppress(ConnectionError): self.assertEqual(client.recv(100), b"")
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as client:
                client.request("GET", "/")
                self.assertEqual(client.getresponse().read(), b"x")
            proc.terminate()
            self.assertEqual(proc.wait(timeout=12), 0)

    def test_ping_behind_what_waits(self):
        """A ping can stand behind much that a slow client still takes. The time for the answer begins behind it."""
        code = '''use http
use web
fn handle(req: Request) -> Response uses net {
    if openSocket(req, "a") { return Response { status: 200, contentType: "", body: "" } }
    return Response { status: 403 }
}
fn message(m: Message) uses net { sendSocket(m.socket, bytes(parseInt(m.data.asText()).getOr(0), 97)) }
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 2, 5, message) }'''
        size = 200000
        with self.serving(code) as (port, proc), open(f"/proc/{proc.pid}/mem", "r+b", 0) as memory:
            words, later = self.clock(memory)
            known = lambda client: self.known(port, client)
            steady, dumb, stuck = clients = [self.join(port, "a", buffer=4096)[:2] for _ in range(3)]
            def take(n):
                """Both read in turns, so that neither of them stands still for long when the machine is busy."""
                for part in [2000] * (n // 2000) + [n % 2000]:
                    for _, stream in (steady, dumb): self.assertEqual(len(stream.read(part)), part)
            for client, _ in clients: client.sendall(self.frame(1, b"%d" % size))
            time.sleep(.5)
            later(31)
            for taken in range(3):
                # All of them are silent, and two take a part of what stands in front of the ping.
                take(30000)
                time.sleep(.3)
                later(11)
                table = words(268438912, 1)[0]
                cut = f"round {taken}, clients cut as slow {words(table + 1040, 1)[0]}, for memory {words(table + 1048, 1)[0]}, silent {words(table + 1072, 1)[0]}"
                self.assertEqual([known(client) for client, _ in clients], [True, True, False], cut)
            for client, _ in (steady, dumb): client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            take(size + 10 - 90000)
            for _, stream in (steady, dumb): self.assertEqual(self.next_frame(stream), (9, b""))
            steady[0].sendall(self.frame(10, b""))
            time.sleep(.3)
            # The rest of it went quickly, so there is one more look, and then the one without an answer has to go.
            later(11)
            later(11)
            self.assertEqual([known(client) for client, _ in clients], [True, False, False])
            self.assertEqual(dumb[1].read(), b"")
            self.assertEqual(words(words(268438912, 1)[0] + 1072, 1), (2,))
            steady[0].sendall(self.frame(1, b"5"))
            # When half a minute has passed until here, the next ping is there already.
            answer = self.next_frame(steady[1])
            self.assertEqual(self.next_frame(steady[1]) if answer == (9, b"") else answer, (2, b"aaaaa"))

    def test_slow_clients_get_the_end(self):
        """The last answer reaches a client that takes it slowly and goes on sending meanwhile, with TLS and without."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        code = '''use http
use https
use web
fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/ws" && openSocket(req, "a") { return Response { body: "" } }
    if req.path == "/crash" { assert(false) }
    if req.path == "/sleep" { sleepMillis(9000) }
    if req.path == "/wrong" { return Response { status: 1000 } }
    if req.path == "/stream" { startStream(200, "text/plain") }
    return Response { contentType: "text/plain", body: bytes(parseInt(requestQuery()).getOr(0), 97) }
}
fn message(m: Message) uses net {
    sendSocket(m.socket, bytes(300000, 98))
    closeSocket(m.socket, 4001)
}
fn main() uses net, args, files, console, clock, random {
    if argCount() > 1 { useCertificate(arg(1), arg(2))? }
    print(listen(0)?)
    serveHttp(handle, 4, 1, message)
}'''
        get = lambda path, *more: "\r\n".join([f"GET {path} HTTP/1.1", "Host: a", *more, "", ""]).encode()
        body = b"a" * 300000
        upgrade = get("/ws", "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==")
        cases = {
            "last answer": (get("/?300000", "Connection: close"), body),
            "stream": (b"GET /stream?300000 HTTP/1.0\r\n\r\n", body),
            "refused body": (get("/?300000") + b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 5000000\r\n\r\n", b"Payload Too Large"),
            "broken request": (get("/?300000") + b"nothing\r\n\r\n", b"Bad Request"),
            "worker over its time": (get("/?300000") + get("/sleep"), b"Gateway Timeout"),
            "worker with a mistake": (get("/?300000") + get("/crash"), b"Internal Server Error"),
            "wrong answer": (get("/?300000") + get("/wrong"), b"Internal Server Error"),
            "closed WebSocket": (upgrade + self.frame(1, b"x"), b"b" * 300000 + b"\x88\x02" + struct.pack(">H", 4001)),
        }
        @contextlib.contextmanager
        def connected(port, buffer):
            with socket.socket() as client:
                if buffer: client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
                client.settimeout(10)
                client.connect(("127.0.0.1", port))
                # Without the goodbye of TLS the end is an error.
                with context.wrap_socket(client, server_hostname="localhost", suppress_ragged_eofs=False) if secure else client as client: yield client
        def slowly(port, first, stop=None):
            """Take 100 KB in a second and send a byte three times meanwhile."""
            with connected(port, 4096) as client:
                client.sendall(first)
                got, sent = b"", time.monotonic()
                try:
                    while data := client.recv(2000):
                        got += data
                        time.sleep(.02)
                        if time.monotonic() - sent > .3:
                            sent = time.monotonic()
                            client.sendall(b"\x89\x80abcd" if first.startswith(b"GET /ws") else b"x")
                        if stop and len(got) > 20000:
                            stop = stop()
                except OSError as reason: return f"{len(got)} bytes and then {reason}"
                return got
        lost = {}
        for secure in (False, True):
            files = ("good.pem", "good.key") if secure else ()
            with self.serving(code, *files) as (port, proc):
                time.sleep(.2)
                before = self.descriptors(proc)
                with concurrent.futures.ThreadPoolExecutor(8) as many:
                    results = {name: many.submit(slowly, port, first) for name, (first, _) in cases.items()}
                for name, (_, end) in cases.items():
                    got = results[name].result()
                    if isinstance(got, str) or not got.endswith(end): lost[name, secure] = got if isinstance(got, str) else f"{len(got)} bytes, the last ones {got[-30:]}"
                # Who sends a whole refused body before it reads must get its answer, too.
                with connected(port, 0) as client:
                    try:
                        client.sendall(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 50000000\r\n\r\n" + bytes(50000000))
                        if b"413 Payload" not in client.recv(1000): lost["upload", secure] = "another answer"
                    except OSError as reason: lost["upload", secure] = str(reason)
                end = time.monotonic() + 8
                while self.descriptors(proc) > before and time.monotonic() < end: time.sleep(.1)
                self.assertEqual(self.descriptors(proc), before)
                # A server that stops lets them finish, although they are idle for it.
                got = slowly(port, get("/?300000"), proc.terminate)
                # A second signal behind its work would end the program in the usual way.
                proc.wait(timeout=12)
                if isinstance(got, str) or not got.endswith(body): lost["stop", secure] = got if isinstance(got, str) else f"{len(got)} bytes"
        self.assertFalse(lost, "\n".join(f"{name}: {what}" for name, what in lost.items()))

    def test_refused_upload_with_busy_workers(self):
        """While no worker has time, a client that still sends its refused body does not lose the answer."""
        code = '''use http
fn handle(req: Request) -> Response uses clock {
    sleepMillis(5000)
    return Response { body: "slept" }
}
fn main() uses net, console, clock { print(listen(0)?) serveHttp(handle, 1) }'''
        with self.serving(code) as (port, _), socket.create_connection(("127.0.0.1", port), 10) as upload, \
             socket.create_connection(("127.0.0.1", port), 10) as other:
            upload.sendall(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 9000000\r\n\r\n")
            time.sleep(.2)
            other.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
            for _ in range(40):
                time.sleep(.1)
                upload.sendall(b"x" * 1000)
            self.assertTrue(upload.recv(1000).endswith(b"Payload Too Large"))
            self.assertTrue(other.recv(1000).endswith(b"slept"))

    def test_end_of_slow_clients_has_limits(self):
        """Behind the last answer a client stays as long as it takes something, but it cannot stay by sending or by waiting."""
        code = '''use http
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" && openSocket(req, requestQuery()) { return Response { body: "" } }
    return Response { body: bytes(parseInt(requestQuery()).getOr(0), 97) }
}
fn message(m: Message) uses net {
    for s in sockets("quiet") {
        sendSocket(s, bytes(200000, 98))
        closeSocket(s, 4001)
    }
}
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 3, 5, message) }'''
        ask = lambda size, more="": f"GET /?{size} HTTP/1.1\r\nHost: a\r\n{more}\r\n".encode()
        with self.serving(code) as (port, proc), open(f"/proc/{proc.pid}/mem", "r+b", 0) as memory:
            words, later = self.clock(memory)
            def client(data):
                one = socket.socket()
                self.addCleanup(one.close)
                one.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                one.settimeout(10)
                one.connect(("127.0.0.1", port))
                one.sendall(data)
                return one
            def take(one, size):
                got = b""
                while len(got) < size and (data := one.recv(size - len(got))): got += data
                return got
            last = "Connection: close\r\n"
            steady, stuck, done, idle = [client(ask(size, more)) for size, more in ((200000, last), (200000, last), (5, last), (200000, ""))]
            quiet, stream, _ = self.join(port, "quiet", buffer=4096)
            other, answers, _ = self.join(port, "other")
            for one, frames in (quiet, stream), (other, answers):
                one.sendall(self.frame(9, b"here"))
                self.assertEqual(self.next_frame(frames), (10, b"here"))
            other.sendall(self.frame(1, b"close the quiet one"))
            time.sleep(.3)
            later(3)
            # The answer has arrived and nothing follows, so it is of no use that the client keeps the connection.
            self.assertEqual([self.known(port, one) for one in (steady, stuck, done, idle, quiet)], [True, True, False, True, True])
            # Smaller steps than the limit of 10 seconds, because a busy machine needs time of its own.
            for part in range(5):
                self.assertEqual((len(take(steady, 12000)), len(stream.read(12000))), (12000, 12000))
                steady.sendall(b"x")
                if part == 0: stuck.sendall(b"x")
                time.sleep(.2)
                later(5)
            self.assertEqual((self.known(port, steady), self.known(port, stuck)), (True, False))
            self.assertEqual(words(words(268438912, 1)[0] + 1040, 1), (1,))
            self.assertTrue(take(steady, 300000).endswith(b"a" * 1000))
            # The time of a closed WebSocket is over now, and later that of an idle client. Both have not taken all yet.
            def sends(one):
                self.assertTrue(self.known(port, one))
                for _ in range(2):
                    one.sendall(b"\x89\x80abcd")
                    time.sleep(.1)
            sends(quiet)
            self.assertTrue(stream.read().endswith(b"b" * 1000 + b"\x88\x02" + struct.pack(">H", 4001)))
            later(45)
            sends(idle)
            self.assertTrue(take(idle, 300000).endswith(b"a" * 1000))
            # Sending alone keeps nobody here for more than ten seconds, and nobody has to go before that.
            flood = client(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 9000000\r\n\r\n")
            def send():
                with contextlib.suppress(OSError):
                    while True:
                        flood.sendall(b"x" * 100)
                        time.sleep(.01)
            many = threading.Thread(target=send)
            many.start()
            time.sleep(.3)
            tick = lambda: words(words(268438912, 1)[0] + 16, 1)[0]
            start = before = tick()
            while self.known(port, flood) and before < start + 60:
                before = tick()
                later(1)
            many.join()
            self.assertIn(before - start, range(14, 30))

    def test_http_websocket(self):
        code = '''use http
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" && sameOrigin() && openSocket(req, requestQuery()) { return Response { status: 200, contentType: "", body: "hello" } }
    return Response { status: 403, contentType: "", body: "" }
}
fn message(m: Message) uses net {
    if m.text && m.data.asText() == "leave" { closeSocket(m.socket, 4001) return }
    if m.text { for s in sockets(m.tag) { sendSocket(s, m.tag + ":" + m.data.asText()) } } else { sendSocket(m.socket, m.data) }
}
fn main() uses net, args, console { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 3, 5, message) }'''
        frame, read = self.frame, self.next_frame
        with self.serving(code) as (port, proc):
            a, fa, head = self.join(port, "red")
            self.assertIn(b"101", head.split(b"\r\n")[0])
            self.assertIn(b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", head)
            b, fb, _ = self.join(port, "red", "Origin: http://a")
            c, fc, _ = self.join(port, "blue")
            self.assertIn(b"403", self.join(port, "red", "Origin: http://evil")[2])
            for client, stream in (a, fa), (b, fb), (c, fc): self.enter(client, stream, b"hello")
            a.sendall(frame(1, b"one ", 0) + frame(9, b"ping") + frame(0, b"two"))
            self.assertEqual(read(fa), (10, b"ping"))
            for stream in (fa, fb):
                self.assertEqual(read(stream), (1, b"red:one two"))
            c.sendall(frame(2, b"\xff" * 5000))
            self.assertEqual(read(fc), (2, b"\xff" * 5000))
            b.sendall(frame(1, b"leave"))
            self.assertEqual(read(fb), (8, struct.pack(">H", 4001)))
            c.sendall(frame(1, b"\xff"))
            self.assertEqual(read(fc)[1][:2], struct.pack(">H", 1007))
            proc.terminate()
            self.assertEqual(read(fa), (8, struct.pack(">H", 1001)))
            proc.wait(timeout=12)

    def test_sockets_that_use_every_descriptor(self):
        """Half messages of WebSockets take a file each. Together with their connections they stop no worker."""
        code = """use http
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" { openSocket(req, "a") }
    return Response { body: "here" }
}
fn message(m: Message) uses net { sendSocket(m.socket, m.data) }
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 2, 30, message) }"""
        with self.serving(code, limit=256) as (port, proc):
            def ask():
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as answer: return answer.read()
            self.assertEqual(ask(), b"here")
            before = self.descriptors(proc)
            many = [self.join(port, "a")]
            while many[-1][2].startswith(b"HTTP/1.1 101"): many.append(self.join(port, "a"))
            self.assertGreater(len(many), 100)
            for client, _, _ in many:
                if self.descriptors(proc) >= 256: break
                # Meanwhile the server drops some of them.
                with contextlib.suppress(OSError): client.sendall(b"\x02\x81\0\0\0\0a")
                time.sleep(.004)
            silent = [socket.create_connection(("127.0.0.1", port)) for _ in range(8)]
            for _ in range(20): self.assertEqual(ask(), b"here")
            for client, stream, _ in many: stream.close()
            for client in [client for client, _, _ in many] + silent: client.close()
            time.sleep(.5)
            self.assertEqual(ask(), b"here")
            time.sleep(.2)
            self.assertEqual(self.descriptors(proc), before)

    def test_workers_killed_while_they_connect(self):
        """A connection that a killed worker was just opening, reserving or accepting is closed."""
        code = """use http
use client
fn handle(req: Request) -> Response uses net, connect, clock {
    let port = parseInt(requestQuery()).getOr(0)
    var a = bytes(16)
    a[0] = 2
    a[2] = port / 256
    a[3] = port % 256
    a[4] = 127
    a[7] = 1
    let own = openListener("127.0.0.1", 0).getOr(0)
    var b = a.slice(0, 16)
    b[2] = listenerPort(own) / 256
    b[3] = listenerPort(own) % 256
    for i in 0..3000 {
        var id = keptConnection("db", 2, 1000).getOr(0)
        if id == 0 { id = openConnection(a, false, "db", 1000).getOr(0) }
        if id != 0 { let _closed = closeConnection(id) }
        let other = openConnection(b, false, "", 1000).getOr(0)
        if other != 0 { let _closed = closeConnection(other) }
        match acceptConnection(own).getOr(None) { Some(found) { let _closed = closeConnection(found) } None {} }
    }
    return Response { body: "done" }
}
fn main() uses net, console, connect, clock { print(listen(0)?) serveHttp(handle, 4, 30) }"""
        with socket.create_server(("127.0.0.1", 0), backlog=512) as target, self.serving(code) as (port, proc):
            over, quiet = threading.Event(), threading.Event()

            def take():
                while not quiet.is_set():
                    with contextlib.suppress(OSError): target.accept()[0].close()

            def load():
                while not over.is_set():
                    with contextlib.suppress(OSError, http.client.HTTPException), urllib.request.urlopen(f"http://127.0.0.1:{port}/?{target.getsockname()[1]}", timeout=5) as answer: answer.read()
            target.settimeout(.2)
            time.sleep(.2)
            before = self.descriptors(proc)
            threads = [threading.Thread(target=work) for work in (take, load, load, load, load)]
            for thread in threads: thread.start()
            chance, end = random.Random(3), time.monotonic() + 6
            while time.monotonic() < end:
                time.sleep(chance.random() * .006)
                if workers := self.workers(proc):
                    with contextlib.suppress(ProcessLookupError): os.kill(chance.choice(workers), signal.SIGKILL)
            over.set()
            # Right after a kill the number can be right for a moment while requests still wait for a worker.
            for thread in threads[1:]: thread.join()
            end = time.monotonic() + 40
            while self.descriptors(proc) != before and time.monotonic() < end: time.sleep(.1)
            quiet.set()
            threads[0].join()
            self.assertEqual(self.descriptors(proc), before)

    def test_messages_give_no_orders_to_a_terminal(self):
        code = """use http
fn handle(req: Request) -> Response uses net {
    assert(req.path == "/type", req.body.asText())
    return Response { contentType: req.body.asText(), body: "" }
}
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 1, 30) }"""
        with tempfile.TemporaryFile("w+b") as errors, self.serving(code, errors=errors) as (port, _):
            for path, body in (("/type", "a\x9b31mred\x7f\x1b\u00e4"), ("/lines", "one\ntwo\x1b[1m\r")):
                with self.assertRaises(urllib.error.HTTPError) as found: urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", data=body.encode())
                found.exception.close()
            errors.seek(0)
            text = errors.read().decode()
        self.assertEqual([c for c in text if c != "\n" and (ord(c) < 32 or 126 < ord(c) < 160)], [])
        self.assertIn("found \"a??31mred?\\u001b\u00e4\"\n", text)
        self.assertIn("assertion failed: one\ntwo?[1m? (", text)

    def test_servers_that_start_together_on_one_socket(self):
        """Between bind and listen a new server looks like a dead one, so the folder is locked meanwhile."""
        app = self.build("use http\nfn main() uses net, args, console { print(listenOn(arg(0), 0)?) }")
        with tempfile.TemporaryDirectory() as tmp:
            def start(address="unix:" + tmp + "/s"): return subprocess.run([app, address], cwd=tmp, capture_output=True, text=True, timeout=10)
            for address in ("unix:" + tmp + "/s", "unix:s"):
                self.assertEqual(start(address).stdout, "0\n")
                folder = os.open(tmp, os.O_RDONLY)
                try:
                    fcntl.flock(folder, fcntl.LOCK_EX)
                    old = os.stat(tmp + "/s").st_ino
                    self.assertIn("another program holds a lock on its folder", start(address).stderr)
                    self.assertEqual(os.stat(tmp + "/s").st_ino, old)
                    with concurrent.futures.ThreadPoolExecutor(1) as pool:
                        waiting = pool.submit(start, address)
                        time.sleep(.3)
                        self.assertFalse(waiting.done())
                        fcntl.flock(folder, fcntl.LOCK_UN)
                        self.assertEqual(waiting.result().stdout, "0\n")
                finally: os.close(folder)
            os.chmod(tmp, 0o300)
            self.assertEqual(start().stdout, "0\n")
            os.chmod(tmp, 0o700)

    def test_slow_sockets_hold_up_nobody(self):
        code = r'''use http
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" && openSocket(req, requestQuery()) { return Response { body: "hello" } }
    return jsonResponse(200, toJson(poolState()))
}
fn part(n: Int, size: Int) -> Bytes { return intText(n) + ":" + bytes(size, 65 + n % 26) }
fn message(m: Message) uses net, console {
    let words = m.data.asText().split(" ")
    let n = parseInt(words[1]).getOr(0)
    if words[0] == "all" { for s in sockets(m.tag) { sendSocket(s, part(n, 100000)) } }
    if words[0] == "me" { for i in 0..n { sendSocket(m.socket, part(i, 1000000)) } }
    if words[0] == "end" { for s in sockets("slow") { print(socketBacklog(s) > 1000000 && socketBacklog(s + 4294967296) == 0 && closeSocket(s, 4002)) } }
    if words[0] == "die" { assert(sendSocket(m.socket, part(1, 5000000)) && n == 0, "over") }
}
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 3, 30, message) }'''
        frame, read = self.frame, self.next_frame
        def part(n, size): return 2, b"%d:" % n + bytes([65 + n % 26]) * size
        with tempfile.TemporaryFile("w+") as errors, self.serving(code, errors=errors) as (port, proc):
            time.sleep(.1)
            before = self.descriptors(proc)
            slow = [self.join(port, "slow", buffer=4096) for _ in range(3)]
            quick = [self.join(port, "slow") for _ in range(2)]
            for client, stream, _ in slow + quick: self.enter(client, stream, b"hello")
            start = time.monotonic()
            for i in range(80):
                quick[0][0].sendall(frame(1, b"all %d" % i))
                for _, stream, _ in quick: self.assertEqual(read(stream), part(i, 100000))
            self.assertLess(time.monotonic() - start, 4)
            # Everything that waits comes in front of the end.
            quick[0][0].sendall(frame(1, b"end 0"))
            for _, stream, _ in slow[1:]:
                for i in range(80): self.assertEqual(read(stream), part(i, 100000))
                self.assertEqual((read(stream), stream.read()), ((8, struct.pack(">H", 4002)), b""))
            # A function that sends its own client more than it takes waits for it.
            own, stream, _ = self.join(port, "own", buffer=65536)
            read(stream)
            own.sendall(frame(1, b"me 40") + frame(1, b"me 1"))
            for i in [*range(40), 0]:
                self.assertEqual(read(stream), part(i, 1000000))
                time.sleep(.02)
            # Its worker ends, but not what it has sent before.
            own.sendall(frame(1, b"die 1"))
            time.sleep(.5)
            self.assertEqual((read(stream), read(stream), stream.read()), (part(1, 5000000), (8, struct.pack(">H", 1011)), b""))
            # The first one has taken nothing for more than ten seconds.
            time.sleep(max(0, start + 14 - time.monotonic()))
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as answer: state = json.loads(answer.read())
            self.assertEqual((state[0], state[2], state[3:17]), (3, 3, [1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0]))
            for client, stream, _ in [*slow, *quick]:
                stream.close()
                client.close()
            time.sleep(.3)
            self.assertEqual(self.descriptors(proc), before)
            self.assertEqual([proc.stdout.readline() for _ in range(5)], [b"true\n"] * 3 + [b"false\n"] * 2)
            errors.seek(0)
            self.assertRegex(errors.read(), r"^app\.duo:14: assertion failed: over\n  called from app\.duo:16\n  while answering a message from own\n$")

    def test_limit_for_slow_sockets(self):
        code = r'''use http
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" && openSocket(req, requestQuery()) { return Response { body: "hello" } }
    if req.path == "/late" { bufferLimit(5000000) }
    if req.path == "/body" { bodyLimit(5000000) }
    return jsonResponse(200, toJson(poolState()))
}
fn message(m: Message) uses net { for s in sockets("all") { sendSocket(s, bytes(100000 * (1 + sockets("some").len))) } }
fn main() uses net, console { print(listen(0)?) bufferLimit(3000000) serveHttp(handle, 3, 30, message) }'''
        with tempfile.TemporaryFile("w+") as errors, self.serving(code, errors=errors) as (port, proc):
            first = self.join(port, "all", buffer=4096)
            sender = self.join(port, "all")
            def send(times):
                for _ in range(times):
                    sender[0].sendall(self.frame(1, b"x"))
                    self.assertEqual(self.next_frame(sender[1])[0], 2)
            for client, stream, _ in first, sender: self.enter(client, stream, b"hello")
            # The system takes up to 4 MB for each connection. Whatever it takes, the first
            # client gets too much for the limit, and the second one, which comes later, does not.
            send(45)
            second = self.join(port, "all", buffer=4096)
            self.enter(*second[:2], b"hello")
            send(29)
            for path in ("late", "body"):
                with self.assertRaises(urllib.error.HTTPError): urllib.request.urlopen(f"http://127.0.0.1:{port}/{path}")
            # One worker may still close the connection of the last answer.
            until = time.monotonic() + 5
            state = [0] * 12
            while state[2] != 3 and time.monotonic() < until:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as answer: state = json.loads(answer.read())
            self.assertEqual((state[2], state[11]), (3, 1))
            for _ in range(29): self.assertEqual(self.next_frame(second[1]), (2, bytes(100000)))
            errors.seek(0)
            # Another worker writes about the client, perhaps later.
            lost = 'a WebSocket client with the tag "all" lost its connection, because more than 3000000 bytes waited for slow clients, see bufferLimit\n'
            written = errors.read()
            self.assertEqual(written.count(lost), 1, written)
            self.assertEqual(written.replace(lost, ""), "app.duo:5: bufferLimit belongs in main, before serveHttp\n  called from app.duo:10\n  while answering GET /late\napp.duo:6: bodyLimit belongs in main, before serveHttp\n  called from app.duo:10\n  while answering GET /body\n")

    def test_web_files(self):
        code = '''use http
use web
fn handle(req: Request) -> Response uses net, files {
    match staticFile(if req.path == "/status" { "/proc/self" } else { "site" }, req) { Some(file) { return file } None { return Response { status: 404, body: "none" } } }
}
fn main() uses net, args, console, files { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 2) }'''
        page = b"<p>hello</p>" * 200
        (self.dir / "site/deep").mkdir(parents=True)
        (self.dir / "site/index.html").write_bytes(page)
        (self.dir / "site/deep/a b.txt").write_bytes(b"0123456789")
        (self.dir / "secret").write_bytes(b"secret")
        with self.serving(code) as (port, proc):
            def ask(path, method="GET", **headers):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.request(method, path, headers={k.replace("_", "-"): v for k, v in headers.items()})
                    res = conn.getresponse()
                    return res.status, res.headers, res.read()
                finally:
                    conn.close()
            status, head, body = ask("/")
            self.assertEqual((status, body, head["Content-Type"]), (200, page, "text/html; charset=utf-8"))
            tag, date = head["ETag"], head["Last-Modified"]
            self.assertEqual(ask("/", If_None_Match=tag)[0], 304)
            self.assertEqual(ask("/", If_Modified_Since=date)[0], 304)
            self.assertEqual(ask("/", If_None_Match='"other"', If_Modified_Since=date)[0], 200)
            status, head, body = ask("/", Accept_Encoding="gzip")
            self.assertEqual((status, head["Content-Encoding"], gzip.decompress(body)), (200, "gzip", page))
            self.assertIn("accept-encoding", head["Vary"].lower())
            status, head, body = ask("/deep/a%20b.txt", Range="bytes=2-4")
            self.assertEqual((status, head["Content-Range"], body), (206, "bytes 2-4/10", b"234"))
            self.assertEqual(ask("/deep/a%20b.txt", Range="bytes=50-")[0], 416)
            self.assertEqual(ask("/deep/a%20b.txt", Range="bytes=2-4", If_Range='"old"')[2], b"0123456789")
            status, head, body = ask("/", "HEAD")
            self.assertEqual((status, head["Content-Length"], body), (200, str(len(page)), b""))
            for path in ["/../secret", "/%2e%2e/secret", "/deep/..%2f..%2fsecret", "/.hidden", "/deep%5c..", "/%00", "/%zz"]:
                self.assertEqual(ask(path)[::2], (404, b"none"), path)
            # Nobody can tell the size and the time of this one. It goes out as it is, and no later request can refer to it.
            for more in ({}, {"Range": "bytes=2-4"}, {"Accept_Encoding": "gzip"}):
                status, head, body = ask("/status", **more)
                self.assertEqual((status, body[:5], head["ETag"], head["Last-Modified"], head["Accept-Ranges"]), (200, b"Name:", None, None, None))

    def test_outgoing_requests(self):
        opened, seen = [], collections.Counter()
        def talk(client):
            with client, client.makefile("rb") as stream:
                while line := stream.readline():
                    size = 0
                    while (field := stream.readline()) not in (b"\r\n", b""):
                        if field.lower().startswith(b"content-length:"):
                            size = int(field.split(b":")[1])
                    body, path = stream.read(size), line.split()[1].decode()
                    seen[path] += 1
                    if path == "/chunks":
                        client.sendall(b"HTTP/1.1 200 OK\r\nX-Tag: yes\r\nTransfer-Encoding: chunked\r\n\r\n5;a=b\r\nhello\r\n6\r\n world\r\n0\r\nX: y\r\n\r\n")
                    elif path == "/slow":
                        time.sleep(1.5)
                        return
                    elif path == "/bad":
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nContent-Length: 4\r\n\r\nabcd")
                    elif path == "/cut":
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nabc")
                        return
                    else:
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
        with self.listener(64) as server:
            def accept():
                with contextlib.suppress(OSError):
                    while True:
                        client = server.accept()[0]
                        opened.append(1)
                        threading.Thread(target=talk, args=(client,), daemon=True).start()
            threading.Thread(target=accept, daemon=True).start()
            base = f"http://127.0.0.1:{server.getsockname()[1]}"
            code = '''use http
use client
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    let url = requestHeader("X-Url")
    let ask = FetchRequest { method: "POST", url: url, headers: emptyList<Text>(), body: req.body, timeoutMillis: 600, maxBytes: 100000, gateway: "", roots: "" }
    match fetch(ask) {
        Ok(a) { return Response { status: a.status, contentType: "", body: fetchedHeader(a, "x-tag") + a.body.asText() } }
        Err(e) { return Response { status: 502, contentType: "", body: e } }
    }
}
fn main() uses net, args, console, connect, files, clock, random { print(listen(parseInt(arg(0))?)?) waitLimit(0) serveHttp(handle, 4) }'''
            with self.serving(code) as (port, proc):
                def ask(path, body=b""):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    try:
                        conn.request("POST", "/", body, headers={"X-Url": path if "://" in path else base + path})
                        res = conn.getresponse()
                        return res.status, res.read()
                    finally:
                        conn.close()
                with concurrent.futures.ThreadPoolExecutor(8) as pool:
                    got = list(pool.map(lambda i: ask("/echo", b"n%d" % i), range(400)))
                self.assertEqual(got, [(200, b"n%d" % i) for i in range(400)])
                self.assertLessEqual(len(opened), 4)
                self.assertEqual(ask("/chunks"), (200, b"yeshello world"))
                for path in ("/bad", "/cut", "/slow"):
                    self.assertEqual(ask(path)[0], 502, path)
                self.assertEqual(seen["/slow"], 1)
                self.assertEqual(ask("http://127.0.0.1:1/")[1], b"connection refused: 127.0.0.1:1")
                self.assertEqual(ask("https://127.0.0.1:1/")[1], b"connection refused: 127.0.0.1:1")
                self.assertEqual(ask(base + "/a\tb")[0], 502)

    def test_headers_of_requests_and_responses(self):
        """fetch() writes some headers itself, and it reads what servers really send."""
        heads, answers = [], {}
        def talk(client):
            with client.makefile("rb") as stream:
                while line := stream.readline():
                    head = [line]
                    while (field := stream.readline()) not in (b"\r\n", b""):
                        head.append(field)
                    heads.append(b"".join(head).decode())
                    client.sendall(answers.get(line.split()[1].decode(), b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"))
        app = self.build('''use client
record Ask { url: Text, method: Text = "GET", headers: List<Text> = [], maxBytes: Int = 1000 }
record Got { status: Int = 0, headers: List<Text> = [], body: Text = "", reason: Text = "" }
fn main() uses args, console, connect, files, clock, random {
    let ask = fromJson<Ask>(arg(0))?
    match fetch(FetchRequest { url: ask.url, method: ask.method, headers: ask.headers, maxBytes: ask.maxBytes, timeoutMillis: 3000 }) {
        Ok(a) { print(toJson(Got { status: a.status, headers: a.headers, body: a.body.asText() })) }
        Err(reason) { print(toJson(Got { reason: reason })) }
    }
}''')
        with self.listening(talk) as port:
            place = f"127.0.0.1:{port}"
            def ask(path, **more):
                heads.clear()
                return json.loads(self.run_app(app, json.dumps({"url": path if "/" not in path[:1] else f"http://{place}{path}", **more}))[0])
            ask("/a")
            self.assertEqual(heads, [f"GET /a HTTP/1.1\r\nHost: {place}\r\nUser-Agent: Duoryn\r\n"])
            ask("/a", method="POST", headers=["X-A: 1", "user-agent: me", "HOST: shop.example", "Expect: 100-continue"])
            self.assertEqual(heads, ["POST /a HTTP/1.1\r\nHOST: shop.example\r\nX-A: 1\r\nuser-agent: me\r\nExpect: 100-continue\r\nContent-Length: 0\r\n"])
            shape = 'expected a header such as "Accept: text/plain", found a line without a name and a colon'
            for headers, reason in (([f"{name}: 5"], f"fetch() takes care of the header {name}, leave it out") for name in ("Content-Length", "transfer-encoding", "Connection", "Upgrade", "TE", "Trailer", "Keep-Alive")):
                self.assertEqual(ask("/a", headers=headers)["reason"], reason)
            for headers, reason in ((["Host: a", "host: b"], "a request has only one header Host"), (["none"], shape), ([": x"], shape),
                                    (["X-A: 1", "A b: c"], 'the name of a header has no blanks and only ASCII characters, found "A b"'),
                                    (["Authorization: Bearer secret\n"], "the header Authorization has a line break or another control character at position 28")):
                self.assertEqual(ask("/a", headers=headers), {"status": 0, "headers": [], "body": "", "reason": reason})
                self.assertEqual(heads, [])
            for url, reason in (("http://a/b c", "a URL has only ASCII characters and no blanks, write the one at position 10 with urlEncode() of the module web"),
                                ("http:///a", "the URL names no host"), ("http://unix:app.sock/", 'a URL names a host, and no local socket such as "unix:app.sock"'),
                                ("http://[0::1;x]/", "neither a host name nor a numeric address: [0::1;x]"), ("http://a:secret@b/", "a URL for fetch() has no user and no password in front of the host, send the header Authorization instead"),
                                ("http://a:99999/", 'expected a host, or a host with a port from 1 to 65535 such as "127.0.0.1:8080", found "a:99999"'),
                                ("example.com", "expected a URL that starts with http:// or https://, found something else"),
                                ("http://a_ä/".replace("ä", "!"), "neither a host name nor a numeric address: a_!")):
                self.assertEqual(ask(url)["reason"], reason)
            self.assertEqual(ask("/a", method="get")["reason"], 'expected a method in capital letters such as GET, found "get"')
            # Answers: the texts of old servers, values in several lines, and what no answer may contain.
            def answer(raw, **more):
                answers["/b"] = raw
                return ask("/b", **more)
            ok = b"HTTP/1.1 200 OK\r\n"
            got = answer(ok + "X-One: José\r\n".encode() + "X-Two: José\r\n".encode("latin-1") + b"X-Long: a\r\n  b\r\n\tc \r\nContent-Length: 2\r\n\r\nhi")
            self.assertEqual(got, {"status": 200, "headers": ["X-One: José", "X-Two: José", "X-Long: a b c", "Content-Length: 2"], "body": "hi", "reason": ""})
            self.assertEqual(answer(b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n" + ok + b"Content-Length: 1\r\n\r\nx")["body"], "x")
            wrong = "the header X-A has a line break or another control character at position "
            for raw, reason in ((ok + b"X-A: b\0c\r\nContent-Length: 0\r\n\r\n", "invalid response: " + wrong + "6"), (ok + b"X-A: b\nX-B: c\r\n\r\n", "invalid response: " + wrong + "6"),
                                (ok + b"X-A: \rb\r\n\r\n", "invalid response: " + wrong + "5"), (ok + b"  X: 1\r\n\r\n", 'invalid response: the name of a header has no blanks and only ASCII characters, found "  X"'),
                                (ok + b"Content-Length : 5\r\n\r\nhello", 'invalid response: the name of a header has no blanks and only ASCII characters, found "Content-Length "'),
                                (b"HTTP/2 200\r\n\r\n", 'expected a response such as "HTTP/1.1 200 OK", found "HTTP/2 200"'), (b"HTTP/1.1 2x0 A\r\n\r\n", 'expected a response such as "HTTP/1.1 200 OK", found "HTTP/1.1 2x0 A"'),
                                (b"HTTP/1.1 -10 A\r\n\r\n", 'expected a response such as "HTTP/1.1 200 OK", found "HTTP/1.1 -10 A"'),
                                (b"HTTP/1.1 101 Switching\r\nUpgrade: x\r\n\r\n", "the server changed to another protocol, which nobody asked for"),
                                *((ok + b"Content-Length: " + n + b"\r\n\r\n", f'invalid response: expected a number of bytes in Content-Length, found "{n.decode()}"') for n in (b"+5", b"-5", b"5, 5", b"", b"0x5")),
                                (ok + b"Content-Length: 1\r\nContent-Length: 2\r\n\r\nab", "invalid response: two lines with Content-Length differ"),
                                (ok + b"Content-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n", "invalid response: Content-Length and Transfer-Encoding exclude each other"),
                                (ok + b"Transfer-Encoding: gzip, chunked\r\n\r\n0\r\n\r\n", 'invalid response: only chunked is supported in Transfer-Encoding, found "gzip, chunked"'),
                                (ok + b"X: " + b"y" * 66000 + b"\r\n\r\n", "the headers of the response are larger than 64 KiB")):
                self.assertEqual(answer(raw), {"status": 0, "headers": [], "body": "", "reason": f"{reason}: {place}"}, raw[:100])
            self.assertEqual(answer(ok + b"Content-Length: 11\r\n\r\nhello world", maxBytes=10)["reason"], f"the response is larger than 10 bytes, which maxBytes allows: {place}")

    def test_records_of_modules_have_defaults(self):
        """A literal names only what matters, so a new field in a module breaks no program."""
        out = self.cli("run", self.source('''use client
use http
use mysql
use postgres
use process
use time
use web
record Pair { a: Text, b: Option<Text> }
fn main() uses console {
    let r = FetchRequest { url: "http://a/" }
    assert(r == fetchRequest("GET", "http://a/", bytes(0)) && r.timeoutMillis == 10000 && r.headers == [])
    assert(FetchResponse {}.status == 200 && Request { path: "/" }.method == "GET")
    let answer = Response { body: "tea" }
    assert(answer.status == 200 && answer.contentType == "text/plain; charset=utf-8" && Response { status: 404 }.body.len == 0)
    match postgresAt("postgres://a@b/c") { Ok(db) { assert(db == Postgres { host: "b", user: "a", database: "c" }) } Err(reason) { print(reason) } }
    assert(mysqlAt("mysql://a@b/c") == Ok(MySql { host: "b", user: "a", database: "c" }) && mysqlValue(MySqlRows {}, 0, "a") == None)
    assert(Command { program: "ls" } == command("ls", []))
    assert(momentMillis(Moment { year: 1970, month: 1, day: 2 }) == Ok(86400000))
    assert(FormPart { name: "a", data: bytes(0) }.fileName == None && Message { socket: 1, data: bytes(0) }.text)
    // Rows made by hand are texts.
    let rows = Rows { columns: ["a", "b"], rows: [[Some("1"), None]] }
    match pgRecords<Pair>(Ok(rows)) { Ok(list) { print(toJson(list)) } Err(reason) { print(reason) } }
    assert(pgValue(rows, 0, "a") == Some("1") && pgValue(rows, 0, "c") == None && pgValue(rows, 1, "a") == None)
}''')).stdout
        self.assertEqual(out, b'[{"a":"1","b":null}]\n')

    def test_requests_side_by_side(self):
        """fetchAll() keeps the order, the time limits and the other requests apart."""
        now, most, opened, lock = [0], [0], [], threading.Lock()
        def talk(client):
            opened.append(1)
            with client.makefile("rb") as stream:
                while line := stream.readline():
                    size, path = 0, line.split()[1].decode()
                    while (field := stream.readline()) not in (b"\r\n", b""):
                        if field.lower().startswith(b"content-length:"):
                            size = int(field.split(b":")[1])
                    if path == "/deaf":
                        # Takes nothing more of a large body.
                        time.sleep(4)
                        return
                    with lock:
                        now[0] += 1
                        most[0] = max(most[0], now[0])
                    read = hashlib.sha256()
                    while size:
                        part = stream.read1(min(size, 50000))
                        read.update(part)
                        size -= len(part)
                    time.sleep(.2 if path.startswith("/slow") else .01)
                    with lock:
                        now[0] -= 1
                    if path == "/cut":
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nabc")
                        return
                    body = path.encode() + b" " + read.hexdigest()[:8].encode()
                    client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
        self.certificate("root", section="authority")
        context = self.certificate("good", "root")
        def secure(raw):
            with context.wrap_socket(raw, server_side=True) as client:
                talk(client)
        app = self.build('''use client
fn main() uses args, console, connect, files, clock, random {
    var requests = emptyList<FetchRequest>()
    for word in arg(1).split(",") {
        let parts = word.split(" ")
        var r = fetchRequest(parts[0], parts[1], bytes(0))
        if parts.len > 2 { r.body = bytes(parseInt(parts[2])?, 120) }
        if parts.len > 3 { r.timeoutMillis = parseInt(parts[3])? }
        r.roots = arg(0)
        requests.push(r)
    }
    let start = monotonicNanos()
    for answer in fetchAll(requests) {
        match answer { Ok(a) { print(intText(a.status) + " " + a.body.asText()) } Err(e) { print(e) } }
    }
    print((monotonicNanos() - start) / 1000000)
    print(fetchAll(emptyList<FetchRequest>()).len)
    if argCount() > 2 {
        for atOnce in [0, 100] {
            for answer in fetchAllWith(filledList(100, requests[0]), atOnce) { assert(answer?.status == 200, "another status") }
            print(atOnce)
        }
    }
}''')
        digest = lambda n: hashlib.sha256(b"x" * n).hexdigest()[:8]
        with self.listening(talk) as plain, self.listening(secure) as sealed:
            here, there = f"http://127.0.0.1:{plain}", f"https://localhost:{sealed}"
            def ask(*requests):
                *lines, millis, none = self.run_app(app, self.dir / "root.pem", ",".join(requests))
                self.assertEqual(none, "0")
                return lines, int(millis)
            # Each of them takes 200 ms.
            lines, millis = ask(*(f"GET {base}/slow{i}" for i, base in enumerate([here, there] * 4)))
            self.assertEqual(lines, [f"200 /slow{i} {digest(0)}" for i in range(8)])
            self.assertLess(millis, 1100)
            lines, millis = ask(f"GET {here}/a", "GET http://127.0.0.1:1/", f"GET {here}/cut", f"POST {there}/up 3000000", f"POST {here}/deaf 9000000 1500",
                                f"GET {here}/slow 0 50", "GET ftp://host/", f"PUT {here}/b 700000", f"POST {there}/deaf 9000000 1500", f"GET {there}/c 0 5000")
            # On a busy machine the 50 ms can be over before the request is out.
            lines[5] = re.sub("while sending the request|while connecting", "without a response", lines[5])
            self.assertEqual(lines, [f"200 /a {digest(0)}", "connection refused: 127.0.0.1:1", f"connection closed within the response: 127.0.0.1:{plain}", f"200 /up {digest(3000000)}",
                                     f"timed out after 1500 ms while sending the request: 127.0.0.1:{plain}", f"timed out after 50 ms without a response: 127.0.0.1:{plain}",
                                     'expected a URL that starts with http:// or https://, found "ftp:"', f"200 /b {digest(700000)}",
                                     f"timed out after 1500 ms while sending the request: localhost:{sealed}", f"200 /c {digest(0)}"])
            self.assertLess(millis, 2600)
            # No more than 32 at the same time, and connections serve again.
            time.sleep(.3)
            most[0] = 0
            opened.clear()
            lines, _ = ask(*(f"GET {here}/{i}" for i in range(150)))
            self.assertEqual(lines, [f"200 /{i} {digest(0)}" for i in range(150)])
            self.assertLessEqual(max(most[0], len(opened)), 32)
            self.assertGreater(most[0], 8)
            # The caller decides how many, and less than one is one.
            most[0] = 0
            out = self.run_app(app, self.dir / "root.pem", f"GET {here}/slow", "x")
            self.assertEqual(out[-2:], ["0", "100"])
            self.assertGreater(most[0], 60)

    def test_queue_of_new_connections(self):
        """As many visitors can wait for their turn as the system allows."""
        most = int(Path("/proc/sys/net/core/somaxconn").read_text())
        app = self.build('''fn main() uses args, console, input, net {
    if arg(0) == "http" { print(listenOn("127.0.0.1", 0)?) } else { print(openListener(arg(0), 0)?) }
    print("ready")
    print(readLine().isOk())
}''')
        for place in ("http", "127.0.0.1", f"unix:{self.dir}/queue"):
            with subprocess.Popen([app, place], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
                proc.stdout.readline(), proc.stdout.readline()
                shown = subprocess.run(["ss", "-ltnxpH"], capture_output=True, text=True, check=True).stdout
                proc.stdin.close()
            line = next(line for line in shown.splitlines() if f"pid={proc.pid}," in line)
            self.assertEqual(int(re.search(r"LISTEN\s+\d+\s+(\d+)", line)[1]), most, line)

    def test_waiting_for_connections(self):
        """The operations for drivers that serve several connections in one process."""
        def talk(client):
            # Nothing is read at first, so no operation can send everything at once.
            time.sleep(.2)
            seen = 0
            while seen < 20000000:
                part = client.recv(100000)
                if not part:
                    return
                self.assertEqual(part.strip(b"x"), b"")
                seen += len(part)
            client.sendall(b"%d" % seen)
        app = self.build('''fn place(port: Int) -> Bytes {
    var address = bytes(16)
    address[0] = 2
    address[2] = port / 256
    address[3] = port % 256
    address[4] = 127
    address[7] = 1
    return address
}
fn opened(port: Int) -> Int uses connect {
    match openConnection(place(port), false, "", 0) { Ok(id) { return id } Err(e) { assert(false, e) } }
    return 0
}
fn main() uses args, console, connect {
    let none = emptyList<Int>()
    print(waitConnections(none, none, 5).len)
    let a = opened(parseInt(arg(0))?)
    let b = opened(parseInt(arg(0))?)
    let c = opened(1)
    match receiveData(a, 100, 0) { Ok(d) { print("data") } Err(e) { print(e) } }
    print(waitConnections([a, b], none, 20).len)
    let data = bytes(20000000, 120)
    var at = [0, 0]
    var turns = 0
    while at[0] < data.len || at[1] < data.len {
        var sending = emptyList<Int>()
        if at[0] < data.len { sending.push(a) }
        if at[1] < data.len { sending.push(b) }
        for id in waitConnections(none, sending, 5000) {
            var i = 0
            if id == b { i = 1 }
            match sendSome(id, data, at[i]) { Ok(next) { at[i] = next } Err(e) { assert(false, e) } }
        }
        turns += 1
    }
    print(turns > 1)
    var left = [a, b]
    while left.len > 0 {
        for id in waitConnections(left, none, 5000) {
            match receiveData(id, 100, 0) { Ok(d) { print(d.asText()) } Err(e) { print(e) } }
            closeConnection(id)
            left.remove(left.indexOf(id))
        }
    }
    print(waitConnections(none, [c], 5000).contains(c))
    match sendSome(c, "x", 0) { Ok(n) { print(n) } Err(e) { print(e) } }
    // A closed connection is ready, so its owner finds out.
    print(waitConnections([a], none, 5000).len)
    match sendSome(a, "x", 0) { Ok(n) { print(n) } Err(e) { print(e) } }
    match sendSome(c, "x", 2) { Ok(n) { print(n) } Err(e) { print(e) } }
}''')
        with self.listening(talk) as port:
            self.assertEqual(self.run_app(app, port), ["0", "timed out", "0", "true", "20000000", "20000000", "true", "connection refused", "1",
                                                       "connection is not open", "expected a position from 0 to 1, found 2"])

    def test_connection_limit(self):
        code = '''use http
fn handle(req: Request) -> Response uses net, connect {
    var id = 0
    match keptConnection("peer", 2, 5000) { Ok(found) { id = found } Err(e) { return jsonResponse(503, e) } }
    if id == 0 {
        var address = bytes(16)
        let port = parseInt(requestQuery()).getOr(0)
        address[0] = 2
        address[2] = port / 256
        address[3] = port % 256
        address[4] = 127
        address[7] = 1
        match openConnection(address, false, "peer", 5000) { Ok(fresh) { id = fresh } Err(e) { return jsonResponse(502, e) } }
    }
    if req.path == "/crash" { assert(false) }
    if req.path == "/forget" { return jsonResponse(200, "forgot") }
    match sendData(id, req.path, 5000) { Ok(done) {} Err(e) { return jsonResponse(502, e) } }
    match receiveData(id, 100, 5000) {
        Ok(data) { keepConnection(id) return jsonResponse(200, data.asText()) }
        Err(e) { return jsonResponse(502, e) }
    }
}
fn main() uses net, args, console, connect { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 24) }'''
        opened = []
        def echo(client):
            with client:
                while data := client.recv(100):
                    client.sendall(data)
        with self.listener(64) as server:
            def accept():
                with contextlib.suppress(OSError):
                    while True:
                        client = server.accept()[0]
                        opened.append(1)
                        threading.Thread(target=echo, args=(client,), daemon=True).start()
            threading.Thread(target=accept, daemon=True).start()
            peer = server.getsockname()[1]
            with self.serving(code) as (port, proc):
                before = self.descriptors(proc)
                def ask(path):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
                    try:
                        conn.request("GET", f"{path}?{peer}")
                        return conn.getresponse().read()
                    finally:
                        conn.close()
                with concurrent.futures.ThreadPoolExecutor(24) as pool:
                    got = list(pool.map(ask, [f"/{i}" for i in range(480)]))
                self.assertEqual(got, [b"/%d" % i for i in range(480)])
                self.assertLessEqual(len(opened), 2)
                with concurrent.futures.ThreadPoolExecutor(8) as pool:
                    list(pool.map(ask, ["/crash", "/forget"] * 20))
                self.assertEqual(ask("/last"), b"/last")
                time.sleep(.2)
                self.assertLessEqual(self.descriptors(proc), before + 2)

    def test_postgres_module(self):
        """A small server for the protocol, the password exchange, TLS and errors."""
        password, salt, statements = b"p@ss", os.urandom(16), []
        self.certificate("root", section="authority")
        context = self.certificate("good", "root")
        mark = hashlib.sha256(ssl.PEM_cert_to_DER_cert((self.dir / "good.pem").read_text().split("-----END")[0] + ssl.PEM_FOOTER)).digest()
        offers, skipped, binds = [b"S"], [None], [b"p=tls-server-end-point,,"]
        def message(kind, body):
            return kind + struct.pack(">I", len(body) + 4) + body
        def session(client, binding=b"n,,"):
            with client, client.makefile("rb") as stream:
                size, code = struct.unpack(">II", stream.read(8))
                stream.read(size - 8)
                if code == 80877103:
                    client.sendall(offers[0])
                    with contextlib.suppress(OSError):
                        session(context.wrap_socket(client, server_side=True), binds[0])
                    return
                if code == 80877102:
                    statements.append("cancel")
                    return
                def receive():
                    kind = stream.read(1)
                    return kind, stream.read(struct.unpack(">I", stream.read(4))[0] - 4) if kind else b""
                if skipped[0] == "login":
                    client.sendall(message(b"Z", b"I"))
                    return receive()
                ways = b"SCRAM-SHA-256\0\0" if binding == b"y,," or client.__class__ is socket.socket else b"SCRAM-SHA-256-PLUS\0SCRAM-SHA-256\0\0"
                client.sendall(message(b"R", struct.pack(">I", 10) + ways))
                first = receive()[1].split(binding, 1)[1]
                challenge = b"r=" + first.split(b"r=")[1] + b"srv,s=" + base64.b64encode(salt) + b",i=600"
                client.sendall(message(b"R", struct.pack(">I", 11) + challenge))
                final = receive()[1]
                bare, proof = final.split(b",p=")
                expected = binding + mark if binding[:1] == b"p" else binding
                self.assertEqual(base64.b64decode(bare.split(b",")[0][2:]), expected)
                salted = hashlib.pbkdf2_hmac("sha256", password, salt, 600)
                sign = lambda key, data: hmac.new(key, data, "sha256").digest()
                key, everything = sign(salted, b"Client Key"), first + b"," + challenge + b"," + bare
                mask = sign(hashlib.sha256(key).digest(), everything)
                if base64.b64decode(proof) != bytes(a ^ b for a, b in zip(key, mask)):
                    client.sendall(message(b"E", b"SFATAL\0C28P01\0Mwrong password\0\0"))
                    return
                if skipped[0] in ("proof", "end"):
                    client.sendall(message(b"R", bytes(4)) * (skipped[0] == "proof") + message(b"Z", b"I"))
                    return receive()
                answer = b"v=" + base64.b64encode(sign(sign(salted, b"Server Key"), everything + bytes(skipped[0] == "right")))
                client.sendall(message(b"R", struct.pack(">I", 12) + answer) + message(b"R", bytes(4))
                               + message(b"S", b"a\0b\0") + message(b"K", bytes(range(8))) + message(b"Z", b"I"))
                sql, values = "", []
                while True:
                    kind, body = receive()
                    if not kind:
                        return
                    if kind == b"P":
                        sql = body.split(b"\0")[1].decode()
                        statements.append(sql)
                    if kind == b"B":
                        at = body.index(b"\0", 1) + 5
                        count, values = struct.unpack(">H", body[at-2:at])[0], []
                        for _ in range(count):
                            size = struct.unpack(">i", body[at:at+4])[0]
                            values.append(None if size < 0 else body[at+4:at+4+size])
                            at += 4 + max(size, 0)
                    if kind == b"S":
                        if sql.startswith("wait"):
                            time.sleep(2)
                            return
                        if sql.startswith("bad"):
                            client.sendall(message(b"E", b"SERROR\0C42601\0Msyntax\nerror\0DKey (a)=(secret) exists.\0HWrite it another way.\0P4\0\0") + message(b"Z", b"I"))
                            continue
                        row = b"".join(struct.pack(">i", -1) if v is None else struct.pack(">i", len(v)) + v for v in values)
                        fields = b"".join(b"c%d\0" % i + bytes(18) for i in range(len(values)))
                        data = (message(b"1", b"") + message(b"2", b"") + message(b"T", struct.pack(">H", len(values)) + fields)
                                + message(b"D", struct.pack(">H", len(values)) + row) + message(b"C", b"SELECT 1\0") + message(b"Z", b"I"))
                        client.sendall(data[:9])
                        time.sleep(.01)
                        client.sendall(data[9:])
        with self.listener(16) as server:
            def accept():
                with contextlib.suppress(OSError):
                    while True:
                        threading.Thread(target=session, args=(server.accept()[0],), daemon=True).start()
            threading.Thread(target=accept, daemon=True).start()
            app = self.build('''use postgres
fn show(r: Result<Rows>) uses console {
    match r {
        Ok(a) {
            var line = "affected " + intText(a.affected)
            for name in a.columns { match pgValue(a, 0, name) { Some(v) { line = line + " " + name + "=" + v } None { line = line + " " + name + " null" } } }
            print(line)
        }
        Err(e) { print("error " + e) }
    }
}
fn main() uses args, console, connect, files, clock, random {
    match postgresAt(arg(0)) {
        Ok(at) {
            var db = at
            db.connections = 2
            db.timeoutMillis = 700
            show(pgQuery(db, "select", [Some("it's; drop"), None<Text>(), Some("é"), Some("")]))
            show(pgQuery(db, "bad", emptyList<Option<Text>>()))
            show(pgQuery(db, "wait", emptyList<Option<Text>>()))
            show(pgQuery(db, "again", emptyList<Option<Text>>()))
        }
        Err(e) { print(e) }
    }
}''')
            place = f"127.0.0.1:{server.getsockname()[1]}"
            url, own = place + "/shop", f"&sslrootcert={self.dir}/root.pem"
            for options, binds[0] in (("", b""), ("?sslmode=verify-full" + own, b"p=tls-server-end-point,,"), ("?sslmode=verify-full&channel_binding=require" + own, b"p=tls-server-end-point,,"),
                                      ("?sslmode=verify-full&channel_binding=disable" + own, b"n,,"), ("?sslmode=verify-ca" + own, b"y,,")):
                statements.clear()
                self.assertEqual(self.run_app(app, "postgres://ada:p%40ss@" + url + options), [
                    "affected 1 c0=it's; drop c1 null c2=é c3=", "error 42601 syntax error at character 4. Write it another way.", f"error timed out after 700 ms: {place}", "affected 1"], options)
                self.assertEqual(statements, ["select", "bad", "wait", "cancel", "again"])
                self.assertEqual(self.run_app(app, "postgres://ada:nope@" + url + options)[0], "error 28P01 wrong password")
            def refused(options, reason):
                self.assertEqual(self.run_app(app, "postgres://ada:p%40ss@" + url + options)[0], f"error {reason}: {place}", (options, skipped))
            refused("?sslmode=verify-full&channel_binding=require" + own, "the server cannot tie the login to its certificate, which channel_binding=require asks for")
            binds[0], unproved = b"p=tls-server-end-point,,", "the server did not prove that it knows the password, so it may be another one"
            # A server that does not know the password must not pass by leaving out the proof.
            for skipped[0], reason in (("login", "invalid message from the server"), ("end", "invalid message from the server"), ("proof", unproved), ("right", unproved)):
                for options in ("", "?sslmode=verify-full" + own):
                    refused(options, reason)
            skipped[0] = None
            refused("?sslmode=require", 'TLS: unknown certificate authority "root", a PEM file with its certificate can be named in roots')
            for offers[0], reason in ((b"N", "the server does not offer TLS, which sslmode=verify-full needs"), (b"SE", "TLS: the server answers without TLS")):
                refused("?sslmode=require" + own, reason)
        # What is wrong with an address. No reason shows a part of a password.
        names = "the postgres URL names no user, expected postgres://user:password@host:5432/database"
        for url, reason in (("a@h/b?sslmode=prefer", "sslmode=prefer does not protect anything, use verify-full or disable"),
                            ("a@h/b?sslmode=on", 'expected sslmode=disable, verify-ca, verify-full or require in the postgres URL, found "on"'),
                            ("a@h/b?channel_binding=yes", 'expected channel_binding=prefer, require or disable in the postgres URL, found "yes"'),
                            ("a@h/b?channel_binding=require", "channel_binding=require needs TLS, add sslmode=verify-full"),
                            ("a@h/b?port=0", 'expected a port from 1 to 65535 in the postgres URL, found "0"'),
                            ("a@h/b?prepare=no", 'expected prepare=true or prepare=false in the postgres URL, found "no"'),
                            ("a@h/b?schema=x", 'unknown option "schema" in the postgres URL, there are host, port, sslmode, sslrootcert, channel_binding and prepare'),
                            ("a@h/b?prepare", 'the option "prepare" of the postgres URL has no value, expected name=value'),
                            ("a@h:x/b", 'expected a host, or a host with a port from 1 to 65535 such as "127.0.0.1:8080", found "h:x"'),
                            ("h/b", names), (":pw@h/b", names), ("a:p/w@h/b", "the postgres URL has a / in front of its @, write it as %2F in a password"),
                            ("a:p%w@h/b", "a % in the postgres URL stands in front of two hexadecimal digits, write %25 for the character itself"),
                            ("a:p%4;@h/b", "a % in the postgres URL stands in front of two hexadecimal digits, write %25 for the character itself"),
                            ("a:p%4@h/b", "a % in the postgres URL stands in front of two hexadecimal digits, write %25 for the character itself"),
                            ("a@/b", "the postgres URL names no host, expected postgres://user:password@host:5432/database or ?host=/run/postgresql"),
                            ("a@/b?host=/run/x&sslmode=require", "a local socket has no TLS, leave out sslmode")):
            self.assertEqual(self.run_app(app, "postgres://" + url), [reason], url)
        self.assertEqual(self.run_app(app, "mysql://root:pw@h/b"), ['expected a URL that starts with postgres:// or postgresql://, found "mysql:"'])

    @contextlib.contextmanager
    def postgres(self, tables, together=1):
        """A server without passwords that knows sessions, transactions and prepared statements.
        "change" alters all tables, so a prepared statement with * no longer fits. `tables` maps other
        statements to columns with their types and rows. Without an entry the values come back.
        Answers leave only when so many statements have arrived as `together` says."""
        sessions, parsed, version = [], [], [0]
        def message(kind, body=b""):
            return kind + struct.pack(">I", len(body) + 4) + body
        def session(client):
            ready, state, out, failed, sql, values, waiting = {}, b"I", b"", False, b"", [], 0
            sessions.append(ready)
            with contextlib.suppress(struct.error), client.makefile("rb") as stream:
                stream.read(struct.unpack(">I", stream.read(4))[0] - 4)
                client.sendall(message(b"R", bytes(4)) + message(b"Z", b"I"))
                while True:
                    kind, body, error = stream.read(1), stream.read(struct.unpack(">I", stream.read(4))[0] - 4), None
                    if kind == b"S":
                        out, failed, waiting = out + message(b"Z", state), False, waiting + 1
                        if waiting % together == 0:
                            client.sendall(out)
                            out = b""
                    if failed or kind == b"S":
                        continue
                    if kind == b"C":
                        ready.pop(body[1:-1], None)
                        out += message(b"3")
                    if kind == b"P":
                        name, text = body.split(b"\0")[:2]
                        text = text.removeprefix(b"/* a /* b */ */ ;-- c\n")
                        if state == b"E" and text not in (b"commit", b"rollback"):
                            error = b"25P02\0Mtransaction is aborted"
                        elif name and name in ready:
                            error = b"42P05\0Malready exists"
                        else:
                            ready[name] = text, version[0]
                            parsed.append((bool(name), text.decode()))
                            out += message(b"1")
                    if kind == b"B":
                        name, at, values = body[1:body.index(b"\0", 1)], body.index(b"\0", 1) + 5, []
                        for _ in range(struct.unpack(">H", body[at-2:at])[0]):
                            size = struct.unpack(">i", body[at:at+4])[0]
                            values.append(None if size < 0 else body[at+4:at+4+size])
                            at += 4 + max(size, 0)
                        sql, made = ready.get(name, (b"", 0))
                        if name not in ready:
                            error = b"26000\0Mprepared statement does not exist"
                        elif state == b"E" and sql not in (b"commit", b"rollback"):
                            error = b"25P02\0Mtransaction is aborted"
                        elif b"*" in sql and made != version[0]:
                            error = b"0A000\0Mcached plan must not change result type"
                        elif sql.startswith(b"number") and not values[0].isdigit():
                            error = b"22P02\0Minvalid input syntax"
                        else:
                            out += message(b"2")
                    if kind == b"E":
                        tag = sql.split()[0].upper()
                        if sql.startswith(b"fail"):
                            error = b"23505\0Mduplicate key"
                        elif sql == b"begin":
                            state = b"T"
                        elif sql in (b"commit", b"rollback"):
                            tag, state = b"ROLLBACK" if state == b"E" else tag, b"I"
                        elif sql == b"change":
                            version[0] += 1
                        elif sql == b"forget":
                            ready.clear()
                        elif sql == b"die":
                            client.shutdown(socket.SHUT_WR)
                            stream.read()
                            return
                        elif sql == b"hang":
                            time.sleep(.6)
                        else:
                            columns, rows = tables.get(sql.decode(), ([(f"c{i}", 25) for i in range(len(values))], [values]))
                            out += message(b"T", struct.pack(">H", len(columns)) + b"".join(
                                name.encode() + bytes(7) + struct.pack(">IHIH", type, 0, 0, 0) for name, type in columns))
                            for row in rows:
                                cells = [v if v is None or isinstance(v, bytes) else v.encode() for v in row]
                                out += message(b"D", struct.pack(">H", len(cells)) + b"".join(
                                    struct.pack(">i", -1) if v is None else struct.pack(">i", len(v)) + v for v in cells))
                            tag = b"SELECT %d" % len(rows)
                        if not error:
                            out += message(b"C", tag + b"\0")
                    if error:
                        out += message(b"E", b"SERROR\0C" + error + b"\0\0")
                        failed, state = True, b"I" if state == b"I" else b"E"
        with self.listening(session) as port:
            yield f"postgres://ada@127.0.0.1:{port}/shop", sessions, parsed

    def test_postgres_statements(self):
        """A connection prepares a statement with values once and repairs what has gone stale."""
        app = self.build('''use postgres
const DB: Result<Postgres> uses args = postgresAt(arg(0))
fn show(r: Result<Rows>) uses console {
    match r {
        Ok(a) {
            var line = "ok"
            for row in a.rows { for cell in row { match cell { Some(text) { line += " " + text } None { line += " null" } } } }
            print(line)
        }
        Err(reason) { print(reason) }
    }
}
fn main() uses args, console, connect, files, clock, random {
    match DB {
        Ok(db) {
            if argCount() > 1 {
                for turn in 0..3 { for i in 0..300 { match pgQuery(db, "statement " + intText(i), [Some("x")]) { Ok(r) { assert(r.affected == 1) } Err(reason) { print(reason) } } } }
                return
            }
            for sql in ["select *", "select *", "change", "select *", "forget", "select *", "number", "fail", "fail"] {
                if sql == "change" || sql == "forget" { show(pgQuery(db, sql, [])) } else { show(pgQuery(db, sql, [Some("7")])) }
            }
            show(pgQuery(db, "number", [Some("x")]))
            show(pgQuery(db, "number", [Some("8")]))
            show(pgQuery(db, "begin", []))
            show(pgQuery(db, "plain", []))
            for turn in 0..2 {
                match pgBegin(db) {
                    Ok(id) {
                        show(pgQueryOn(id, db, "begin", []))
                        if turn == 0 { show(pgQueryOn(id, db, "change", [])) }
                        show(pgQueryOn(id, db, "select *", [Some("9")]))
                        show(pgQueryOn(id, db, "number", [Some("9")]))
                        show(pgQueryOn(id, db, "commit", []))
                        print(pgFinish(id, db))
                    }
                    Err(reason) { print(reason) }
                }
            }
        }
        Err(reason) { print(reason) }
    }
}''')
        with self.postgres({"plain": ([("n", 23)], [["1"], ["2"]])}) as (url, sessions, parsed):
            answers = ["ok 7", "ok 7", "ok", "ok 7", "ok", "ok 7", "ok 7", "23505 duplicate key", "23505 duplicate key",
                       "22P02 invalid input syntax", "ok 8", "a transaction needs pgBegin and pgQueryOn", "ok 1 2",
                       "ok", "ok", "0A000 cached plan must not change result type", "25P02 transaction is aborted",
                       "a statement of the transaction had failed, so nothing was committed", "true", "ok", "ok 9", "ok 9", "ok", "true"]
            self.assertEqual(self.run_app(app, url), answers)
            self.assertEqual([sql for name, sql in parsed if name],
                             ["select *", "select *", "select *", "number", "fail", "number", "select *"])
            self.assertEqual(len(sessions), 1)
            # Without prepared statements nothing can go stale.
            parsed.clear()
            fresh = answers[:15] + ["ok 9", "ok 9", "ok"] + answers[18:]
            self.assertEqual(self.run_app(app, url + "?prepare=false"), fresh)
            self.assertFalse(any(name for name, sql in parsed))
            # A session keeps a limited number of statements.
            self.run_app(app, url, "many")
            self.assertLessEqual(len(sessions[-1]), 127)
            self.assertGreater(len(sessions[-1]), 100)
            self.assertIn("expected prepare=true or prepare=false", self.run_app(app, url + "?prepare=1")[0])

    def test_postgres_round_trip(self):
        """pgQueryAll() sends all statements at once, and each of them fails or succeeds on its own."""
        app = self.build('''use postgres
const DB: Result<Postgres> uses args = postgresAt(arg(0))
record Pair { a: Int, b: Text }
fn show(results: List<Result<Rows>>) uses console {
    var line = emptyList<Text>()
    for r in results {
        match r {
            Ok(a) {
                var cells = "ok"
                for row in a.rows { for cell in row { match cell { Some(text) { cells += " " + text } None { cells += " null" } } } }
                line.push(cells)
            }
            Err(reason) { line.push(reason) }
        }
    }
    print(line.join(", "))
}
fn statements(list: Text) -> List<PgStatement> {
    var out = emptyList<PgStatement>()
    for part in list.split(",") {
        let words = part.split("=")
        if words.len > 1 { out.push(pgStatement(words[0], [Some(words[1])])) } else { out.push(pgStatement(part, [])) }
    }
    return out
}
fn main() uses args, console, connect, files, clock, random {
    match DB {
        Ok(at) {
            var db = at
            if argCount() > 1 {
                for i in 1..argCount() {
                    if arg(i).contains("hang") { db.timeoutMillis = 200 } else { db.timeoutMillis = 10000 }
                    show(pgQueryAll(db, statements(arg(i))))
                }
                return
            }
            print(pgQueryAll(db, []).len)
            show(pgQueryAll(db, [pgStatement("plain", []), pgStatement("a\\u0000b", []), pgStatement("one", [Some("1")]), pgStatement("one", filledList(65536, Some("1")))]))
            for turn in 0..2 {
                var many = emptyList<PgStatement>()
                for i in 0..300 { many.push(pgStatement("statement " + intText(i), [Some(intText(i))])) }
                let answers = pgQueryAll(db, many)
                for i in 0..300 { match answers[i] { Ok(r) { match r.rows[0][0] { Some(text) { assert(text == intText(i)) } None { assert(false) } } } Err(reason) { print(reason) } } }
            }
            let large = "x".repeat(1000000)
            var sum = 0
            for answer in pgQueryAll(db, filledList(20, pgStatement("large", [Some(large)]))) {
                match answer { Ok(r) { match r.rows[0][0] { Some(text) { if text == large { sum += 1 } } None {} } } Err(reason) { print(reason) } }
            }
            print(sum)
            for answer in pgQueryAll(db, statements("pairs=1,plain,fail,pairs,change")) {
                match pgRecords<Pair>(answer) { Ok(rows) { print(toJson(rows)) } Err(reason) { print(reason) } }
            }
        }
        Err(reason) { print(reason) }
    }
}''')
        tables = {"plain": ([("n", 23)], [["1"], ["2"]]), "pairs": ([("a", 23), ("b", 25)], [["1", "x"], ["-2", None]])}
        open_ = "a transaction needs pgBegin and pgQueryOn"
        cases = {
            "select *=1,number=2,fail=3,number=x,number=5,plain,select *=6": "ok 1, ok 2, 23505 duplicate key, 22P02 invalid input syntax, ok 5, ok 1 2, ok 6",
            "select *=1,change,select *=2,number=3,select *=4": "ok 1, ok, ok 2, ok 3, ok 4",
            "number=1,forget,select *=2,number=3,plain": "ok 1, ok, ok 2, ok 3, ok 1 2",
            "plain,begin,plain": f"ok 1 2, {open_}, {open_}",
            "begin,plain,commit,number=4": "ok, ok 1 2, ok, ok 4",
            "begin,fail,number=1,commit,number=4": "ok, 23505 duplicate key, 25P02 transaction is aborted, a statement of the transaction had failed, so nothing was committed, ok 4",
            "begin,fail,/* a /* b */ */ ;-- c\ncommit,number=4": "ok, 23505 duplicate key, a statement of the transaction had failed, so nothing was committed, ok 4",
            "begin,fail,/* a /* b */ */ ;-- c\nrollback,number=4": "ok, 23505 duplicate key, ok, ok 4",
            "number=6,hang,number=7": "ok 6, timed out after 200 ms: HERE, timed out after 200 ms: HERE",
            "number=8,die,number=9": "ok 8, connection closed by the server: HERE, connection closed by the server: HERE",
            "number=10": "ok 10",
        }
        with self.postgres(tables) as (url, sessions, parsed):
            place = url.split("@")[1].split("/")[0]
            self.assertEqual(self.run_app(app, url, *cases), [line.replace("HERE", place) for line in cases.values()])
            self.assertEqual([sql for name, sql in parsed if name][:4], ["select *", "number", "fail", "number"])
            self.assertEqual(len(sessions), 3)
            answers = self.run_app(app, url)
            self.assertEqual(answers[:2] + answers[2:3], ["0", "ok 1 2, a statement has no character with the code 0, found one at position 1, ok 1, a statement takes up to 65535 values, found 65536", "20"])
            self.assertEqual(answers[3:], ["column b is NULL in row 2, so its field has to be an Option", "the result has no column a", "23505 duplicate key",
                                           "column b is NULL in row 2, so its field has to be an Option", "[]"])
            self.assertLessEqual(sum(bool(name) for name in sessions[-1]), 127)
        # This server says nothing until all three have arrived.
        with self.postgres(tables, 3) as (url, sessions, parsed):
            self.assertEqual(self.run_app(app, url, "plain,one=1,two=2", "one=3,two=4,one=5"), ["ok 1 2, ok 1, ok 2", "ok 3, ok 4, ok 5"])

    def test_postgres_records(self):
        """pgSelect() fills records by the names of the columns and says which column does not fit."""
        app = self.build('''use postgres
const DB: Result<Postgres> uses args = postgresAt(arg(0))
enum Level { Low High as "high" }
record Detail { zip: Int, tags: List<Text> }
record Item {
    id: Int
    name: Text as "full name"
    price: Float
    ok: Bool
    note: Option<Text>
    total: Text
    level: Level
    detail: Option<Detail>
}
record Pair { a: Int, b: Text }
fn show<T>(result: Result<List<T>>) uses console {
    match result { Ok(rows) { print(toJson(rows)) } Err(reason) { print(reason) } }
}
fn within(db: Postgres) -> Result<List<Pair>> uses connect, files, clock, random {
    let id = pgBegin(db)?
    let _ = pgQueryOn(id, db, "begin", [])?
    let pairs = pgSelectOn<Pair>(id, db, "pairs", [Some("1")])
    pgFinish(id, db)
    return pairs
}
fn main() uses args, console, connect, files, clock, random {
    match DB {
        Ok(db) {
            show(pgSelect<Item>(db, "items", [Some("1")]))
            show(pgSelect<Pair>(db, "pairs", []))
            show(within(db))
            for i in 1..argCount() { show(pgSelect<Pair>(db, arg(i), [None])) }
            show(pgSelect<Item>(db, "detail", []))
            show(pgSelect<Int>(db, "pairs", []))
            show(pgSelect<Pair>(db, "begin", []))
        }
        Err(reason) { print(reason) }
    }
}''')
        columns = [("id", 20), ("full name", 25), ("price", 701), ("ok", 16), ("note", 1043), ("total", 1700), ("level", 90000), ("detail", 3802), ("more", 23)]
        item = ["-9223372036854775808", 'a "b"\\\n é', "1e+20", "t", None, "12.50", "high", '{"zip": 5, "tags": ["x"], "y": null}', "1"]
        pair = lambda a, b, *rows: ([("a", a), ("b", b)], rows)
        wrong = {
            "null": (pair(23, 25, ["1", "x"], ["2", None]), "column b is NULL in row 2, so its field has to be an Option"),
            "numeric": (pair(1700, 25, ["1", "x"]), "column a: expected Int, found numeric in row 1, cast it with ::int8"),
            "integer": (pair(23, 23, ["1", "2"]), "column b: expected Text, found int4 in row 1, cast it with ::text"),
            "missing": (([("a", 23)], [["1"]]), "the result has no column b"),
            "twice": (([("a", 23), ("b", 25), ("a", 23)], [["1", "x", "2"]]), "the result has two columns a"),
            "empty": (pair(1700, 23), "[]"),
            "fail": (None, "23505 duplicate key"),
        }
        tables = {name: table for name, (table, reason) in wrong.items() if table}
        tables |= {"items": (columns, [item, ["7", "", "-0.5", "f", "n", "0", "Low", None, None]]), "pairs": pair(23, 25, ["1", "x"], ["-2", "\ty"]),
                   "detail": (columns, [item, item[:7] + ['{"zip": "5", "tags": []}', "1"]])}
        with self.postgres(tables) as (url, sessions, parsed):
            answers = self.run_app(app, url, *wrong)
        self.assertEqual(json.loads(answers[0]), [
            {"id": -2**63, "full name": item[1], "price": 1e20, "ok": True, "note": None, "total": "12.50", "level": "high", "detail": {"zip": 5, "tags": ["x"]}},
            {"id": 7, "full name": "", "price": -.5, "ok": False, "note": "n", "total": "0", "level": "Low", "detail": None}])
        self.assertEqual([json.loads(line) for line in answers[1:3]], [[{"a": 1, "b": "x"}, {"a": -2, "b": "\ty"}]] * 2)
        self.assertEqual(answers[3:-3], [reason for table, reason in wrong.values()])
        self.assertEqual(answers[-3:], ["column detail: expected Int at /zip in row 2",
                                        "expected Int, but each row is a record with the columns a, b",
                                        "a transaction needs pgBegin and pgQueryOn"])

    def test_postgres_pool(self):
        """Workers share connections and what is prepared on them."""
        code = '''use http
use postgres
const DB: Result<Postgres> uses args = database()
fn database() -> Result<Postgres> uses args {
    var db = postgresAt(arg(1))?
    db.connections = 3
    return Ok(db)
}
fn handle(req: Request) -> Response uses connect, files, clock, random, args {
    let known = DB
    match known {
        Ok(db) {
            if req.path == "/crash" {
                match pgBegin(db) { Ok(id) { assert(false) } Err(reason) { return jsonResponse(500, reason) } }
            }
            match pgQuery(db, "statement " + req.path.slice(1, 2), [Some(req.path)]) {
                Ok(r) { match pgValue(r, 0, "c0") { Some(text) { return jsonResponse(200, text) } None { } } }
                Err(reason) { return jsonResponse(500, reason) }
            }
        }
        Err(reason) { return jsonResponse(500, reason) }
    }
    return jsonResponse(500, "")
}
fn main() uses net, args, console, connect, files, clock, random {
    print(listen(parseInt(arg(0))?)?)
    serveHttp(handle, 12)
}'''
        with self.postgres({}) as (url, sessions, parsed), self.serving(code, url) as (port, proc):
            def ask(path):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request("GET", path)
                    return conn.getresponse().read().decode()
                finally:
                    conn.close()
            paths = [f"/{i % 7}/{i}" for i in range(600)]
            with concurrent.futures.ThreadPoolExecutor(24) as pool:
                self.assertEqual(list(pool.map(ask, paths)), paths)
            self.assertLessEqual(len(sessions), 3)
            self.assertLessEqual(len(parsed), 21)
            self.assertTrue(all(name for name, sql in parsed))
            # A worker that dies takes its connection along, and the next one starts without statements.
            with concurrent.futures.ThreadPoolExecutor(24) as pool:
                list(pool.map(ask, ["/crash"] * 30))
                self.assertEqual(list(pool.map(ask, paths)), paths)

    def test_postgres_time_limit(self):
        """One limit covers the wait for a free connection and the statement."""
        code = '''use http
use postgres
const DB: Result<Postgres> uses args = database()
fn database() -> Result<Postgres> uses args {
    var db = postgresAt(arg(1))?
    db.connections = 1
    db.timeoutMillis = 700
    return Ok(db)
}
fn answer(path: Text) -> Result<Text> uses connect, files, clock, random, args {
    let db = DB?
    if path == "/hold" {
        let id = pgBegin(db)?
        sleepMillis(300)
        pgFinish(id, db)
        return Ok("held")
    }
    if path == "/keep" {
        let id = pgBegin(db)?
        let second = pgBegin(db)
        pgFinish(id, db)
        return Ok(match second { Ok(_id) { "two" } Err(reason) { reason } })
    }
    pgQuery(db, path.slice(1), [])?
    return Ok("done")
}
fn handle(req: Request) -> Response uses connect, files, clock, random, args {
    return Response { body: match answer(req.path) { Ok(text) { text } Err(reason) { reason } } }
}
fn main() uses net, args, console, connect, files, clock, random {
    print(listen(parseInt(arg(0))?)?)
    serveHttp(handle, 2)
}'''
        with self.postgres({}) as (url, sessions, parsed), self.serving(code, url) as (port, proc):
            place = url.split("@")[1].split("/")[0]
            def ask(path):
                with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
                    start = time.monotonic()
                    conn.request("GET", path)
                    return conn.getresponse().read().decode(), time.monotonic() - start
            # This server takes 600 ms for "hang".
            self.assertEqual(ask("/hang")[0], "done")
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                first = pool.submit(ask, "/hold")
                time.sleep(.1)
                text, seconds = pool.submit(ask, "/hang").result()
                self.assertEqual((first.result()[0], text), ("held", f"timed out after 700 ms: {place}"))
                self.assertLess(seconds, 1.4)
            self.assertEqual(ask("/keep")[0], f"no free connection within 700 ms, 1 in use: {place}")

    @contextlib.contextmanager
    def mysql(self, context=None):
        """A server that gives values back as a row, for the user ada with the password p@ss. With a context
        it wants TLS and then sees the password itself. It keeps what it was asked, and the open transactions."""
        sessions, asked = [], []
        def framed(turn, *payloads):
            return b"".join(struct.pack("<I", len(p))[:3] + bytes([turn + i]) + p for i, p in enumerate(payloads))
        def session(client):
            ready, opened = {}, False
            sessions.append(ready)
            number, salt = len(sessions), b"abcdefgh12345678abcd"
            method = b"caching_sha2_password" if context else b"mysql_native_password"
            def read(n):
                data = b""
                while len(data) < n:
                    data += (part := client.recv(n - len(data)))
                    if not part: raise EOFError
                return data
            def receive(): return read(int.from_bytes(read(4)[:3], "little"))
            with contextlib.suppress(EOFError):
                client.sendall(framed(0, b"\x0a8.4.0\0" + struct.pack("<I", number) + salt[:8] + b"\0\xff\xff\xff\2\0\xff\xff\x15" + bytes(10) + salt[8:] + b"\0" + method + b"\0"))
                turn = 2
                if context:
                    receive()
                    client, turn = context.wrap_socket(client, server_side=True), 3
                user, rest = receive()[32:].split(b"\0", 1)
                if context:
                    client.sendall(framed(turn, b"\1\4"))
                    right, turn = receive() == b"p@ss\0", turn + 2
                else:
                    kept = hashlib.sha1(hashlib.sha1(b"p@ss").digest()).digest()
                    known = bytes(a ^ b for a, b in zip(rest[1:21], hashlib.sha1(salt + kept).digest()))
                    right = hashlib.sha1(known).digest() == kept
                if not right: return client.sendall(framed(turn, b"\xff\x15\4#28000Access denied for 'ada'@'%'"))
                client.sendall(framed(turn, b"\0\0\0\2\0\0\0"))
                while True:
                    sent = receive()
                    kind, sql, values, answer = sent[0], sent[1:], [], None
                    if kind == 14: sql = b"ping"
                    if kind == 25:
                        del ready[sent[1]]
                        continue
                    if kind == 22:
                        ready[number_ := len(ready) + 1] = sql
                        asked.append("prepare " + sql.decode())
                        marks, some = sql.count(b"?"), b"\3def\0\0\0\1?\0\x0c\x3f\0" + bytes(4) + b"\xfd" + bytes(5)
                        client.sendall(framed(1, b"\0" + struct.pack("<IHHBH", number_, 0, marks, 0, 0), *([some] * marks + [b"\xfe\0\0\2\0"]) * (marks > 0)))
                        continue
                    if kind == 23:
                        sql = ready[sent[1]]
                        marks = sql.count(b"?")
                        at = 11 + (marks + 7) // 8 + 2 * marks
                        for i in range(marks):
                            if sent[10 + i // 8] >> i % 8 & 1: values.append(None)
                            else:
                                values.append(sent[at + 1:at + 1 + sent[at]])
                                at += 1 + sent[at]
                    if kind != 23: asked.append(sql.decode())
                    word = sql.split()[0]
                    if word == b"begin": opened = True
                    if word in (b"commit", b"rollback", b"lose"): opened = False
                    if word == b"wait":
                        time.sleep(2)
                        return
                    state = bytes([2 + opened, 0])
                    if word in (b"fail", b"lose"): answer = [b"\xff\x26\4#23000Duplicate\nentry"]
                    elif not values: answer = [b"\0\3\7" + state + b"\0\0"]
                    else:
                        columns = [b"\3def\0\0\0\2c%d\0\x0c\x2d\0" % i + bytes(4) + b"\xfd" + bytes(5) for i in range(len(values))]
                        nulls = sum(1 << i + 2 for i, v in enumerate(values) if v is None).to_bytes((len(values) + 9) // 8, "little")
                        answer = [bytes([len(values)]), *columns, b"\xfe\0\0" + state, b"\0" + nulls + b"".join(bytes([len(v)]) + v for v in values if v is not None), b"\xfe\0\0" + state]
                    data = framed(1, *answer)
                    client.sendall(data[:9])
                    client.sendall(data[9:])
        with self.listening(session) as port:
            yield f"127.0.0.1:{port}", sessions, asked

    def test_mysql_module(self):
        """Logins, statements, transactions and errors against a small server. tests/mysql_fuzz.py goes further."""
        app = self.build('''use mysql
fn show(r: Result<MySqlRows>) uses console {
    match r {
        Ok(a) {
            var line = intText(a.affected) + " " + intText(a.lastId)
            if a.open { line += " open" }
            for name in a.columns { match mysqlValue(a, 0, name) { Some(v) { line += " " + name + "=" + v } None { line += " " + name + " null" } } }
            print(line)
        }
        Err(e) { print("error " + e) }
    }
}
fn main() uses args, console, connect, files, clock, random {
    match mysqlAt(arg(0)) {
        Ok(at) {
            var db = at
            db.connections = 2
            db.timeoutMillis = 700
            show(mysqlQuery(db, "echo ? ? ? ?", [Some("it's; drop"), None, Some("é"), Some("")]))
            show(mysqlQuery(db, "change", []))
            show(mysqlQuery(db, "fail", []))
            show(mysqlQuery(db, "echo ?", []))
            show(mysqlQuery(db, "begin", []))
            match mysqlBegin(db) {
                Ok(id) {
                    for sql in ["begin", "change", "lose", "change", "commit", "rollback", "begin", "commit"] { show(mysqlQueryOn(id, db, sql, [])) }
                    print(mysqlFinish(id, db))
                }
                Err(e) { print(e) }
            }
            show(mysqlQuery(db, "wait", []))
            show(mysqlQuery(db, "change", []))
        }
        Err(e) { print(e) }
    }
}''')
        ended = "error an earlier error has ended this transaction on the server, so nothing else runs in it. Send rollback, then begin again"
        self.certificate("root", section="authority")
        for context, options in ((None, ""), (self.certificate("good", "root"), f"?security=verify-full&roots={self.dir}/root.pem")):
            with self.mysql(context) as (place, sessions, asked):
                self.assertEqual(self.run_app(app, f"mysql://ada:p%40ss@{place}/shop{options}"), [
                    "1 0 c0=it's; drop c1 null c2=é c3=", "3 7", "error 1062 23000 Duplicate entry", "error the statement has 1 question marks for values, found 0 values",
                    "error a transaction needs mysqlBegin and mysqlQueryOn", "3 7 open", "3 7 open", "error 1062 23000 Duplicate entry", ended, ended, "3 7", "3 7 open", "3 7", "true",
                    f"error timed out after 700 ms: {place}", "3 7"])
                names = "set names utf8mb4, time_zone = '+00:00', autocommit = 1"
                self.assertEqual(asked, [names, "prepare echo ? ? ? ?", "prepare change", "prepare fail", "ping", "prepare echo ?", "ping", "begin", "rollback", "begin", "prepare lose", "ping", "rollback", "begin", "commit",
                                         "prepare wait", "kill 1", names, "prepare change"])
                self.assertEqual(self.run_app(app, f"mysql://ada:nope@{place}/shop{options}")[0], "error 1045 28000 Access denied for 'ada'@'%'")
        # What is wrong with an address. No reason shows a part of a password.
        user = "the mysql URL names no user, expected mysql://user:password@host:3306/database"
        for url, reason in (("a@h/b?security=yes", 'expected the security auto, verify-full, verify-ca or disable, found "yes"'), ("a@h/b?ssl=1", 'unknown option "ssl" in the mysql URL, there are socket, security and roots'),
                            ("a@h/b?roots", 'the option "roots" of the mysql URL has no value, expected name=value'), ("h/b", user), (":pw@h/b", user),
                            ("a:p/w@h/b", "the mysql URL has a / or a ? in front of its @, write them as %2F and %3F in a password"),
                            ("a:p%w@h/b", "a % in the mysql URL stands in front of two hexadecimal digits, write %25 for the character itself"),
                            ("a@/b", "the mysql URL names no host, expected mysql://user:password@host:3306/database or ?socket=/run/mysqld/mysqld.sock"),
                            ("a@/b?socket=/run/x&security=verify-ca", "a local socket has no TLS, leave out security=verify-ca"),
                            ("a:p%00@h/b", "the user, the password and the database have no character with the code 0")):
            self.assertEqual(self.run_app(app, "mysql://" + url), [reason], url)
        self.assertEqual(self.run_app(app, "postgres://root:pw@h/b"), ['expected a URL that starts with mysql:// or mariadb://, found "postgres:"'])
        # What changes a connection closes it, also in a comment that the server runs. The other statements share one.
        app = self.build('''use mysql
fn main() uses args, console, connect, files, clock, random {
    let db = mysqlAt(arg(0))?
    for sql in ["change", "set a = 1", "change", "/*!50000 set a = 1 */", "change", "/* b */ -- c\\n /*M!100100 set a = 1 */", "change", "/* set */ change", "/*", "/*!", "change"] { let _ = mysqlQuery(db, sql, []) }
}''')
        with self.mysql() as (place, sessions, asked):
            self.run_app(app, f"mysql://ada:p%40ss@{place}/shop")
            self.assertEqual(len(sessions), 5)

    def test_mysql_pool(self):
        """Workers share connections and what is prepared on them, and nobody finds the transaction of another one."""
        code = '''use http
use mysql
const DB: Result<MySql> uses args = database()
fn database() -> Result<MySql> uses args {
    var db = mysqlAt(arg(1))?
    db.connections = 3
    return Ok(db)
}
fn answer(path: Text) -> Result<Text> uses connect, files, clock, random, args {
    let db = DB?
    if path == "/leave" || path == "/crash" {
        let id = mysqlBegin(db)?
        mysqlQueryOn(id, db, "begin", [])?
        if path == "/crash" { assert(id == 0) }
        mysqlFinish(id, db)
        return Ok(path)
    }
    return Ok(mysqlValue(mysqlQuery(db, "statement " + path.slice(1, 2) + " ?", [Some(path)])?, 0, "c0").getOr(""))
}
fn handle(req: Request) -> Response uses connect, files, clock, random, args { return Response { body: answer(req.path).getOr("failed") } }
fn main() uses net, args, console, connect, files, clock, random {
    print(listen(parseInt(arg(0))?)?)
    serveHttp(handle, 12)
}'''
        with self.mysql() as (place, sessions, asked), self.serving(code, f"mysql://ada:p%40ss@{place}/shop") as (port, proc):
            def ask(path):
                with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
                    conn.request("GET", path)
                    return conn.getresponse().read().decode()
            paths = [f"/{i % 7}/{i}" if i % 9 else "/leave" for i in range(600)]
            with concurrent.futures.ThreadPoolExecutor(24) as pool:
                self.assertEqual(list(pool.map(ask, paths)), paths)
                self.assertLessEqual(len(sessions), 3)
                self.assertLessEqual(sum(sql.startswith("prepare") for sql in asked), 21)
                self.assertEqual(asked.count("rollback"), asked.count("begin"))
                # A worker that dies takes its connection along, and the next one starts without statements.
                list(pool.map(ask, ["/crash"] * 30))
                self.assertEqual(list(pool.map(ask, paths)), paths)

    def certificate(self, name, issuer=None, section="server", key="P-256", days=(-1, 30), more=""):
        """A key and a certificate with the chain above it, made by openssl."""
        config, pem = self.dir / "openssl.cnf", self.dir / f"{name}.pem"
        config.write_text("[req]\ndistinguished_name=req\n[ca]\ndefault_ca=all\n"
                          f"[all]\ndatabase={self.dir}/index\nnew_certs_dir={self.dir}\ndefault_md=sha256\nrand_serial=yes\npolicy=any\n"
                          "[any]\ncommonName=supplied\n"
                          "[authority]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign\n"
                          "[server]\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n"
                          "[person]\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=clientAuth\n"
                          "[elsewhere]\nsubjectAltName=DNS:*.localhost,IP:127.0.0.2\n[shop]\nsubjectAltName=DNS:*.shop.test\n[nothing]\nkeyUsage=digitalSignature\n" + more)
        (self.dir / "index").touch()
        new = ["ec", "-pkeyopt", "ec_paramgen_curve:" + key] if key.startswith("P-") else [key]
        above = self.dir / f"{issuer or name}.pem"
        sign = ["-cert", above] if issuer else ["-selfsign"]
        start, end = (time.strftime("%Y%m%d%H%M%SZ", time.gmtime(time.time() + 86400 * d)) for d in days)
        for args in (["req", "-new", "-subj", "/CN=" + name, "-nodes", "-newkey", *new, "-keyout", pem.with_suffix(".key"),
                      "-out", pem.with_suffix(".csr")],
                     ["ca", "-batch", "-notext", "-in", pem.with_suffix(".csr"), *sign, "-keyfile",
                      above.with_suffix(".key"), "-startdate", start, "-enddate", end, "-extensions", section, "-out", pem]):
            subprocess.run(["openssl", args[0], "-config", config, *args[1:]], check=True, capture_output=True, timeout=30)
        if issuer:
            pem.write_bytes(pem.read_bytes() + above.read_bytes())
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(pem, pem.with_suffix(".key"))
        return context

    @contextlib.contextmanager
    def listening(self, talk):
        """Run talk(client) in a thread for every connection to a new port."""
        def accept(server):
            with contextlib.suppress(OSError):
                while True:
                    client = server.accept()[0]
                    client.settimeout(10)
                    threading.Thread(target=run, args=(client,), daemon=True).start()
        def run(client):
            with client, contextlib.suppress(OSError):
                talk(client)
        with self.listener(64) as server:
            threading.Thread(target=accept, args=(server,), daemon=True).start()
            yield server.getsockname()[1]

    def secure_talk(self, context, opened, data):
        """An HTTP server behind TLS. The path is the length of the answer."""
        def talk(raw):
            with context.wrap_socket(raw, server_side=True) as client, client.makefile("rb") as stream:
                opened.append(client.version())
                while line := stream.readline():
                    while stream.readline() not in (b"\r\n", b""):
                        pass
                    path = line.split()[1].decode()
                    if path in ("/end", "/cut"):
                        client.sendall(b"HTTP/1.0 200 OK\r\n\r\nabc")
                        if path == "/end":
                            client.unwrap()
                        return
                    client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (int(path[1:]), data[:int(path[1:])]))
        return talk

    HTTPS = '''use http
use web
use https
fn hear(m: Message) uses net { sendSocket(m.socket, "again " + m.data.asText()) }
fn handle(req: Request) -> Response uses net, files {
    if req.path == "/ws" && openSocket(req, "all") { return Response { body: "welcome" } }
    if req.path == "/file" { return Response { body: fileBytes("large").getOr(bytes(0)) } }
    if req.path == "/state" { return Response { body: intText(poolState()[13]) + " " + intText(poolState()[14]) } }
    if req.path == "/parts" {
        startStream(200, "text/plain")
        for i in 0..3 { sendPart(intText(i) + "\\n") }
        return Response { body: "end" }
    }
    return Response { body: req.method + " " + req.path + " " + req.body.asText() }
}
fn main() uses net, args, files, console, clock, random {
    let port = listen(parseInt(arg(0))?)?
    for i in 0..(argCount() - 1) / 2 { useCertificate(arg(2 * i + 1), arg(2 * i + 2))? }
    print(port)
    serveHttp(handle, 2, 5, hear)
}'''

    def test_https_server(self):
        """A server that speaks TLS itself, with its own clients and with those of Python."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        self.certificate("other", "root", "shop", "rsa:2048")
        data = random.Random(4).randbytes(9000000)
        (self.dir / "large").write_bytes(data)
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        client = self.build('''use client
use crypto
use websocket
fn main() uses args, console, connect, files, clock, random {
    var r = FetchRequest { url: "https://localhost:" + arg(0) + "/x", method: "PUT", body: bytes(100000, 97), roots: "root.pem" }
    for _ in 0..2 { print(fetch(r)?.body.len) }
    r.url = "https://127.0.0.1:" + arg(0) + "/file"
    r.maxBytes = 10000000
    print(hexText(sha256(fetch(r)?.body)))
    r.url = "http://localhost:" + arg(0) + "/"
    let plain = fetch(r)?
    print(intText(plain.status) + " " + plain.body.asText())
    var socket = connectSocket(SocketRequest { url: "wss://localhost:" + arg(0) + "/ws", roots: "root.pem" })?
    sendMessage(socket, "hello")?
    for _ in 0..2 {
        socket = nextMessage(socket, 3000)?
        match socket.event { Message(text) { print(text) } Quiet { print("quiet") } Binary(_data) { print("binary") } Closed(code, _reason) { print(code) } }
    }
}''').rename(self.dir / "client")
        with tempfile.NamedTemporaryFile("w") as errors, self.serving(self.HTTPS, "good.pem", "good.key", "other.pem", "other.key", errors=errors) as (port, proc):
            out = subprocess.run([client, str(port)], cwd=self.dir, capture_output=True, text=True, timeout=20)
            self.assertEqual((out.stdout.splitlines(), out.stderr), (["100007", "100007", hashlib.sha256(data).hexdigest(), "400 This port speaks HTTPS, not plain HTTP", "welcome", "again hello"], ""))
            for name, mine in (("localhost", "good"), ("a.shop.test", "other")):
                with context.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5), server_hostname=name) as one, one.makefile("rb") as stream:
                    self.assertEqual((one.version(), ssl.DER_cert_to_PEM_cert(one.getpeercert(True))), ("TLSv1.3", (self.dir / f"{mine}.pem").read_text().split("-----END")[0] + ssl.PEM_FOOTER + "\n"))
                    one.sendall(b"GET /a HTTP/1.1\r\nHost: x\r\n\r\nPOST /b HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\nabcGET /parts HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                    got = stream.read()
                    self.assertIn(b"\r\n\r\nGET /a HTTP/1.1 200 OK\r\n", got)
                    self.assertIn(b"\r\n\r\nPOST /b abcHTTP/1.1 200 OK\r\n", got)
                    self.assertTrue(got.endswith(b"\r\n\r\n2\r\n0\n\r\n2\r\n1\n\r\n2\r\n2\n\r\n3\r\nend\r\n0\r\n\r\n"), got[-200:])
            old = ssl.create_default_context(cafile=self.dir / "root.pem")
            old.maximum_version = ssl.TLSVersion.TLSv1_2
            with self.assertRaisesRegex(ssl.SSLError, "PROTOCOL_VERSION"):
                old.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5), server_hostname="localhost")
            time.sleep(.2)
            with context.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5), server_hostname="localhost") as one:
                one.sendall(b"GET /state HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                # Three connections of the first client, two here and this one, then plain HTTP and TLS 1.2.
                self.assertRegex(one.makefile("rb").read().split(b"\r\n\r\n")[1], rb"^6 2$")
            self.assertEqual(Path(errors.name).read_text(), "")

    def test_https_clients_share_memory(self):
        """An upload has to go because an answer needs its room. The words to one client must not get into the records of the other."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        code = '''use http
use https
fn handle(req: Request) -> Response { return Response { body: bytes(20000000, 97 + req.body.len) } }
fn main() uses net, args, files, console, clock, random {
    let port = listen(0)?
    useCertificate(arg(1), arg(2))?
    bodyLimit(6000000)
    bufferLimit(3000000)
    print(port)
    serveHttp(handle, 2)
}'''
        with self.serving(code, "good.pem", "good.key") as (port, _), contextlib.ExitStack() as clients:
            def client():
                raw = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=10))
                return clients.enter_context(context.wrap_socket(raw, server_hostname="localhost"))
            for _ in range(5):
                upload, reader = client(), client()
                upload.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 5000000\r\n\r\n" + bytes(2500000))
                time.sleep(.2)
                reader.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                self.assertEqual(upload.makefile("rb").readline(), b"HTTP/1.1 503 Service Unavailable\r\n")
                self.assertTrue(reader.makefile("rb").read().split(b"\r\n\r\n", 1)[1] == b"a" * 20000000)

    def test_https_keeps_clients_apart(self):
        """The end of an upload that is refused comes with more bytes behind it. They must not count as words of the next client."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        code = '''use http
use https
use web
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" && openSocket(req, "all") { return Response { body: "welcome" } }
    return Response { body: "upload" }
}
fn hear(m: Message) uses net, clock {
    if m.data == "fill" {
        for _ in 0..80 { sendSocket(m.socket, bytes(100000, 97)) }
        sleepMillis(3000)
    } else { sendSocket(m.socket, "you said " + m.data) }
}
fn main() uses net, args, files, console, clock, random {
    let port = listen(0)?
    useCertificate(arg(1), arg(2))?
    bufferLimit(1048576)
    print(port)
    serveHttp(handle, 2, 9, hear)
}'''
        def said(text):
            return b"\x81" + bytes([128 + len(text)]) + bytes(4) + text
        with self.serving(code, "good.pem", "good.key") as (port, _), contextlib.ExitStack() as clients:
            def client(opens=False):
                raw = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=10))
                one = clients.enter_context(context.wrap_socket(raw, server_hostname="localhost"))
                if opens:
                    one.sendall(b"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==\r\n\r\n")
                    got = b""
                    while not got.endswith(b"\x81\x07welcome"):
                        got += one.recv(1000)
                return one
            quiet, slow, upload = client(True), client(True), client()
            upload.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 20000\r\n\r\n" + b"b" * 10000)
            time.sleep(.3)
            # One worker is busy now, and nobody else holds bytes that could go.
            slow.sendall(said(b"fill"))
            time.sleep(1)
            upload.sendall(b"b" * 10000 + said(b"words of somebody else"))
            self.assertEqual(upload.makefile("rb").readline(), b"HTTP/1.1 503 Service Unavailable\r\n")
            quiet.sendall(said(b"hello"))
            self.assertEqual(quiet.recv(1000)[2:], b"you said hello")

    def test_https_failed_handshakes(self):
        """Clients whose handshake has failed keep their connections open. They must not take the places of those that are in the middle of one."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        context = ssl.create_default_context(cafile=self.dir / "root.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        app = self.build(self.HTTPS)
        proc = subprocess.Popen([app, "0", "good.pem", "good.key"], cwd=self.dir, stdout=subprocess.PIPE, text=True, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256)))
        with proc, contextlib.ExitStack() as clients:
            clients.callback(proc.terminate)
            port = int(proc.stdout.readline())
            def stranger():
                clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=10)).sendall(b"\x19\3\3\0\1a")
            for _ in range(75):
                stranger()
            time.sleep(.2)
            for _ in range(5):
                into, out = ssl.MemoryBIO(), ssl.MemoryBIO()
                one = context.wrap_bio(into, out, server_hostname="localhost")
                raw = clients.enter_context(socket.create_connection(("127.0.0.1", port), timeout=10))
                with contextlib.suppress(ssl.SSLWantReadError):
                    one.do_handshake()
                raw.sendall(out.read())
                while True:
                    into.write(raw.recv(65536))
                    try:
                        one.do_handshake()
                        break
                    except ssl.SSLWantReadError:
                        pass
                stranger()
                time.sleep(.05)
                one.write(b"GET /a HTTP/1.1\r\nHost: x\r\n\r\n")
                raw.sendall(out.read())
                into.write(raw.recv(65536))
                self.assertTrue(one.read(65536).startswith(b"HTTP/1.1 200 OK\r\n"))

    def test_https_certificates(self):
        """What is wrong with a certificate comes out before the server starts, and new files need no restart."""
        self.certificate("root", section="authority")
        for name, section, days in (("good", "server", (-1, 30)), ("new", "server", (-1, 30)), ("old", "server", (-9, -1)), ("early", "server", (5, 30)), ("bare", "nothing", (-1, 30))):
            self.certificate(name, "root", section, days=days)
        self.certificate("wide", "root", key="P-384")
        app = self.build(self.HTTPS)
        (self.dir / "empty").write_text("nothing here")
        for chain, key, reason in (
                ("good.pem", "new.key", "the private key in new.key does not belong to the first certificate in good.pem"),
                ("none.pem", "good.key", "cannot read the certificate: "),
                ("good.pem", "none.key", "cannot read the private key: "),
                ("empty", "good.key", "no certificate in the file empty, expected one that starts with -----BEGIN CERTIFICATE-----"),
                ("good.pem", "empty", ""),
                ("wide.pem", "wide.key", ""),
                ("old.pem", "old.key", "certificate has expired at "),
                ("early.pem", "early.key", "certificate is not valid yet, only from "),
                ("bare.pem", "bare.key", "certificate has no alternative names, so no client accepts it: bare.pem")):
            out = subprocess.run([app, "0", chain, key], cwd=self.dir, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(out.returncode, 0, (chain, key))
            self.assertEqual(out.stdout, "", (chain, key))
            self.assertIn(reason, out.stderr)
            self.assertIn(chain if "certificate" in reason else key, out.stderr)
            if key.endswith(".key") and key != "none.key":
                self.assertNotIn((self.dir / key).read_text().splitlines()[1][:20], out.stderr)
        for end in ("pem", "key"):
            shutil.copy(self.dir / f"good.{end}", self.dir / f"used.{end}")
            os.utime(self.dir / f"used.{end}", (1000000000, 1000000000))
        def shown(port):
            context = ssl.create_default_context(cafile=self.dir / "root.pem")
            context.verify_flags &= ~ssl.VERIFY_X509_STRICT
            with context.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5), server_hostname="localhost") as one:
                pem = ssl.DER_cert_to_PEM_cert(one.getpeercert(True)).split("-----END")[0]
            return next(name for name in ("good", "new") if (self.dir / f"{name}.pem").read_text().startswith(pem))
        with self.serving(self.HTTPS, "used.pem", "used.key") as (port, proc):
            self.assertEqual({shown(port) for _ in range(6)}, {"good"})
            for end in ("pem", "key"):
                shutil.copy(self.dir / f"new.{end}", self.dir / f"next.{end}")
                os.utime(self.dir / f"next.{end}", (1100000000, 1100000000))
                os.replace(self.dir / f"next.{end}", self.dir / f"used.{end}")
            self.assertEqual({shown(port) for _ in range(6)}, {"new"})

    def test_tls_client(self):
        """Python's TLS on the other side, with good and with bad certificates."""
        self.certificate("root", section="authority", key="P-384")
        self.certificate("middle", "root", "authority")
        self.certificate("stranger", section="authority")
        data, opened = random.Random(3).randbytes(300000), []
        digest = lambda n: f"200 {n} {hashlib.sha256(data[:n]).hexdigest()}"
        good = self.certificate("good", "middle")
        retry, old = self.certificate("rsa", "root", key="rsa:2048"), self.certificate("old", "root")
        retry.set_ecdh_curve("prime256v1")
        old.maximum_version = ssl.TLSVersion.TLSv1_2
        app = self.build('''use client
use crypto
fn main() uses args, console, connect, files, clock, random {
    var r = fetchRequest("GET", "", bytes(0))
    r.roots = arg(0)
    r.timeoutMillis = 4000
    for path in split(arg(2), ",") {
        r.url = arg(1) + path
        match fetch(r) {
            Ok(a) { print(intText(a.status) + " " + intText(a.body.len) + " " + hexText(sha256(a.body))) }
            Err(e) { print(e) }
        }
    }
}''')
        def ask(context, paths, host="localhost", roots="root", change=None):
            opened.clear()
            def plain(client):
                client.recv(4096)
                client.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            with self.listening(self.secure_talk(context, opened, data) if context else plain) as port:
                def relay(client):
                    # Flip one bit of what the server sends.
                    with socket.create_connection(("127.0.0.1", port)) as server:
                        def forward():
                            with contextlib.suppress(OSError):
                                while part := client.recv(65536):
                                    server.sendall(part)
                        threading.Thread(target=forward, daemon=True).start()
                        seen = 0
                        while part := bytearray(server.recv(65536)):
                            if seen <= change < seen + len(part):
                                part[change - seen] ^= 16
                            seen += len(part)
                            client.sendall(part)
                with self.listening(relay) as between:
                    place = f"{host}:{between if change else port}"
                    lines = self.run_app(app, self.dir / f"{roots}.pem", "https://" + place, paths)
                    for line in lines:
                        self.assertTrue(line.startswith("200 ") or line.endswith(": " + place), line)
                    return [line.removesuffix(": " + place) for line in lines]
        self.assertEqual(ask(good, "/5,/0,/300000,/70000"), [digest(n) for n in (5, 0, 300000, 70000)])
        self.assertEqual(opened, ["TLSv1.3"])
        # An RSA key, and a curve that takes a second greeting.
        self.assertEqual(ask(retry, "/16384", "127.0.0.1"), [digest(16384)])
        # Only a goodbye ends an answer without a length.
        self.assertEqual(ask(good, "/end,/cut"), [f"200 3 {hashlib.sha256(b'abc').hexdigest()}", "connection lost"])
        for context, change, reason in [
                (self.certificate("late", "middle", days=(-9, -1)), None, r"TLS: certificate has expired at 20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\.000Z"),
                (self.certificate("soon", "middle", days=(1, 9)), None, r"TLS: certificate is not valid yet, only from 20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\.000Z"),
                (self.certificate("elsewhere", "middle", "elsewhere"), None, r'TLS: certificate is not for this host, only for "\*\.localhost", 127\.0\.0\.2'),
                (self.certificate("person", "middle", "person"), None, "TLS: certificate is not for a server"),
                (self.certificate("foreign", "stranger"), None, 'TLS: unknown certificate authority "stranger", a PEM file with its certificate can be named in roots'),
                (self.certificate("alone"), None, "TLS: certificate has signed itself, a PEM file with it can be named in roots"),
                (self.certificate("below", "good"), None, 'TLS: certificate comes from "good", which is no authority'),
                (old, None, "TLS refused by the server: it may not support TLS 1.3, which this client needs"),
                (None, None, "TLS: the server answers without TLS"),
                (good, 150, "TLS: damaged record"), (good, 100000, "TLS: damaged record")]:
            self.assertRegex(ask(context, "/300000", change=change)[0], f"^{reason}$")
        self.assertEqual(ask(good, "/5", roots="absent"), [f"TLS: cannot read trusted authorities: no such file or folder: {self.dir}/absent.pem"])
        (self.dir / "empty.pem").write_text("nothing")
        self.assertEqual(ask(good, "/5", roots="empty"), [f"TLS: no trusted authorities in the file {self.dir}/empty.pem, expected certificates in PEM"])

    def test_tls_names_and_limits(self):
        """Every name of a certificate is compared with every limit above it. A server cannot keep a client busy with that."""
        self.certificate("root", section="authority")
        self.certificate("other", section="authority")
        app = self.build('''use client
fn main() uses args, console, connect, files, clock, random {
    var r = fetchRequest("GET", arg(0), bytes(0))
    r.roots = arg(1)
    r.timeoutMillis = 2000
    match fetch(r) { Ok(a) { print(a.body.asText()) } Err(reason) { print(reason) } }
}''')
        def talk(client):
            with context.wrap_socket(client, server_side=True) as secure:
                secure.recv(65536)
                secure.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\ngood")
        for count, wanted in ((120, "good\n"), (6000, "TLS: certificates have too many names for the limits of their authorities: localhost:PORT\n")):
            more = ("[limited]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign\nnameConstraints=critical,@limits\n[limits]\n"
                    + "".join(f"excluded;DNS.{i}=b{i}\n" for i in range(count)) + "[crowded]\nsubjectAltName=@names\n[names]\nDNS.0=localhost\n"
                    + "".join(f"DNS.{i + 1}=a{i}\n" for i in range(count)))
            self.certificate(f"middle{count}", "root", section="limited", more=more)
            context = self.certificate(f"leaf{count}", f"middle{count}", section="crowded", more=more)
            with self.listening(talk) as port:
                for roots in ("root", "other") if count > 1000 else ("root",):
                    done = subprocess.run([app, f"https://localhost:{port}/", self.dir / f"{roots}.pem"], capture_output=True, text=True, timeout=5)
                    self.assertEqual(done.stdout, wanted.replace("PORT", str(port)))

    def test_tls_drop_by_drop(self):
        """A server that sends its first message in tiny records gets no more time than any other."""
        self.certificate("root", section="authority")
        app = self.build('''use redis
fn main() uses args, console, connect, files, clock, random {
    var db = redisAt("rediss://localhost:" + arg(0) + "/0?roots=root.pem")?
    db.timeoutMillis = 300
    let begin = monotonicNanos()
    match redisGet(db, "a") { Ok(_found) { print("found") } Err(reason) { print(reason) } }
    print((monotonicNanos() - begin) / 1000000 < 2000)
}''')
        def talk(client):
            client.recv(5000)
            with contextlib.suppress(OSError):
                for byte in b"\2\0\xff\xf0" + bytes(65520):
                    client.sendall(b"\x16\3\3\0\1" + bytes([byte]))
                    until = time.perf_counter() + .0004
                    while time.perf_counter() < until: pass
        with self.listening(talk) as port:
            done = subprocess.run([app, str(port)], cwd=self.dir, capture_output=True, text=True, timeout=20)
        self.assertIn("timed out", done.stdout)
        self.assertTrue(done.stdout.endswith("\ntrue\n"), done.stdout)

    def test_tls_more_than_a_goodbye(self):
        """A megabyte behind the goodbye of a server goes nowhere."""
        self.certificate("root", section="authority")
        context = self.certificate("good", "root")
        app = self.build('''use client
fn main() uses args, console, connect, files, clock, random {
    var r = fetchRequest("GET", arg(0), bytes(0))
    r.roots = arg(1)
    r.timeoutMillis = 5000
    for i in 0..4 {
        match fetch(r) { Ok(a) { print(a.body.asText()) } Err(e) { print(e) } }
        // What the client has freed by now has to be whole.
        var parts = emptyList<Bytes>()
        for j in 0..100 { parts.push(bytes(3000, 7)) }
        for p in parts { if p != bytes(3000, 7) { print("changed") } }
    }
}''')
        def talk(client):
            incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
            secure = context.wrap_bio(incoming, outgoing, server_side=True)
            def until(step):
                while True:
                    try:
                        return step()
                    except ssl.SSLWantReadError:
                        client.sendall(outgoing.read())
                        incoming.write(client.recv(65536))
            until(secure.do_handshake)
            until(lambda: secure.read(65536))
            secure.write(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nabc")
            with contextlib.suppress(ssl.SSLWantReadError):
                secure.unwrap()
            with contextlib.suppress(OSError):
                client.sendall(outgoing.read() + b"A" * 1000000)
        with self.listening(talk) as port:
            lines = self.run_app(app, f"https://localhost:{port}/", self.dir / "root.pem")
        self.assertEqual(lines, 4 * [f"connection closed within the response: localhost:{port}"])

    def test_flood_of_wrong_name_answers(self):
        """Somebody who sends wrong answers without end does not keep a lookup beyond its limit."""
        ways = [["unshare", "-rnm"], *[["sudo", "-n", "unshare", "-nm"]] * ("CI" in os.environ)]
        way = next((w for w in ways if shutil.which(w[0]) and subprocess.run([*w, "true"], capture_output=True).returncode == 0), None)
        if way is None: self.skipTest("no network of its own here, its name server needs port 53")
        app = self.build('''use client
fn main() uses console, connect, files, clock, random {
    print(fetch(FetchRequest { url: "http://shop.example/", timeoutMillis: 1000 }).isErr())
}''')
        (self.dir / "resolv.conf").write_text("nameserver 127.0.0.1\n")
        flood = self.dir / "flood.py"
        flood.write_text('''import os, socket, subprocess, sys, time
server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
server.bind(("127.0.0.1", 53))
start = time.monotonic()
app = subprocess.Popen(sys.argv[1:], stdout=subprocess.PIPE, text=True)
_, client = server.recvfrom(4096)
senders = []
for _ in range(8):
    senders.append(os.fork())
    if senders[-1] == 0:
        server.connect(client)
        while time.monotonic() < start + 8:
            try: server.send(b"x")
            except OSError: pass
        os._exit(0)
said = app.communicate(timeout=20)[0].strip()
print(said, time.monotonic() - start)
for pid in senders:
    os.kill(pid, 9)
    os.waitpid(pid, 0)
''')
        done = subprocess.run([*way, "sh", "-c", 'ip link set lo up && mount --bind "$1" "$(realpath /etc/resolv.conf)" && exec "$2" -B "$3" "$4"', "sh",
                               self.dir / "resolv.conf", sys.executable, flood, app], capture_output=True, text=True, timeout=40)
        self.assertEqual(done.returncode, 0, done.stderr)
        failed, took = done.stdout.split()
        self.assertEqual(failed, "true")
        self.assertLess(float(took), 5)

    def test_localhost_asks_no_name_server(self):
        """localhost is this machine without /etc/hosts too, whatever a server for names says."""
        ways = [["unshare", "-rnm"], *[["sudo", "-n", "unshare", "-nm"]] * ("CI" in os.environ)]
        way = next((w for w in ways if shutil.which(w[0]) and subprocess.run([*w, "true"], capture_output=True).returncode == 0), None)
        if way is None: self.skipTest("no network of its own here, its name server needs port 53")
        app = self.build('''use client
fn main() uses args, console, connect, files, clock, random {
    for host in ["localhost", "LocalHost", "shop.localhost", "notlocalhost"] {
        match fetch(FetchRequest { url: "http://" + host + ":" + arg(0) + "/", timeoutMillis: 3000 }) { Ok(a) { print(a.body.asText()) } Err(_) { print("error") } }
    }
}''')
        (self.dir / "resolv.conf").write_text("nameserver 127.0.0.1\nsearch corp.example\n")
        (self.dir / "hosts").write_text("")
        names = self.dir / "names.py"
        names.write_text('''import http.server, socket, subprocess, sys, threading
asked, server = [], socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
server.bind(("127.0.0.1", 53))
def answer():
    while True:
        data, client = server.recvfrom(4096)
        asked.append(data[12:])
        # There is no such name.
        server.sendto(data[:2] + b"\\x81\\x83" + data[4:6] + bytes(6) + data[12:], client)
threading.Thread(target=answer, daemon=True).start()
class Page(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "4")
        self.end_headers()
        self.wfile.write(b"here")
page = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=page.serve_forever, daemon=True).start()
print(subprocess.run([sys.argv[1], str(page.server_address[1])], capture_output=True, text=True, timeout=20).stdout.split())
# The page above asks for the name of its own address.
names = b" ".join(asked).lower()
print(b"notlocalhost" in names and b"localhost" not in names.replace(b"notlocalhost", b""))
''')
        done = subprocess.run([*way, "sh", "-c", 'ip link set lo up && mount --bind "$1" "$(realpath /etc/resolv.conf)" && mount --bind "$2" /etc/hosts && exec "$3" -B "$4" "$5"', "sh",
                               self.dir / "resolv.conf", self.dir / "hosts", sys.executable, names, app], capture_output=True, text=True, timeout=40)
        self.assertEqual((done.returncode, done.stdout), (0, "['here', 'here', 'here', 'error']\nTrue\n"), done.stderr)

    def test_tls_between_workers(self):
        """Workers pass encrypted connections on, also when some are killed."""
        self.certificate("root", section="authority")
        context, data, opened = self.certificate("good", "root"), random.Random(4).randbytes(40000), []
        code = '''use http
use client
use crypto
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    var r = fetchRequest("GET", requestHeader("X-Url"), bytes(0))
    r.roots = requestHeader("X-Roots")
    match fetch(r) {
        Ok(a) { return Response { status: a.status, contentType: "", body: base64(a.body) } }
        Err(e) { return Response { status: 502, contentType: "", body: e } }
    }
}
fn main() uses net, args, console, connect, files, clock, random { print(listen(parseInt(arg(0))?)?) waitLimit(0) serveHttp(handle, 4) }'''
        with self.listening(self.secure_talk(context, opened, data)) as peer, self.serving(code) as (port, proc):
            before = self.descriptors(proc)
            def ask(size):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
                with contextlib.closing(conn), contextlib.suppress(OSError, http.client.HTTPException):
                    conn.request("GET", "/", headers={"X-Url": f"https://localhost:{peer}/{size}", "X-Roots": str(self.dir / "root.pem")})
                    res = conn.getresponse()
                    return res.status, res.read()
                return 0, b""
            sizes = [random.Random(i).choice([1, 100, 16384, 16385, 40000]) for i in range(160)]
            wanted = [(200, base64.b64encode(data[:n])) for n in sizes]
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                self.assertEqual(list(pool.map(ask, sizes)), wanted)
                self.assertLessEqual(len(opened), 4)
                answers = pool.map(ask, sizes)
                for _ in range(5):
                    time.sleep(.02)
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(self.workers(proc)[0], signal.SIGKILL)
                # Whoever got an answer got the right one.
                got = [(a, w) for a, w in zip(answers, wanted) if a[0] == 200]
            self.assertGreater(len(got), 100)
            self.assertEqual([a for a, _ in got], [w for _, w in got])
            self.assertEqual(ask(40000), (200, base64.b64encode(data)))
            time.sleep(.2)
            # Four kept connections, and one that a killed worker was just opening.
            self.assertLessEqual(self.descriptors(proc), before + 5)

    def test_tls_key_change(self):
        """The server of openssl changes its keys and asks for new ones."""
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        app = self.build('''use client
fn main() uses args, console, connect, files, clock, random {
    var r = fetchRequest("GET", arg(0), bytes(0))
    r.roots = arg(1)
    r.timeoutMillis = 5000
    for i in 0..3 { match fetch(r) { Ok(a) { print(a.body.asText()) } Err(e) { print(e) } } }
}''')
        with subprocess.Popen(["openssl", "s_server", "-accept", "127.0.0.1:0", "-tls1_3", "-naccept", "1", "-key", self.dir / "good.key",
                               "-cert", self.dir / "good.pem"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as server:
            try:
                while not (line := server.stdout.readline()).startswith(b"ACCEPT "):
                    self.assertTrue(line)
                port = int(line.rsplit(b":", 1)[1])
                with subprocess.Popen([app, f"https://localhost:{port}/", self.dir / "root.pem"], stdout=subprocess.PIPE, text=True) as client:
                    for i, change in enumerate([b"", b"k\n", b"K\n"]):
                        while (line := server.stdout.readline()).strip():
                            pass
                        for part in (change, b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nn%d" % i):
                            server.stdin.write(part)
                            server.stdin.flush()
                            time.sleep(.05)
                    self.assertEqual(client.communicate(timeout=10)[0].splitlines(), ["n0", "n1", "n2"])
            finally:
                server.kill()

    def test_maps(self):
        out = self.cli("run", self.source('''record Item {
    name: Text
    tags: Map<Text, Int>
}
fn count(words: List<Text>) -> Map<Text, Int> {
    var out = emptyMap<Text, Int>()
    for w in words { out.put(w, out.getOr(w, 0) + 1) }
    return out
}
fn main() uses console {
    let c = count(["a", "b", "a", "c", "b", "a"])
    for k in c.keys() { print(k + "=" + intText(c.getOr(k, -1))) }
    var ids = emptyMap<Int, Text>()
    for i in 0..1000 { ids.put(i * i, "v" + intText(i)) }
    for i in 0..1000 { if i % 3 == 0 { ids.remove(i * i) } }
    print(ids.len)
    match ids.get(49) { Some(v) { print(v) } None { print("none") } }
    match ids.get(9) { Some(v) { print(v) } None { print("none") } }
    let old = ids
    ids.put(9, "again")
    print(old.has(9))
    print(ids.len - old.len)
    var item = Item { name: "x", tags: emptyMap<Text, Int>() }
    item.tags.put("k", 5)
    item.tags.put("k", item.tags.getOr("k", 0) + 1)
    print(item.tags.getOr("k", 0))
    var all = emptyMap<Text, List<Int>>()
    for i in 0..10 { all.put(intText(i % 3), all.getOr(intText(i % 3), emptyList<Int>()).push(i)) }
    for v in all.values() { print(v.len) }
}''')).stdout.decode().split()
        self.assertEqual(out, ["a=3", "b=2", "c=1", "666", "v7", "none", "false", "1", "6", "4", "3", "3"])
        for body, message in [("let m = emptyMap<Float, Int>()", "E206 the keys of a Map are Text or Int, got Float"),
                              ("var m = emptyMap<Text, Int>() m.put(1, 2)", "expected Text, got Int"),
                              ("var m = emptyMap<Text, Int>() m.put(\"a\", \"b\")", "expected Int, got Text"),
                              ("var m = emptyMap<Text, Int>() for x in m { }", "map.keys()"),
                              ("var m = emptyMap<Text, Int>() print(m[1])", "expected Text, got Int"),
                              ("let m = emptyMap<Text, Int>() m[\"a\"] = 1", "m cannot change, declare it with var in line 1"),
                              ("var m = emptyMap<Text, Int>() m.add(1)", "E205")]:
            error = self.cli("check", self.source("fn main() uses console { " + body + " }"), status=1).stderr.decode()
            self.assertIn(message, error.replace("  ", " "), body)

    def test_map_brackets(self):
        source = self.source('''record Group { name: Text, items: List<Text>, total: Int }
record Wrap { items: List<Int> }
record State { groups: Map<Text, Group>, counts: Map<Int, Int>, grid: List<List<Int>> }

fn bump(items: List<Int>, by: Int) -> List<Int> {
    var out = items
    for i in 0..out.len { out[i] += by }
    return out
}

test "a value in brackets" {
    var m = emptyMap<Text, Int>()
    m["a"] = 1
    m["b"] = 2
    m["a"] += 5
    assert(m["a"] == 6)
    assert(m["a"] * m["b"] == 12)
    let key = "b"
    assert(m[key] == 2)
    assert(m[key + ""] == 2)
    assert(m.keys() == ["a", "b"])
    let old = m
    m[key] = 9
    assert(old[key] == 2 && m[key] == 9)
    assert(old == old && m != old)
}

test "a list in a map" {
    var m = emptyMap<Text, List<Int>>()
    for i in 0..10 { m.getOr(["even", "odd"][i % 2], []).push(i) }
    assert(m["even"] == [0, 2, 4, 6, 8])
    assert(m["odd"].len == 5)
    assert(m["odd"][1] == 3)
    m["odd"][1] = 33
    m["odd"][1] += 1
    m["odd"].remove(0)
    m["odd"].insert(0, 7)
    m["odd"].dropLast()
    assert(m["odd"] == [7, 34, 5, 7])
    let copy = m
    m["odd"].push(1)
    assert(copy["odd"].len == 4 && m["odd"].len == 5)
    var sum = 0
    for x in m["even"] { sum += x }
    assert(sum == 20)
    m["even"] = bump(m["even"], 1)
    assert(m["even"][0] == 1 && copy["even"][0] == 0)
    m.put("even", bump(m["even"], 1))
    m.put("even", m.getOr("even", []).push(5))
    m.put("new", m.getOr("new", []).push(5))
    m["new"] = m.getOr("new", []).push(6)
    m["newer"] = m.getOr("newer", [1]).push(6)
    assert(m["even"].len == 6 && m["new"] == [5, 6] && m["newer"] == [1, 6])
    assert(copy["even"] == [0, 2, 4, 6, 8])
}

test "records in a map in a record" {
    var s = State { groups: emptyMap(), counts: emptyMap(), grid: [[1, 2], [3]] }
    let names = ["tea", "nut", "tea", "fig", "tea"]
    for i in 0..names.len {
        let name = names[i]
        s.groups.getOr(name, Group { name: name, items: [], total: 0 }).total += i
        s.groups[name].items.push(intText(i))
        s.counts.getOr(name.len, 0) += 1
    }
    assert(s.groups["tea"].total == 6)
    assert(s.groups["tea"].items.join(",") == "0,2,4")
    assert(s.groups["nut"].name + s.groups["fig"].name == "nutfig")
    assert(s.counts[3] == 5)
    s.groups["tea"] = Group { name: "TEA", items: ["x"], total: s.groups["tea"].total * 2 }
    assert(s.groups["tea"].total == 12 && s.groups["tea"].items == ["x"])
    s.counts[-4] = 5
    assert(s.counts.keys() == [3, -4])
    s.grid[0].push(5)
    assert(s.grid == [[1, 2, 5], [3]])
}

test "bytes and texts" {
    var m = emptyMap<Int, Bytes>()
    m[7] = bytes(3)
    m[7][1] = 65
    m[7][1] += 1
    assert(m[7][1] == 66 && m[7].len == 3)
    var t = emptyMap<Text, Text>()
    t["a"] = "x"
    t["a"] += "y" + intText(5)
    t.getOr("b", "new") += "er"
    assert(t["a"] == "xy5" && t["b"] == "newer")
    var maps = emptyMap<Text, Map<Text, Int>>()
    maps.getOr("a", emptyMap())["b"] = 5
    maps["a"]["c"] = 6
    maps["a"].put("d", 7)
    maps["a"].remove("b")
    assert(maps["a"].keys() == ["c", "d"] && maps["a"]["d"] == 7)
}

test "a part that goes back" {
    var grid = [[1, 2], [3, 4], [5]]
    let first = grid
    for y in 0..grid.len {
        var row = grid[y]
        row.push(y)
        if y == 1 { row[0] = 0 }
        grid[y] = row
        assert(row.len == grid[y].len)
    }
    assert(grid == [[1, 2, 0], [0, 4, 1], [5, 2]] && first == [[1, 2], [3, 4], [5]])
    var m = emptyMap<Text, List<Int>>()
    for i in 0..100 {
        var list = m.getOr("a", [])
        list.push(i)
        m.put("a", list)
        var other = m["a"]
        other[i] += 1
        m["a"] = other
    }
    assert(m["a"].len == 100 && m["a"][99] == 100)
    var s = State { groups: emptyMap(), counts: emptyMap(), grid: grid }
    var g = s.grid
    g.push([7])
    s.grid = g
    var w = Wrap { items: [1] }
    var items = w.items
    items.push(2)
    w.items = items
    assert(s.grid.len == 4 && w.items == [1, 2] && grid.len == 3)
}
fn main() { }''')
        self.assertEqual(self.cli("test", source).stdout.count(b"PASS"), 5)
        for body, message in [('print(m["b"])', 'the map has no key "b"'), ('m["b"] += 1', 'the map has no key "b"'), ("print(ids[7].len)", "the map has no key 7"),
                              ("ids[8].push(5)", "the map has no key 8")]:
            app = self.build('fn main() { var m = emptyMap<Text, Int>() m["a"] = 1 var ids = emptyMap<Int, List<Int>>() ids[5] = [1] print(m["a"] + ids[5].len) ' + body + ' }')
            result = subprocess.run([app], capture_output=True, text=True, timeout=5)
            self.assertEqual((result.stdout, result.returncode), ("2\n", 1), body)
            self.assertIn(message, result.stderr, body)
        for body, message in [('m.getOr("a", 0) = 1', "write map[key] = value"), ('m["a"].x = 1', "E210"), ('m[1] = 1', "expected Text, got Int"),
                              ('m["a"] = "b"', "expected Int, got Text"), ('m.getOr("a", "b") += 1', "expected Int, got Text"), ('m.get("a") += 1', "E")]:
            error = self.cli("check", self.source("fn main() { var m = emptyMap<Text, Int>() " + body + " }"), status=1).stderr.decode()
            self.assertIn(message, error, body)

    def test_cost_of_lists_in_maps(self):
        # A list in a map, a record or a list grows in constant time, whichever way a program writes it.
        head = '''record Group { items: List<Int>, total: Int }
fn work(n: Int) -> Int {
    var m = emptyMap<Text, List<Int>>()
    var g = emptyMap<Int, Group>()
    var grid = [[0], [0]]
    m["a"] = []
    g[5] = Group { items: [], total: 0 }
    let k = 1
    for i in 0..n {
        '''
        for body in ['m["a"].push(i)', 'm.getOr("a", []).push(i)', 'm.getOr("b", []).push(i)', 'm.put("a", m.getOr("a", []).push(i))', 'm["a"] = m["a"].push(i)',
                     'm["b"] = m.getOr("b", []).push(i)', 'var list = m.getOr("a", []) list.push(i) m.put("a", list)', 'var list = m["a"] list.push(i) m["a"] = list',
                     "g[5].items.push(i) g[5].total += i", "g.getOr(k, Group { items: [], total: 0 }).items.push(i)", "var one = g[5] one.items.push(i) g[5] = one",
                     "grid[k].push(i)", "var row = grid[k] row.push(i) grid[k] = row", "grid[k] = grid[k].push(i)"]:
            tail = '''
    }
    return m.getOr("a", []).len + m.getOr("b", []).len + g[5].items.len + g.getOr(k, Group { items: [], total: 0 }).items.len + grid[k].len
}
fn main() uses console { print(work(20000)) print(memoryCopied()) print(memoryLive()) }'''
            size, copied, live = map(int, self.run_app(self.build(head + body + tail))[:3])
            self.assertEqual((size, live), (20001, 0), body)
            self.assertLess(copied, 1_500_000, body)

    def test_enums(self):
        source = self.source('''enum Shape { Circle(radius: Float) Box(width: Float, height: Float) Group(parts: List<Shape>, name: Text) Empty }
enum Color { Red Green Blue }
enum Chain { End Link(value: Int, rest: Chain) }
fn area(s: Shape) -> Float {
    match s {
        Group(parts, _) {
            var sum = 0.0
            for p in parts { sum += area(p) }
            return sum
        }
        Shape.Box(w, h) { return w * h }
        Circle(r) { return 3.0 * r * r }
        Empty { return 0.0 }
    }
}
fn next(c: Color) -> Color {
    match c { Red { return Color.Green } Green { return Color.Blue } Blue { return Color.Red } }
}
fn total(chain: Chain) -> Int {
    var sum = 0
    var here = chain
    while true {
        match here {
            Link(value, rest) {
                sum += value
                here = rest
            }
            End { return sum }
        }
    }
}
fn kind(status: Int) -> Text {
    match status { 200, 201 { return "fine" } -1 { return "none" } 5000000000 { return "large" } else { return "other" } }
}
fn verb(method: Text) -> Int {
    match method { "GET", "HEAD" { return 1 } "PUT" { return 2 } else { return 0 } }
}
fn main() uses console {
    let box = Shape.Box(width: 2.0, height: 3.5)
    let group = Shape.Group([Shape.Circle(1.0), box, Shape.Empty], "all")
    print(area(group))
    print(group.name + box.name)
    print(next(Color.Red) == Color.Green && next(Color.Red) != Color.Blue)
    match Color.from("Blue") { Some(c) { print(next(c).name) } None { print("none") } }
    match Color.from("blue") { Some(c) { print(next(c).name) } None { print("none") } }
    var chain = Chain.End
    for i in 0..300000 { chain = Chain.Link(i, chain) }
    print(total(chain))
    print(kind(201) + kind(-1) + kind(5000000000) + kind(7))
    print(verb("HEAD") + verb("PUT") * 10 + verb("get") * 100)
    var seen = emptyMap<Text, Color>()
    for c in [Color.Red, Color.Blue, Color.Red] { seen.put(c.name, c) }
    print(seen.len)
    var count = 0
    for s in [box, Shape.Empty, group, Shape.Circle(1.0), box] {
        match s { Empty { continue } Circle(r) { break } else { count += 10 } }
        count += 1
    }
    print(count)
}''')
        out = self.cli("run", source).stdout.decode().split()
        self.assertEqual(out, ["10", "GroupBox", "true", "Red", "none", "44999850000", "finenonelargeother", "21", "2", "22"])
        memory = json.loads(self.cli("simulate", source, "--json").stderr.decode())
        self.assertEqual((memory["live_bytes"], memory["metadata_bytes"]), (0, 0))
        head = "enum S { A(x: Int) B C(y: Text, z: Int) }\nenum K { P Q }\nfn main() uses console { let s = S.B let k = K.P "
        for body, message in [("match s { A(x) { } B { } }", "E214 match of S has no arm for C, add it or else { }"),
                              ("match s { A(x) { } A(y) { } else { } }", "E214 second arm for A"),
                              ("match k { P { } Q { } else { } }", "E214 nothing reaches this arm"),
                              ("match s { C(y) { } else { } }", "E214 C(y: Text, z: Int) has 2 values, name each of them or write _"),
                              ("match s { A(x), B { } else { } }", "E214 an arm that names values stands for one variant only"),
                              ("match s { _ { } }", "E214 else { } takes all other values"),
                              ("match 5 { 1 { } }", "E214 match of Int needs an else arm"),
                              ("let t = S.C(\"a\")", "E214 C needs 2 values: C(y: Text, z: Int)"),
                              ("let t = S.C(z: 1, y: \"a\")", "E214 the next value of C(y: Text, z: Int) is y"),
                              ("let t = S.D", "E210 unknown variant D of S, it has A, B, C"),
                              ("let t = Q", "E205 unknown variable: Q, write K.Q"),
                              ("print(s < s)", "E206 S has only the operators == and !="),
                              ("print(k)", "E206 print cannot show a value of the enum K, write print(k.name) for its variant"),
                              ("print(k + 1)", "E206 type mismatch: expected K, got Int")]:
            error = self.cli("check", self.source(head + body + " }"), status=1).stderr.decode()
            self.assertIn(message, error.replace("  ", " "), body)

    def test_lists_of_rows(self):
        """Records with plain fields stand in their list. Loops over them take no memory, and an item that leaves is a value of its own."""
        code = """enum Kind { Red Green }
record Row { low: Int, share: Float, kind: Kind, on: Bool }
record One { n: Int }
record Page { rows: List<Row>, name: Text }
fn total(rows: List<Row>, ones: List<One>) -> Int noalloc {
    var sum = 0
    for row in rows {
        if row.kind == Kind.Green { continue }
        sum += row.low
        if row.low > 90 { break }
    }
    for i in 0..ones.len {
        let one = ones[i]
        sum += one.n * rows[i % rows.len].low
    }
    if rows.any(row => row.on && row.share > 0.5) { sum += rows.count(row => !row.on) + rows.sum(row => row.low % 3) }
    return sum
}
fn work(rounds: Int) {
    var rows = emptyList<Row>()
    for i in 0..100 { rows.push(Row { low: i, share: i.toFloat() / 100.0, kind: if i % 3 == 0 { Kind.Green } else { Kind.Red }, on: i % 2 == 0 }) }
    let ones = [3, 4, 5].map(n => One { n: n })
    let before = rows
    let kept = rows[7]
    rows[7].low = 1000
    rows[8] = rows[7]
    rows[7].on = true
    assert(kept.low == 7 && !kept.on && before[8].low == 8 && !rows[8].on && rows[8].low == 1000 && before != rows)
    var page = Page { rows: rows, name: "a" }
    page.rows[0].low -= 5
    assert(rows[0].low == 0 && page.rows[0].low == -5 && page.rows.contains(rows[1]) && page.rows.indexOf(rows[0]) == 100)
    var sum = 0
    for _ in 0..rounds { sum += total(rows, ones) }
    print(sum)
    print(toJson(rows.slice(7, 9)))
    print(fromJson<List<Row>>(toJson(rows)).getOr([]) == rows)
}
fn main() { work(ROUNDS) }"""
        used = []
        for rounds in [1, 3000]:
            done = self.cli("simulate", self.source(code.replace("ROUNDS", str(rounds))), "--json")
            once = 0
            for i in range(100):
                low = 1000 if i in (7, 8) else i
                if i % 3 == 0: continue
                once += low
                if low > 90: break
            lows = [1000 if i in (7, 8) else i for i in range(100)]
            on = [i % 2 == 0 or i == 7 for i in range(100)]
            on[8] = False
            once += 3 * 0 + 4 * 1 + 5 * 2 + on.count(False) + sum(low % 3 for low in lows)
            self.assertEqual(done.stdout.decode().splitlines(), [str(once * rounds), '[{"low":1000,"share":0.07,"kind":"Red","on":true},{"low":1000,"share":0.07,"kind":"Red","on":false}]', "true"])
            memory = json.loads(done.stderr.decode())
            self.assertEqual([memory[k] for k in ("live_bytes", "metadata_bytes", "packed_list_bytes", "mapped_bytes")], [0, 0, 0, 0])
            used.append(memory["allocations"])
        self.assertEqual(used[0], used[1])
        # The limit counts items and not words, and lists of several GB have right addresses.
        done = self.cli("run", self.source("""record Wide { a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int, h: Int }
record One { n: Int }
fn main() {
    var wide = filledList(80000000, Wide { a: 0, b: 0, c: 0, d: 0, e: 0, f: 0, g: 0, h: 0 })
    wide[79999999].h = 5
    wide[69999999].a = 6
    print(wide.slice(69999999, 70000001)[0].a + wide[79999999].h + wide.len)
    var ones = filledList(134217728, One { n: 0 })
    ones[134217727].n = 4
    print(ones.len)
    ones.push(One { n: 1 })
}"""), status=1, seconds=60)
        self.assertEqual(done.stdout.decode().split(), ["80000011", "134217728"])
        self.assertIn(b":11: a list has at most 134,217,728 items", done.stderr)
        # A whole item needs memory, so a function without memory cannot pass it on.
        head = "record One { n: Int }\nfn of(one: One) -> Int noalloc { return one.n }\nfn first(ones: List<One>) -> Int noalloc { "
        for body in "return of(ones[0])", "let one = ones[0] return of(one)", "var sum = 0 for one in ones { sum += of(one) } return sum", "return if ones.any(of2) { 1 } else { 0 }":
            error = self.cli("check", self.source(head + body + " }\nfn of2(one: One) -> Bool noalloc { return one.n > 0 }\nfn main() { print(first([One { n: 1 }])) }"), status=1).stderr
            self.assertIn(b"E302  the function first is noalloc, but it takes memory", error, body)

    def test_variable_named_like_an_enum(self):
        """Behind the name of a variable stands its field, also when an enum has the same name and a variant like the field."""
        app = self.build("""enum Token { Number(value: Int) End }
record Marks { End: Token }
fn main() {
    let Token = Marks { End: Token.Number(4) }
    let tokens = [Token.End]
    print(Token.End == Token.End) print(tokens[0] == Token.End) print(tokens[0] != Token.End)
}
""")
        self.assertEqual(subprocess.check_output([app], timeout=20), b"true\ntrue\nfalse\n")

    def test_lists_of_enum_rows(self):
        """Enums with plain values stand in their list as well, and a match on an item takes no memory."""
        code = """enum Token { Number(value: Int) Range(low: Int, high: Int, step: Float) End }
fn total(tokens: List<Token>) -> Int noalloc {
    var sum = 0
    for token in tokens {
        match token {
            Number(value) { sum += value }
            Range(low, high, step) { sum += if step > 0.3 { high } else { low } }
            End { break }
        }
    }
    for i in 0..tokens.len {
        if tokens[i] == Token.End || tokens[i].name.len == 5 { continue }
        let token = tokens[i]
        sum += match token { Number(value) { value } else { 1 } }
    }
    return sum + tokens.count(t => t != Token.End) + tokens.sum(t => match t { Range(_, high, _) { high } else { 0 } })
}
fn work(rounds: Int) {
    var tokens = emptyList<Token>()
    for i in 0..90 { tokens.push(if i % 3 == 0 { Token.Number(i) } else if i % 3 == 1 { Token.Range(i, i + 1, i.toFloat() / 100.0) } else { Token.End }) }
    tokens = tokens.filter(t => t != Token.End).push(Token.End)
    let before = tokens
    let kept = tokens[0]
    tokens[0] = Token.Range(5, 6, 0.0)
    tokens[1] = tokens[0]
    tokens[2] = Token.End
    tokens[2] = Token.Number(6)
    assert(kept == Token.Number(0) && before[1] != tokens[1] && tokens[0] == tokens[1] && before[2] == Token.Number(3))
    // The words that a variant does not use never tell two values apart.
    var again = tokens.map(t => match t { Number(value) { Token.Number(value) } Range(low, high, step) { Token.Range(low, high, step) } End { Token.End } })
    assert(again == tokens && again.reversed().reversed() == tokens && again.indexOf(Token.End) == 60 && again.contains(Token.Number(6)))
    again[0] = Token.Range(5, 6, -0.0)
    assert(again == tokens)
    again[0] = Token.Range(5, 6, 0.0 / 0.0)
    assert(again != again && !again.contains(again[0]))
    var sum = 0
    for _ in 0..rounds { sum += total(tokens) }
    print(sum)
    print(toJson(tokens.slice(1, 4) + [Token.End]))
    print(fromJson<List<Token>>(toJson(tokens)).getOr([]) == tokens)
}
fn main() { work(ROUNDS) }"""
        tokens = [(i,) if i % 3 == 0 else (i, i + 1, i / 100) for i in range(90) if i % 3 < 2]
        tokens[0] = tokens[1] = (5, 6, 0.0)
        tokens[2] = (6,)
        once = sum(t[0] if len(t) == 1 else t[1] if t[2] > .3 else t[0] for t in tokens) + sum(t[0] for t in tokens if len(t) == 1) + 60 + sum(t[1] for t in tokens if len(t) == 3)
        used = []
        for rounds in [1, 3000]:
            done = self.cli("simulate", self.source(code.replace("ROUNDS", str(rounds))), "--json")
            self.assertEqual(done.stdout.decode().splitlines(), [str(once * rounds), '[{"type":"Range","low":5,"high":6,"step":0},{"type":"Number","value":6},{"type":"Range","low":4,"high":5,"step":0.04},{"type":"End"}]', "true"])
            memory = json.loads(done.stderr.decode())
            self.assertEqual([memory[k] for k in ("live_bytes", "metadata_bytes", "packed_list_bytes", "mapped_bytes")], [0, 0, 0, 0])
            used.append(memory["allocations"])
        self.assertEqual(used[0], used[1])
        head = "enum One { Is(n: Int) No }\nfn of(one: One) -> Int noalloc { return match one { Is(n) { n } No { 0 } } }\nfn first(ones: List<One>) -> Int noalloc { "
        for body in "return of(ones[0])", "let one = ones[0] return of(one)", "return ones.sum(of)", "return if ones[0] == ones[1] { 1 } else { 0 }":
            error = self.cli("check", self.source(head + body + " }\nfn main() { print(first([One.Is(1), One.No])) }"), status=1).stderr
            self.assertIn(b"E302  the function first is noalloc, but it takes memory", error, body)
        # A variant with 15 values still stands in the list, one with 16 does not.
        for n in 15, 16:
            values = ", ".join(f"v{k}: Int" for k in range(n))
            text = f"enum Many {{ Few(n: Int) All({values}) }}\nfn main() {{\n    var all = emptyList<Many>()\n    for i in 0..1000 {{ all.push(Many.Few(i)) }}\n    all[7] = Many.All({', '.join(map(str, range(n)))})\n    print(all.sum(m => match m {{ Few(n) {{ n }} All({', '.join('_' for _ in range(n - 1))}, last) {{ last }} }}))\n}}"
            done = self.cli("simulate", self.source(text), "--json")
            self.assertEqual(done.stdout.decode(), f"{499500 - 7 + n - 1}\n")
            memory = json.loads(done.stderr.decode())
            self.assertEqual([memory["allocations"] < 100, memory["peak_packed_list_bytes"] > 0], [n == 15] * 2)
        for right, told in ("One.No.name", "type mismatch: expected One, got Text"), ("One.Is", "E214  Is needs its values: One.Is(n: Int)"):
            error = self.cli("check", self.source(f"enum One {{ Is(n: Int) No }}\nfn main() {{ let a = One.Is(1) print(a == {right}) }}"), status=1).stderr
            self.assertIn(told.encode(), error)

    def test_records_without_memory(self):
        # Records, Options, Results and enums that stay in a function take no memory at
        # all, however often a loop makes new ones.
        code = """record Vec { x: Float, y: Float }
record Range { low: Int, high: Int }
enum State { Idle Counting(from: Int, steps: Int) Done(total: Int) }
fn plus(a: Vec, b: Vec) -> Vec { return Vec { x: a.x + b.x, y: a.y + b.y } }
fn times(a: Vec, k: Float) -> Vec { return Vec { x: a.x * k, y: a.y * k } }
fn above(items: List<Int>, limit: Int) -> Option<Int> {
    for item in items { if item > limit { return Some(item) } }
    return None<Int>()
}
fn half(n: Int) -> Result<Int> { return if n % 2 == 0 { Ok(n / 2) } else { Err("odd") } }
fn quarter(n: Int) -> Result<Int> { return Ok(half(half(n)?)?) }
fn wider(r: Range, by: Int) -> Range { return Range { low: r.low - by, high: r.high + by } }
fn moving(rounds: Int) -> Int {
    var place = Vec { x: 1.0, y: 0.0 }
    var speed = Vec { x: 0.0, y: 1.0 }
    for _ in 0..rounds {
        speed = plus(speed, times(place, -0.001))
        place = plus(place, times(speed, 0.001))
    }
    return (place.x * 1000.0).toInt()
}
fn looking(rounds: Int) -> Int {
    let items = [3, 9, 27, 81]
    var sum = 0
    for i in 0..rounds {
        match above(items, i % 100) { Some(item) { sum += item } None { sum += 1 } }
        match quarter(i) { Ok(n) { sum += n } Err(_reason) { sum -= 1 } }
    }
    return sum
}
fn counting(rounds: Int) -> Int {
    var state = State.Idle
    var sum = 0
    var range = Range { low: 0, high: 0 }
    for i in 0..rounds {
        state = match state {
            Idle { State.Counting(i, 1) }
            Counting(from, steps) { if steps == 5 { State.Done(from + steps) } else { State.Counting(from, steps + 1) } }
            Done(total) {
                sum += total
                State.Idle
            }
        }
        range = wider(range, i % 3)
    }
    return sum + range.high - range.low
}
fn main() {
    print(moving(ROUNDS))
    print(looking(ROUNDS))
    print(counting(ROUNDS))
}"""
        used = []
        for rounds in [7, 5000]:
            done = self.cli("simulate", self.source(code.replace("ROUNDS", str(rounds))), "--json")
            x, y, vx, vy, looking, counting, state, low, high = 1.0, 0.0, 0.0, 1.0, 0, 0, None, 0, 0
            for i in range(rounds):
                vx, vy = vx - x * 0.001, vy - y * 0.001
                x, y = x + vx * 0.001, y + vy * 0.001
                looking += next((item for item in [3, 9, 27, 81] if item > i % 100), 1) + (i // 4 if i % 4 == 0 else -1)
                if state is None: state = (i, 1)
                elif state[1] == 0: counting, state = counting + state[0], None
                else: state = (state[0] + 5, 0) if state[1] == 5 else (state[0], state[1] + 1)
                low, high = low - i % 3, high + i % 3
            self.assertEqual(done.stdout.decode().split(), [str(int(x * 1000)), str(looking), str(counting + high - low)])
            memory = json.loads(done.stderr.decode())
            used.append((memory["peak_metadata_bytes"], memory["allocations"], memory["metadata_bytes"]))
        self.assertEqual(used[0], used[1])
        self.assertEqual(used[0][2], 0)
        # A slot can hold a number or a value with an owner, and nobody may look at the
        # word at all. A variable can hold only variants that need no memory anyway.
        done = self.cli("simulate", self.source("""enum Tree { Leaf(on: Bool) Many(all: List<Tree>) One(tree: Tree) }
enum Node { A(n: Int) B(x: Float, t: Text) C }
record Row { items: List<Text>, size: Int }
fn turned(tree: Tree) -> Tree {
    match tree {
        Leaf(on) { return Tree.Leaf(!on) }
        Many(all) { return Tree.Many(allTurned(all)) }
        One(inner) { return Tree.One(turned(inner)) }
    }
}
fn allTurned(all: List<Tree>) -> List<Tree> {
    var out = all
    for i in 0..out.len { out[i] = turned(out[i]) }
    return out
}
fn leaves(tree: Tree) -> Int {
    match tree {
        Leaf(on) { return if on { 1 } else { 100 } }
        Many(all) { return all.map(leaves).sum() }
        One(inner) { return leaves(inner) }
    }
}
fn keep<T>(x: T) -> Result<T> { return Ok(x) }
fn rowOf(name: Text) -> Result<Row> {
    if 0 > 2 { parseInt(name)? }
    return keep(Row { items: ["5", name], size: 2 })
}
fn size(node: Node, more: Int) -> Int {
    match node { A(n) { return n + more } B(x, t) { return t.len + x.toInt() } C { return 10 * more } }
}
fn waiting(rounds: Int) -> Int {
    var node = Node.C
    let l = (Row { items: ["7"], size: rounds }).items
    var k = 0
    while k < rounds {
        k += 1
        for _ in 0..5 { node = Node.C }
    }
    return size(node, l.len) + size(node, 2)
}
fn main() {
    let tree = turned(Tree.Many([Tree.One(Tree.One(Tree.Leaf(true))), Tree.Leaf(false), Tree.Many([Tree.One(Tree.Leaf(false))])]))
    print(leaves(tree))
    print(rowOf("a").isOk())
    print(waiting(2))
}"""), "--json")
        self.assertEqual(done.stdout.decode().split(), ["102", "true", "30"])
        memory = json.loads(done.stderr.decode())
        self.assertEqual((memory["live_bytes"], memory["metadata_bytes"]), (0, 0))

    def test_records_with_many_fields(self):
        # In front of every 64 fields a word tells which of them the record owns. The
        # first field of an enum value is the number of its variant.
        types = ["Text", "Int", "List<Int>", "Option<Text>", "Float"]
        makes = ['"t" + intText(k + #)', "k + #", "[k, #]", 'if (k + #) % 2 == 0 { Some("o" + intText(k + #)) } else { None }', "(k + #).toFloat()"]
        for count in [1, 63, 64, 65, 130, 1000]:
            with self.subTest(fields=count):
                last = count - 1
                fields = ", ".join(f"f{i}: {types[i % 5]}" for i in range(count))
                values = ", ".join(f"f{i}: " + makes[i % 5].replace("#", str(i)) for i in range(count))
                def content(k): return {f"f{i}": [f"t{k + i}", k + i, [k, i], f"o{k + i}" if (k + i) % 2 == 0 else None, float(k + i)][i % 5] for i in range(count)}
                turned = {name: value for name, value in reversed(content(1).items()) if value is not None}
                done = self.cli("simulate", self.source(f"""record Wide {{ {fields} }}
enum Choice {{ Few(n: Int) Many({fields}) }}
fn made(k: Int) -> Wide {{ return Wide {{ {values} }} }}
fn chosen(k: Int) -> Choice {{ return Choice.Many({", ".join(part.split(": ", 1)[1] for part in values.split(", f"))}) }}
fn read(text: Text) -> Text {{ return match fromJson<Wide>(text) {{ Ok(_) {{ "read" }} Err(reason) {{ reason }} }} }}
fn main() {{
    let a = made(1)
    var b = a
    b.f0 = made(5).f0
    b.f{last} = made(5).f{last}
    print(a == made(1) && a != b && [b, a].contains(made(1)))
    let text = toJson(b)
    print(text)
    print(fromJson<Wide>(text)? == b)
    print(fromJson<Wide>({json.dumps(json.dumps(turned))})? == a)
    print(read(text.slice(0, text.len - 1)))
    print(read(text.slice(0, text.len - 1) + ",\\"f{last}\\":" + toJson(made(1).f{last}) + "}}"))
    let c = chosen(3)
    print(c == chosen(3) && c != chosen(4) && c != Choice.Few(3))
    print(toJson(c))
    print(fromJson<Choice>(toJson(c))? == c)
}}"""), "--json")
                lines = done.stdout.decode().splitlines()
                changed = content(1) | {"f0": content(5)["f0"], f"f{last}": content(5)[f"f{last}"]}
                self.assertEqual(json.loads(lines[1]), changed)
                self.assertEqual(json.loads(lines[7]), {"type": "Many"} | content(3))
                self.assertEqual([lines[i] for i in (0, 2, 3, 6, 8)], ["true"] * 5)
                self.assertIn("the text ends too early", lines[4])
                self.assertEqual(lines[5], f"name occurs twice at /f{last}")
                memory = json.loads(done.stderr.decode())
                self.assertEqual([memory["live_bytes"], memory["metadata_bytes"], memory["packed_list_bytes"]], [0, 0, 0])
        # The last fields hold the next record and a text, and all of them go without
        # a function that calls itself.
        fields = ", ".join(f"f{i}: Int" for i in range(70))
        values = ", ".join(f"f{i}: k" for i in range(70))
        done = self.cli("simulate", self.source(f"""record Node {{ {fields}, next: Option<Node>, name: Text }}
fn main() {{
    var first: Option<Node> = None
    for k in 0..100000 {{ first = Some(Node {{ {values}, next: first, name: "n" + intText(k) }}) }}
    match first {{ Some(node) {{ print(node.name) }} None {{ }} }}
}}"""), "--json")
        self.assertEqual(done.stdout.decode().split(), ["n99999"])
        memory = json.loads(done.stderr.decode())
        self.assertEqual([memory["live_bytes"], memory["metadata_bytes"]], [0, 0])

    def test_fields_that_come_back(self):
        # The value of a field goes to a variable, and the record gets a new one later. It
        # owns the new one, although nothing stood there when the record got its memory.
        done = self.cli("simulate", self.source("""record Pair { a: Text, b: Text }
fn other(n: Int) -> Pair { return Pair { a: "a" + intText(n), b: "b" + intText(n) } }
fn once(n: Int) -> Int {
    var pair = other(n)
    if n % 2 == 0 {
        pair = Pair { a: "x" + intText(n), b: "y" + intText(n) }
        let x = pair.a
        print(x.len)
    }
    pair.a = "new" + intText(n)
    return pair.a.len + pair.b.len
}
fn often(n: Int) -> Int {
    var pair = other(n)
    var sum = 0
    for i in 0..n {
        if i % 3 == 0 { pair = Pair { a: "x" + intText(n * i), b: "y" + intText(i) } }
        let x = pair.a
        sum += x.len
        pair.a = x + intText(i)
    }
    return sum + pair.b.len
}
fn main() {
    print(once(1))
    print(once(4))
    print(often(9))
}"""), "--json")
        self.assertEqual(done.stdout.decode().split(), ["6", "2", "6", "35"])
        memory = json.loads(done.stderr.decode())
        self.assertEqual([memory["live_bytes"], memory["metadata_bytes"]], [0, 0])

    def test_moves_of_memory(self):
        """The machine code that moves blocks, on processors with and without large registers."""
        result = subprocess.run([sys.executable, "-B", ROOT / "tests/moves.py", "--seconds", "0.2"], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("without registers of 32 bytes", result.stdout)

    def test_growth_into_released_pages(self):
        """A list grows into the pages behind it that wait, also when they are another mapping of the kernel, which
        cannot move both as one. Then lists and texts of all sizes grow, shrink and go in random order."""
        app = self.build("""
            fn right(list: List<Int>, count: Int) -> Bool {
                if list.len != count { return false }
                for i in 0..count { if list[i] != 3 && i < 45000 || list[i] != i * 7 && i >= 45000 { return false } }
                return true
            }
            fn main() uses console {
                var before = bytes(6000000, 7)
                var list = filledList(45000, 3)
                print(before[5999999])
                before = bytes(1, 1)
                for i in 45000..400000 { list.push(i * 7) }
                print(right(list, 400000))
                for i in 400000..3000000 { list.push(i * 7) }
                print(right(list, 3000000))
            }
        """)
        self.assertEqual(self.run_app(app), ["7", "true", "true"])
        code = """
            fn next(state: Int) -> Int { return (state * 1103515245 + 12345) % 2147483648 }
            fn right(list: List<Int>, slot: Int) -> Bool {
                for i in 0..list.len { if list[i] != i * 8 + slot { return false } }
                return true
            }
            fn piece(n: Int, slot: Int) -> Text {
                var out = ""
                for i in 0..n { out += intText((i + slot) % 10) }
                return out
            }
            fn sound(text: Text, slot: Int) -> Bool {
                var i = 0
                for b in text.asBytes() {
                    if b != 48 + (i % 1000 + slot) % 10 { return false }
                    i += 1
                }
                return true
            }
            fn main() uses console, args {
                var state = parseInt(arg(0)).getOr(1)
                let steps = parseInt(arg(1)).getOr(100)
                var lists = [emptyList<Int>(), emptyList<Int>(), emptyList<Int>(), emptyList<Int>(), emptyList<Int>()]
                var texts = ["", "", "", "", ""]
                var pieces = emptyList<Text>()
                for slot in 0..5 { pieces.push(piece(1000, slot)) }
                var wrong = 0
                for step in 0..steps {
                    state = next(state)
                    let slot = state / 65536 % 5
                    state = next(state)
                    let kind = state / 65536 % 10
                    state = next(state)
                    var size = state / 65536 % 1000
                    if size % 3 == 0 { size *= 300 } else if size % 3 == 1 { size *= 40 }
                    if kind < 4 {
                        let from = lists[slot].len
                        for i in from..from + size { lists[slot].push(i * 8 + slot) }
                    } else if kind < 7 {
                        if size % 2 == 0 { texts[slot] += pieces[slot].repeat(size / 100) } else {
                            for _ in 0..size / 100 { texts[slot] += pieces[slot] }
                        }
                    } else if kind == 7 { lists[slot] = emptyList<Int>() } else if kind == 8 { texts[slot] = "" } else if lists[slot].len > size {
                        lists[slot] = lists[slot].slice(0, size)
                    }
                    if step % 8 == 0 {
                        for k in 0..5 { if !right(lists[k], k) || !sound(texts[k], k) { wrong += 1 } }
                    }
                }
                for k in 0..5 { if !right(lists[k], k) || !sound(texts[k], k) { wrong += 1 } }
                lists = []
                texts = []
                pieces = []
                print("" + intText(wrong) + " wrong, " + intText(memoryLive()) + " bytes in use")
            }
        """
        app = self.build(code)
        with concurrent.futures.ThreadPoolExecutor() as pool:
            for lines in pool.map(lambda seed: self.run_app(app, str(seed), "250"), range(6)):
                self.assertEqual(lines, ["0 wrong, 1 bytes in use"])
        # With hardly any registers this takes up to five times as long, see few_registers.py.
        numbers = json.loads(self.cli("simulate", self.source(code), "--json", "--", "7", "250", seconds=60).stderr.splitlines()[-1])
        self.assertEqual([numbers[k] for k in ("live_bytes", "mapped_bytes", "metadata_bytes")], [0, 0, 0])

    def test_parts_outlive_their_record(self):
        # A record lends its parts to a loop or a variable. On some ways it goes before them,
        # and what comes next takes a block of the same size.
        done = self.cli("run", self.source("""record Shelf { name: Text, items: List<Text>, size: Int }
record House { shelf: Shelf, number: Int }

fn made(n: Int) -> Text { return "a text with the number " + intText(n) }
fn shelf(n: Int) -> Shelf { return Shelf { name: made(n), items: ["one", made(n + 1), made(n + 2)], size: n } }
fn look(shelf: Shelf) -> Int {
    var sum = 0
    for i in 0..6 { if i % 3 == shelf.size { sum += i * shelf.items.len } else { sum += shelf.size + shelf.items[1].len } }
    return sum + shelf.size + shelf.items.len + shelf.name.len
}
fn lookInside(house: House) -> Int {
    var sum = house.number
    for i in 0..3 { sum += look(house.shelf) * i }
    return sum + house.shelf.size + house.number
}
fn early(shelf: Shelf, least: Int) -> Int uses console {
    for text in shelf.items {
        if text.len > least {
            let n = look(shelf)
            let other = made(n)
            print(text + "," + intText(other.len))
            return n
        }
    }
    return look(shelf)
}
fn broken(shelf: Shelf, least: Int) -> Text {
    var found = "nothing"
    for text in shelf.items {
        if text.len > least {
            let other = made(look(shelf))
            found = text + "," + other
            break
        }
        if text == "more" { found = intText(look(shelf)) }
    }
    return found
}
fn kept(shelf: Shelf, first: Bool) -> Text {
    let items = shelf.items
    let name = shelf.name
    if first {
        let other = made(look(shelf))
        return items[1] + "," + name + "," + other
    }
    return items[2] + "," + intText(look(shelf))
}
fn deep(house: House, least: Int) -> Text {
    for text in house.shelf.items {
        if text.len > least {
            let other = made(lookInside(house))
            return text + "," + other
        }
    }
    return intText(lookInside(house))
}
fn option(shelf: Shelf, least: Int) -> Text {
    match shelf.items.find(text => text.len > least) {
        Some(text) {
            let other = made(look(shelf))
            return text + "," + other
        }
        None { return intText(look(shelf)) }
    }
}
fn main() uses console {
    let before = memoryLive()
    for least in [4, 99] {
        for n in 0..3 {
            print(early(shelf(n), least))
            print(broken(shelf(n), least))
            print(deep(House { shelf: shelf(n), number: n }, least))
            print(option(shelf(n), least))
        }
    }
    for n in 0..3 { print(kept(shelf(n), true) + "," + kept(shelf(n), false)) }
    print(memoryLive() - before)
}
""")).stdout.decode().splitlines()

        def made(n): return f"a text with the number {n}"

        def look(n): return sum(i * 3 if i % 3 == n else n + len(made(n + 1)) for i in range(6)) + n + 3 + len(made(n))

        def inside(n): return n + sum(look(n) * i for i in range(3)) + n + n
        lines = []
        for found in (True, False):
            for n in range(3):
                text = made(n + 1)
                if found: lines += [f"{text},{len(made(look(n)))}", str(look(n)), f"{text},{made(look(n))}", f"{text},{made(inside(n))}", f"{text},{made(look(n))}"]
                else: lines += [str(look(n)), "nothing", str(inside(n)), str(look(n))]
        lines += [f"{made(n + 1)},{made(n)},{made(look(n))},{made(n + 2)},{look(n)}" for n in range(3)]
        self.assertEqual(done, [*lines, "0"])

    def test_known_ways(self):
        # A way passes by a question whose answer it knows. Each value has to come along,
        # and what a variable can be is decided before the first way changes.
        done = self.cli("run", self.source("""enum Kind { Red Green Blue }

fn isThere(n: Int) -> Bool {
    for i in 0..n { if i * i == 25 { return true } }
    return false
}
fn lines(list: List<Int>) -> Int uses console {
    var rank = 0
    var from = 0
    for i in 0..list.len {
        if list[i] == 10 {
            let signs = i - from
            if signs > 1 && isThere(signs) { rank = signs }
            if rank > 0 { print(i) }
            from = i + 1
        }
    }
    return rank
}
// Both ways behind a question lead to the same place, with different values.
fn sameGoal(a: Int, b: Int, kind: Kind) -> Text {
    var text = "text"
    var found = Kind.Red
    if a == 0 {
        while a > 0 { text += "x" }
        if b == 0 {
            found = kind
            if text == "" { found = Kind.Green }
        }
    }
    return found.name + text
}
// Both ways pass by the same question and give a variable different values.
fn sameQuestion(a: Int, b: Int) -> Int uses console {
    var text = "text"
    var k = 0
    if a < 5 {
        while a > 9 { text += "x" }
        if a == 0 && b > 2 || b > 5 {
            k = 1
            if text == "" { k = 7 }
        }
        if k == 1 { print("one") } else { print("none") }
    }
    return k
}
// The number that is divided comes from a question that some ways pass by.
fn divided(k: Int) -> Int {
    let a = [[k, k]].filter(x => false).sum(x => k + 659418) % 8
    assert(a == [[k, k]].filter(x => false).sum(x => k + 659418) % 8)
    let b = [[k, k], [k]].sum(x => x.len - 2 * k) % 8
    assert(b == [[k, k], [k]].sum(x => x.len - 2 * k) % 8)
    return a * 100 + b
}
fn states(text: Text) -> Text {
    var state = 0
    var words = 0
    var quoted = 0
    for b in text.asBytes() {
        if state == 0 && b != 32 {
            state = if b == 34 { 2 } else { 1 }
            words += 1
        } else if state == 1 && b == 32 { state = 0 } else if state == 2 {
            if b == 34 { state = 0 } else { quoted += 1 }
        }
    }
    return intText(words) + " " + intText(quoted) + " " + intText(state)
}
fn firstOf(list: List<Int>, limit: Int) -> Int {
    var found = None<Int>()
    for x in list {
        if x > limit { found = Some(x) }
        if found != None<Int>() { break }
    }
    match found { Some(x) { return x } None { return -1 } }
}
fn main() uses console {
    print(lines([10, 1, 1, 1, 1, 1, 1, 1, 10, 10, 10]))
    print(lines([10, 1, 1, 10, 10]))
    for a in 0..2 { for b in 0..2 { print(sameGoal(a, b, Kind.Blue)) } }
    for a in 0..2 { for b in [2, 3, 5, 6] { print(sameQuestion(a, b)) } }
    for k in [0, 1, 7] { print(divided(k)) }
    print(states("one \\"two three\\" four \\"five"))
    print(firstOf([1, 2, 3, 4], 2))
    print(firstOf([1, 2, 3, 4], 9))
}
""")).stdout.decode().split()
        marks = ["8", "9", "10", "7", "0", "Bluetext", "Redtext", "Redtext", "Redtext"]
        for a in range(2):
            for b in [2, 3, 5, 6]:
                k = int(a == 0 and b > 2 or b > 5)
                marks += ["one" if k else "none", str(k)]
        for k in [0, 1, 7]:
            n = 2 - 2 * k + 1 - 2 * k
            marks.append(str(n - 8 * int(n / 8)))
        self.assertEqual(done, marks + ["4", "13", "2", "3", "-1"])

    def test_choices_without_a_jump(self):
        # A small step that only one way takes needs no jump. A sum that gets too large
        # still ends the program only when this way is taken.
        code = """fn guarded(n: Int, k: Int, add: Bool) -> Int {
    var sum = n
    if add { sum += k }
    return sum
}
fn either(n: Int, k: Int, add: Bool) -> Int {
    var sum = n
    if add { sum += k } else { sum -= k }
    return sum
}
fn both(n: Int, k: Int, add: Bool) -> Int {
    var sum = n
    var steps = 0
    if add {
        sum += k
        steps = 1
    } else { steps = 2 }
    return sum - steps
}
fn turned(n: Int, k: Int, add: Bool) -> Int { return if add { n } else { k - n } }
fn name(flag: Bool, given: Text) -> Text {
    let word = if flag { "yes" } else { "no" }
    let other = if flag { given } else { "" }
    return word + other
}
fn late(n: Int, flag: Bool, given: Text) -> Text uses console {
    var word = if flag { "bc" } else { given }
    let list = [n, n].filter(x => flag)
    word = if n == 5 { word } else { "" }
    print(flag)
    return word + intText(list.len)
}
fn half(flag: Bool, n: Float) -> Float { return if flag { n } else { n / 2.0 } }
fn counts(list: List<Int>, limit: Int) -> List<Int> {
    var least = list[0]
    var greatest = list[0]
    var above = 0
    var bits = 0
    for x in list {
        if x < least { least = x }
        if x > greatest { greatest = x }
        if x > limit { above += 1 }
        if x % 2 == 0 { bits = bitOr(bits, 1) } else { bits = bitXor(bits, 2) }
    }
    return [least, greatest, above, bits]
}
fn main() uses console {
    let most = 9223372036854775807
    print(guarded(most, 1, false))
    print(guarded(most - 1, 1, true))
    print(either(most, -1, true))
    print(either(-most, -5, false))
    print(both(most, most, false))
    print(both(5, 2, true))
    print(turned(-most, most, true))
    print(turned(1, most, false))
    print(name(true, "!") + name(false, "!"))
    print(late(5, true, "a") + late(5, false, "a") + late(4, false, "a"))
    print(half(true, 2.5) + half(false, 2.5))
    for x in counts([3, -7, 12, 5, 5, 40], 4) { print(x) }
    LAST
}
"""
        most = 2 ** 63 - 1
        lines = [most, most, most - 1, 5 - most, most - 2, 6, -most, most - 1, "yes!no", "true", "false", "false", "bc2a00", 3.75, -7, 40, 4, 1]
        for last, wrong in [("print(guarded(most, 1, true))", True), ("print(either(-most, 2, false))", True), ("print(both(2, most, true))", True),
                            ("print(turned(-1, most, false))", True), ("print(guarded(-most, -1, false))", False)]:
            path = self.source(code.replace("LAST", last))
            done = self.cli("run", path, status=int(wrong))
            self.assertEqual(done.stdout.decode().split(), [str(x) for x in lines + ([] if wrong else [-most])])
            if wrong: self.assertIn(b"integer overflow, the result needs more than 64 bits", done.stderr)

    def test_sums_that_nobody_reads(self):
        # Only the check of such a sum stays in the program. It has to end it in the same
        # cases, wherever the two numbers come from, also when all registers are taken.
        least, most = -2 ** 63, 2 ** 63 - 1
        operands = {"a": lambda a, b: a, "b": lambda a, b: b, "list[i]": lambda a, b: a, "list[j]": lambda a, b: b, "pair.first": lambda a, b: a,
                    "pair.second": lambda a, b: b, "list.len": lambda a, b: 2, "3": lambda a, b: 3, "-4000000001": lambda a, b: -4000000001, str(most): lambda a, b: most}
        signs = {"+": ("tryAdd", lambda x, y: x + y), "-": ("trySub", lambda x, y: x - y), "*": ("tryMul", lambda x, y: x * y)}
        head = "a: Int, b: Int, list: List<Int>, i: Int, j: Int, pair: Pair"
        sums = [(x, sign, y) for x in operands for sign in signs for y in operands if x[0] not in "-39" or y[0] not in "-39"]
        code = ["record Pair { first: Int, second: Int }", "fn numbers(from: Int) -> Result<List<Int>> uses args {", "    var list = emptyList<Int>()",
                "    for k in from..argCount() { list.push(parseInt(arg(k))?) }", "    return Ok(list)", "}"]
        for n, (x, sign, y) in enumerate(sums):
            code += [f"fn free{n}({head}) -> Int {{", f"    var _sum = {x}", f"    _sum {sign}= {y}", "    return 5", "}",
                     f"fn full{n}({head}, more: List<Int>) -> Int {{", *(f"    let m{k} = more[{k}]" for k in range(14)), f"    var _sum = {x}", f"    _sum {sign}= {y}",
                     "    return " + " + ".join(f"m{k} * (m{(k + 5) % 14} + {k})" for k in range(14)), "}",
                     f"fn asked{n}({head}) -> Int {{", f"    match {signs[sign][0]}({x}, {y}) {{", "        Ok(sum) { return sum % 1000 }", "        Err(_reason) { return 1234 }", "    }", "}"]
        code += ["fn main() uses console, args {", "    let list = numbers(1)?", "    let pair = Pair { first: list[0], second: list[1] }", "    let more = list.map(x => x % 7)",
                 "    let many = more + more + more + more + more + more + more", "    let i = more.len - 2", "    match parseInt(arg(0))? {",
                 *(f"        {n} {{ print(free{n}(list[0], list[1], list, i, i + 1, pair) + full{n}(list[0], list[1], list, i, i + 1, pair, many)) }}" for n in range(len(sums))),
                 *(f"        {n + 1000} {{ print(full{n}(list[0], list[1], list, i, i + 1, pair, many)) }}" for n in range(len(sums))),
                 "        else {", *(f"            print(asked{n}(list[0], list[1], list, i, i + 1, pair))" for n in range(len(sums))), "        }", "    }", "}"]
        app = self.build("\n".join(code))
        rest = lambda n, k: n - k * int(abs(n) // k * (1 if n >= 0 else -1))
        values = [(most, 1), (least, -1), (1, least), (2 ** 62, 2 ** 62), (-2 ** 62, -2 ** 62 - 1), (3037000500, 3037000500), (-3037000500, 3037000499), (-7, 40), (0, least)]
        jobs = [(n + start, x, sign, y, *values[(n + turn) % len(values)]) for n, (x, sign, y) in enumerate(sums) for start in (0, 1000) for turn in (0, 4)]

        def runs(job):
            n, x, sign, y, a, b = job
            fits = least <= signs[sign][1](operands[x](a, b), operands[y](a, b)) <= most
            done = subprocess.run([app, str(n), str(a), str(b)], capture_output=True)
            small = [rest(a, 7), rest(b, 7)] * 7
            total = sum(small[k] * (small[(k + 5) % 14] + k) for k in range(14)) + (5 if n < 1000 else 0)
            right = (0, f"{total}\n".encode()) if fits else (1, b"")
            if (done.returncode, done.stdout) != right or not fits and b"integer overflow, the result needs more than 64 bits" not in done.stderr:
                return f"{x} {sign} {y} with a = {a} and b = {b}: {done.returncode} {done.stdout!r} {done.stderr!r}, expected {right}"
        with concurrent.futures.ThreadPoolExecutor(4) as pool: self.assertEqual([wrong for wrong in pool.map(runs, jobs) if wrong], [])
        for a, b in values:
            results = [signs[sign][1](operands[x](a, b), operands[y](a, b)) for x, sign, y in sums]
            expected = [rest(n, 1000) if least <= n <= most else 1234 for n in results]
            self.assertEqual([int(x) for x in self.run_app(app, "9999", str(a), str(b))], expected, (a, b))

    def test_lent_arguments(self):
        # A function that only looks at an argument leaves its release to the caller, who
        # often need not count anything. The value stays the same while the function looks
        # at it, whatever happens to other owners, and in the end everything is released.
        done = self.cli("simulate", self.source("""record Shelf { name: Text, books: List<Text>, size: Int }

fn weight(t: Text, factor: Int) -> Int {
    var sum = 1
    for b in t.asBytes() { sum = (sum * factor + b) % 1000003 }
    if sum % 2 == 0 { return sum + t.len }
    return sum
}
fn deeper(t: Text, n: Int) -> Int {
    if n == 0 { return weight(t, 31) }
    return deeper(t, n - 1) + 1
}
fn even(t: Text, n: Int) -> Int { if n == 0 { return weight(t, 3) } return odd(t, n - 1) }
fn odd(t: Text, n: Int) -> Int { if n == 0 { return weight(t, 5) } return even(t, n - 1) }
fn outer(t: Text, n: Int) -> Int {
    let first = weight(t, 67)
    let more = if n == 0 { 0 } else { inner(n - 1) }
    return first + more + t.len
}
fn inner(n: Int) -> Int { return outer("inner" + intText(n), n) % 1000 + 1 }
fn total(shelf: Shelf) -> Int {
    var sum = weight(shelf.name, 7)
    for book in shelf.books { sum = (sum * 3 + weight(book, 11)) % 1000003 }
    return sum + shelf.size
}
fn place(shelf: Shelf, wanted: Text) -> Int {
    for i in 0..shelf.books.len { if shelf.books[i] == wanted { return i } }
    return -1
}
fn changed(start: Shelf) -> Int {
    var shelf = start
    let first = shelf.books[0]
    let before = weight(first, 13)
    shelf.books[0] = "new" + intText(before % 10)
    let now = weight(shelf.books[0], 13) + weight(first, 13)
    shelf.name = shelf.name + first
    shelf.books[1] += intText(weight(shelf.books[1], 2) + place(shelf, first))
    return (now + total(shelf) * 3 + total(start) + place(start, first)) % 1000003
}
fn kept(t: Text, n: Int) -> List<Text> {
    if n > 3 { return [t, t + "!"] }
    if weight(t, 17) % 2 == n % 2 { return [intText(weight(t, 19))] }
    return []
}
fn grown(list: List<Text>, t: Text, n: Int) -> List<Text> {
    var out = list
    for i in 0..n {
        out.push(t + intText(i))
        out[0] = out[out.len - 1] + intText(weight(out[0], 23) + weight(out[i], 29))
    }
    return out
}
fn maybe(o: Option<Text>, n: Int) -> Int {
    match o {
        Some(t) { return weight(t, n) + weight(t, n + 1) }
        None { return n }
    }
}
fn all(list: List<Text>) -> Int {
    var sum = 0
    for t in list { sum = (sum * 31 + weight(t, 37)) % 1000003 }
    return sum
}
fn main() uses console, args {
    let name = "shelf " + intText(argCount())
    let shelf = Shelf { name: name, books: ["one" + name, "two" + name, "three" + name], size: 3 }
    print(deeper(name, 5) + deeper("x" + name, 3))
    print(even(name, 4) + odd(name, 4) + even(name + name, 3))
    print(outer(name, 6))
    print(changed(shelf))
    print(changed(Shelf { name: "", books: ["", name], size: 0 }))
    print(total(shelf) + place(shelf, "three" + name) + place(shelf, "four"))
    for n in 0..6 { print(kept(name, n).join(",") + kept(name + "?", n).join(";")) }
    let list = grown(shelf.books, name, 4)
    print(all(list) + all(shelf.books) + all(grown(list, list[2], 3)) + all(list))
    print(maybe(Some(name), 41) + maybe(None, 43) + maybe(Some(shelf.books[1]), 47))
    print(all(list.map(t => t + intText(weight(t, 53)))) + list.count(t => weight(t, 59) % 2 == 0))
    print(all(list.sortedBy(t => weight(t, 61))))
    for sum in [[name, name], [name], []].map(x => all(x)) { print(sum) }
}"""), "--json")

        def weight(t, factor):
            total = 1
            for b in t.encode(): total = (total * factor + b) % 1000003
            return total + len(t) if total % 2 == 0 else total

        def outer(t, n): return weight(t, 67) + (outer(f"inner{n - 1}", n - 1) % 1000 + 1 if n else 0) + len(t)

        def total(shelf):
            result = weight(shelf[0], 7)
            for book in shelf[1]: result = (result * 3 + weight(book, 11)) % 1000003
            return result + shelf[2]

        def place(shelf, wanted): return shelf[1].index(wanted) if wanted in shelf[1] else -1

        def changed(start):
            shelf = [start[0], [*start[1]], start[2]]
            first = shelf[1][0]
            shelf[1][0] = f"new{weight(first, 13) % 10}"
            now = weight(shelf[1][0], 13) + weight(first, 13)
            shelf[0] += first
            shelf[1][1] += str(weight(shelf[1][1], 2) + place(shelf, first))
            return (now + total(shelf) * 3 + total(start) + place(start, first)) % 1000003

        def kept(t, n): return [t, t + "!"] if n > 3 else [str(weight(t, 19))] if weight(t, 17) % 2 == n % 2 else []

        def grown(out, t, n):
            out = [*out]
            for i in range(n):
                out.append(f"{t}{i}")
                out[0] = out[-1] + str(weight(out[0], 23) + weight(out[i], 29))
            return out

        def maybe(t, n): return n if t is None else weight(t, n) + weight(t, n + 1)

        def every(texts):
            result = 0
            for t in texts: result = (result * 31 + weight(t, 37)) % 1000003
            return result
        name = "shelf 0"
        shelf = [name, ["one" + name, "two" + name, "three" + name], 3]
        texts = grown(shelf[1], name, 4)
        expected = [weight(name, 31) + 5 + weight("x" + name, 31) + 3, weight(name, 3) + weight(name, 5) + weight(name + name, 5), outer(name, 6),
                    changed(shelf), changed(["", ["", name], 0]), total(shelf) + 2 - 1,
                    *(",".join(kept(name, n)) + ";".join(kept(name + "?", n)) for n in range(6)),
                    every(texts) * 2 + every(shelf[1]) + every(grown(texts, texts[2], 3)), maybe(name, 41) + 43 + maybe(shelf[1][1], 47),
                    every([t + str(weight(t, 53)) for t in texts]) + sum(weight(t, 59) % 2 == 0 for t in texts),
                    every(sorted(texts, key=lambda t: weight(t, 61))), every([name, name]), every([name]), 0]
        self.assertEqual(done.stdout.decode().split("\n"), [*map(str, expected), ""])
        memory = json.loads(done.stderr.decode())
        self.assertEqual([memory["live_bytes"], memory["metadata_bytes"], memory["packed_list_bytes"]], [0, 0, 0])

    def test_text_that_only_one_variant_owns(self):
        # In one variant the word is a text of the program, in another one a number. The
        # question who owns it ends in a choice between this text and nothing.
        code = """enum Node { A(n: Int) B(x: Float, t: Text) C D(l: List<Int>, n: Int) }
enum One { Of(n: Int) }

fn mixed(h: Int, v: Int) -> Int { return h * 31 + v }

fn walk(node: Node, text: Text) -> Int {
    var h = 1
    var one = One.Of(1)
    let v = if text == "" { Node.B(1.5, "") } else { node }
    let w = Node.B(2.5, "constant")
    if [7].contains(text.len) { }
    match w {
        A(n) { h = n }
        B(x, t) { one = if x > 3.0 { One.Of(1) } else if w != v { One.Of(t.len) } else { One.Of(3) } }
        C { }
        D(_, n) {
            let i = min(3, n)
            h = mixed(h, i)
        }
    }
    match v { A(n) { h = mixed(h, n) } B(x, t) { h = mixed(h, t.len + x.toInt()) } C { h = mixed(h, 5) } D(l, n) { h = mixed(h, l.len + n) } }
    match one { Of(n) { return mixed(h, n) } }
}

fn main() {
    print(walk(Node.C, ""))
    print(walk(Node.C, "a"))
    print(walk(Node.A(4), "a"))
    print(walk(Node.B(7.25, "text"), "a"))
    print(walk(Node.B(2.5, "constant"), "a"))
    print(walk(Node.D([1, 2], 9), "a"))
}
"""
        def mixed(h, v): return h * 31 + v
        expected = [mixed(mixed(1, k), n) for k, n in [(1, 8), (5, 8), (4, 8), (11, 8), (10, 3), (11, 8)]]
        self.assertEqual([int(line) for line in self.cli("run", self.source(code)).stdout.split()], expected)

    def test_names_of_variants_beside_texts(self):
        # Nobody owns the name of a variant, because it stands in the program. A variable that holds such a name or a
        # text of its own may hold the same text as another variable, so both count its owners together.
        done = self.cli("simulate", self.source("""enum Kind { Red Green Blue }
fn joined(n: Int) -> Text {
    let first = intText(n) + "."
    var other = first
    if n % 7 == 0 { other = Kind.Green.name }
    var all = ""
    for i in 0..9 {
        all += first + other + "," + first + ";"
        all += intText(n * i)
    }
    return all + first
}
fn names(kinds: List<Kind>, texts: List<Text>) -> List<Text> {
    var out: List<Text> = []
    for i in 0..kinds.len {
        var name = kinds[i].name
        if i % 3 == 1 { name = texts[i % texts.len] }
        out.push(name)
        out.push(name + texts[0])
        out[0] = name
    }
    return out
}
fn main() uses console, args {
    print(joined(1234567))
    print(joined(70))
    print(names([Kind.Blue, Kind.Red, Kind.Green, Kind.Blue, Kind.Blue], ["a" + intText(argCount()), "b" + intText(argCount())]).join(" "))
}"""), "--json")
        def joined(n):
            first = f"{n}."
            other = "Green" if n % 7 == 0 else first
            return "".join(f"{first}{other},{first};{n * i}" for i in range(9)) + first
        self.assertEqual(done.stdout.decode().split("\n"), [joined(1234567), joined(70), "a0 Bluea0 b0 b0a0 Green Greena0 Blue Bluea0 a0 a0a0", ""])
        self.assertEqual(json.loads(done.stderr.decode())["live_bytes"], 0)

    def test_enums_in_json_and_tools(self):
        types = '''/// One step.
enum Step as "kind" {
    Run(name: Text as "n", limit: Option<Int>) as "run"
    Stop
}
/// How bad it is.
enum Level { Low as "low" High }
record Plan { level: Level, steps: List<Step> }
'''
        source = self.source(types + '''fn show(text: Text) uses console {
    match fromJson<Plan>(text) { Ok(p) { print(toJson(p)) } Err(reason) { print(reason) } }
}
fn main() uses console {
    print(toJson(Plan { level: Level.Low, steps: [Step.Run("a", None), Step.Stop, Step.Run("b", Some(5))] }))
    show("{\\"steps\\":[{\\"n\\":\\"x\\",\\"more\\":[{}],\\"kind\\":\\"run\\"}],\\"level\\":\\"High\\"}")
    show("{\\"level\\":\\"high\\",\\"steps\\":[]}")
    show("{\\"level\\":\\"low\\",\\"steps\\":[{\\"kind\\":\\"walk\\"}]}")
    show("{\\"level\\":\\"low\\",\\"steps\\":[{\\"kind\\":\\"run\\"}]}")
    show("{\\"level\\":\\"low\\",\\"steps\\":[{\\"n\\":\\"x\\"}]}")
    show("{\\"level\\":\\"low\\",\\"steps\\":[{\\"kind\\":\\"Stop\\",\\"kind\\":\\"Stop\\"}]}")
}''')
        out = self.cli("run", source).stdout.decode().splitlines()
        self.assertEqual(out, ['{"level":"low","steps":[{"kind":"run","n":"a","limit":null},{"kind":"Stop"},{"kind":"run","n":"b","limit":5}]}',
                               '{"level":"High","steps":[{"kind":"run","n":"x","limit":null}]}', "expected low or High at /level, found another text",
                               "expected run or Stop at /steps/0/kind, found another text",
                               "missing value at /steps/0/n", "missing value at /steps/0/kind", "name occurs twice at /steps/0/kind"])
        docs = self.cli("doc", source).stdout.decode()
        self.assertIn("## Enum Step\n One step.\n\n- Run(name: Text as \"n\", limit: Option<Int>) as \"run\"\n- Stop\n## Enum Level\n How bad it is.\n\n- Low as \"low\"\n- High\n", docs)
        after = self.source(source.read_text().replace('High }', 'High Worst }'), "after.duo")
        changes = json.loads(self.cli("diff", source, after, "--json", status=2).stdout.decode())["changes"]
        self.assertEqual([c["after"] for c in changes], [{"name": "Level", "variants": ['Low as "low"', "High", "Worst"]}])
        text = 'enum Shape {\n    Circle(r: Float) as "circle"\n    Empty\n}\nfn main() { let s = Shape.Circle(2.0) }\n'
        e = self.editor(shape=text)
        self.assertEqual(e.at("definition", "shape.duo", "Shape.|Circle")["range"], {"start": {"line": 1, "character": 4}, "end": {"line": 1, "character": 10}})
        self.assertEqual(e.at("hover", "shape.duo", "Shape.|Circle")["contents"]["value"], "```duoryn\nShape.Circle(r: Float)\n```")
        self.assertEqual([option["label"] for option in e.at("completion", "shape.duo", "Shape.|Circle(")["items"]], ["Circle", "Empty"])
        self.assertIn("two variants of Level have the JSON name low", self.cli("check", self.source("enum Level { Low as \"low\" low }\nfn main() { print(toJson(Level.low)) }"), status=1).stderr.decode())
        self.assertIn("uses the JSON name type", self.cli("check", self.source("enum A { X(type: Int) }\nfn main() { print(toJson(A.X(1))) }"), status=1).stderr.decode())

    def test_known_types_need_no_words(self):
        out = self.cli("run", self.source('''record Page { tags: List<Text>, owner: Option<Text>, counts: Map<Text, Int> }
fn total(xs: List<Int>, extra: Option<Int>) -> Int {
    match extra { None { return xs.len } Some(x) { return xs.len + x } }
}
fn find(x: Int) -> Option<Map<Text, Int>> {
    if x == 0 { return None }
    return Some(emptyMap())
}
fn load(x: Int) -> Result<Option<Int>> {
    if x == 0 { return Ok(None) }
    return Err("no")
}
fn main() uses console {
    var page = Page { tags: [], owner: None, counts: emptyMap() }
    page.owner = Some("me")
    page.owner = None
    page.tags = ["a"]
    page.tags = []
    let xs: List<Option<Int>> = [None, Some(3), None]
    var rows: List<List<Int>> = []
    rows.push([])
    rows = rows.push([]).push([4])
    let grid: List<List<Int>> = filledList(3, [])
    print(page.tags.len + xs.len * 10 + rows.len * 100 + grid.len * 1000)
    print(total([], None) + total([1, 2], Some(5)))
    match find(1) { Some(m) { print(m.len) } None { print("none") } }
    match load(0) { Ok(found) { match found { Some(n) { print(n) } None { print("nothing") } } } Err(reason) { print(reason) } }
}''')).stdout.decode().split()
        self.assertEqual(out, ["3330", "7", "0", "nothing"])
        for body, message in [("let x = []", "an empty list needs its type here, such as emptyList<Int>()"), ("let x = None", "None needs its type here, such as None<Int>()"),
                              ("let x = emptyMap()", "an empty map needs its types here"), ("let x: Int = None", "type mismatch: expected Int, got None")]:
            self.assertIn(message, self.cli("check", self.source("fn main() { " + body + " }"), status=1).stderr.decode())

    def test_typed_json(self):
        program = r"""record Address { street: Text, zip: Option<Text> }
record User {
    id: Int
    name: Text
    mail: Text as "e-mail"
    score: Float
    active: Bool
    home: Option<Address>
    tags: List<Text>
    counts: Map<Text, Int>
    friends: List<User>
}
fn main() uses input, console {
    var more = true
    while more {
        match readLine() {
            Err(e) { more = false }
            Ok(line) {
                match line {
                    None { more = false }
                    Some(text) {
                        match fromJson<User>(text) {
                            Ok(u) { print(toJson(u)) }
                            Err(e) { print("error: " + e) }
                        }
                    }
                }
            }
        }
    }
    match fromJson<Map<Int, List<Float>>>("{\"5\": [1, 2.5e3, -0.1], \"-3\": []}") { Ok(m) { print(toJson(m)) } Err(e) { print(e) } }
    match fromJson<List<Option<Int>>>("[1, null, 3]") { Ok(m) { print(toJson(m)) } Err(e) { print(e) } }
    print(toJson(5) + toJson("x") + toJson([1.0, 2.5]) + toJson(true))
}
"""
        full = {"id": -7, "name": 'Ada "L"\n\u00e4\U0001f600', "e-mail": "a@b.c", "score": 2.5, "active": True, "home": {"street": "Main", "zip": None},
                "tags": ["x", "y"], "counts": {"a": 1, "b/c": 2}, "friends": []}
        def text(**changes): return json.dumps({**full, **changes}, ensure_ascii=False)
        cases = [
            (json.dumps(full), full),
            (" " + text(extra=[1, {"a": None}], friends=[full, full]) + " ", {**full, "friends": [full, full]}),
            (text(home=None), {**full, "home": None}),
            (text(score=3), {**full, "score": 3}),
            ("{}", "missing value at /id"),
            ("[1]", "expected an object at the top level, found a list"),
            ("null", "expected an object at the top level, found null"),
            (text(id="1"), "expected Int at /id, found a text"),
            (text(id=1.5), "expected Int at /id, found another number"),
            (text(id={}), "expected Int at /id, found an object"),
            (text(id=10**19), "Int outside 64 bits at /id"),
            ('{"id": 1, "id": 2}', "name occurs twice at /id"),
            (text(tags=["a", 5]), "expected Text at /tags/1, found another number"),
            (text(counts={"b/c": True}), "expected Int at /counts/b~1c, found true"),
            (text(friends=[full, {"id": 2}]), "missing value at /friends/1/name"),
            ('{"id": 1, "name": "x', "invalid JSON at byte 18: this text has no end"),
            ('{"id": 1,}', "invalid JSON at byte 9: a comma stands in front of the end"),
            ('{"tags": ["a",]}', "invalid JSON at byte 14: a comma stands in front of the end"),
            ('{"id": 1 "name": 2}', "invalid JSON at byte 9: expected a comma or }"),
            ('{"tags": ["a" "b"]}', "invalid JSON at byte 14: expected a comma or ]"),
            ('{"id" 1}', "invalid JSON at byte 6: expected a colon"),
            ("{'id': 1}", "invalid JSON at byte 1: expected a name in double quotes"),
            ('{"name": \'x\'}', "invalid JSON at byte 9: a text needs double quotes"),
            ('{"other": [1, {"a": True}]}', "invalid JSON at byte 20: expected a value"),
            ('{"other": {"a" 1}}', "invalid JSON at byte 15: expected a colon"),
            ('{"id": 1', "invalid JSON at byte 8: the text ends too early"),
            ('{"score": 1.}', "invalid JSON at byte 12: expected a digit"),
            ('{"score": -', "invalid JSON at byte 11: the text ends too early"),
            ('{"name": "a\\q"}', "invalid JSON at byte 11: an unknown escape"),
            ('{"name": "a\tb"}', "invalid JSON at byte 11: a line end or another control character in a text needs an escape such as \\n"),
            ('{"other": ' + "[" * 127 + "]" * 127 + "}", "missing value at /id"),
            ('{"other": ' + "[" * 128 + "]" * 128 + "}", "invalid JSON at byte 137: more than 128 levels"),
            (text() + "x", f"invalid JSON at byte {len(text().encode())}: expected nothing more behind the value"),
        ]
        out = self.cli("run", self.source(program), data="".join(line + "\n" for line, _ in cases).encode()).stdout.decode().splitlines()
        self.assertEqual(len(out), len(cases) + 3)
        for (line, expected), got in zip(cases, out):
            if isinstance(expected, str): self.assertEqual(got, "error: " + expected, line)
            else:
                self.assertEqual(json.loads(got), expected, line)
                self.assertEqual(got, json.dumps(expected, ensure_ascii=False, separators=(",", ":")), line)
        self.assertEqual(out[-3:], ['{"5":[1,2500,-0.1],"-3":[]}', "[1,null,3]", '5"x"[1,2.5]true'])
        for source, message in [
            ("record A { data: Bytes }\nfn main() uses console { print(toJson(A { data: bytes(3) })) }", "Bytes inside A has no JSON form"),
            ('record A { a: Int, b: Int as "a" }\nfn main() uses console { print(toJson(A { a: 1, b: 2 })) }', "two fields of A have the JSON name a"),
            ('fn main() uses console { match fromJson<Result<Int>>("1") { Ok(v) { print("x") } Err(e) { print(e) } } }', "has no JSON form"),
            ('fn main() uses console { match fromJson<Missing>("1") { Ok(v) { print("x") } Err(e) { print(e) } } }', "unknown type: Missing"),
        ]:
            self.assertIn(message, self.cli("check", self.source(source), status=1).stderr.decode())

    def test_sorting_and_text(self):
        out = self.cli("run", self.source('''record P { name: Text age: Int score: Float }
fn age(p: P) -> Int { return p.age }
fn name(p: P) -> Text { return p.name }
fn score(p: P) -> Float { return p.score }
fn names(ps: List<P>) -> Text {
    var out = ""
    for p in ps { out += p.name }
    return out
}
fn main() uses console {
    print("[" + ["pear", "fig", "apple", "figs", "", "appl", "apple"].sorted().join(",") + "]")
    for x in [3, -1, 9223372036854775807, 0, -9223372036854775807, 3].sorted() { print(x) }
    for x in [2.5, -0.5, 1e300, -1e300, 0.0].sorted() { print(x) }
    let ps = [P { name: "c", age: 3, score: 1.5 }, P { name: "a", age: 3, score: -1.5 }, P { name: "b", age: 1, score: 0.5 }]
    print(names(ps.sortedBy(age)) + " " + names(ps.sortedBy(name)) + " " + names(ps.sortedBy(score).reversed()))
    var s = [1, 2, 3, 4, 5]
    s.remove(1)
    s.dropLast()
    print(s.len + s[1])
    let t = "  Hello, World of Duoryn  "
    print("<" + t.trim() + ">")
    print(t.contains("World of") && !t.contains("world") && t.trim().startsWith("Hello") && t.trim().endsWith("Duoryn"))
    print(t.trim().lower() + t.trim().upper())
    print("a,b,,c".split(",").join("|") + " " + intText("".split(",").len) + " " + "one\\r\\ntwo\\nthree".lines().join("|"))
    print("banana".replace("an", "[x]") + " " + "ab".repeat(3) + " " + "7".padStart(3, "0") + "ä".padEnd(4, ".") + "|" + "hello".slice(1, 3))
    print("hello hello".indexOf("lo", 4) + "hello".indexOf("zz", 0))
}''')).stdout.decode().split("\n")
        self.assertEqual(out, ["[,appl,apple,apple,fig,figs,pear]", "-9223372036854775807", "-1", "0", "3", "3", "9223372036854775807",
                               "-1e300", "-0.5", "0", "2.5", "1e300", "bca abc cba", "6", "<Hello, World of Duoryn>", "true",
                               "hello, world of duorynHELLO, WORLD OF DUORYN", "a|b||c 1 one|two|three",
                               "b[x][x]a ababab 007ä...|el", "14", ""])

    def test_failures_name_every_caller(self):
        error = self.cli("run", self.source('''fn third(xs: List<Int>, i: Int) -> Int { return xs[i] }

fn second(xs: List<Int>, depth: Int) -> Int {
    if depth == 0 { return third(xs, 5) }
    return second(xs, depth - 1) + 0
}

fn main() uses console {
    let total = second([1, 2, 3], 40)
    print(total)
}'''), status=1).stderr.decode()
        self.assertEqual(error, "app.duo:1: list index 5 outside range, the list has 3 items\n  called from app.duo:4\n"
                                "  called from app.duo:5\n  called from app.duo:9\n")
        error = self.cli("run", self.source('fn main() uses files, console {\n    print(readFile("/nowhere/x")?.len)\n}'), status=1).stderr
        self.assertEqual(error, b"app.duo:2: no such file or folder: /nowhere/x\n")

    def test_endless_loops_need_no_return(self):
        out = self.cli("run", self.source('''fn next(n: Int) -> Int {
    var i = 0
    while true {
        i += 1
        for k in 0..3 { if k == 1 { break } }
        if i > n { return i }
        if i % 2 == 0 { continue }
    }
}
fn pick(n: Int) -> Int {
    if n > 3 { return 1 } else {
        while true { if n < 100 { return 2 } }
    }
}
fn main() uses console { print(next(5)) print(pick(2)) print(pick(9)) }''')).stdout
        self.assertEqual(out, b"6\n2\n1\n")
        for code in ["fn f(n: Int) -> Int {\n    while true { if n > 3 { break } }\n}\nfn main() { f(1) }",
                     "fn f(n: Int) -> Int {\n    if n > 3 { f(1) } else { while true { } }\n}\nfn main() { f(1) }"]:
            self.assertIn(b"app.duo:3:1  E204", self.cli("check", self.source(code), status=1).stderr)

    def test_loop_variables_survive_vector_search(self):
        out = self.cli("run", self.source('''fn sum(rows: Bytes, query: Bytes) -> Float {
    var total = 0.0
    var step = 1.0
    for i in 0..3 {
        total = total + step
        step = step + 1.0
        let r = dot32Rows(rows, query)
        assert(r.len == 4)
        total = total + step
    }
    return total
}
fn main() uses console { print(sum(bytes(64, 0), bytes(16, 0))) }''')).stdout
        self.assertEqual(out, b"15\n")

    def test_time_grows_with_the_input_only(self):
        """Input that somebody has prepared makes nothing slow. Each of these takes some milliseconds, and minutes when the time grows with the square."""
        self.assertEqual(self.cli("run", self.source("""use web
use csv
use crypto
use compress
use pattern

fn many(n: Int, part: Text) -> Text { return part.repeat(n / part.len) }

fn work(kind: Text, n: Int) -> Int {
    if kind == "trim" { return ("x" + many(n, " ") + "x" + many(n, " ") + "\\n").trim().len }
    if kind == "lines" { return many(n, "\\n").lines().len + many(n, "\\r\\n").lines().len }
    if kind == "split empty parts" { return many(n, ",").split(",").len }
    if kind == "replace grows" { return many(n, "a").replace("a", "aaaa").len }
    if kind == "replace overlaps" { return many(n, "ab").replace("aba", "x").len }
    if kind == "slices" { var s = 0 let t = many(n, "ab") for i in 0..n { s += t.slice(i, i + 1).len } return s }
    if kind == "joined" { var parts = emptyList<Text>() for i in 0..n { parts.push("a") } return parts.join("").len }
    if kind == "grown text" { var t = "" for i in 0..n { t = t + "a" } return t.len }
    if kind == "padded" { return "x".padStart(n, "ab").len }
    if kind == "starts" { return if many(n, "a").startsWith(many(n, "a")) { 1 } else { 0 } }
    if kind == "digits" { return floatText(parseFloat(many(n, "7") + "e-" + intText(n)).getOr(0.0)).len }
    if kind == "zeros" { return floatText(parseFloat("0." + many(n, "0") + "7e" + intText(n)).getOr(0.0)).len }
    if kind == "int" { return parseInt(many(n, "0") + "7").getOr(0) }
    if kind == "lower" { return many(n, "ÀB").lower().len + many(n, "ßa").upper().len }
    if kind == "html" { return escapeHtml(many(n, "<\\"&")).len }
    if kind == "query" { return formFields(many(n, "a=%41&")).len + formValues(many(n, "a=%41&"), "a").len }
    if kind == "url" { return urlDecode(many(n, "%41+")).len }
    if kind == "csv" { return csvRows("\\"" + many(n, "\\"\\"") + "\\"", ",").getOr([]).len }
    if kind == "csv rows" { return csvRows(many(n, "a,\\"b\\"\\n"), ",").getOr([]).len }
    if kind == "json text" { return fromJson<Text>("\\"" + many(n, "\\\\u00e9\\\\n") + "\\"").getOr("").len }
    if kind == "json list" { return fromJson<List<Int>>("[" + many(n, "1,") + "1]").getOr([]).len }
    if kind == "json skipped" { return fromJson<Map<Text, Int>>("{\\"a\\":" + many(n, "[") + "}").getOr(emptyMap<Text, Int>()).len }
    if kind == "json pointer" { return jsonGet("{\\"x\\":[" + many(n, "[1],") + "1],\\"y\\":5}", "/y").getOr("").len }
    if kind == "pretty" { return toJson(many(n, "\\"\\\\\\n").lines()).len }
    if kind == "base64" { return fromBase64(base64(many(n, "abc").asBytes())).getOr(bytes(0)).len }
    if kind == "hex" { return hexText(many(n, "abc").asBytes()).len }
    if kind == "gzip" { return compress("gzip", many(n, "abcabcabd").asBytes()).len + compress("gzip", bytes(n)).len + compress("gzip", many(n, "a") + "b" + many(n, "a")).len }
    if kind == "pattern" { return allMatches(pattern("(a|aa)+$"), many(n, "a") + "b").len }
    if kind == "pattern dot" { return replaceMatches(pattern("x.*y"), many(n, "x"), "").len }
    if kind == "pattern lazy" { return splitMatches(pattern("a.*?b"), many(n, "a")).len }
    if kind == "sorted texts" { var t = emptyList<Text>() for i in 0..n / 100 { t.push(many(2000, "a") + intText(i * 7919 % 100003)) } return t.sorted().len }
    if kind == "sorted beginnings" { var t = emptyList<Text>() let long = many(n / 5, "a") for i in 0..n / 40 { t.push(long.slice(0, 8 * (i * 7919 % (n / 40)))) } return t.sorted().len }
    if kind == "sorted equal" { var t = emptyList<Int>() for i in 0..n { t.push(i % 2) } return t.sorted().len }
    if kind == "map" { var m = emptyMap<Int, Int>() for i in 0..n { m[i * 65536] = i } return m.len }
    if kind == "map removed" { var m = emptyMap<Int, Int>() for i in 0..n { m[i] = i if i > 0 { m.remove(i - 1) } } return m.keys().len }
    if kind == "words" { return many(n, " a").split(" ").len }
    if kind == "chars" { return many(n, "é").chars().len }
    if kind == "quoted" { return quoted(many(n, "\\"")).len }
    if kind == "tryText" { return tryText(many(n, "é").asBytes()).getOr("").len }
    if kind == "lossy" { return lossyText(bytes(n, 200)).len }
    if kind == "exponents" {
        var signs = 0
        for i in 0..n / 4 { for text in ["1e300", "1e-300", "4.9e-324", "1.7976931348623157e308"] { signs += floatText(parseFloat(text).getOr(0.0)).len } }
        return signs
    }
    if kind == "text search" { return many(n, "a").indexOf(many(n / 2, "a") + "b") }
    if kind == "text split" { return many(n, "a").split(many(n / 4, "a") + "b" + many(n / 4, "a")).len }
    if kind == "text replace" { return many(n, "a").replace("b" + many(n / 2, "a"), "x").len }
    return -1
}

fn main() uses clock, console {
    for kind in ["trim", "lines", "split empty parts", "replace grows", "replace overlaps", "slices", "joined", "grown text", "padded", "starts", "digits", "zeros", "int", "lower", "html", "query", "url", "csv", "csv rows", "json text", "json list", "json skipped", "json pointer", "pretty", "base64", "hex", "gzip", "pattern", "pattern dot", "pattern lazy", "sorted texts", "sorted beginnings", "sorted equal", "map", "map removed", "words", "chars", "quoted", "tryText", "lossy", "exponents", "text search", "text split", "text replace"] {
        let from = monotonicNanos()
        if work(kind, 400000) < 0 { print("no work for " + kind) }
        let millis = (monotonicNanos() - from) / 1000000
        if millis > 5000 { print(kind + " takes " + intText(millis) + " ms") }
    }
}""")).stdout.decode(), "")

    def test_sorting_texts_that_agree_for_long(self):
        """Many beginnings of one text, some with another end. Items with equal keys keep their order."""
        app = self.build("""
            record Item { name: Text, place: Int }
            fn main() uses console, args {
                var state = parseInt(arg(0)).getOr(1)
                let n = parseInt(arg(1)).getOr(100)
                let long = "a".repeat(60) + "b".repeat(300) + "a".repeat(3000)
                var texts = emptyList<Text>()
                var items = emptyList<Item>()
                for i in 0..n {
                    state = (state * 1103515245 + 12345) % 2147483648
                    let from = state / 65536 % 3 * 60
                    state = (state * 1103515245 + 12345) % 2147483648
                    let size = state / 65536 % 3000
                    state = (state * 1103515245 + 12345) % 2147483648
                    var text = long.slice(from, from + size)
                    if state / 65536 % 4 == 0 { text += "c" } else if state / 65536 % 4 == 1 { text += "\\u0000".repeat(state / 1048576 % 12) }
                    texts.push(text)
                    items.push(Item { name: text, place: i })
                }
                for text in texts { print(text) }
                print("=")
                for text in texts.sorted() { print(text) }
                print("=")
                for item in items.sortedBy(item => item.name) { print(item.place) }
            }
        """)
        for seed in range(1, 13):
            out = subprocess.run([app, str(seed), str(40 * seed)], capture_output=True, check=True, timeout=60).stdout
            texts, ordered, places = (part.split(b"\n")[:-1] for part in out.split(b"=\n"))
            self.assertEqual(len(texts), 40 * seed)
            self.assertEqual(ordered, sorted(texts))
            self.assertEqual([int(place) for place in places], sorted(range(len(texts)), key=lambda i: texts[i]))

    def test_changing_a_shared_buffer_is_linear(self):
        started = time.monotonic()
        out = self.cli("run", self.source('''fn change(n: Int) -> Int {
    let data = bytes(n, 1)
    var copy = data
    for i in 0..n { copy[i] = 2 }
    assert(data[n - 1] == 1 && data[0] == 1)
    return copy[n - 1] + copy[0]
}
fn main() uses console { print(change(1000) + change(200000) + change(2560000) + change(8000000)) }''')).stdout
        self.assertEqual(out, b"16\n")
        self.assertLess(time.monotonic() - started, 5)

    def test_exact_numbers_in_the_source(self):
        """A number is a Decimal where one is expected, and the operators are exact. decimal_fuzz.py has the random programs."""
        out = self.cli("run", self.source("""use decimal
const VAT: Decimal = 0.19
const DEBT: Decimal = -1_000.50
record Item { name: Text price: Decimal = 1.25 }
enum Cost { Free Fixed(amount: Decimal) }
fn same<T>(x: T) -> T { return x }
fn total<T>(items: List<T>, start: T) -> T { var all = start for x in items { all += x } return all }
fn using(x: Decimal, f: fn(Decimal) -> Decimal) -> Decimal { return f(x) }
fn grown<T>(x: T, n: Int) -> T { var y = x while y < 5 { for i in 0..n { y += 2 } } return y - 1 }
fn half() -> Decimal { return 0.5 }
fn some(n: Int) -> Option<Decimal> { if n > 0 { return Some(1.10) } return None }
fn tried(n: Int) -> Result<Decimal> { if n > 0 { return Ok(-0.5) } return Err("no") }
fn small(a: Decimal) -> Bool noalloc uses none { return 0 < a && a <= 100.50 && a != 3 }
fn main() {
    let a: Decimal = 0.1
    let b: Decimal = 0.2
    print(a + b)
    print(0.1 + 0.2, 3 / 2, 2.0 * 0.5, grown(a, 2), grown(3, 2), grown(-0.5 * a, 1))
    print(VAT, DEBT, half(), -a, -(a + 1), -(-(1)) * a)
    print((1 + VAT) * 100, 100 * (1 + 0.19) * a, 0.19 * a, 2 - a, 1 + 2 * a + 3, 0x10 * a, 1.5e+2 * a)
    var t: Decimal = 1e3
    t += 0.5
    t -= 1
    t *= 2
    print(t, t > 0, 0 < t, t == 1999, 1999.00 == t, 1999 != t)
    print(total([a, b, 0.3], 0), same(a), same<Decimal>(1.50), using(1.5, x => 2 * x), using(1, negated), small(a), small(3))
    var item = Item { name: "a" }
    item.price += 1
    print(item.price, item == Item { name: "a", price: 2.250 }, [item].sum(i => i.price * 2), [item].map(i => i.price).contains(2.25))
    var list: List<Decimal> = [1, 2.50, -3]
    list[0] = 7
    list[1] *= 2
    list.push(0.3)
    print(list == [7.0, 5, -3.00, 0.30], list.indexOf(5.0), list.contains(7.1), list.filter(x => x > 0).len, list.sortedBy(x => x.decimalOrder())[0])
    var m = emptyMap<Text, Decimal>()
    m["x"] = 0.1
    m["x"] += 0.2
    print(m["x"], m.getOr("z", 7.5), m.values() == [0.30])
    print(some(1).getOr(0), some(0).getOr(9.90), some(1) == Some(1.1), tried(1)?, tried(0).getOr(3))
    match Cost.Fixed(9.99) { Free { } Fixed(amount) { print(amount, amount > 9) } }
    let c: Decimal = if a > 1 { 0.25 } else { 1 }
    let d: Decimal = match some(0) { Some(x) { x } None { 0.75 } }
    let zero: Decimal = 0.000
    print(c, d, zero, zero == -0.0, -zero, Decimal {} == zero, 0.000000001 * c, 1000000000 * c)
    let long: Decimal = 123456789012345678901234567890.123456789012345678901234567890
    print(long, long - long, -long < long)
    assert(0.3 == a + b && a < b)
    assert(0.4 < a + b, "why")
}
"""), status=1)
        self.assertEqual(out.stdout.decode().splitlines(), [
            "0.3", "0.30000000000000004 1 1 7.1 6 4.95", "0.19 -1000.5 0.5 -0.1 -1.1 0.1", "119 11.9 0.019 1.9 4.2 1.6 15", "1999 true true true true false",
            "0.6 0.1 1.5 3 -1 true false", "2.25 true 4.5 true", "true 1 false 3 -3", "0.3 7.5 true", "1.1 9.9 true -0.5 3", "9.99 true",
            "1 0.75 0 true 0 true 0.000000001 1000000000", "123456789012345678901234567890.12345678901234567890123456789 0 true"])
        self.assertIn("assertion failed: why (0.4 < 0.3)", out.stderr.decode())

    def test_decimal_of_every_number(self):
        """decimal takes a Text, an Int or a Float, and whole numbers are exact like all others. An Int needs no ?, but may have one."""
        lines = self.cli("run", self.source("""use decimal
record Item { price: Decimal qty: Int }
fn half(x: Decimal) -> Decimal { return x * 0.5 }
fn read(x: Float) -> Text { return match decimal(x) { Ok(d) { d.decimalText() } Err(reason) { reason } } }
fn main() {
    let a: Decimal = 1
    let b: Decimal = -1
    print(a, b, a + 1, 1 + a, a > 0, half(1), half(0.2), Item { price: 1, qty: 1 }.price, Item { price: 0.2, qty: 1 }.price)
    let list: List<Decimal> = [1, 0.2, -3]
    print(list[0], list[1], list[2])
    let n = 7
    let x = 0.1
    print(decimal("1.50")?, decimal(n)?, decimal(x)?, decimal(1)?, decimal(0.1)?, decimal(-2.50)?, decimal(0.1 + 0.2)?, decimal(x + 0.2)?, decimal(a)?)
    print(n.decimal()?, x.decimal()?, "3".decimal()?, decimal(-9223372036854775807 - 1)?, decimal(n * 2 - 3)?, decimal(0.12345678901234567890123)?)
    print([1, 2].map(decimal) == [decimalOf(1), 2], ["1", "x"].map(decimal)[1].isErr(), [0.5].map(decimal)[0].isOk())
    let none = x - 0.1
    print(read(1.0 / none))
    print(read(none / none))
}
""")).stdout.decode().splitlines()
        self.assertEqual(lines, ["1 -1 2 2 true 0.5 0.1 1 0.2", "1 0.2 -3", "1.5 7 0.1 1 0.1 -2.5 0.3 0.30000000000000004 1",
                                 "7 0.1 3 -9223372036854775808 11 0.12345678901234567890123", "true true true",
                                 'expected a decimal number such as 12.50, found "inf"', 'expected a decimal number such as 12.50, found "NaN"'])

    def test_int_beside_a_decimal(self):
        """An Int becomes a Decimal wherever one is expected, before anything is calculated with it. decimal_fuzz.py mixes both at random."""
        done = self.cli("run", self.source("""use decimal
record Item { name: Text, price: Decimal, count: Int = 1 }
fn half(x: Decimal) -> Decimal { return x * 0.5 }
fn back(n: Int) -> Decimal { return n }
fn same<T>(a: T, b: T) -> Bool { return a == b }
fn pick(n: Int, there: Bool) -> Decimal { return if there { n } else { 0.5 } }
fn using(f: fn(Int) -> Decimal) -> Decimal { return f(4) }
fn add<T>(x: T, y: T) -> T { return x + y }
fn read<T>(x: T) -> Result<Decimal> { return Ok(decimal(x)?) }
const LIMIT = 2
const RATE: Decimal = LIMIT
const HALVES: Decimal = LIMIT * 2 + 0.5
fn main() {
    let price: Decimal = 19.99
    let count = 3
    let items = [Item { name: "a", price: 0.1, count: 2 }, Item { name: "b", price: count }]
    print(price * count, count * price, count + price, count - price, price - count)
    print(price > count, count > price, count == price, price != count, 3 == price, count < price)
    let a: Decimal = count
    let b: Decimal = count * 2 + 0.5
    let c: Decimal = 2 * count
    let d: Decimal = -count
    let e: Decimal = (count + 1) * 0.25
    let big = 9223372036854775807
    let f: Decimal = big * big
    print(a, b, c, d, e, f)
    print(half(count), back(count), pick(count, true), pick(count, false), same(a, count))
    print(items.sum(i => i.price * i.count), items.sum(i => i.count * i.price))
    let list: List<Decimal> = [count, 0.5, count + 1]
    print(toJson(list), list.sum(x => x))
    var total: Decimal = 0
    total += count
    total *= count
    total -= items.len
    print(total, decimal(5), decimal(count) + 0.5, decimal(count)?, decimal(-7), decimal(0.1), decimal("2.5")? * count)
    print((count + 1) * price, count % 2 * price, "abc".len * price, [10, 20][count / 2] * price)
    assert(count < price)
    assert(count == a)
    assert(a == count)
    let some: Option<Decimal> = Some(count)
    print(some.getOr(count), Some(price).getOr(count))
    var m = emptyMap<Text, Decimal>()
    m["x"] = count
    m["x"] += count
    print(toJson(m), max(price.compared(count), 0))
    var row = Item { name: "c", price: count }
    row.price = count + 1
    row.price += count
    print(row.price, count.dividedBy(4, 2, Rounding.HalfUp), count.plus(price), a.times(count), using(n => n), using(n => n * 0.5))
    print(add(a, count), add(count, count), add(1.5, 2.5), LIMIT * price, RATE + HALVES, read(count)?, read(0.1)?, read("7")?)
    assert(count > price, "stop here")
}
"""), status=1)
        self.assertEqual(done.stdout.decode().splitlines(), [
            "59.97 59.97 22.99 -16.99 16.99", "true false false true false true",
            "3 6.5 6 -3 1 85070591730234615847396907784232501249", "1.5 3 3 0.5 true", "3.2 3.2", "[3,0.5,4] 7.5",
            "7 5 3.5 3 -7 0.1 7.5", "79.96 19.99 59.97 399.8", "3 19.99", '{"x":6} 1',
            "7 0.75 22.99 9 4 2", "6 6 4 39.98 6.5 3 0.1 7"])
        self.assertIn("assertion failed: stop here (3 > 19.99)", done.stderr.decode())

    def test_smaller_and_larger_decimals(self):
        """min, max and abs take Decimals, with an Int or a number in the source on either side. decimal_fuzz.py nests them at random."""
        done = self.cli("run", self.source("""use decimal
fn larger(a: Int, b: Int) -> Int { return max(a, b) }
fn main() {
    let price: Decimal = 19.99
    let discount: Decimal = 25.5
    let count = 3
    print(max(price - discount, 0), min(price, discount), max(price, 20), max(count, price), min(count, price))
    print(price.max(discount), price.min(0.5), count.max(price), (-price).abs(), abs(price - discount), abs(price))
    let least: Decimal = max(0.5, 3)
    let most: Decimal = min(count, 0.1 + 0.2)
    print(max(0.5, price), max(-0.5, price - 20), min(0.1 + 0.2, price), max(0.5, max(0.25, 0 - price)), least, most, 0.5 + max(1.5, price))
    print(max(5, count), max(1.5, 2.0 * 3.0), max(0.5, 2.5), larger(1, 2), abs(-7), abs(-0.5), max((7 - 1) * 2, price))
    var best: Decimal = 0
    for n in 0..5 { best = max(best, price * n) }
    print(best, price, discount)
    assert(memoryLive() <= 64)
}
"""))
        self.assertEqual(done.stdout.decode().splitlines(), [
            "0 19.99 20 19.99 3", "25.5 0.5 19.99 19.99 5.51 19.99", "19.99 -0.01 0.3 0.5 3 0.3 20.49", "5 6 2.5 2 7 0.5 19.99", "79.96 19.99 25.5"])

    def test_order_of_decimals(self):
        """sorted and sortedBy take Decimals, keep equal ones in their order and change no other list. An Int before a number with a fraction and a Decimal calculates exactly."""
        done = self.cli("run", self.source("""use decimal
record Item { name: Text price: Decimal }
fn cost(item: Item) -> Decimal { return item.price * 2 }
fn main() {
    let prices: List<Decimal> = [10, 9.99, -3, 0.5, -30, 9.990, 0]
    print(toJson(prices.sorted()), toJson(prices), toJson(prices.sorted().reversed()))
    let items = [Item { name: "tea", price: 2.5 }, Item { name: "jam", price: 10 }, Item { name: "salt", price: 2.50 }, Item { name: "oil", price: -1 }]
    print(items.sortedBy(item => item.price).map(item => item.name).join(" "), items.sortedBy(item => -item.price).map(item => item.name).join(" "), items.sortedBy(cost)[0].name)
    print(items.sortedBy(item => { let twice = item.price * 2 twice - 1 }).map(item => item.name).join(" "), emptyList<Decimal>().sorted().len)
    let count = 3
    let price: Decimal = 19.99
    print(count * 0.5 * price, count * 0.5 * 2 * price, count * -0.5 * price, count + 0.5 * price, count - 0.5 - price, count * 0.5 < price, 7 - count * 0.5 * price)
    let half: Decimal = count * 0.5
    print(half, count * 0.5 * (price + 1), max(count * 0.5 * price, 0))
    assert(memoryLive() <= 64)
}
"""))
        self.assertEqual(done.stdout.decode().splitlines(), [
            "[-30,-3,0,0.5,9.99,9.99,10] [10,9.99,-3,0.5,-30,9.99,0] [10,9.99,9.99,0.5,0,-3,-30]", "oil tea salt jam jam tea salt oil oil", "oil tea salt jam 0",
            "29.985 59.97 -29.985 12.995 -17.49 true -22.985", "1.5 31.485 29.985"])

    def test_print_of_several_values(self):
        """All values stand on one line with a blank between them, and it leaves in one write, however long it is."""
        path = self.source("""use decimal
fn said(n: Int) -> Int { eprint("said", n) return n }
fn main() {
    let price: Decimal = 0.10
    print(1, true, false, 2.5, "text", "", price + 0.2, -9223372036854775807 - 1)
    print()
    print("only")
    eprint(said(1), said(2), "end")
    eprint()
    for n in [4076, 4077, 4078, 4079, 4080, 9000] { print("a".repeat(n), n, "ä" + intText(n)) }
    assert(memoryLive() <= 64)
}
""")
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with ours, theirs:
            theirs.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
            done = subprocess.run([DUO, "run", path], stdout=theirs, stderr=subprocess.PIPE, timeout=30)
            theirs.close()
            writes = []
            while part := ours.recv(65536): writes.append(part.decode())
        self.assertEqual((done.returncode, done.stderr.decode()), (0, "said 1\nsaid 2\n1 2 end\n\n"))
        self.assertEqual(writes, ["1 true false 2.5 text  0.3 -9223372036854775808\n", "\n", "only\n"] + ["a" * n + f" {n} ä{n}\n" for n in (4076, 4077, 4078, 4079, 4080, 9000)])

    def test_decimals_as_json(self):
        """A Decimal is a number in JSON with all its digits. A text with a number is one too, and nothing else ends the program."""
        self.assertEqual(self.cli("run", self.source("""use decimal
record Item { name: Text, price: Decimal, rebate: Option<Decimal>, tax: Decimal = 0.19 }
enum Pay { Cash(amount: Decimal) Free }
fn read(text: Text) uses console { print(match fromJson<Item>(text) { Ok(x) { toJson(x) } Err(e) { e } }) }
fn main() uses console {
    print(toJson(Item { name: "tea", price: 12.50, rebate: Some(0.000000001) }))
    print(toJson([Pay.Cash(-1000000000), Pay.Free]), toJson(emptyMap<Text, Decimal>().put("a", 0)))
    read("{\\"name\\":\\"a\\",\\"price\\":1.50e3}")
    read("{\\"name\\":\\"a\\",\\"price\\":\\"-0.10\\",\\"rebate\\":12345678901234567890.123456789,\\"tax\\":0}")
    for price in ["\\"1,5\\"", "\\"\\"", "\\"true\\"", "\\" 1\\"", "\\"\\\\u0037\\"", "{\\"parts\\":[4,1]}", "[2]", "null", "1e999999999999999999999", "1e-10001"] { read("{\\"name\\":\\"a\\",\\"price\\":" + price + "}") }
    read("{\\"name\\":\\"a\\",\\"price\\":01}")
}
""")).stdout.decode(), """{"name":"tea","price":12.5,"rebate":0.000000001,"tax":0.19}
[{"type":"Cash","amount":-1000000000},{"type":"Free"}] {"a":0}
{"name":"a","price":1500,"rebate":null,"tax":0.19}
{"name":"a","price":-0.1,"rebate":12345678901234567890.123456789,"tax":0}
expected Decimal at /price, found another text
expected Decimal at /price, found another text
expected Decimal at /price, found another text
expected Decimal at /price, found another text
{"name":"a","price":7,"rebate":null,"tax":0.19}
expected Decimal at /price, found an object
expected Decimal at /price, found a list
expected Decimal at /price, found null
Decimal with more than 10000 digits on one side of the point at /price
Decimal with more than 10000 digits on one side of the point at /price
invalid JSON at byte 21: expected a comma or }
""")

    def test_random_decimals(self):
        path = self.source("""use decimal
test "sums" (a: Decimal, b: Decimal, more: List<Decimal>) {
    assert(a + b - b == a)
    assert(more.reversed().sum(x => x) == decimalSum(more))
}
test "wrong" (price: Decimal) { assert(price < 5) }
""")
        done = self.cli("test", path, status=1)
        self.assertIn(b"price = 5", done.stdout + done.stderr)

    def test_exact_decimal_numbers(self):
        """Known values of the module decimal. tests/decimal_fuzz.py compares every function with Python."""
        app = self.build(r'''use decimal
record Item { name: Text, price: Decimal }
fn d(text: Text) -> Decimal { return match decimal(text) { Ok(x) { x } Err(reason) { failed(reason) } } }
fn failed(reason: Text) -> Decimal { print(reason) return Decimal {} }
fn main() uses console, args {
    if arg(0) == "zero" { print(decimalText(dividedBy(d("1"), d("0.00"), 2, Rounding.Up))) }
    if arg(0) == "root" { print(decimalText(squareRoot(d("-1"), 2, Rounding.Up))) }
    if arg(0) == "shares" { print(intText(shares(d("1.005"), [1, 2], 2).len)) }
    print(d("0.1").plus(d("0.2")).decimalText())
    print(d("1.50") == d("15e-1") && d("-0.0") == Decimal {})
    for way in [Rounding.HalfEven, Rounding.HalfUp, Rounding.HalfDown, Rounding.Up, Rounding.Down, Rounding.Ceiling, Rounding.Floor] {
        print(["2.5", "3.5", "-2.5", "2.500000000000000000001", "999999999.5"].map(x => d(x).decimalFixed(0, way)).join(" "))
    }
    print(d("999999999999999999.995").decimalFixed(2, Rounding.HalfUp))
    print(d("1234567").rounded(-3, Rounding.HalfEven).decimalText())
    print(d("2").dividedBy(d("3"), 30, Rounding.HalfEven).decimalText())
    print(d("1.05").raised(30).rounded(6, Rounding.HalfEven).decimalText())
    print(d("2").squareRoot(40, Rounding.Down).decimalText())
    print(d("-7.5").remainder(d("2")).decimalText())
    print(d("-0.05").shares([1, 1, 1], 2).map(x => x.decimalText()).join(" "))
    print([Item { name: "b", price: d("10") }, Item { name: "a", price: d("9.99") }, Item { name: "c", price: d("-3") }, Item { name: "d", price: d("-3.01") }].sortedBy(i => i.price.decimalOrder()).map(i => i.name).join(""))
    print(decimalOf(-9223372036854775807 - 1).decimalInt() == Ok(-9223372036854775807 - 1))
    match d("9223372036854775808").decimalInt() { Ok(_) { print("wrong") } Err(reason) { print(reason) } }
    for bad in ["", "-", ".5", "5.", "1,5", "+1", " 1", "1e", "1e+", "0x1", "1.2.3", "NaN", "1e10001", "1e99999999999999999999", "9".repeat(10001), "line\nbreak"] {
        match decimal(bad) { Ok(x) { print("wrong " + decimalText(x)) } Err(reason) { print(reason) } }
    }
    print(decimal("0e99999999999999999999") == Ok(Decimal {}))
}
''')
        run = lambda *words: subprocess.run([app, *words], capture_output=True, text=True, timeout=20)
        done = run("all")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:18], ["0.3", "true", "2 4 -2 3 1000000000", "3 4 -3 3 1000000000", "2 3 -2 3 999999999", "3 4 -3 3 1000000000", "2 3 -2 2 999999999",
                                      "3 4 -2 3 1000000000", "2 3 -3 2 999999999", "1000000000000000000.00", "1235000", "0.666666666666666666666666666667", "4.321942",
                                      "1.4142135623730950488016887242096980785696", "-1.5", "-0.02 -0.02 -0.01", "dcab", "true"])
        self.assertIn("9223372036854775808", lines[18])
        self.assertEqual(len(lines), 36)
        for line in lines[19:35]: self.assertRegex(line, "^expected a decimal number such as 12.50, found|^a decimal number has up to 10000 digits")
        self.assertEqual(lines[35], "true")
        for word, reason in [("zero", "division by zero"), ("root", "a negative number has no square root"), ("shares", "up to 2 digits behind the point")]:
            done = run(word)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(reason, done.stderr)

    def test_time_zones(self):
        """Known days on which clocks were set. tests/zone_fuzz.py compares all zones with Python."""
        if not Path("/usr/share/zoneinfo/Europe/Berlin").is_file(): self.skipTest("needs the package tzdata")
        broken, old = self.dir / "broken", self.dir / "old"
        data = Path("/usr/share/zoneinfo/Europe/Berlin").read_bytes()
        broken.write_bytes(data[:-3])
        old.write_bytes(data[:4] + b"\0" + data[5:])
        app = self.build(r'''use time
fn at(text: Text) -> Int { return parseTime(text).getOr(0) }
fn clocks(text: Text) -> Text { return text.slice(11, text.len) }
fn read(path: Text) -> Text uses files {
    match readZone("mine", readFile(path).getOr(bytes(0))) { Ok(zone) { return zone.name } Err(reason) { return reason } }
}
fn failure(name: Text) -> Text uses files { match timeZone(name) { Ok(zone) { return zone.name } Err(reason) { return reason } } }
fn main() uses files, console, args {
    let berlin = timeZone("Europe/Berlin").getOr(Zone { name: "" })
    let dublin = timeZone("Europe/Dublin").getOr(Zone { name: "" })
    let nepal = timeZone("Asia/Kathmandu").getOr(Zone { name: "" })
    for text in ["1890-01-01", "1945-07-01", "2026-03-29T00:59:59.999Z", "2026-03-29T01:00:00Z", "2026-10-25T00:59:59Z", "2026-10-25T01:00:00Z", "2090-07-01", "9999-12-30"] {
        let here = localTime(berlin, at(text))
        print(here + " " + clocks(localTime(dublin, at(text))) + " " + clocks(localTime(nepal, at(text))) + " " + toJson(parseTime(here) == Ok(at(text))))
    }
    // An hour that is left out, and one that occurs twice.
    let skipped = localMillis(berlin, Moment { year: 2026, month: 3, day: 29, hour: 2, minute: 30 }).getOr(0)
    let twice = localMillis(berlin, Moment { year: 2026, month: 10, day: 25, hour: 2, minute: 30, milli: 7 }).getOr(0)
    print(localTime(berlin, skipped) + " " + localTime(berlin, twice) + " " + toJson(localMoment(berlin, twice)))
    print(localMillis(berlin, Moment { year: 2026, month: 2, day: 29 }) == Err("the date 2026-02-29 does not exist"))
    // Days of 23 and 25 hours, and a month that is too short.
    let spring = at("2026-03-28T12:00:00+01:00")
    let autumn = at("2026-10-25T12:00:00+01:00")
    print([addLocalDays(berlin, spring, 1) - spring, autumn - addLocalDays(berlin, autumn, -1)].map(ms => intText(ms / 3600000)).join(" "))
    print(localTime(berlin, addLocalMonths(berlin, at("2026-01-31T09:00:00+01:00"), 6)) + " " + localTime(berlin, addLocalMonths(berlin, at("2026-05-31T09:00:00+02:00"), -3)))
    // Far outside of the calendar, behind the last change.
    print(addLocalDays(berlin, 9223372036700000000, -1))
    print(isoTime(zoneChange(berlin, spring).getOr(0)) + " " + toJson(zoneChange(nepal, spring) == None) + " " + intText(zoneOffset(nepal, 0)))
    let utc = timeZone("UTC").getOr(berlin)
    print(localTime(utc, 0) + " " + toJson(zoneChange(utc, 0) == None))
    // The first and the last moment, where clocks elsewhere show another year.
    let york = timeZone("America/New_York").getOr(berlin)
    print(localTime(york, at("0001-01-01")) + " " + localTime(berlin, at("9999-12-31T23:59:59.999Z")) + " " + toJson(localMoment(york, at("0001-01-01")).year) + " " + toJson(localMoment(berlin, at("9999-12-31T23:59:59.999Z"))))
    for name in ["Europe/Nowhere", "Europe", "../../etc/passwd", "/etc/localtime", "", "zone.tab"] { print(failure(name)) }
    print(read(arg(0)) + ", " + read(arg(1)) + ", " + read("/usr/share/zoneinfo/Asia/Tokyo"))
}''')
        self.assertEqual(self.run_app(app, broken, old), """1890-01-01T00:53:28.000+00:53:28 23:34:39.000-00:25:21 05:41:16.000+05:41:16 true
1945-07-01T03:00:00.000+03:00 01:00:00.000+01:00 05:30:00.000+05:30 true
2026-03-29T01:59:59.999+01:00 00:59:59.999+00:00 06:44:59.999+05:45 true
2026-03-29T03:00:00.000+02:00 02:00:00.000+01:00 06:45:00.000+05:45 true
2026-10-25T02:59:59.000+02:00 01:59:59.000+01:00 06:44:59.000+05:45 true
2026-10-25T02:00:00.000+01:00 01:00:00.000+00:00 06:45:00.000+05:45 true
2090-07-01T02:00:00.000+02:00 01:00:00.000+01:00 05:45:00.000+05:45 true
9999-12-30T01:00:00.000+01:00 00:00:00.000+00:00 05:45:00.000+05:45 true
2026-03-29T03:30:00.000+02:00 2026-10-25T02:30:00.007+02:00 {"year":2026,"month":10,"day":25,"hour":2,"minute":30,"second":0,"milli":7}
true
23 25
2026-07-31T09:00:00.000+02:00 2026-02-28T09:00:00.000+01:00
9223372036613600000
2026-03-29T01:00:00.000Z true 19800000
1970-01-01T00:00:00.000+00:00 true
0001-01-01T00:00:00.000+00:00 9999-12-31T23:59:59.999+00:00 0 {"year":10000,"month":1,"day":1,"hour":0,"minute":59,"second":59,"milli":999}
unknown time zone: Europe/Nowhere
unknown time zone: Europe
invalid name of a time zone: ../../etc/passwd
invalid name of a time zone: /etc/localtime
invalid name of a time zone: 
invalid name of a time zone: zone.tab
not a time zone file: mine, a time zone file without a rule for the future: mine, mine""".split("\n"))

    def test_dates_queries_and_tokens(self):
        """Compare the modules time, web and crypto with Python."""
        src = self.source(r'''use time
use web
use crypto
fn answer(line: Text) -> Text {
    let at = line.indexOf(" ", 0)
    let kind = line.slice(0, at)
    let rest = line.slice(at + 1, line.len)
    if kind == "iso" { return isoTime(parseInt(rest).getOr(0)) + " " + intText(weekday(parseInt(rest).getOr(0))) }
    if kind == "read" {
        match parseTime(rest) {
            Ok(n) { return intText(n) }
            Err(reason) { return reason }
        }
    }
    if kind == "months" {
        let words = rest.split(" ")
        return isoTime(addMonths(parseInt(words[0]).getOr(0), parseInt(words[1]).getOr(0)))
    }
    if kind == "lossy" {
        match fromBase64(rest) {
            Ok(data) { return base64(lossyText(data).asBytes()) }
            Err(reason) { return reason }
        }
    }
    if kind == "form" { return toJson(formFields(rest)) }
    if kind == "url" { return urlEncode(rest) + " " + toJson(urlDecode(urlEncode(rest)) == rest) }
    if kind == "sign" { return signToken(rest, "a key of some length".asBytes()) }
    if kind == "token" {
        match tokenPayload(rest, "a key of some length".asBytes(), 1000) {
            Ok(payload) { return payload }
            Err(reason) { return "error: " + reason }
        }
    }
    return "unknown"
}
fn main() uses input, console {
    var open = true
    while open {
        match readLine() {
            Ok(found) {
                match found {
                    Some(line) { print(answer(line)) }
                    None { open = false }
                }
            }
            Err(reason) { open = false }
        }
    }
}''')
        utc, epoch = datetime.timezone.utc, datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
        iso = lambda ms: (epoch + datetime.timedelta(milliseconds=ms)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        rng, asked, wanted = random.Random(4417), [], []
        def ask(kind, value, answer):
            asked.append(kind + " " + value)
            wanted.append(answer)
        times = [0, -1, 951782400000, 951868799999, 4107542400000, -62135596800000, 253402300799999]
        times += [rng.randrange(-62135596800000, 253402300800000) for _ in range(3000)]
        for ms in times:
            when = epoch + datetime.timedelta(milliseconds=ms)
            ask("iso", str(ms), f"{iso(ms)} {(when.weekday() + 1) % 7}")
            ask("read", iso(ms), str(ms))
            offset = rng.randrange(-1439, 1440)
            if 1 < when.year < 9999:
                shifted = when.astimezone(datetime.timezone(datetime.timedelta(minutes=offset)))
                ask("read", shifted.isoformat(sep=rng.choice("T ")), str(ms))
                months = rng.randrange(-40, 41)
                total = when.year * 12 + when.month - 1 + months
                if 12 <= total < 119988:
                    year, month = total // 12, total % 12 + 1
                    last = calendar.monthrange(year, month)[1]
                    ask("months", f"{ms} {months}", iso((when.replace(year=year, month=month, day=min(when.day, last)) - epoch) // datetime.timedelta(milliseconds=1)))
        lost = "expected Z or an offset such as +01:00 at the end of "
        for text, answer in [("2026-02-29", "the date 2026-02-29 does not exist"), ("2024-02-29", "1709164800000"), ("2026-13-01", "the date 2026-13-01 does not exist"),
                             ("2026-12-22T24:00:00Z", "the time 24:00:00.000 does not exist"), ("2026-12-22T10:00:00", lost + '"2026-12-22T10:00:00"'),
                             ("2026-12-22 10:00:00+01", "1797930000000"), ("2026-12-22T10:00Z", "1797933600000"), ("2026-12-22T10:00:00.1239Z", "1797933600123"),
                             ("2026-12-22T10:00:00.Z", 'expected digits behind the seconds in "2026-12-22T10:00:00.Z"'), ("0001-01-01T00:00:00+01:00", "time is outside the years 1 to 9999"),
                             ("", 'expected a time such as 2026-12-22T16:34:05Z, found ""'), ("2026-12-22T10:00:00Zx", lost + '"2026-12-22T10:00:00Zx"')]:
            ask("read", text, answer)
        pieces = [b"a", "ä".encode(), "€".encode(), "😀".encode(), b"\xff", b"\xc0\x80", b"\xe0\x80", b"\xed\xa0\x80", b"\xf0\x9f", b"\xf4\x90\x80\x80", b"\x80"]
        for _ in range(1500):
            data = b"".join(rng.choice(pieces) for _ in range(rng.randrange(12)))
            if rng.random() < .3: data = rng.randbytes(rng.randrange(20))
            ask("lossy", base64.b64encode(data).decode(), base64.b64encode(data.decode("utf-8", "replace").encode()).decode())
        for _ in range(800):
            query = "".join(rng.choice(["a", "b", "=", "&", "%41", "%", "%c3%a4", "%ff", "+", "c=1", "&a=2", "%2", "%zz", ";"]) for _ in range(rng.randrange(1, 14)))
            fields = {}
            for name, value in urllib.parse.parse_qsl(query, keep_blank_values=True, errors="replace"): fields.setdefault(name, value)
            ask("form", query, json.dumps(fields, ensure_ascii=False, separators=(",", ":")))
        for _ in range(300):
            text = "".join(rng.choice("abzAZ09-._~ /?&=+%äß€😀!'()*") for _ in range(rng.randrange(1, 20)))
            ask("url", text, urllib.parse.quote(text, safe="") + " true")
        key = b"a key of some length"
        part = lambda data: base64.urlsafe_b64encode(data).rstrip(b"=").decode()
        def token(head, payload, secret=key):
            signed = part(head.encode()) + "." + part(payload.encode())
            return signed + "." + part(hmac.new(secret, signed.encode(), "sha256").digest())
        good = '{"alg":"HS256","typ":"JWT"}'
        ask("sign", '{"sub":"7"}', token(good, '{"sub":"7"}'))
        for head, payload, secret, answer in [
                (good, '{"sub":"ä","exp":1001}', key, '{"sub":"ä","exp":1001}'), (good, '{"exp":1000}', key, "error: token has expired 0 s ago"),
                (good, '{"exp":1000.5}', key, '{"exp":1000.5}'), (good, '{"nbf":1001}', key, "error: token is not valid yet, only in 1 s"), (good, '{"nbf":1000}', key, '{"nbf":1000}'),
                (good, '{"sub":"7"}', b"another", "error: signature is wrong"), ('{"alg":"none"}', '{}', key, 'error: expected the algorithm HS256, found "none"'),
                ('{"alg":"HS256","crit":["x"]}', '{}', key, "error: token has an unknown extension"), (good, '[1]', key, "error: expected an object as payload"),
                ('{"alg":"HS256","crit":["x"],"crit":["x"]}', '{}', key, "error: a name occurs twice on the way to /crit"),
                (good, '{"exp":1,"exp":1}', key, "error: a name occurs twice on the way to /exp"), (good, '{"nbf":5000,"nbf":5000}', key, "error: a name occurs twice on the way to /nbf")]:
            ask("token", token(head, payload, secret), answer)
        for broken in ["a.b", "", token(good, '{"exp":"soon"}'), token(good, "{"), token(good, "{}") + "A", token(good, "{}").replace(".", "..", 1)]:
            asked.append("token " + broken)
            wanted.append(None)
        out = self.cli("run", src, data="\n".join(asked).encode() + b"\n").stdout.decode().split("\n")[:-1]
        self.assertEqual(len(out), len(wanted))
        for question, answer, right in zip(asked, out, wanted):
            if right is None: self.assertTrue(answer.startswith("error: "), (question, answer))
            else: self.assertEqual(answer, right, question)

    # The signed examples of RFC 7515, appendix A.2 and A.3.
    RFC7515 = {
        "RS256": ("eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiJqb2UiLA0KICJleHAiOjEzMDA4MTkzODAsDQogImh0dHA6Ly9leGFtcGxlLmNvbS9pc19yb290Ijp0cnVlfQ.cC4h"
                  "iUPoj9Eetdgtv3hF80EGrhuB__dzERat0XF9g2VtQgr9PJbu3XOiZj5RZmh7AAuHIm4Bh-0Qc_lF5YKt_O8W2Fp5jujGbds9uJdbF9CUAr7t1dnZcAcQjbKB"
                  "YNX4BAynRFdiuB--f_nZLgrnbyTyWzO75vRK5h6xBArLIARNPvkSjtQBMHlb1L07Qe7K0GarZRmB_eSN9383LcOLn6_dO--xi12jzDwusC-eOkHWEsqtFZES"
                  "c6BfI7noOPqvhJ1phCnvWh6IeYI2w9QOYEUipUTI8np6LbgGY9Fs98rqVt5AXLIhWkWywlVmtVrBp0igcN_IoypGlUPQGe77Rw",
                  {"kty": "RSA", "e": "AQAB", "n":
                   "ofgWCuLjybRlzo0tZWJjNiuSfb4p4fAkd_wWJcyQoTbji9k0l8W26mPddxHmfHQp-Vaw-4qPCJrcS2mJPMEzP1Pt0Bm4d4QlL-yRT-SFd2lZS-pCgNMsD1W_"
                   "YpRPEwOWvG6b32690r2jZ47soMZo9wGzjb_7OMg0LOL-bSf63kpaSHSXndS5z5rexMdbBYUsLA9e-KXBdQOS-UTo7WTBEMa2R2CapHg665xsmtdVMTBQY4uD"
                   "Zlxvb3qCo5ZwKh9kG4LT6_I5IhlJH7aGhyxXFvUK-DWNmoudF8NAco9_h9iaGNj8q2ethFkMLs91kzk2PAcDTW9gb54h4FRWyuXpoQ"}),
        "ES256": ("eyJhbGciOiJFUzI1NiJ9.eyJpc3MiOiJqb2UiLA0KICJleHAiOjEzMDA4MTkzODAsDQogImh0dHA6Ly9leGFtcGxlLmNvbS9pc19yb290Ijp0cnVlfQ.DtEh"
                  "U3ljbEg8L38VWAfUAqOyKAM6-Xx-F4GawxaepmXFCgfTjDxw5djxLa8ISlSApmWQxfKTUJqPP3-Kg6NU1Q",
                  {"kty": "EC", "crv": "P-256", "x": "f83OJ3D2xF1Bg8vub9tLe1gHMzV76e8Tus9uPHvRVEU", "y": "x_FEzRu9m36HLN_tue659LNpXW6pCyStikYjKIWI5a0"})}

    def signer(self, name, kind="RSA", size=2048):
        """A JWK and a function that signs with its key, both made by openssl."""
        pem = self.dir / f"{name}.key"
        option = f"rsa_keygen_bits:{size}" if kind == "RSA" else "ec_paramgen_curve:P-256"
        openssl = lambda *args, data=None: subprocess.run(["openssl", *map(str, args)], input=data, check=True, capture_output=True, timeout=30).stdout
        openssl("genpkey", "-algorithm", kind, "-pkeyopt", option, "-out", pem)
        text = lambda data: base64.urlsafe_b64encode(data).rstrip(b"=").decode()
        if kind == "RSA":
            jwk = {"kty": "RSA", "n": text(bytes.fromhex(openssl("rsa", "-in", pem, "-noout", "-modulus").decode().split("=")[1])), "e": "AQAB"}
        else:
            point = openssl("pkey", "-in", pem, "-pubout", "-outform", "DER")[-64:]
            jwk = {"kty": "EC", "crv": "P-256", "x": text(point[:32]), "y": text(point[32:])}
        def sign(claims, **head):
            head = {"alg": "RS256" if kind == "RSA" else "ES256", "kid": name, **head}
            signed = text(json.dumps({k: v for k, v in head.items() if v is not None}).encode()) + "." + text(json.dumps(claims).encode())
            seal = openssl("dgst", "-sha256", "-sign", pem, data=signed.encode())
            if kind == "EC":
                r, s = re.fullmatch(rb"\x30.\x02.(?P<r>.{%d})\x02.(?P<s>.*)" % seal[3], seal, re.S).groups()
                seal = b"".join(n.lstrip(b"\0").rjust(32, b"\0") for n in (r, s))
            return signed + "." + text(seal)
        return {"kid": name, "use": "sig", **jwk}, sign

    def test_tokens_of_a_provider(self):
        """Run the documented login beside a provider that changes its keys."""
        code = next(x for x in re.findall(r"```duoryn\n(.*?)```", (ROOT / "docs/language.md").read_text(), re.S) if "verifyToken" in x)
        (first, sign), (second, curve), (third, later) = (self.signer(*x) for x in (("one",), ("two", "EC"), ("three",)))
        served = [json.dumps({"keys": [first, second]}).encode()]
        class Provider(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/.well-known/jwks.json" else 404)
                self.send_header("Content-Length", str(len(served[0])))
                self.end_headers()
                self.wfile.write(served[0])
            def log_message(self, *args): pass
        provider = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        issuer = f"http://127.0.0.1:{provider.server_port}"
        for old, new in (("https://login.example", issuer), ("    listen(8080)?", "    print(listen(0)?)"), ("600000", "50")):
            self.assertEqual(code.count(old), 1)
            code = code.replace(old, new)
        with self.serving(code) as (port, _):
            def status(header):
                with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as client:
                    client.request("GET", "/", headers={"Authorization": header} if header else {})
                    answer = client.getresponse()
                    return answer.status, json.loads(answer.read())
            def soon(header, wanted):
                end = time.monotonic() + 10
                while (got := status(header)) != wanted and time.monotonic() < end: time.sleep(.02)
                self.assertEqual(got, wanted)
            now, no = int(time.time()), (401, "please log in")
            claims = {"iss": issuer, "aud": "shop", "exp": now + 600, "sub": "7"}
            soon("Bearer " + sign(claims), (200, "7"))
            self.assertEqual(status("Bearer " + curve({**claims, "aud": ["other", "shop"], "sub": "8"})), (200, "8"))
            for header in (None, "Bearer ", "Basic " + sign(claims), "Bearer " + sign({**claims, "aud": "other"}), "Bearer " + sign({**claims, "exp": now - 61}),
                           "Bearer " + sign({**claims, "iss": issuer + "/"}), "Bearer " + later(claims), "Bearer " + later(claims, kid="one"), "Bearer " + sign(claims)[:-3] + "AAA"):
                self.assertEqual(status(header), no, header)
            served[0] = json.dumps({"keys": [third, {"kty": "new"}, 5]}).encode()
            soon("Bearer " + later(claims), (200, "7"))
            self.assertEqual(status("Bearer " + sign(claims)), no)
            served[0] = b"<h1>Sorry</h1>"
            time.sleep(.3)
            self.assertEqual(status("Bearer " + later(claims)), (200, "7"))
        provider.shutdown()
        provider.server_close()

    def test_reasons_against_tokens(self):
        app = self.build("""use crypto
record Question { token: Text, keys: Text, rules: TokenRules, now: Int }
fn main() uses input, console {
    while true {
        match fromJson<Question>(readLine().getOr(None).getOr("")) {
            Ok(q) {
                match verifyToken(q.token, q.keys, q.rules, q.now) {
                    Ok(payload) { print(payload) }
                    Err(reason) { print("refused: " + reason) }
                }
            }
            Err(_end) { return }
        }
    }
}""")
        (big, sign), (small, weak), (point, curve) = (self.signer(*x) for x in (("big",), ("small", "RSA", 1024), ("point", "EC")))
        good, rules, asked, wanted = {"iss": "a", "aud": "b", "exp": 1000}, {"issuer": "a", "audience": "b", "skew": 0}, [], []
        def ask(token, answer, keys=(big, small, point), now=999, **other):
            asked.append(json.dumps({"token": token, "keys": keys if isinstance(keys, str) else json.dumps({"keys": keys}), "rules": {**rules, **other}, "now": now}))
            wanted.append(json.dumps(good) if answer is None else "refused: " + answer)
        for name, (token, jwk) in self.RFC7515.items():
            payload = base64.urlsafe_b64decode(token.split(".")[1] + "==").decode()
            for now, answer in ((1300819379, None), (1300819380, "token has expired 0 s ago")):
                ask(token, answer, [self.RFC7515["ES256"][1], jwk], now, issuer="joe", anyAudience=True)
                if answer is None: wanted[-1] = payload
        for one in (sign, curve):
            ask(one(good), None)
            ask(one(good), "token has expired 5000 s ago", now=6000)
            ask(one(good), None, now=1059, skew=60)
            ask(one(good), "token has expired 60 s ago", now=1060, skew=60)
            ask(one({**good, "nbf": 1000}), "token is not valid yet, only in 1 s")
            ask(one({**good, "iss": "A"}), 'token comes from another issuer: "A"')
            ask(one({**good, "aud": ["c", "d"]}), 'token is for another audience: "c, d"')
            ask(one({k: v for k, v in good.items() if k != "aud"}), 'token is for another audience: ""')
            ask(one({k: v for k, v in good.items() if k != "exp"}), "missing value at /exp")
            ask(one({**good, "exp": "1000"}), "expected Float at /exp, found a text")
            ask(one(good, crit=["exp"]), "token has an unknown extension")
            ask(one(good, kid="none"), 'unknown key: "none"')
            ask(one(good, kid=None), None)
            for alg in ("none", "HS256", "RS384", "PS256", "ES384", ""): ask(one(good, alg=alg), f'expected the algorithm RS256, ES256 or EdDSA, found "{alg}"')
        twice = base64.urlsafe_b64encode(b'{"alg":"RS256","crit":["x"],"crit":["x"]}').decode().rstrip("=")
        ask(twice + "." + sign(good).split(".", 1)[1], "a name occurs twice on the way to /crit")
        ask(sign(good, alg="ES256"), 'unknown key: "big"')
        ask(curve(good, alg="RS256"), 'unknown key: "point"')
        ask(weak(good), 'weak or damaged key: "small"')
        ask(weak(good, kid="big"), "signature is wrong")
        ask(sign(good), 'unknown key: "big"', [{**big, "use": "enc"}])
        ask(sign(good), 'unknown key: "big"', [{**big, "alg": "PS256"}])
        ask(sign(good), 'unknown key: "big"', [{**big, "key_ops": ["encrypt"]}])
        ask(sign(good), 'weak or damaged key: "big"', [{**big, "n": big["n"] + "="}])
        ask(sign(good), None, [{"kty": 5}, {**big, "n": small["n"]}, 7, {**big, "key_ops": ["verify"], "alg": "RS256"}])
        secret = lambda head, key: (lambda text: text + "." + base64.urlsafe_b64encode(hmac.digest(key, text.encode(), "sha256")).decode().rstrip("="))(head + "." + sign(good).split(".")[1])
        ask(secret(base64.urlsafe_b64encode(b'{"alg":"HS256","kid":"big"}').decode().rstrip("="), base64.urlsafe_b64decode(big["n"] + "==")), 'expected the algorithm RS256, ES256 or EdDSA, found "HS256"')
        ask(sign(good).rsplit(".", 1)[0] + ".", "signature is wrong")
        for keys, reason in (("", "expected a JWKS document with keys"), ("{}", "expected a JWKS document with keys"), ('{"keys":[]}', 'unknown key: "big"')): ask(sign(good), reason, keys)
        for token, count in (("", 1), ("a.b", 2), ("a.b.c.d", 4)): ask(token, f"expected a token with three parts between dots, found {count}")
        for other in ({"issuer": ""}, {"audience": ""}): ask(sign(good), "name the issuer and the audience of the tokens", **other)
        ask(sign(good), "the skew must be from 0 to 3600 seconds", skew=3601)
        out = subprocess.run([app], input="\n".join(asked).encode(), capture_output=True, timeout=30, check=True).stdout.decode()
        self.assertEqual(out, "".join(line + "\n" for line in wanted))

    def test_html_and_csv(self):
        """Compare escapeHtml and the module csv with Python and with a model of RFC 4180."""
        app = self.build(r"""use csv
use web
record Question { kind: Text, text: Text = "", separator: Text = ",", rows: List<List<Text>> = [] }
fn main() uses input, console {
    while true {
        match fromJson<Question>(readLine().getOr(None).getOr("")) {
            Ok(q) {
                if q.kind == "html" { print(toJson(escapeHtml(q.text))) } else if q.kind == "write" { print(toJson(csvText(q.rows, q.separator))) } else if q.kind == "maps" {
                    match csvMaps(q.text, q.separator) {
                        Ok(maps) { print(toJson(maps)) }
                        Err(reason) { print(toJson(reason)) }
                    }
                } else {
                    match csvRows(q.text, q.separator) {
                        Ok(rows) { print(toJson(rows)) }
                        Err(reason) { print(toJson(reason)) }
                    }
                }
            }
            Err(_end) { return }
        }
    }
}""")
        def model(text, separator):
            """The rows with their lines, or a reason."""
            rows, row, first, at = [], [], 0, len(text) - len(text.removeprefix("\ufeff"))
            line = lambda at: len(re.findall(r"\r\n|\n|\r", text[:at + (text[at - 1:at + 1] == "\r\n")])) + 1 - (text[at - 1:at + 1] == "\r\n")
            field = re.compile(r'(?:"((?:[^"]|"")*+)"|([^"\r\n' + re.escape(separator) + r']*))(' + re.escape(separator) + r"|\r\n|\n|\r|\Z)")
            while at < len(text) or row:
                if not row:
                    if text[at] in "\r\n":
                        at += 1
                        continue
                    first = at
                found = field.match(text, at)
                if not found:
                    if text[at:at + 1] != '"':
                        return f"line {line(at)}: a quote inside of a field without quotes"
                    end = re.compile(r'"(?:[^"]|"")*+"').match(text, at)
                    return f"line {line(end.end())}: text behind a closing quote" if end else f"line {line(at)}: a quote is never closed"
                row.append(found[2] if found[1] is None else found[1].replace('""', '"'))
                at = found.end()
                if found[3] != separator:
                    rows.append((line(first), row))
                    row = []
            return rows
        rng, asked, wanted = random.Random(4180), [], []
        def ask(kind, answer, **question):
            asked.append(json.dumps({"kind": kind, **question}))
            wanted.append(answer)
        def read(text, separator=","):
            rows = model(text, separator)
            ask("read", rows if isinstance(rows, str) else [row for _, row in rows], text=text, separator=separator)
            if isinstance(rows, list) and not re.search(r"(?:^|[\r\n])[^\"]*\r(?!\n)", text):
                self.assertEqual([row for row in csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), delimiter=separator, strict=True) if row], [row for _, row in rows])
            if isinstance(rows, list) and rows:
                names = rows[0][1]
                twice = next((name for i, name in enumerate(names) if name in names[:i]), None)
                uneven = next(((at, row) for at, row in rows if len(row) != len(names)), None)
                if twice is not None: rows = f"line {rows[0][0]}: two columns with the name {json.dumps(twice, ensure_ascii=False)}"
                elif uneven: rows = f"line {uneven[0]}: expected {len(names)} field{'s' * (len(names) != 1)}, found {len(uneven[1])}"
                else: rows = [dict(zip(names, row)) for _, row in rows[1:]]
            ask("maps", rows, text=text, separator=separator)
        for text in ("", "a", "a,,", 'a,"b\nc","b\nc"', "a,", ",", "a,b\r\n1,2\r\n", 'x\n"a ""b"", c"\n', '"', '""', '"a"b', 'a\n\n"b\nc" d', 'a"b', "\ufeffa,b\n1,2", 'a\r\r\n"b\r\n', "a,a", "a,b\n\n1", "a\n1,2", '"\ufeffa"'): read(text)
        pieces = ["a", "b", "ä", "\u2028", " ", "\t", ",", ",", ";", '"', '"', '""', '","', '\n', "\r\n", "\r", '"\n"', "\ufeff", '"a, ""b"""', "longer than the others", "'"]
        for _ in range(6000):
            read("".join(rng.choice(pieces) for _ in range(rng.randrange(1, 16))), rng.choice(",,;\t "))
        for _ in range(2500):
            separator = rng.choice(",,;\t|")
            rows = [["".join(rng.choice(["a", "ä", " ", ",", ";", '"', "\n", "\r", "|", "7"]) for _ in range(rng.choice([0, 1, 2, 5]))) for _ in range(rng.randrange(1, 5))] for _ in range(rng.randrange(4))]
            out = io.StringIO(newline="")
            csv.writer(out, delimiter=separator).writerows(rows)
            ask("write", out.getvalue(), rows=rows, separator=separator)
            ask("read", rows, text=out.getvalue(), separator=separator)
        ask("write", '"\ufeffa","\ufeffb"\r\n', rows=[["\ufeffa", "\ufeffb"]])
        for separator in ("", ",,", '"', "\n", "\r", "ä"): ask("read", "a CSV separator is one ASCII character other than a quote or a line end", text="a", separator=separator)
        for _ in range(2000):
            text = "".join(rng.choice(["a", "ä", "😀", "&", "<", ">", '"', "'", "&amp;", "=", "?", "\n"]) for _ in range(rng.randrange(12)))
            ask("html", html.escape(text).replace("&#x27;", "&#39;"), text=text)
        out = subprocess.run([app], input="\n".join(asked).encode(), capture_output=True, timeout=60, check=True).stdout.decode().split("\n")[:-1]
        self.assertEqual(len(out), len(wanted))
        for question, answer, right in zip(asked, out, wanted):
            self.assertEqual(json.loads(answer), right, question)
        # Reading takes time in proportion to the text, also for hostile ones.
        for text in (",".join(f"c{i}" for i in range(200000)), '"' * 1000000, "a," * 500000, "\r\n" * 500000 + '"', '"a""b",' * 150000):
            start = time.monotonic()
            subprocess.run([app], input="\n".join(json.dumps({"kind": kind, "text": text}) for kind in ("maps", "read")).encode(), stdout=subprocess.DEVNULL, timeout=20, check=True)
            self.assertLess(time.monotonic() - start, 3)

    def test_cookies_that_no_browser_takes(self):
        app = self.build('''use web
fn main() uses args, net {
    let bad = [Cookie { name: "" }, Cookie { name: "a", value: "b c" }, Cookie { name: "a", path: "/;x" }, Cookie { name: "a", domain: "a\\r\\nb" }, Cookie { name: "a", sameSite: "lax; x" }, Cookie { name: "a=b" }, Cookie { name: "é" },
        Cookie { name: "a", domain: "a b" }, Cookie { name: "a", path: "" }, Cookie { name: "abc", value: "1234567890".repeat(410) }, Cookie { name: "a", sameSite: "None", secure: false },
        Cookie { name: "__Secure-a", secure: false }, Cookie { name: "__Host-a", secure: false }, Cookie { name: "__host-a", domain: "a.example" }, Cookie { name: "__Host-a", path: "/b" }]
    sendCookie(bad[parseInt(arg(0))?])
}''')
        want = ["a cookie needs a name", "the value of the cookie a cannot hold the byte 32 at position 1, pass it through urlEncode", "the path of the cookie a cannot hold the byte 59 at position 1",
                "the domain of the cookie a cannot hold the byte 13 at position 1", 'sameSite of the cookie a is Strict, Lax or None, found "lax; x"', "the name of a cookie has no equals sign: a=b",
                "the name of a cookie cannot hold the byte 195 at position 0", "the domain of the cookie a cannot hold the byte 32 at position 1", 'the path of the cookie a begins with a slash, found ""',
                "browsers take up to 4096 bytes as name and value of a cookie, found 4103, so store the data and send its key", "browsers ignore the cookie a unless it is secure",
                "browsers ignore the cookie __Secure-a unless it is secure", "browsers ignore the cookie __Host-a unless it is secure",
                "browsers ignore the cookie __host-a unless it has the path / and no domain", "browsers ignore the cookie __Host-a unless it has the path / and no domain"]
        for i, text in enumerate(want):
            result = subprocess.run([app, str(i)], capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stdout), (1, ""))
            self.assertIn(text, result.stderr)
            self.assertIn("app.duo:6: ", result.stderr)

    def test_cookies_in_several_headers(self):
        code = '''use http
use web
fn handle(_req: Request) -> Response uses net { return Response { body: cookie("a").getOr("-") + "|" + cookie("b").getOr("-") } }
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 1) }'''
        with self.serving(code) as (port, _):
            for lines, want in ((b"Cookie: a=1\r\nCookie: b=2", b"1|2"), (b"Cookie: b=2; c=3\r\ncookie: x=y;a=1", b"1|2"), (b"Cookie: a=\xff\r\nCookie: b=2", b"\xef\xbf\xbd|2"), (b"Cookie: x=\xff; b=2; a=1", b"1|2"), (b"Cookie: ba=1", b"-|-")):
                with self.subTest(lines), socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                    client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n" + lines + b"\r\n\r\n")
                    self.assertEqual(client.makefile("rb").read().split(b"\r\n\r\n")[1], want)

    def test_where_a_request_comes_from(self):
        """What a browser says about the page behind a request, also when there is no Origin."""
        code = '''use http
use web
fn handle(_req: Request) -> Response uses net { return Response { body: toJson(sameOrigin()) } }
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 1) }'''
        cases = [([], True), (["Sec-Fetch-Site: cross-site"], False), (["Sec-Fetch-Site: same-site"], False), (["Sec-Fetch-Site: none"], True),
                 (["Sec-Fetch-Site: same-origin", "Origin: https://a.example"], True), (["Sec-Fetch-Site: cross-site", "Origin: http://b.example"], False),
                 (["Sec-Fetch-Site: same-origin", "Sec-Fetch-Site: cross-site"], False), (["Origin: https://B.example"], True), (["Origin: http://b.example"], True),
                 (["Origin: null"], False), (["Origin:"], False), (["Origin: https://b.example:8443"], False), (["Origin: https://b.example.evil"], False),
                 (["Origin: https://evil/b.example"], False), (["Origin: https://b.example", "Origin: https://evil"], False), (["Origin: \xff"], False)]
        with self.serving(code) as (port, _):
            for lines, want in cases:
                with self.subTest(lines), socket.create_connection(("127.0.0.1", port), timeout=5) as client:
                    client.sendall("\r\n".join(["GET / HTTP/1.1", "Host: b.example", "Connection: close", *lines, "", ""]).encode("latin1"))
                    self.assertEqual(client.makefile("rb").read().split(b"\r\n\r\n")[1], json.dumps(want).encode())

    def test_login_example(self):
        """Sessions of the example: new at each login, gone after logout, and not in the store as they are."""
        app, store = self.dir / "login", self.dir / "login.db"
        self.cli("build", ROOT / "examples/login.duo", "-o", app)
        self.cli("lint", ROOT / "examples/login.duo")
        self.assertNotEqual(subprocess.run([app, store, "add", "ada"], input=b"short\n", capture_output=True, timeout=5).returncode, 0)
        for name, password in ((b"ada", b"long enough"), (b"<b>", b"another one")):
            subprocess.run([app, store, "add", name], input=password + b"\n", check=True, timeout=5)
        with subprocess.Popen([app, store, "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                port = int(proc.stdout.readline().decode().rsplit(":", 1)[1])
                def ask(method, path, form=None, **headers):
                    client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    client.request(method, path, urllib.parse.urlencode(form) if form else None, {k.replace("_", "-"): v for k, v in headers.items()})
                    with client.getresponse() as answer:
                        body = answer.read().decode()
                    client.close()
                    return answer.status, answer.getheader("Set-Cookie"), body
                def login(name, password, **headers):
                    return ask("POST", "/login", {"name": name, "password": password}, **headers)
                planted = "__Host-session=planted"
                status, line, _ = login("ada", "long enough", Cookie=planted)
                self.assertEqual(status, 303)
                self.assertRegex(line, r"^__Host-session=[\w-]{43}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000$")
                first = line.split(";")[0]
                second = login("ada", "long enough")[1].split(";")[0]
                self.assertNotEqual(first, second)
                self.assertNotIn(first.split("=")[1].encode(), store.read_bytes())
                self.assertIn("Hello ada", ask("GET", "/", Cookie=first)[2])
                self.assertIn("Hello &lt;b&gt;", ask("GET", "/", Cookie=login("<b>", "another one")[1].split(";")[0])[2])
                for cookie in (planted, "__Host-session=", first[:-1], "session=" + first.split("=")[1]):
                    self.assertNotIn("Hello", ask("GET", "/", Cookie=cookie)[2])
                self.assertEqual(ask("POST", "/logout", Cookie=first, Sec_Fetch_Site="cross-site")[0], 403)
                self.assertEqual(login("ada", "long enough", Origin="https://evil.example")[0], 403)
                status, line, _ = ask("POST", "/logout", Cookie=first)
                self.assertEqual((status, line.split(";")[0], "Max-Age=0" in line), (303, "__Host-session=", True))
                self.assertNotIn("Hello", ask("GET", "/", Cookie=first)[2])
                self.assertIn("Hello", ask("GET", "/", Cookie=second)[2])
                self.assertEqual({login(*pair)[0] for pair in (("nobody", ""), ("", ""), ("a" * 200, "x"), ("ada", "x" * 5000), ("ada\0", "long enough"))}, {401})
                # Many at once get no more attempts than one after the other. Two have counted before.
                with concurrent.futures.ThreadPoolExecutor(8) as pool:
                    list(pool.map(lambda i: login("ada", f"wrong {i}"), range(12)))
                self.assertEqual(login("ada", "long enough")[0], 401)
                counters = subprocess.run([ROOT / "duoryn", "db", "list", store], capture_output=True, text=True, timeout=5)
                self.assertNotIn("long enough", counters.stdout)
            finally:
                proc.terminate()
                self.assertEqual(proc.wait(timeout=12), 0)
            self.assertEqual(proc.stderr.read(), b"")

    def test_metrics_and_logs(self):
        src = r'''use http
use web
use metrics
use crypto
fn route(req: Request) -> Response uses net, random, clock {
    if req.path == "/cookie" {
        setCookie("id", "a.b", 60)
        setCookie("old", "", -1)
        sendCookie(Cookie { name: "theme", value: "dark", seconds: 5, path: "/shop", domain: "a.example", sameSite: "None", httpOnly: false })
        sendCookie(Cookie { name: "plain", secure: false, sameSite: "Strict" })
        return jsonResponse(200, toJson([uuid(), uuid(), timeUuid(), timeUuid()]))
    }
    if req.path == "/query" {
        match queryValue("q") {
            Some(q) { return jsonResponse(200, toJson(q)) }
            None { return jsonResponse(404, "null") }
        }
    }
    if req.path == "/fail" { assert(false) }
    return jsonResponse(200, "{}")
}
fn handle(req: Request) -> Response uses net, clock, random, console {
    let started = monotonicNanos()
    if req.path == "/metrics" { return Response { status: 200, contentType: metricsType(), body: metricsText() } }
    let answer = route(req)
    var name = req.path
    if req.path.startsWith("/~") { name = "/~{user}" }
    observeRequest(req.method, name, answer.status, started)
    logRequest(req, answer.status, started, req.path == "/proxied")
    return answer
}
fn main() uses net, console, clock, random {
    addCounter("jobs", 3)
    addCounter("jobs_done_total{kind=\"a\"}", 4)
    addCounter("jobs{kind=\"~{x}\"}", -5)
    observe("db_seconds", "", monotonicNanos() - 3000000)
    print(listen(0)?)
    serveHttp(handle, 4)
}'''
        with self.serving(src, errors=subprocess.PIPE) as (port, process):
            def get(path, **headers):
                request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
                try: answer = urllib.request.urlopen(request, timeout=5)
                except urllib.error.HTTPError as error: answer = error
                with answer: return answer.status, answer.read().decode(), answer.headers
            status, body, headers = get("/cookie")
            self.assertEqual(headers.get_all("Set-Cookie"), ["id=a.b; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=60", "old=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0",
                                                                "theme=dark; Path=/shop; Domain=a.example; Secure; SameSite=None; Max-Age=5", "plain=; Path=/; HttpOnly; SameSite=Strict"])
            ids = [uuid.UUID(text) for text in json.loads(body)]
            self.assertEqual([i.version for i in ids], [4, 4, 7, 7])
            self.assertEqual(len(set(ids)), 4)
            self.assertTrue(all(i.variant == uuid.RFC_4122 for i in ids))
            self.assertLess(abs((ids[2].int >> 80) / 1000 - time.time()), 60)
            self.assertEqual(get("/query?a=1&q=two+w%C3%B6rds&q=3")[:2], (200, '"two wörds"'))
            self.assertEqual(get("/query?a=1")[0], 404)
            self.assertEqual(get("/fail?token=secret")[0], 500)
            get("/~ada")
            get("/~bo")
            with socket.create_connection(("127.0.0.1", port), 5) as client:
                client.sendall(b"GET /proxied HTTP/1.1\r\nHost: a\r\nX-Forwarded-For: 6.6.6.6\r\nX-Forwarded-For: 7.7.7.7, 10.1.2.3\r\nConnection: close\r\n\r\n")
                client.makefile("rb").read()
            # Invented methods must not use up the room for names.
            for i in range(20):
                with socket.create_connection(("127.0.0.1", port), 5) as client:
                    client.sendall(b"HACK%d /query?q=1 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % i)
                    self.assertTrue(client.makefile("rb").read().startswith(b"HTTP/1.1 200 "))
            with concurrent.futures.ThreadPoolExecutor(16) as many: list(many.map(lambda i: get("/many"), range(200)))
            status, text, headers = get("/metrics")
            self.assertEqual(headers["Content-Type"], "text/plain; version=0.0.4; charset=utf-8")
            lines = text.split("\n")
            types = [line.split()[2] for line in lines if line.startswith("# TYPE")]
            self.assertEqual(len(types), len(set(types)), "every metric appears once")
            for line in ["http_workers 4", "http_workers_failed_total 1", 'http_pool_answers_total{status="500"} 1', 'http_clients_cut_total{reason="memory"} 0', 'http_clients_cut_total{reason="silent"} 0', "# TYPE jobs gauge", "jobs 3", 'jobs{kind="~{x}"} -5', "# TYPE jobs_done_total counter", 'jobs_done_total{kind="a"} 4',
                         'http_requests_total{method="GET",route="/~{user}",status="200"} 2', 'http_requests_total{method="GET",route="/many",status="200"} 200',
                         'http_requests_total{method="GET",route="/query",status="404"} 1', "# TYPE http_request_duration_seconds histogram",
                         'http_requests_total{method="other",route="/query",status="200"} 20',
                         'http_request_duration_seconds_count{method="GET",route="/many"} 200', 'http_request_duration_seconds_bucket{method="GET",route="/many",le="+Inf"} 200',
                         'db_seconds_bucket{le="0.0025"} 0', 'db_seconds_bucket{le="0.005"} 1', "db_seconds_count 1"]:
                self.assertIn(line, lines)
            self.assertRegex(text, r"\ndb_seconds_sum 0\.003\d{6}\n")
            process.terminate()
            errors = process.stderr.read().decode().split("\n")
        logged = [json.loads(line) for line in errors if line.startswith("{")]
        self.assertEqual(len(logged), 226)
        self.assertEqual({entry["client"] for entry in logged}, {"127.0.0.1", "10.1.2.3"})
        self.assertIn(("/query", 200), [(entry["path"], entry["status"]) for entry in logged])
        self.assertRegex(logged[0]["time"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
        failure = errors.index("  while answering GET /fail")
        self.assertIn("assertion failed", errors[failure - 3] + errors[failure - 2])
        self.assertNotIn("secret", "\n".join(errors))

    def test_programs_stand_at_random_addresses(self):
        """Nobody can know where the code, the stack and the data of a program are. Failures and samples still find their lines."""
        app = self.build("""fn deep(n: Int) -> Int {
    if n == 0 { return 10 / n }
    return deep(n - 1) + 1
}
fn main() uses files, console { print(readText("/proc/self/maps")?) print(deep(3)) }""")
        places = []
        for _ in range(20):
            done = subprocess.run([app], capture_output=True, text=True, timeout=5)
            self.assertEqual((done.returncode, done.stderr), (1, "app.duo:2: division by zero\n  called from app.duo:3\n  called from app.duo:5\n"))
            lines = done.stdout.splitlines()
            places.append([line.split("-")[0] for line in lines if line.endswith((str(app), "[stack]"))])
            self.assertFalse([line for line in lines if line[:1].isalnum() and "wx" in line.split()[1]], done.stdout)
        self.assertEqual([len(set(column)) for column in zip(*places)], [20] * len(places[0]), places)

    def test_symbols_name_every_function(self):
        src = self.source("""fn deep(n: Int) -> Int {
    if n == 0 { assert(false) }
    return deep(n - 1) + 1
}
fn main() { print(deep(3)) }""")
        plain, named = self.dir / "plain", self.dir / "named"
        self.cli("build", src, "-o", plain)
        self.cli("build", src, "-o", named, "--symbols")
        data = named.read_bytes()
        table = struct.unpack_from("<Q", data, 40)[0]
        self.assertEqual(struct.unpack_from("<HHHH", data, 56), (2, 64, 4, 3))
        sections = [struct.unpack_from("<IIQQQQIIQQ", data, table + 64 * i) for i in range(4)]
        code, symbols, names = sections[1:]
        text = lambda at: data[names[4] + at:data.index(b"\0", names[4] + at)].decode()
        self.assertEqual([text(s[0]) for s in sections], ["", ".text", ".symtab", ".strtab"])
        found = {}
        for at in range(symbols[4] + 24, symbols[4] + symbols[5], 24):
            name, kind, _, section, address, size = struct.unpack_from("<IBBHQQ", data, at)
            self.assertEqual((kind, section), (18, 1))
            self.assertTrue(code[3] <= address and address + size <= code[3] + code[5])
            found[text(name)] = data[address - 0x400000:address - 0x400000 + size]
        for name in ("main", "deep", "__fail"):
            self.assertIn(b"\x55\x48\x89\xe5", found[name][:32])
        results = [subprocess.run([app], capture_output=True) for app in (plain, named)]
        self.assertEqual(*[(r.returncode, r.stdout, r.stderr) for r in results])
        self.assertIn(b"called from app.duo:5", results[1].stderr)
        # An executable with symbols can also be built again in place.
        self.cli("build", src, "-o", named, "--symbols")
        self.cli("build", src, "-o", named)
        self.assertEqual(named.read_bytes(), plain.read_bytes())

    def test_forms_with_files(self):
        code = r'''use http
use web
use crypto
record Part { name: Text, file: Option<Text>, kind: Text, data: Text }
fn handle(req: Request) -> Response uses net {
    match formParts(req) {
        Ok(parts) {
            var out = emptyList<Part>()
            for p in parts { out.push(Part { name: p.name, file: p.fileName, kind: p.contentType, data: hexText(p.data) }) }
            return jsonResponse(200, toJson(out))
        }
        Err(reason) { return jsonResponse(400, toJson(reason)) }
    }
}
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 2) }'''
        rng = random.Random(77)
        with self.serving(code) as (port, process):
            link = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            self.addCleanup(link.close)
            def post(body, kind):
                link.request("POST", "/", body, {"Content-Type": kind})
                answer = link.getresponse()
                return answer.status, json.loads(answer.read())
            for turn in range(400):
                boundary = rng.choice(["x", "----WebKitFormBoundary7MA4YWxkTrZu0gW", "a'b(c)+_,-./:=?"])
                pieces = [b"\r\n", b"\r\n--", b"--" + boundary.encode()[:-1], b"\r\n--" + boundary.encode()[:-1], b"-", b"\r", b"\n", b"\0\xff\xfe", b"text", b"%22"]
                parts, body = [], b"" if rng.random() < .8 else b"a preamble\r\n"
                for _ in range(rng.randrange(1, 6)):
                    name = rng.choice(["a", "file", "ü €", 'say "hi"', "", "a;b=c"])
                    file = rng.choice([None, "photo.jpg", 'x"y.txt', "日本.png", "C:\\folder\\report.pdf", "../../etc/passwd"])
                    kind = rng.choice([None, "image/png", "text/plain; charset=utf-8"])
                    data = b"".join(rng.choice(pieces) for _ in range(rng.randrange(8))) if rng.random() < .8 else rng.randbytes(rng.randrange(3000))
                    if ("\r\n--" + boundary).encode() in b"\r\n" + data + b"\r\n": continue
                    quote = lambda text: text.replace('"', rng.choice(["%22", '\\"']))
                    lines = [f'Content-Disposition: form-data; name="{quote(name)}"' + (f'; filename="{quote(file)}"' if file is not None else "")]
                    if kind: lines.insert(rng.randrange(2), "content-type: " + kind)
                    body += f"--{boundary}\r\n".encode() + "\r\n".join(lines).encode() + b"\r\n\r\n" + data + b"\r\n"
                    parts.append({"name": name, "file": None if file is None else re.split(r"[/\\]", file)[-1], "kind": kind or "text/plain", "data": data.hex()})
                if not parts: continue
                body += f"--{boundary}--".encode() + rng.choice([b"", b"\r\n", b"\r\nan epilogue"])
                kind = rng.choice([f'multipart/form-data; boundary="{boundary}"', f"Multipart/Form-Data; charset=utf-8; boundary=\"{boundary}\""])
                if boundary.isalnum(): kind = f"multipart/form-data;boundary={boundary}"
                self.assertEqual(post(body, kind), (200, parts), (body, kind))
                cut = rng.randrange(body.rindex(b"--" + boundary.encode() + b"--") + 2 + len(boundary))
                self.assertEqual(post(body[:cut], kind)[0], 400, body[:cut])
            # Only bodyLimit limits their number.
            many = b"".join(b"--x\r\nContent-Disposition: form-data; name=a\r\n\r\n\r\n" for _ in range(19000)) + b"--x--"
            status, parts = post(many, "multipart/form-data; boundary=x")
            self.assertEqual((status, len(parts), parts[-1]), (200, 19000, {"name": "a", "file": None, "kind": "text/plain", "data": ""}))
            self.assertEqual(post(b"", "text/plain"), (400, 'expected the content type multipart/form-data, found "text/plain"'))
            self.assertEqual(post(b"--x\r\n\r\ndata\r\n--x--", "multipart/form-data; boundary=x"), (400, 'a part of the form has no name: ""'))
            self.assertEqual(post(b"--x\r\nA: b\r\n\r\ndata\r\n--x--", "multipart/form-data; boundary=x"), (400, 'a part of the form has no name: "A: b"'))
            self.assertEqual(post(b"--x\r\nA: b\r\n\r\ndata", "multipart/form-data; boundary=x"), (400, "the form ends within part 1"))
            self.assertEqual(post(b"--x\r\nA: b", "multipart/form-data; boundary=x"), (400, "the form ends within the headers of part 1"))
            self.assertEqual(post(b"--xy", "multipart/form-data; boundary=x"), (400, "the form ends without its last boundary"))
            self.assertEqual(post(b"--xyz", "multipart/form-data; boundary=x"), (400, "expected a line end behind the boundary at position 3"))
            self.assertEqual(post(b"--x--", "multipart/form-data"), (400, 'expected a boundary of up to 200 bytes in the content type, found "multipart/form-data"'))

    def test_body_limit(self):
        code = '''use http
use crypto
fn handle(req: Request) -> Response uses net { return jsonResponse(200, intText(req.body.len) + " " + hexText(sha256(req.body.slice(0, req.body.len / 100)))) }
fn main() uses net, console { bodyLimit(3000000) print(listen(0)?) serveHttp(handle, 3) }'''
        data = random.Random(5).randbytes(3000001)
        good = b"3000000 " + hashlib.sha256(data[:30000]).hexdigest().encode()
        with self.serving(code) as (port, process):
            def send(chunked, size, pause, answer):
                head = b"POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n" + (b"Transfer-Encoding: chunked\r\n\r\n" if chunked else b"Content-Length: %d\r\n\r\n" % size)
                with socket.create_connection(("127.0.0.1", port), timeout=10) as link:
                    link.sendall(head)
                    out = b""
                    try:
                        for at in range(0, size, 250000):
                            part = data[at:min(size, at + 250000)]
                            link.sendall(b"%x\r\n" % len(part) + part + b"\r\n" if chunked else part)
                            time.sleep(pause)
                        if chunked: link.sendall(b"0\r\n\r\n")
                    except (ConnectionResetError, BrokenPipeError): pass
                    try:
                        while more := link.recv(65536): out += more
                    except ConnectionResetError: pass
                self.assertIn(answer, out)
            with concurrent.futures.ThreadPoolExecutor(8) as many:
                jobs = [many.submit(send, chunked, 3000000, pause, good) for chunked in (False, True) for pause in (0, .02) for _ in range(3)]
                jobs += [many.submit(send, chunked, 3000001, 0, b"413 Payload Too Large") for chunked in (False, True) for _ in range(2)]
                for job in jobs: job.result()
        for wrong in ("0", "1073741825"):
            self.assertIn(b"bodyLimit expects 1 to 1073741824 bytes, found ", self.cli("run", self.source("fn main() uses net { bodyLimit(" + wrong + ") }"), status=1).stderr)

    def test_limits_that_a_server_chooses(self):
        """idleLimit, stopLimit, headerLimit, messageLimit and connectionLimit, at the limit and one above it."""
        code = '''use http
use web
fn handle(req: Request) -> Response uses net, clock {
    if req.path == "/slow" { sleepMillis(3000) }
    if req.path == "/ws" && openSocket(req, "") { return Response { body: "" } }
    return Response { body: intText(requestHeader("x-long").len) + " " + intText(req.body.len) }
}
fn message(m: Message) uses net { sendSocket(m.socket, if m.data.len < 9 { bytes(parseInt(m.data.asText()).getOr(0), 113) } else { intText(m.data.len).asBytes() }) }
fn main() uses net, clock, console {
    idleLimit(2) stopLimit(6) headerLimit(100000) messageLimit(3000000) connectionLimit(40)
    print(listen(0)?)
    serveHttp(handle, 2, 30, message)
}'''
        def frame(data):
            return b"\x82\xff" + struct.pack(">Q", len(data)) + b"\0\0\0\0" + data
        def ask(link, size, body=b""):
            head = b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\nX-Long: " % len(body)
            link.sendall(head + b"x" * (size - len(head) - 4) + b"\r\n\r\n" + body)
            return size - len(head) - 4
        with self.serving(code) as (port, proc):
            def connected():
                link = socket.create_connection(("127.0.0.1", port), timeout=20)
                self.addCleanup(link.close)
                return link
            link = connected()
            for body in b"", b"b" * 50000:
                n = ask(link, 100000, body)
                self.assertTrue(link.recv(1000).endswith(b"\r\n\r\n%d %d" % (n, len(body))))
            began = time.monotonic()
            self.assertEqual(link.recv(10), b"")
            self.assertTrue(1.4 < time.monotonic() - began < 4, time.monotonic() - began)
            # The same in pieces, and one byte more.
            for size, answer in (100000, b" 200 OK"), (100001, b" 431 "):
                link = connected()
                head = b"GET / HTTP/1.1\r\nHost: a\r\nX-Long: "
                text = head + b"y" * (size - len(head) - 4) + b"\r\n\r\n"
                for at in range(0, size, 30000):
                    link.sendall(text[at:at + 30000])
                    time.sleep(.05)
                self.assertIn(answer, link.recv(1000))
            # A message may have three million bytes, in one frame or in parts.
            for parts, answer in ([3000000], b"3000000"), ([1500000, 1500000], b"3000000"), ([3000001], None), ([3000000, 1], None):
                link = connected()
                link.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MTIzNDU2Nzg5MDEyMzQ1Ng==\r\n\r\n")
                self.assertIn(b" 101 ", link.recv(1000))
                try:
                    for i, n in enumerate(parts):
                        data = frame(b"m" * n) if n > 65535 else b"\x82" + bytes([128 + n]) + b"\0\0\0\0" + b"m" * n
                        link.sendall(bytes([(2 if i == 0 else 0) + (128 if i == len(parts) - 1 else 0)]) + data[1:])
                    got = link.recv(100)
                except ConnectionError: got = b"\x88\x02" + struct.pack(">H", 1009)
                if answer: self.assertEqual(got[2:], answer)
                else: self.assertEqual(got[:4], b"\x88\x02" + struct.pack(">H", 1009))
            # The other way they may be as large as all that waits together.
            for size in 40000000, 67108865:
                link = connected()
                link.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MTIzNDU2Nzg5MDEyMzQ1Ng==\r\n\r\n")
                self.assertIn(b" 101 ", link.recv(1000))
                link.sendall(b"\x82\x88\0\0\0\0%d" % size)
                got = bytearray()
                while len(got) < size + 10 and (more := link.recv(1 << 20)): got += more
                self.assertTrue(got == b"\x82\x7f" + struct.pack(">Q", size) + b"q" * size if size < 50000000 else got[2:4] == struct.pack(">H", 1011), got[:20])
            # The connection that has been idle for the longest time goes when there are more than forty.
            # On a busy machine the first ones can reach idleLimit before they are counted. That says nothing.
            for _ in range(5):
                time.sleep(2.5)
                began = time.monotonic()
                many = [connected() for _ in range(60)]
                while (left := self.known(port, *many)) > 48 and time.monotonic() - began < 1.8: time.sleep(.05)
                took = time.monotonic() - began
                for one in many: one.close()
                if took < 1.8: break
            self.assertTrue(38 <= left <= 48, (left, took))
            link = connected()
            link.sendall(b"GET /slow HTTP/1.1\r\nHost: a\r\n\r\n")
            time.sleep(.5)
            proc.terminate()
            self.assertIn(b"200 OK", link.recv(1000))
        # After stopLimit nobody waits any longer.
        with self.serving(code.replace("stopLimit(6)", "stopLimit(1)")) as (port, proc):
            with socket.create_connection(("127.0.0.1", port), timeout=20) as link:
                link.sendall(b"GET /slow HTTP/1.1\r\nHost: a\r\n\r\n")
                time.sleep(.5)
                began = time.monotonic()
                proc.terminate()
                self.assertEqual(proc.wait(timeout=10), 0)
                self.assertTrue(.8 < time.monotonic() - began < 2.4, time.monotonic() - began)
        for call, message in {"idleLimit(0)": "idleLimit expects 1 to 86400 seconds, found 0", "stopLimit(86401)": "stopLimit expects 1 to 86400 seconds, found 86401",
                              "headerLimit(1023)": "headerLimit expects 1024 to 1048576 bytes, found 1023", "messageLimit(124)": "messageLimit expects 125 to 1073741824 bytes, found 124",
                              "connectionLimit(900001)": "connectionLimit expects 16 to 900000 connections, found 900001", "bufferLimit(5)": "bufferLimit expects 1048576 to 1099511627776 bytes, found 5"}.items():
            self.assertIn(message, self.cli("run", self.source("fn main() uses net { " + call + " }"), status=1).stderr.decode())
        app = self.build(code.replace("connectionLimit(40)", "connectionLimit(200000)"))
        few = subprocess.run([app], cwd=self.dir, capture_output=True, text=True, timeout=20, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (3000, 3000)))
        self.assertIn("connectionLimit(200000) needs 228617 descriptors, and the system allows this program 3000, see ulimit -n", few.stderr)

    def test_times_that_a_server_chooses(self):
        """slowLimit, uploadLimit, pingLimit and keepLimit, shorter and longer than without them."""
        code = '''use http
use web
use client
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/ws" { if openSocket(req, "a") { return Response { status: 200, contentType: "", body: "" } } }
    if req.path == "/ask" { return match fetch(FetchRequest { url: "http://127.0.0.1:" + req.body.asText() }) { Ok(r) { Response { body: r.body } } Err(why) { Response { status: 502, body: why } } } }
    return Response { body: intText(req.body.len) }
}
fn message(m: Message) uses net { sendSocket(m.socket, m.data) }
fn main() uses net, clock, console, connect, files, random {
    LIMITS
    print(listen(0)?)
    serveHttp(handle, 2, 30, message)
}'''
        socket_request = b"GET /ws HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MTIzNDU2Nzg5MDEyMzQ1Ng==\r\n\r\n"
        def lasts(link):
            """How long until the other side has ended the connection, 15 when it has not."""
            began = time.monotonic()
            link.settimeout(15)
            try:
                while link.recv(65536): pass
            except TimeoutError: return 15
            except ConnectionError: pass
            return time.monotonic() - began
        def talk(client):
            with client.makefile("rb") as stream:
                while stream.readline():
                    while stream.readline() not in (b"\r\n", b""): pass
                    client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            ended.append(time.monotonic())
        def times(port):
            """The times of a silent client, of half a header, of a slow body and of a quiet WebSocket."""
            links = [socket.create_connection(("127.0.0.1", port), timeout=20) for _ in range(4)]
            links[1].sendall(b"GET / HTTP/1.1\r\nHo")
            links[2].sendall(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 10\r\n\r\nabc")
            links[3].sendall(socket_request)
            self.assertIn(b" 101 ", links[3].recv(1000))
            with concurrent.futures.ThreadPoolExecutor(4) as pool: took = list(pool.map(lasts, links))
            for link in links: link.close()
            return took
        with self.listening(talk) as other:
            def asks(port):
                """How long a connection to the other server stays."""
                ended.clear()
                with socket.create_connection(("127.0.0.1", port), timeout=20) as link:
                    place = str(other).encode()
                    link.sendall(b"POST /ask HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n%s" % (len(place), place))
                    self.assertTrue(link.recv(1000).endswith(b"\r\n\r\nok"))
                    began = time.monotonic()
                    while not ended and time.monotonic() - began < 6: time.sleep(.05)
                    return time.monotonic() - began
            ended = []
            with self.serving(code.replace("LIMITS", "slowLimit(2) uploadLimit(4) pingLimit(3) keepLimit(2)")) as (port, proc), concurrent.futures.ThreadPoolExecutor(1) as one:
                kept = one.submit(asks, port)
                silent, half, body, quiet = times(port)
                for took, least in (silent, 1.4), (half, 1.4), (body, 3.4), (quiet, 4.4), (kept.result(), 1.4):
                    self.assertTrue(least <= took <= least + 4, (silent, half, body, quiet, kept.result()))
            with self.serving(code.replace("LIMITS", "slowLimit(30) uploadLimit(120) pingLimit(60) keepLimit(120)")) as (port, proc), concurrent.futures.ThreadPoolExecutor(1) as one:
                kept = one.submit(asks, port)
                self.assertEqual(times(port), [15] * 4)
                self.assertGreaterEqual(kept.result(), 6)
        for call, most in ("slowLimit", 86400), ("uploadLimit", 86400), ("pingLimit", 3600), ("keepLimit", 86400):
            for value in 0, most + 1:
                self.assertIn(f"{call} expects 1 to {most} seconds, found {value}", self.cli("run", self.source(f"fn main() uses net {{ {call}({value}) }}"), status=1).stderr.decode())

    def test_number_functions(self):
        """Compare rounding, decimals and the module math with Python."""
        src = self.source(r'''use math
fn number(word: Text) -> Float { return floatFromBits(parseInt(word).getOr(0)) }
fn one(kind: Text, x: Float) -> Float {
    match kind {
        "floor" { return x.floor() }
        "ceil" { return x.ceil() }
        "round" { return x.round() }
        "abs" { return x.abs() }
        "sqrt" { return x.sqrt() }
        "exp" { return exp(x) }
        "ln" { return ln(x) }
        "log2" { return log2(x) }
        "log10" { return log10(x) }
        "sin" { return sin(x) }
        "cos" { return cos(x) }
        "tan" { return tan(x) }
        "atan" { return atan(x) }
        "asin" { return asin(x) }
        "acos" { return acos(x) }
        else {
            assert(false)
            return 0.0
        }
    }
}
fn two(kind: Text, x: Float, y: Float) -> Float {
    match kind {
        "min" { return min(x, y) }
        "max" { return x.max(y) }
        "pow" { return pow(x, y) }
        "atan2" { return atan2(x, y) }
        else {
            assert(false)
            return 0.0
        }
    }
}
fn main() uses input, console {
    var open = true
    while open {
        match readLine() {
            Ok(found) {
                match found {
                    Some(line) {
                        let w = line.split(" ")
                        if w[0] == "fixed" { print(number(w[1]).fixed(parseInt(w[2])?)) } else if w.len == 2 { print(floatBits(one(w[0], number(w[1])))) } else { print(floatBits(two(w[0], number(w[1]), number(w[2])))) }
                    }
                    None { open = false }
                }
            }
            Err(reason) { open = false }
        }
    }
}''')
        bits = lambda x: struct.unpack("<q", struct.pack("<d", x))[0]
        real = lambda n: struct.unpack("<d", struct.pack("<q", int(n)))[0]
        rng, asked, checks = random.Random(3106), [], []
        special = [0.0, -0.0, 0.5, -0.5, 1.5, 2.5, -2.5, 1.005, 0.49999999999999994, 4503599627370495.5, 2.0**52, -2.0**53, 1e300, 5e-324, math.inf, -math.inf, math.nan]
        wide = lambda: rng.choice([rng.choice(special), rng.uniform(-3, 3), rng.uniform(-1e6, 1e6), rng.randrange(-4000, 4000) / 8, rng.choice([-1, 1]) * 10 ** rng.uniform(-300, 300)])
        def ask(kind, values, want, slack=0):
            asked.append(" ".join([kind] + [str(bits(v)) for v in values]))
            checks.append((want, slack))
        whole = lambda x, f: x if not math.isfinite(x) or abs(x) >= 2.0**52 else math.copysign(f(x), x)
        for _ in range(1500):
            x, y = wide(), wide()
            ask("floor", [x], whole(x, math.floor))
            ask("ceil", [x], whole(x, math.ceil))
            ask("round", [x], whole(x, lambda v: math.floor(abs(fractions.Fraction(v)) + fractions.Fraction(1, 2))))
            ask("abs", [x], abs(x))
            ask("sqrt", [x], math.nan if x < 0 else math.sqrt(x))
            nan = x != x or y != y
            ask("min", [x, y], math.nan if nan else min((x, math.copysign(1, x)), (y, math.copysign(1, y)))[0])
            ask("max", [x, y], math.nan if nan else max((x, math.copysign(1, x)), (y, math.copysign(1, y)))[0])
            if math.isfinite(x):
                digits = rng.choice([0, 1, 2, 2, 2, 3, 6, 9, 10, 20, 100])
                asked.append(f"fixed {bits(x)} {digits}")
                with decimal.localcontext(prec=800): value = decimal.Decimal(x).quantize(decimal.Decimal(1).scaleb(-digits), decimal.ROUND_HALF_UP)
                checks.append((f"{value:f}" if x or value else f"{abs(value):f}", None))
            small = rng.choice([rng.uniform(-1, 1), rng.uniform(-10, 10), rng.uniform(-1e6, 1e6)])
            above = rng.choice([rng.uniform(0.001, 3), 10 ** rng.uniform(-300, 300)])
            unit = rng.choice([rng.uniform(-1, 1), 1 - 10 ** rng.uniform(-15, -1)])
            for kind, value, slack in [("exp", rng.uniform(-700, 700), 1), ("ln", above, 1), ("log2", above, 1), ("log10", above, 2), ("sin", small, 1), ("cos", small, 1),
                                       ("tan", small, 3), ("atan", small, 1), ("asin", unit, 3), ("acos", unit, 3)]:
                ask(kind, [value], {"ln": math.log}.get(kind) and math.log(value) if kind == "ln" else getattr(math, kind)(value), slack)
            base, power = rng.uniform(0, 10), rng.choice([rng.uniform(-250, 250), float(rng.randrange(-40, 40))])
            ask("pow", [base, power], math.pow(base, power), 1)
            near = 1 + rng.choice([-1, 1]) * 10 ** rng.uniform(-12, -6)
            power = rng.choice([-1, 1]) * rng.uniform(0, 700) / abs(near - 1)
            ask("pow", [near, power], math.pow(near, power), 1)
            ask("atan2", [small, wide()], None, 1)
            asked[-1] = f"atan2 {bits(small)} {bits(above)}"
            checks[-1] = (math.atan2(small, above), 1)
        out = self.cli("run", src, data="\n".join(asked).encode() + b"\n").stdout.decode().split("\n")[:-1]
        self.assertEqual(len(out), len(checks))
        for question, got, (want, slack) in zip(asked, out, checks):
            if slack is None: self.assertEqual(got, want, question)
            elif want != want: self.assertTrue(math.isnan(real(got)), question)
            elif slack == 0 or want == 0 or math.isinf(want): self.assertEqual(int(got), bits(want), (question, real(got), want))
            else: self.assertLessEqual(abs(real(got) - want), slack * math.ulp(want), (question, real(got), want))
        src = self.source("""use math
fn max(a: Text, b: Text) -> Text { return a + b }
fn main() uses random, console {
    var seen = filledList(6, 0)
    for i in 0..600 { seen[randomInt(1, 6) - 1] += 1 }
    for n in seen { assert(n > 40) }
    assert(randomInt(5, 5) == 5 && randomInt(-3, -3) == -3)
    print(max("own ", "name") + " " + intText(min(3, -4)) + " " + intText((2.99).toInt()) + " " + intText((-7).abs()))
}""")
        self.assertEqual(self.cli("run", src).stdout, b"own name -4 2 7\n")
        for code, message in [("abs(-9223372036854775807 - 1)", b"integer overflow"), ("(9.3e18).toInt()", b"the Float 9.3e18 does not fit an Int of 64 bits"), ("(0.0 / 0.0).toInt()", b"the Float NaN does not fit an Int of 64 bits")]:
            self.assertIn(message, self.cli("run", self.source("fn main() { print(" + code + ") }"), status=1).stderr)

    def test_own_names_next_to_modules(self):
        """A program may name its functions like those of any standard module."""
        builtin = set("trim lower upper lines split replace repeat padStart padEnd contains startsWith endsWith sorted sortedBy reversed dropLast remove join min max abs sqrt floor ceil round toInt fixed floatBits floatFromBits get put has keys values getOr digest keyedDigest stretchedKey sealBytes openBytes curveKey curveShared curveVerify rsaPower pemBlocks cipherSuites secureConnection alertConnection".split())
        modules = sorted(path.stem for path in (ROOT / "std").glob("*.duo"))
        names = builtin | {name for m in modules for name in re.findall(r"^(?:private )?fn (\w+)", (ROOT / f"std/{m}.duo").read_text(), re.M)}
        self.own_names(modules, names)
        # Two modules offer the same names. Only a plain name needs an answer to which one.
        two = "use jobs\nuse pgjobs\nuse postgres\nconst DB = Postgres { host: \"\", user: \"\", database: \"\" }\n"
        effects = "uses args, database, connect, files, clock, random, console"
        src = self.source(two + f"""fn main() {effects} {{
    let here = jobs.JobQueue {{ store: arg(0), name: "a" }}
    let there = pgjobs.JobQueue {{ db: DB, name: "a" }}
    print(jobs.addJob(here, Job {{ payload: "1" }}).getOr("").len)
    print(match pgjobs.addJob(there, Job {{ payload: "1" }}) {{ Ok(_) {{ "added" }} Err(reason) {{ reason }} }})
}}""")
        self.assertEqual(self.cli("run", src, "--", self.dir / "two.db").stdout, b"36\nexpected the name or the address of a host, found an empty text\n")
        for code, name in ((f"fn main() {effects} {{ let _ = addJob(jobs.JobQueue {{ store: \"a\", name: \"a\" }}, Job {{ payload: \"1\" }}) }}", "addJob"),
                           ("fn f(q: JobQueue) { }\nfn main() { }", "JobQueue")):
            self.assertIn(f"E211  {name} stands in several modules (jobs, pgjobs), write jobs.{name} or pgjobs.{name}\n".encode(), self.cli("check", self.source(two + code), status=1).stderr)
        # Twice in a file, or one of the few fixed names, stays an error.
        for text in ("fn a() {}\nfn a() {}\nfn main() {}", "fn print() {}\nfn main() {}", "use math\nfn exp() {}\nfn exp() {}\nfn main() {}"):
            self.assertIn(b"E211", self.cli("check", self.source(text), status=1).stderr)

    def test_names_of_operations(self):
        """A function may have the name of an operation. The first value of a call decides between the two."""
        fixed = "print assert len bytes withItem Ok Err Some None emptyList emptyMap serveHttp runEvery parallelMap".split()
        for name in fixed:
            message = f"app.duo:1:4  E211  {name} is a name of the language, choose another one\n"
            self.assertTrue(self.cli("check", self.source(f"fn {name}(n: Int) {{ }}\nfn main() {{ }}"), status=1).stderr.decode().endswith(message), name)
        listed = (ROOT / "docs/ai-guide.md").read_text(encoding="utf8").split("Only these names are fixed: ")[1].split(".")[0]
        self.assertEqual(sorted(re.findall("`([^`]+)`", listed)), sorted(fixed))
        operations = [line for line in self.cli("guide", "reference").stdout.decode().splitlines() if line not in fixed and not line.startswith("use ")]
        # The module https uses this one, so the reference does not name it.
        operations.append("answerHandshakes")
        src = self.source("".join(f"fn {n}(only: Bool) -> Int {{ if only {{ return 1 }} return 0 }}\n" for n in sorted(set(operations)))
                          + "fn main() { print(" + " + ".join(f"{n}(true) + true.{n}()" for n in sorted(set(operations))) + ") }")
        self.assertGreater(len(set(operations)), 170)
        self.assertEqual(self.cli("run", src).stdout, b"%d\n" % (2 * len(set(operations))))
        src = self.source("""record Stack { items: List<Int> }
enum take { more(n: Int) less }
fn push(s: Stack, x: Int) -> Stack { return Stack { items: s.items.push(x) } }
fn slice(s: Stack) -> Int { return s.items[s.items.len - 1] }
fn join(x: Int) -> Int { return x + 1 }
fn accept(x: Int) -> Bool { return x > 0 }
fn listen(who: Text) -> Text { return who + "!" }
fn remove(id: Text) -> Text { return "-" + id }
fn getOr(x: Int) -> Int { return x }
fn trim(x: Int) -> Int { return x / 10 }
fn main() {
    var s = Stack { items: [1] }
    s = s.push(5)
    s = push(s, 6)
    s.items.push(7)
    var list = [1, 2, 3]
    list.push(4)
    list.remove(0)
    var m = emptyMap<Text, List<Int>>()
    m.getOr("a", []).push(5)
    m["a"].push(6)
    m.remove("b")
    m["a"] = m.getOr("a", []).push(7)
    print(["a", "b"].join(",") + intText(join(4)) + intText(5.join()))
    print(s.slice() + list.len * 10 + m["a"].len * 100)
    print(bytes(9).slice(3, 5).len)
    print(accept(3))
    print(listen("me") + "x".remove() + intText(parseInt("7").getOr(0)))
    print(trim("  a ") + " b ".trim() + intText(trim(75)) + intText(38.trim()))
    match take.more(n: 5) { more(n) { print(n) } less { print(0) } }
}""")
        self.assertEqual(self.cli("run", src).stdout, b"a,b56\n337\n2\ntrue\nme!-x7\nab73\n5\n")
        self.cli("fmt", src)
        self.assertEqual(self.cli("run", src).stdout, b"a,b56\n337\n2\ntrue\nme!-x7\nab73\n5\n")
        # The message shows the function when neither can take the value, and a lost copy stays an error.
        self.assertIn(b"E206  wrong arguments to trim: got (Bool), it is declared as fn trim(x: Int)", self.cli("check", self.source("fn trim(x: Int) { }\nfn main() { trim(true) }"), status=1).stderr)
        lost = "record Stack { items: List<Int> }\nfn push(s: Stack, x: Int) { }\nfn some() -> List<Int> { return [1] }\nfn main() {\n    some().push(5)\n}"
        self.assertIn(b"app.duo:5:5  E213  push returns a changed copy and nothing uses it", self.cli("check", self.source(lost), status=1).stderr)

    def test_operations_and_other_files(self):
        """In a file that does not load the module, an operation goes before a function of its name."""
        self.source("fn tidy(t: Text) -> Text { return t.trim() + trim(\" z \") + trim(5) }\nfn size(n: Int) -> Int { return min(n, 3) + largest(1, 2) }\n", "words.duo")
        self.source("fn largest(a: Int, b: Int) -> Int { return max(a, b) + 100 }\nfn min(a: Int, b: Int) -> Int { return 1000 }\nfn has(a: Int, b: Int) -> Bool { return a > b }\nfn keys() -> Int { return 7 }\n", "numbers.duo")
        self.source("fn check() -> Bool { return has(5, 4) && keys() == 7 && 9.has(8) }\n", "third.duo")
        src = self.source("""use words
use numbers
use third
fn trim(t: Text) -> Text { return "<" + t + ">" }
fn main() {
    print(trim(" a ") + " b ".trim())
    print(tidy(" c "))
    print(size(9))
    print(min(1, 2))
    print(third.check())
}""")
        self.assertIn(b"words.duo:1:60  E206  wrong arguments to trim: got (Int), it is declared as fn trim(t: Text) -> Text", self.cli("check", src, status=1).stderr)
        self.source("fn tidy(t: Text) -> Text { return t.trim() + trim(\" z \") }\nfn size(n: Int) -> Int { return min(n, 3) + largest(1, 2) }\n", "words.duo")
        self.assertEqual(self.cli("run", src).stdout, b"< a >< b >\ncz\n105\n1000\ntrue\n")
        # No public function of a module of the compiler has the name of an operation.
        taken = {line for line in self.cli("guide", "reference").stdout.decode().splitlines() if not line.startswith("use ")}
        for path in (ROOT / "std").glob("*.duo"):
            self.assertEqual(taken & set(re.findall(r"^fn (\w+)", path.read_text(encoding="utf8"), re.M)), set(), path.name)

    def test_text_over_several_lines(self):
        quotes = '"""'
        src = self.source(f'''const PAGE = {quotes}
    <html>
      <p class="x">a \\"quoted\\" b</p>

    </html>
    {quotes}
const JSON = {quotes}{{"a": [1, "b"]}}{quotes}
record P {{ a: Int as {quotes}the a{quotes} }}
fn main() {{
    print(PAGE)
    print(JSON)
    print({quotes}
        one
          two\\ttab // no comment }} {{
        {quotes})
    let empty = {quotes}
        {quotes}
    let blank = {quotes}
        a
{" " * 5}

        {quotes}
    print(intText(empty.len) + " " + toJson(blank))
    print(toJson(P {{ a: 5 }}))
    match "a\\nb" {{ {quotes}
        a
        b
        {quotes} {{ print("same") }} else {{ print("other") }} }}
    print({quotes}say "hi" to \\u00e9{quotes} + {quotes}!{quotes})
    print({quotes}
\t\ttabs
\t\t\tmore
\t\t{quotes}.lines().len)
}}
'''.replace("\\", "\\").replace("\\t\\t", "\t\t").replace("\\t", "\\t"))
        text = src.read_text(encoding="utf8")
        expected = '''<html>
  <p class="x">a "quoted" b</p>

</html>
{"a": [1, "b"]}
one
  two\ttab // no comment } {
0 "a\\n\\n"
{"the a":5}
same
say "hi" to é!
2
'''.encode()
        self.assertEqual(self.cli("run", src).stdout, expected)
        # The formatter keeps the inside, whatever stands around it, and line breaks of Windows are the same.
        self.cli("fmt", src)
        self.cli("fmt", src, "--check")
        self.assertEqual(self.cli("run", src).stdout, expected)
        for piece in re.findall('""".*?"""', text, re.S): self.assertIn(piece, src.read_text(encoding="utf8"))
        src.write_bytes(text.replace("\n", "\r\n").encode())
        self.assertEqual(self.cli("run", src).stdout, expected)
        for inside, row, column, message in (
            (f"let x = {quotes}\n        a", 2, 13, "the three quotes at the end of this text are missing"),
            (f"let x = {quotes}\n        a\n      b\n        {quotes}", 4, 7, "this line starts in front of the last three quotes of its text"),
            (f"let x = {quotes}a\n        b\n        {quotes}", 2, 13, "a text of several lines starts in the line behind the three quotes"),
            (f"let x = {quotes}\n        a\n        b{quotes}", 4, 10, "the last three quotes of a text of several lines need a line of their own"),
            (f"let x = {quotes}\n        a\\q\n        {quotes}", 3, 10, "a text has no escape \\q, use \\n, \\t, \\\", \\\\ or \\u0041"),
            (f'let x = "a\n        b"', 2, 13, "this text has no end in its line, close it with a double quote, write \\n for a line break or three quotes around several lines"),
        ):
            with self.subTest(inside):
                got = self.cli("check", self.source(f"fn main() {{\n    {inside}\n    print(x)\n}}\n"), status=1).stderr.decode()
                self.assertIn(f"app.duo:{row}:{column}  E101  {message}", got)
        # Lines are counted on behind the text, also for a failure at run time.
        src = self.source(f"fn main() {{\n    let x = {quotes}\n        a\n        {quotes} + yy\n    print(zz)\n}}\n")
        self.assertEqual([line.split("  ")[0].rsplit("/", 1)[1] for line in self.cli("check", src, "--all", status=1).stderr.decode().splitlines()], ["app.duo:4:15", "app.duo:5:11"])
        src = self.source(f"fn main() {{\n    let x = [{quotes}\n        a\n        {quotes}, {quotes}\n        b\n        {quotes}]\n    print(x[2])\n}}\n")
        self.assertIn(b"app.duo:7: list index 2 outside range, the list has 2 items\n", self.cli("run", src, status=1).stderr)

    # A function with one part for each kind of statement. Every part has a damaged form with the place and the code
    # of its error. Later parts use none of the damaged variables.
    PARTS = [
        ("    let _limit = 5", "    let _limit = parse(5)", 18, "E205"),
        ("    for o in orders {", "    for o in ordrs {", 14, "E205"),
        ("        sum += 1", "        sum += \"x\"", 16, "E206"),
        ("        if sum > 4 {", "        if sum > true {", 18, "E206"),
        ("            sum -= 2", "            smu -= 2", 13, "E205"),
        ("        } else if sum > 100 {", "        } else if sum.foo > 100 {", 23, "E210"),
        ("            sum -= 3", "            sum -= flag", 20, "E206"),
        ("        } else {", None, 0, ""),
        ("            sum -= 4", "            sum = [1, true].len", 23, "E206"),
        ("        }", None, 0, ""),
        ("    }", None, 0, ""),
        ("    while sum > 1000 {", "    while sum {", 11, "E206"),
        ("        if sum == 7 { break }", "        if sum == 7 { brek }", 23, "E205"),
        ("        sum -= 5", "        sum -= intText(5)", 16, "E206"),
        ("    }", None, 0, ""),
        ("    match state {", "    match statee {", 11, "E205"),
        ("        Open { sum += 6 }", "        Open { sum += 6.5 }", 23, "E206"),
        ("        Paid(at) { sum += 7 }", "        Paid(at) { sum.push(7) }", 24, "E206"),
        ("    }", None, 0, ""),
        ("    match parseInt(\"5\") {", "    match parseInt(5) {", 11, "E205"),
        ("        Ok(n) { sum += 8 }", "        Ok(n) { sum += 8 + true }", 28, "E206"),
        ("        Err(e) { sum += 9 }", "        Err(e) { sum += nothing() }", 25, "E205"),
        ("    }", None, 0, ""),
        ("    let text: Text = intText(sum)", "    let text: Text = sum", 22, "E206"),
        ("    sum += text.len", "    sum += text", 12, "E206"),
        ("    print(text)", "    print([text])", 5, "E206"),
        ("    return sum", "    return text", 5, "E206"),
    ]

    def test_every_error_of_a_function(self):
        """check --all goes on behind an error in the same function, also into the blocks of a wrong statement."""
        head = "enum State { Open Paid(at: Int) }\nfn work(orders: List<Int>, state: State, flag: Bool) -> Int {\n    var sum = 0\n"
        rest = "}\nfn main() { print(work([], State.Open, true) + 1) }\n"
        damaged = [i for i, part in enumerate(self.PARTS) if part[1]]
        self.assertGreater(int(self.cli("run", self.source(head + "\n".join(p[0] for p in self.PARTS) + "\n" + rest)).stdout.split()[-1]), 0)
        rng = random.Random(20)
        for chosen in [damaged] + [[i] for i in damaged] + [sorted(rng.sample(damaged, rng.randint(2, 9))) for _ in range(40)]:
            with self.subTest(chosen):
                src = self.source(head + "\n".join(p[1] if i in chosen else p[0] for i, p in enumerate(self.PARTS)) + "\n" + rest)
                errors = [json.loads(line)["error"] for line in self.cli("check", src, "--all", "--json", status=1).stdout.splitlines()]
                self.assertEqual([(e["line"], e["column"], e["code"]) for e in errors], [(i + 4, self.PARTS[i][2], self.PARTS[i][3]) for i in chosen])
        # What follows from an error is no error of its own.
        src = self.source("""record Order { id: Int }
fn main() {
    let order = load(5)
    let id = order.id + 1
    print(id * 2)
    if id > 3 { print(id.foo) print(order.id) }
    for x in order.items { print(x) print(x.foo + "a") }
    let other = Order { id: id }
    print(other.id)
    match order { Ok(v) { print(v) } Err(e) { print(e) } }
}""")
        self.assertEqual(len(self.cli("check", src, "--all", status=1).stderr.splitlines()), 1)
        editor = self.editor(app=head + "\n".join(p[1] or p[0] for p in self.PARTS) + "\n" + rest)
        self.assertEqual([x[:3] for x in editor.findings("app.duo")], [(i + 4, self.PARTS[i][2], self.PARTS[i][3]) for i in damaged])

    def test_folder_of_a_test(self):
        """testFolder() gives an empty folder that disappears with its test, whatever happens in it."""
        base = self.dir / "place"
        base.mkdir()
        keep = self.dir / "keep"
        (keep / "inner").mkdir(parents=True)
        (keep / "file").write_text("stays")
        code = """use process
const KEEP = "/KEEP"
fn note(path: Text) uses files { match createFile(path, "x".asBytes()) { Ok(_) { } Err(e) { assert(false, e) } } }
test "one" uses files, console, database, process, clock, input {
    let a = testFolder()
    let b = testFolder()
    print(a)
    assert(a != b && listDir(a) == Ok([]))
    note(a + "/x")
    note(a + "/.hidden")
    assert(createDir(a + "/deep")?)
    assert(createDir(a + "/deep/er")?)
    note(a + "/deep/er/y")
    for i in 0..1500 { note(b + "/" + intText(i)) }
    let linked = runCommand(Command { program: "ln", arguments: ["-s", KEEP, a + "/link"] })
    assert(linked.isOk() && readFile(a + "/link/file")?.asText() == "stays")
    assert(dbPut(b + "/s.db", "k", "v").isOk())
}
test "two" uses files, console { print(testFolder()) assert(false, "no luck") }
test "three" uses files, console { print(testFolder()) let list = [1] print(list[list.len]) }
test "four" uses files, console, process, clock, input {
    print(testFolder())
    let _ = runCommand(Command { program: "sh", arguments: ["-c", "kill -9 $PPID"] })
}
fn main() uses files, console { print(testFolder()) }"""
        src = self.source(code.replace("/KEEP", str(keep)))
        done = self.cli("test", src, status=1, env={**os.environ, "TMPDIR": str(base)})
        folders = [line for line in done.stdout.decode().splitlines() if line.startswith(str(base))]
        self.assertEqual(len(set(folders)), 4)
        for folder in folders: self.assertRegex(folder, r"/duoryn-test-\d+-1/1$")
        self.assertIn(b"1 passed, 3 failed", done.stdout)
        self.assertEqual(list(base.iterdir()), [])
        self.assertEqual((keep / "file").read_text(), "stays")
        self.assertTrue((keep / "inner").is_dir())
        self.assertIn(b"testFolder() works only in a test", self.cli("run", src, status=1).stderr)
        # Nobody else can look into it, and a folder that is there already is not taken.
        src = self.source('test "a" uses files, console { print(testFolder()) sleepMillis(300) }'.replace("uses files, console", "uses files, console, clock"))
        with subprocess.Popen([DUO, "test", src], stdout=subprocess.PIPE, env={**os.environ, "TMPDIR": str(base)}) as proc:
            path = Path(proc.stdout.readline().decode().strip())
            self.assertEqual([path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777], [0o700, 0o700])
            proc.communicate(timeout=20)
        self.assertFalse(path.parent.exists())
        gone = self.cli("test", src, status=1, env={**os.environ, "TMPDIR": str(self.dir / "nowhere")})
        self.assertIn(b"cannot create a folder for the test", gone.stderr)

    def test_own_clock_and_more_for_a_test(self):
        """A test has its own clock, random numbers, arguments and environment, and the next one has the real ones again."""
        code = """use math
use process
use time
fn slow() -> Int uses clock { let start = monotonicNanos() for i in 0..10 { sleepMillis(86400000) } return monotonicNanos() - start }
test "clock" uses clock {
    let before = monotonicNanos()
    testClock(951782400000)
    assert(isoTime(unixMillis()) == "2000-02-29T00:00:00.000Z")
    assert(slow() == 864000000000000)
    assert(isoTime(unixMillis()) == "2000-03-10T00:00:00.000Z")
    assert(monotonicNanos() - before >= 864000000000000)
    let last = monotonicNanos()
    testClock(0)
    assert(unixMillis() == 0 && monotonicNanos() == last)
    sleepMillis(1)
    assert(unixMillis() == 1 && monotonicNanos() == last + 1000000)
}
test "real clock" uses clock { assert(unixMillis() > 1700000000000) let a = monotonicNanos() sleepMillis(20) assert(monotonicNanos() - a >= 20000000) }
test "random" uses random {
    testRandom(7)
    let a = randomBytes(40)?
    let b = randomBytes(40)?
    let c = randomInt(1, 1000000)
    testRandom(7)
    assert(a != b && randomBytes(40)? == a && randomBytes(40)? == b && randomInt(1, 1000000) == c)
    testRandom(8)
    assert(randomBytes(40)? != a)
    assert(randomBytes(0)?.len == 0 && randomBytes(-1).isErr())
    var seen = emptyMap<Int, Bool>()
    let many = randomBytes(5000)?
    for i in 0..many.len { seen[many[i]] = true }
    assert(seen.len == 256)
}
test "real random" uses random { assert(randomBytes(40)? != randomBytes(40)?) }
test "arguments" uses args, env, process, clock, input {
    let home = environment("HOME")?
    testArgs(["one", "", "drei \u00e4"])
    assert(argCount() == 3 && arg(0) == "one" && arg(1) == "" && arg(2) == "drei \u00e4" && tryArg(3).isErr())
    assert(environment("HOME")? == home)
    testEnvironment(["PORT=80", "EMPTY=", "SUM=a=b", "PATH=/usr/bin:/bin"])
    assert(environment("PORT")? == "80" && environment("EMPTY")? == "" && environment("SUM")? == "a=b" && environment("HOME").isErr())
    assert(arg(2) == "drei \u00e4")
    assert(runCommand(Command { program: "sh", arguments: ["-c", "echo $PORT$HOME"] })?.output.asText() == "80\\n")
    testArgs([])
    assert(argCount() == 0 && environment("PORT")? == "80")
    testEnvironment([])
    assert(environment("PORT").isErr())
}
test "real environment" uses env { assert(environment("HOME").isOk() && environment("PORT").isErr()) }
fn main() {}"""
        env = {name: value for name, value in os.environ.items() if name != "PORT"}
        done = self.cli("test", self.source(code), env={**env, "HOME": "/home/me"})
        self.assertIn(b"6 passed, 0 failed", done.stdout, done.stdout + done.stderr)
        for call, uses, message in [("testClock(-1)", "clock", b"expected milliseconds since 1970"), ('testArgs(["a\\u0000"])', "args", b"zero byte"),
                                    ('testEnvironment(["A"])', "env", b"expected NAME=value"), ('testEnvironment(["=A"])', "env", b"expected NAME=value")]:
            self.assertIn(message, self.cli("test", self.source(f'test "a" uses {uses} {{ {call} }}\nfn main() {{}}'), status=1).stderr, call)
        for call, uses in [("testClock(1)", "clock"), ("testRandom(1)", "random"), ('testArgs(["a"])', "args"), ('testEnvironment(["A=b"])', "env")]:
            self.assertIn(call.split("(")[0].encode() + b"() works only in a test", self.cli("run", self.source(f"fn main() uses {uses} {{ {call} }}"), status=1).stderr)
            self.assertIn(b"E30", self.cli("check", self.source(f"fn main() {{ {call} }}"), status=1).stderr)

    def test_server_inside_a_test(self):
        """testServer answers beside a test, shares its clock, and is gone with all its processes afterwards."""
        note = self.dir / "note"
        src = self.source("""use http
use client
use websocket
fn answer(request: Request) -> Response uses clock, files {
    if request.path == "/now" { return Response { body: intText(unixMillis()) } }
    if request.path == "/fail" { assert(request.path == "") }
    if request.path == "/write" { for i in 0..100000 { let _ = writeFile(request.body.asText(), intText(i)) } }
    return Response { status: 404, body: request.method + " " + intText(request.body.len) }
}
fn other(request: Request) -> Response { return Response { body: "other" } }
fn hear(message: Message) uses net { let _ = sendSocket(message.socket, message.text) }
fn get(url: Text) -> Text uses connect, files, clock, random {
    let r = fetch(FetchRequest { url: url })
    match r { Ok(a) { return intText(a.status) + " " + a.body.asText() } Err(e) { return e } }
}
test "two servers and a clock" uses net, connect, files, clock, random, console {
    testClock(1700000000000)
    let a = testServer(answer)
    let b = testServer(other)
    assert(a.startsWith("http://127.0.0.1:") && a != b)
    assert(get(a + "/now") == "200 1700000000000")
    sleepMillis(5000)
    assert(get(a + "/now") == "200 1700000005000" && get(b) == "200 other" && get(a + "/x") == "404 GET 0")
    assert(get(a + "/fail").startsWith("500"))
    assert(get(a + "/x") == "404 GET 0" && listen(0)? > 0)
    print(a + " " + b)
}
test "limits" uses net, connect, files, clock, random {
    bodyLimit(10)
    let a = testServer(answer)
    assert(fetch(FetchRequest { method: "POST", url: a, body: bytes(10) })?.body.asText() == "POST 10")
    assert(fetch(FetchRequest { method: "POST", url: a, body: bytes(11) })?.status == 413)
}
test "still writing" uses net, connect, files, clock, random {
    let a = testServer(answer)
    let folder = testFolder()
    done(writeFile("NOTE", folder))
    let _ = fetch(FetchRequest { method: "POST", url: a + "/write", body: (folder + "/f").asBytes(), timeoutMillis: 200 })
    assert(false)
}
test "random" (words: List<Text>) uses net, connect, files, clock, random {
    let data = words.join("").asBytes()
    assert(fetch(FetchRequest { method: "POST", url: testServer(answer), body: data })?.body.asText() == "POST " + intText(data.len))
}
fn done(r: Result<Bool>) { assert(r.isOk()) }
fn main() {}""".replace("NOTE", str(note)).replace("fn hear(message: Message) uses net { let _ = sendSocket(message.socket, message.text) }\n", "").replace("use websocket\n", ""))
        done = self.cli("test", src, "--runs", "20", status=1)
        told = done.stdout.decode().splitlines()
        self.assertEqual(told[1:], ["PASS two servers and a clock", "PASS limits", "FAIL still writing", "PASS random", "3 passed, 1 failed"], done.stderr)
        for url in told[0].split():
            with self.assertRaises(ConnectionRefusedError): socket.create_connection(("127.0.0.1", int(url.rpartition(":")[2])), 5)
        self.assertFalse(Path(note.read_text()).exists())
        self.cli("test", self.source("""use http
use web
use websocket
fn answer(request: Request) -> Response uses net { return if openSocket(request, "all") { Response {} } else { Response { status: 400 } } }
fn hear(message: Message) uses net { sendSocket(message.socket, "heard " + message.data.asText()) }
test "messages" uses net, connect, files, clock, random {
    let socket = connectSocket(SocketRequest { url: testServer(answer, hear).replace("http:", "ws:") + "/" })?
    done(sendMessage(socket, "hello"))
    match nextMessage(socket, 5000)?.event { SocketEvent.Message(text) { assert(text == "heard hello") } else { assert(false) } }
}
fn done(r: Result<Bool>) { assert(r.isOk()) }
fn main() {}"""))
        self.certificate("root", section="authority")
        self.certificate("good", "root")
        self.cli("test", self.source("""use http
use https
use client
fn answer(request: Request) -> Response { return Response { body: "secret" } }
test "with a certificate" uses net, connect, files, clock, random {
    assert(useCertificate("DIR/good.pem", "DIR/good.key")?)
    let server = testServer(answer)
    assert(server.startsWith("https://localhost:"))
    assert(fetch(FetchRequest { url: server + "/", roots: "DIR/root.pem" })?.body.asText() == "secret")
    assert(fetch(FetchRequest { url: server + "/" }).isErr())
}
fn main() {}""".replace("DIR", str(self.dir))))
        for code, message in [('use http\nfn a(n: Int) -> Int { return n }\ntest "a" uses net { print(testServer(a)) }\nfn main() {}', b"E206  testServer needs a function from Request to Response"),
                              ('use http\nfn a(r: Request) -> Response { return Response {} }\ntest "a" { assert(testServer(a) != "") }\nfn main() {}', b"E303  missing permission net")]:
            self.assertIn(message, self.cli("test", self.source(code), status=1).stderr)
        src = self.source('use http\nfn a(r: Request) -> Response { return Response {} }\nfn main() uses net, console { print(testServer(a)) }')
        self.assertIn(b"testServer() works only in a test", self.cli("run", src, status=1).stderr)

    def test_tests_with_random_values(self):
        """A test with parameters runs with many values, and a failure shows the simplest ones."""
        head = """enum Shape { Dot Circle(radius: Float) Group(parts: List<Shape>) }
enum Color { Red Green }
enum Chain { Link(next: Chain) End }
record Order { id: Int, name: Text, tags: List<Text>, note: Option<Text>, color: Color = Color.Green, prices: Map<Text, Float> }
"""
        cases = [("same length", "(items: List<Int>)", "assert(items.sorted().len == items.len)", None),
                 ("round trip", "(order: Order, shape: Shape, counts: Map<Int, Bool>, chain: Chain)", """assert(toJson(fromJson<Order>(toJson(order))?) == toJson(order))
    assert(toJson(fromJson<Shape>(toJson(shape))?) == toJson(shape) && toJson(fromJson<Chain>(toJson(chain))?) == toJson(chain))
    assert(toJson(fromJson<Map<Int, Bool>>(toJson(counts))?) == toJson(counts))""", None),
                 ("letters", "(text: Text)", 'assert(text.chars().join("") == text)', None),
                 ("short", "(items: List<Int>)", 'print("noise") assert(items.len < 3)', "items = [0,0,0]"),
                 ("small", "(n: Int)", "assert(n < 1000)", "n = 1000"),
                 ("not low", "(n: Int)", "assert(n > -50)", "n = -50"),
                 ("lowest", "(n: Int)", "assert(abs(n) >= 0)", f"n = {-2 ** 63}"),
                 ("two", "(a: Int, b: Int)", "assert(a < 10 || b < 20)", "a = 10\nb = 20"),
                 ("sum", "(items: List<Int>)", "var s = 0 for x in items { if x > 0 && x < 1000 { s += x } } assert(s < 100)", "items = [100]"),
                 ("name", "(a: Text, order: Order)", 'assert(!order.name.contains("b"))', 'a = ""\norder = {"id":0,"name":"b","tags":[],"note":null,"color":"Red","prices":{}}'),
                 ("shape", "(shape: Shape)", 'match shape { Shape.Group(parts) { assert(parts.len < 2) } else { } }', 'shape = {"type":"Group","parts":[{"type":"Dot"},{"type":"Dot"}]}'),
                 ("reason", "(on: Bool)", 'if on { let _ = fromJson<Int>("x")? }', "on = true"),
                 ("left out", "(n: Int)", "if n < 0 { return } assert(n >= 0)", None)]
        src = self.source(head + "".join(f'test "{name}" {values} uses console {{\n    {body}\n}}\n' for name, values, body, _ in cases) + 'test "plain" { assert(true) }\nfn main() {}\n')
        done = self.cli("test", src, status=1)
        failed = [case for case in cases if case[3]]
        errors = done.stderr.decode()
        self.assertEqual(done.stdout.decode().replace("noise\n", "", 1), "".join(("FAIL " if case[3] else "PASS ") + case[0] + "\n" for case in cases) + f"PASS plain\n{len(cases) + 1 - len(failed)} passed, {len(failed)} failed\n", errors)
        for name, _, _, values in failed: self.assertIn(values + "\napp.duo:", errors, name)
        self.assertEqual(self.cli("test", src, status=1).stderr, done.stderr)
        # Every order and enum can come, and other seeds give other values.
        seen = self.source("""enum Color { Red Green Blue }
test "a" (color: Color, words: Map<Text, Int>, n: Option<Int>, x: Float) uses files {
    done(appendFile("/LOG", (toJson(color) + " " + intText(words.len) + " " + toJson(n.isSome()) + " " + toJson(x) + "\\n").asBytes()))
}
fn done(r: Result<Bool>) { assert(r.isOk()) }
fn main() {}""".replace("/LOG", str(self.dir / "log")))
        logs = []
        for more in [], [], ["--seed", "5"], ["--runs", "7"]:
            (self.dir / "log").unlink(missing_ok=True)
            self.cli("test", seen, *more)
            logs.append((self.dir / "log").read_text().splitlines())
        self.assertEqual([len(log) for log in logs], [100, 100, 100, 7])
        self.assertTrue(logs[0] == logs[1] != logs[2] and logs[0][:7] == logs[3])
        self.assertEqual({line.split()[0] for line in logs[0]}, {'"Red"', '"Green"', '"Blue"'})
        self.assertGreater(max(int(line.split()[1]) for line in logs[0]), 5)
        self.assertEqual({line.split()[2] for line in logs[0]}, {"true", "false"})
        self.assertGreater(len({line.split()[3] for line in logs[0]}), 50)
        # A failure that does not come again, a run without end, and what cannot be made.
        odd = self.cli("test", self.source('test "odd" (n: Int) uses clock { assert(n < 3 || unixMillis() % 2 == 9 || monotonicNanos() < 0) }\nfn main() {}'), status=1)
        self.assertIn(b"n = 3\n", odd.stderr)
        for code, message in [('test "a" (f: Bytes) { assert(f.len >= 0) }', b"app.duo:1:14  E206  Bytes has no JSON form"), ('test "a" (n) { }', b"E100"), ('test "a" () { assert(true) }', None),
                              ('test "a" (n: Int, n: Int) { assert(n == n) }', b"E20")]:
            done = self.cli("test", self.source(code + "\nfn main() {}"), status=1 if message else 0)
            if message: self.assertIn(message, done.stderr, code)
        for words in ["--runs", "0"], ["--runs", "x"], ["--seed", "-1"], ["--runs"]: self.cli("test", src, *words, status=1)
        # The formatter, the editor and a build know such a test.
        src = self.source('test   "a"(n:Int,m : List<Int>)   uses console{ print(n+m.len) }\nfn main() {}\n')
        self.cli("fmt", src)
        self.assertTrue(src.read_text().startswith('test "a" (n: Int, m: List<Int>) uses console {'), src.read_text())
        self.cli("check", src)
        self.cli("lint", src)
        self.cli("build", src, "-o", self.dir / "app")

    def test_time_limit_by_the_clock_of_a_test(self):
        """A request to a service that does not answer ends by the clock of a test too."""
        with socket.create_server(("127.0.0.1", 0)) as silent:
            code = f"""use client
test "silent" uses connect, clock, random, files {{
    testClock(5000)
    match fetch(FetchRequest {{ url: "http://127.0.0.1:{silent.getsockname()[1]}/", timeoutMillis: 300 }}) {{ Ok(_) {{ assert(false) }} Err(e) {{ assert(e.contains("timed out after 300 ms"), e) }} }}
    assert(unixMillis() == 5300)
}}
fn main() {{}}"""
            done = self.cli("test", self.source(code))
            self.assertIn(b"1 passed", done.stdout, done.stderr)

    def test_short_questions(self):
        """isSome and the others, the characters of a text, dbGet, and what parseInt refuses."""
        store = self.dir / "find.db"
        src = self.source("""record Item { name: Text }
fn found(items: List<Item>, name: Text) -> Option<Item> { return items.find(item => item.name == name) }
fn main() uses database, args, console {
    let items = [Item { name: "a" }]
    print(intText([found(items, "a").isSome(), found(items, "b").isSome(), found(items, "a").isNone(), found(items, "b").isNone()].count(x => x)))
    print(parseInt("5").isOk() && !parseInt("5").isErr() && parseInt("x").isErr() && !parseInt("x").isOk() && Some(5).isSome() && None<Text>().isNone())
    print("aé€😀b".chars().join("|") + intText("".chars().len))
    print(dbGet(arg(0), "k") == Ok(None))
    assert(dbPut(arg(0), "k", "v") == Ok(true))
    print(dbGet(arg(0), "k") == Ok(Some("v")) && dbGet(arg(0), "q") == Ok(None))
    print(dbGet("/", "q").isErr())
    for text in ["9223372036854775807", "-9223372036854775808", "9223372036854775808", "-9223372036854775809", "123456789012345678901234567890", "12345678901234567890x", "", "-", "5x"] {
        match parseInt(text) { Ok(n) { print(n) } Err(e) { print(e) } }
    }
    let live = memoryLive()
    for i in 0..1000 {
        assert(found(items, "a").isSome() && parseInt("x" + intText(i)).isErr() && ("é" + intText(i)).chars().len > 1)
        assert(dbGet(arg(0), "none" + intText(i)).isOk())
    }
    print(memoryLive() - live)
}""")
        large = [f"the number {n} does not fit an Int of 64 bits" for n in ("9223372036854775808", "-9223372036854775809", "123456789012345678901234567890", "12345678901234567890x")]
        wrong = [f'expected an Int, found "{n}"' for n in ("", "-", "5x")]
        want = ["2", "true", "a|é|€|😀|b0", "true", "true", "true", "9223372036854775807", "-9223372036854775808", *large, *wrong, "0"]
        self.assertEqual(self.cli("run", src, "--", store).stdout.decode().splitlines(), want)

    def own_names(self, modules, names):
        self.assertGreater(len(names), 200)
        uses = "".join(f"use {m}\n" for m in modules)
        own = "".join(f"fn {n}(only: Bool) -> Bool {{ return !only }}\n" for n in sorted(names))
        calls = " && ".join(f"!{n}(true)" for n in sorted(names))
        src = self.source(uses + own + "fn main() { print(" + calls + ") }")
        self.assertEqual(self.cli("run", src).stdout, b"true\n")
        self.cli("check", src, "--all")
        # The modules keep using their own functions and the built-in ones.
        src = self.source(uses + """fn trim(x: Int) -> Int { return x + 1 }
fn split(x: Int) -> Int { return x }
fn max(a: Text, b: Text) -> Text { return a + b }
fn round(x: Text) -> Text { return x }
fn mathWave(x: Int) -> Int { return x }
fn moment(x: Int) -> Int { return x }
fn pow(a: Int, b: Int) -> Int { return a * b }
fn digest(x: Int) -> Int { return x }
fn main() uses console {
    print(max("a", intText(trim(pow(3, digest(4))))))
    print(sin(1.0)) print(cos(100.0)) print(isoDate(951782400000)) print(moment(5)) print(urlDecode("a%20b+c")) print(mathWave(2)) print(hexText(sha256(bytes(0)).take(4)))
}""")
        self.assertEqual(self.cli("run", src).stdout, b"a13\n0.8414709848078965\n0.8623188722876839\n2000-02-29\n5\na b+c\n2\ne3b0c442\n")

    def test_decimal_literals(self):
        """Compare decimal constants in the source with Python, also halves between two values."""
        rng = random.Random(964)
        real = lambda n: struct.unpack("<d", struct.pack("<Q", n))[0]
        words = ["0.0", "1.0", "0.1", "1e-999", "5e-324", "2.4703282292062327e-324", "2.4703282292062328e-324", "1.7976931348623157e308", "1.7976931348623158e308", "2.2250738585072011e-308",
                 "9007199254740993.0", "9007199254740992.5", "9007199254740991.0", "123456789012345678901234567890.0", "3.141592653589793238462643383279502884197", "0." + "0" * 400 + "1", "1" * 330 + ".5e-320",
                 "0.1000000000000000055511151231257827021181583404541015625", "0.1000000000000000055511151231257827021181583404541015626", "8.5e0", "1E5", "1e+5", "1_000.5"]
        for _ in range(600):
            n = rng.choice([rng.getrandbits(62), rng.getrandbits(52), rng.randrange(1, 2000), 0x3ff0000000000000 + rng.getrandbits(50)])
            n = min(n, 0x7fefffffffffffff)
            with decimal.localcontext(prec=1200):
                half = (decimal.Decimal(real(n)) + decimal.Decimal(real(n + 1))) / 2 if n < 0x7fefffffffffffff else decimal.Decimal(real(n))
                words += [repr(real(n)), rng.choice([str, lambda v: f"{v:.30e}"])(half), f"{half:.{rng.randrange(15, 40)}e}", f"{rng.uniform(0, 1000):.{rng.randrange(1, 25)}f}"]
        words = [w if re.search(r"[.eE]", w) else w + ".0" for w in words]
        for at in range(0, len(words), 400):
            part = words[at:at + 400]
            src = self.source("fn main() {\n" + "".join(f"    print(floatBits({w}))\n" for w in part) + "}")
            out = self.cli("run", src).stdout.split()
            for word, got in zip(part, out, strict=True):
                self.assertEqual(int(got), struct.unpack("<q", struct.pack("<d", float(word)))[0], word)
        # A constant with many digits costs nothing while the program runs.
        src = self.source("fn main() uses console, clock {\n    let start = monotonicNanos()\n    var x = 0.0\n    for i in 0..1000000 { x = x * 0.12345678901234567 + 6.62607015e-34 }\n    assert(monotonicNanos() - start < 500000000)\n    print(x > 0.0)\n}")
        self.assertEqual(self.cli("run", src).stdout, b"true\n")

    def test_patterns(self):
        """The module pattern: matches, groups, replacing, splitting, messages and the time of a search."""
        src = self.source(r'''use pattern
fn show(found: Option<PatternMatch>) {
    match found {
        Some(m) { print(intText(m.start) + "-" + intText(m.end) + " " + m.groups.join("|")) }
        None { print("none") }
    }
}
fn wrong(text: Text) {
    match tryPattern(text) {
        Ok(p) { print("fine") }
        Err(reason) { print(reason) }
    }
}
fn main() {
    let mail = pattern("^[\\w.+-]+@[\\w-]+(\\.[\\w-]+)+$")
    print(matches(mail, "a.b+c@mail.example.org")) print(matches(mail, "a.b@mail")) print(matches(mail, "x y@z.de"))
    let date = pattern("(?<year>\\d{4})-(\\d\\d)(?:-(\\d\\d))?")
    show(firstMatch(date, "from 2026-12-22 on")) show(firstMatch(date, "2026-12")) show(firstMatch(date, "26-12"))
    match firstMatch(date, "2026-12-22") { Some(m) { print(namedGroup(date, m, "year")) } None {} }
    for m in allMatches(pattern("[a-zäöü]+"), "Über den Wölken 12 ab") { print(m.groups[0]) }
    print(replaceMatches(date, "2026-12-22, 2027-01", "$2/$<year> [$&] $$1 $9"))
    print(replaceMatches(pattern("\\s+"), "  a \n b  ", " ") + "|" + replaceMatches(pattern("x*"), "axb", "-"))
    print(splitMatches(pattern("\\s*[,;]\\s*"), "a , b;c,,d").join("|") + " " + splitMatches(pattern(""), "aö€").join("|"))
    show(firstMatch(pattern("a|ab|abc"), "xabc")) show(firstMatch(pattern("a+?b*"), "aabb")) show(firstMatch(pattern("(a*)(a+)"), "aaa")) show(firstMatch(pattern("(?i)straße|ABC"), "aBc"))
    show(firstMatch(pattern("(?m)^b$"), "a\nb\nc")) show(firstMatch(pattern("^b$"), "a\nb\nc")) show(firstMatch(pattern("(?s)a.b"), "a\nb")) show(firstMatch(pattern("a.b"), "a\nb"))
    show(firstMatch(pattern("\\bcat\\b"), "concat cat")) show(firstMatch(pattern("[^\\W\\d_]{2,}"), "1_a bc")) show(firstMatch(pattern("\\x41\\u00e4\\u{1F600}\\."), "Aä😀."))
    print(matches(pattern("^" + patternQuote("1+1=2 (ok) [a] ä") + "$"), "1+1=2 (ok) [a] ä"))
    wrong("(") wrong(")") wrong("[a") wrong("a**") wrong("(?=a)") wrong("\\1") wrong("[b-a]") wrong("\\q") wrong("a{2,1}") wrong("(?<n>a)(?<n>b)") wrong("(((a{1000}){1000}){1000})") wrong("a{,2}") wrong("[]") wrong("ä(*") wrong("|".repeat(200000)) wrong("(?:" + "|".repeat(200000) + ")x")
    // Such patterns take hours in other engines.
    print(matches(pattern("^(a+)+$"), "a".repeat(20000) + "!")) print(matches(pattern("^(a|a?)*$"), "a".repeat(20000) + "!")) print(matches(pattern("(x+x+)+y"), "x".repeat(20000)))
}''')
        self.assertEqual(self.cli("run", src).stdout.decode(), """true
false
false
5-15 2026-12-22|2026|12|22
0-7 2026-12|2026|12|
none
2026
ber
den
ölken
ab
12/2026 [2026-12-22] $1 $9, 01/2027 [2027-01] $1 $9
 a b |-a--b-
a|b|c||d a|ö|€
1-2 a
0-1 a
0-3 aaa|aa|a
0-3 aBc
2-3 b
none
0-3 a
b
none
7-10 cat
4-6 bc
0-8 Aä😀.
true
wrong pattern at position 1: a group without an end
wrong pattern at position 0: a closing parenthesis without an opening one
wrong pattern at position 2: a set without an end
wrong pattern at position 2: nothing to repeat
wrong pattern at position 1: a look ahead or behind is not supported
wrong pattern at position 1: a group cannot be named by its number inside a pattern
wrong pattern at position 4: a range from a larger to a smaller character
wrong pattern at position 1: an unknown escape
wrong pattern at position 1: the second number of a repetition is smaller
wrong pattern at position 10: a group name that is used twice
wrong pattern at position 17: this repetition makes the pattern too large, it would have more than 10000 steps
wrong pattern at position 1: a repetition needs its first number, write {0,2}
wrong pattern at position 1: an empty set, write \\] for the bracket
wrong pattern at position 3: nothing to repeat
wrong pattern at position 5001: the pattern is too large, it has more than 10000 steps
wrong pattern at position 5004: the pattern is too large, it has more than 10000 steps
false
false
false
""")
        failed = self.cli("run", self.source('use pattern\nfn main() {\n    print(matches(pattern("a("), "a"))\n}'), status=1)
        self.assertIn(b"app.duo:3", failed.stderr)

    def test_patterns_on_hard_texts(self):
        """All matches in a long text take time in proportion to its length, even if every search runs on to its end."""
        src = self.source(r'''use pattern
fn count(p: Pattern, text: Text) uses console { print(intText(allMatches(p, text).len) + " " + intText(replaceMatches(p, text, "").len) + " " + intText(splitMatches(p, text).len)) }
fn wrong(text: Text) uses console {
    match tryPattern(text) {
        Ok(p) { print("fine") }
        Err(reason) { print(reason) }
    }
}
fn main() uses console {
    let a = "a".repeat(100000)
    count(pattern("a.*b|a"), a)
    count(pattern("(a[^b]*b|a)"), a)
    count(pattern("a([^b]*b)?"), a)
    count(pattern("a?(b.*c)?"), "ab".repeat(50000))
    count(pattern("a(.{0,30}.{0,40}.*b)?"), a)
    count(pattern("(a|aa)+?$|a"), a)
    var words = "stop"
    for i in 0..400 { words += "|w" + intText(i * 7) }
    count(pattern("\\b(?:" + words + ")\\b"), "w14 w15 stop w2793 w2794 ".repeat(4000))
    wrong("(a)".repeat(400))
    wrong("(a)".repeat(500))
    wrong("\\d{2}{3}") wrong("x{2}+") wrong("{3}") wrong("a|{1,2}") wrong("{a}{") wrong("a{1,2}?") wrong("a{ 2}") wrong("a{1001}")
    print(matchFrom(pattern("ä"), "äöä", 2).isSome())
    print(matchFrom(pattern("ä"), "äöä", 1).isSome())
}''')
        self.assertEqual(self.cli("run", src, status=1).stdout.decode(), """100000 0 100001
100000 0 100001
100000 0 100001
100001 50000 50001
100000 0 100001
1 0 2
12000 52000 12001
fine
wrong pattern at position 1500: the pattern is too large for 500 groups, write (?: for those without a use
wrong pattern at position 5: nothing to repeat
wrong pattern at position 4: nothing to repeat
wrong pattern at position 0: nothing to repeat
wrong pattern at position 2: nothing to repeat
fine
fine
fine
wrong pattern at position 1: a repetition has at most 1000 rounds
true
""")

    def test_long_numbers_and_the_server(self):
        """print of a number with 20 characters must leave the state of the server alone, before and during a request."""
        app = self.build('''use http
fn answer(req: Request) -> Response uses net, console {
    print(-9223372036854775807 - 1)
    return Response { status: 200, contentType: "text/plain", body: req.path }
}
fn main() uses net, console {
    print(listen(0)?)
    print(1234567890123456789)
    print(-9223372036854775807 - 1)
    serveHttp(answer, 1)
}''')
        with subprocess.Popen([app], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                port = int(proc.stdout.readline())
                self.assertEqual(proc.stdout.readline(), b"1234567890123456789\n")
                self.assertEqual(proc.stdout.readline(), b"-9223372036854775808\n")
                for path in ("/a", "/b"):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
                        self.assertEqual(response.read().decode(), path)
                    self.assertEqual(proc.stdout.readline(), b"-9223372036854775808\n")
            finally:
                proc.terminate()
                self.assertEqual(proc.communicate(timeout=10)[1], b"")

    def test_constants(self):
        """Values with a name at the top level, worked out once per process."""
        program = '''use pattern

/// Seconds of a day.
const DAY = 24 * 60 * 60
const WEEK = 7 * DAY
const NAME = "shop"
const RATE = 0.19
const DEBUG = false
const LOW = -5
const MAXIMUM = 9223372036854775807
const SIZES: List<Int> = [1, 2, 3, DAY]
const MAIL: Pattern = pattern("^[a-z]+@[a-z]+\\\\.[a-z]+$")
const ORIGIN = Point { x: 1, y: -1 }
const PRICES: Map<Text, Int> = prices()
const GRID: List<List<Int>> = [[1, 2], [3, 4], SIZES]
const FAVOURITE = Color.Green
const HALF = RATE / 2.0
const COMPUTED: Int = SIZES.len * 10

enum Color { Red, Green, Blue }
record Point { x: Int, y: Int }

fn prices() -> Map<Text, Int> {
    var m = emptyMap<Text, Int>()
    m.put("apple", 3)
    m.put("pear", 5)
    return m
}

// A changed copy leaves the constant alone.
fn change() -> Int {
    var sizes = SIZES
    sizes[0] = 100
    sizes.push(7)
    var g = GRID
    g[2][1] = 50
    return sizes.len + sizes[0] + SIZES[0] + g[2][1] + GRID[2][1]
}

fn next(n: Int) -> Int noalloc { return n + DAY % 7 }

fn main() uses console {
    print(DAY) print(WEEK) print(NAME) print(RATE) print(DEBUG) print(LOW) print(MAXIMUM)
    print(SIZES.len) print(SIZES[3]) print(GRID[1][0]) print(GRID[2][3]) print(ORIGIN.x + ORIGIN.y) print(change()) print(change())
    match PRICES.get("pear") { Some(n) { print(n) } None { print("none") } }
    print(HALF) print(COMPUTED) print(matches(MAIL, "a@b.c")) print(MAIL.matches("a@b")) print(FAVOURITE == Color.Green)
    for size in SIZES { print(size) }
    print(NAME == "shop") print(NAME + "!") print(NAME.len)
    let NAME = 5
    print(NAME * DAY) print(-DAY) print(100 - LOW) print(next(1))
}'''
        self.assertEqual(self.cli("run", self.source(program)).stdout.decode().split("\n"), """86400 604800 shop 0.19 false -5 9223372036854775807
4 86400 3 86400 0 158 158 5 0.095 40 true false true 1 2 3 86400 true shop! 4 432000 -86400 105 7""".split() + [""])
        # The work happens at the first use, and only once.
        late = '''const TABLE: List<Int> uses console = make(5)
const NEVER: Int uses console = noisy()
fn make(n: Int) -> List<Int> uses console {
    print("made")
    var out: List<Int> = []
    for i in 0..n { out.push(i * i) }
    return out
}
fn noisy() -> Int uses console { print("noisy") return 1 }
fn total() -> Int uses console {
    var sum = 0
    for x in TABLE { sum += x }
    return sum
}
fn main() uses console {
    print("start")
    for i in 0..3 { print(total() + TABLE[i]) }
    if TABLE.len == 0 { print(NEVER) }
}'''
        self.assertEqual(self.cli("run", self.source(late)).stdout.decode(), "start\nmade\n30\n31\n34\n")
        round_trip = "const A: Int = first()\nconst B: Int = second()\nfn first() -> Int { return B + 1 }\nfn second() -> Int { return A + 1 }\nfn main() { print(A) }"
        self.assertIn(b"a constant needs its own value", self.cli("run", self.source(round_trip), status=1).stderr)
        # Constants of another module, in tests and in the documentation.
        (self.dir / "shared.duo").write_text('/// The greeting.\nconst GREETING = "hello"\nconst GOODS: List<Text> = ["tea", "milk"]\nfn greet(name: Text) -> Text { return GREETING + " " + name }\n')
        src = self.source('''use shared
const BOTH: Text = GREETING + GOODS[1]
fn main() uses console { print(greet("x")) print(BOTH) }
test "constants" { assert(BOTH == "hellomilk") assert(GOODS.contains("tea")) }
test "again" { assert(GOODS.len == 2) }''')
        self.assertEqual(self.cli("run", src).stdout.decode(), "hello x\nhellomilk\n")
        self.assertIn(b"2 passed, 0 failed", self.cli("test", src).stdout)
        self.assertEqual(self.cli("check", "--all", src).returncode, 0)
        self.assertIn(b"## const GREETING: Text\n The greeting.", self.cli("doc", self.dir / "shared.duo").stdout)
        # Every worker of a server works its own copy out.
        app = self.build('''use http
const NUMBERS: List<Int> = filledList(1000, 7)
fn answer(req: Request) -> Response uses net {
    var sum = 0
    for x in NUMBERS { sum += x }
    return Response { status: 200, contentType: "text/plain", body: intText(sum) }
}
fn main() uses net, console {
    print(listen(0)?)
    serveHttp(answer, 3)
}''')
        with subprocess.Popen([app], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                port = int(proc.stdout.readline())
                for _ in range(20):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response: self.assertEqual(response.read(), b"7000")
            finally:
                proc.terminate()
                self.assertEqual(proc.communicate(timeout=10)[1], b"")

    def test_constants_with_escapes_above_their_line(self):
        """A constant may have every escape, wherever it is used, and a wrong one is found at its place."""
        code = 'fn main() { print(MARK.len) print(more()) print(MARK == Kind) }\nfn more() -> Text { return MARK.slice(2, MARK.len) + "." }\nconst MARK = "a\\u0000\\u00e9\\ud83d\\ude00\\n\\u0041"\nconst Kind = "a\\u0000\\u00e9\\ud83d\\ude00\\n\\u0041"\n'
        self.assertEqual(self.cli("run", self.source(code)).stdout.decode(), "10\n\u00e9\U0001f600\nA.\ntrue\n")
        for wrong in ("\\u12", "\\u00g0", "\\ud83d\\u00"):
            for lines in (["fn main() { print(MARK) }", f'const MARK = "a{wrong}"'], [f'const MARK = "a{wrong}"', "fn main() { print(MARK) }"]):
                self.assertIn(f":{lines.index(next(x for x in lines if x.startswith('const'))) + 1}:".encode(), self.cli("run", self.source("\n".join(lines)), status=1).stderr.split(b"E101")[0])

    def test_wrong_constants(self):
        """Every mistake names the constant."""
        main = "\nfn main() { print(1) }"
        for source, code, message in (
            ("const A = [1]" + main, "E206", "this constant needs its type: const A: Type = ..."),
            ("const A: Int = \"x\"" + main, "E206", "type mismatch: expected Int, got Text"),
            ("const A: Int" + main, "E103", "a constant is written const A: Type = value, found "),
            ("const A: Int =" + main, "E103", "expected the value of the constant A, found "),
            ("const A = 1\nconst A = 2" + main, "E211", "the name A stands twice, also in line 1"),
            ("const A = 1\nfn A() { }" + main, "E211", "the name A stands twice, also in line 1"),
            ("const A = 1\nfn main() { A = 2 }", "E208", "A is a constant and cannot change, copy it into a var first"),
            ("const A: List<Int> = [1]\nfn main() { A.push(2) }", "E208", "A is a constant and cannot change, copy it into a var first"),
            ("const A: List<Int> = [1]\nfn main() { A[0] = 2 }", "E208", "A is a constant and cannot change, copy it into a var first"),
            ("const A = 1\nfn main() { print(A()) }", "E205", "A is a constant, write it without parentheses"),
            ("const A: Int = f()\nfn f() -> Int uses console { print(1) return 1 }" + main, "E303", "in constant A"),
            ("const A: Int uses console = f()\nfn f() -> Int uses console { print(1) return 1 }\nfn g() -> Int uses none { return A }\nfn main() { print(g()) }", "E303", "in function g"),
            ("const A: List<Int> = [1]\nfn f() -> Int noalloc { return A[0] }\nfn main() { print(f()) }", "E302", "noalloc"),
        ):
            with self.subTest(source):
                got = self.cli("run", self.source(source), status=1).stderr
                self.assertIn(code.encode(), got)
                self.assertIn(message.encode(), got)
        # A constant that fails stops the program at its first use.
        self.assertIn(b"app.duo:1: integer overflow", self.cli("run", self.source("const A = 9223372036854775807 + 1\nfn main() { print(A) }"), status=1).stderr)
        self.assertEqual(self.cli("run", self.source("const A = 9223372036854775807 + 1" + main)).stdout, b"1\n")

    def test_list_operations(self):
        """Parts, joined lists, search and insertion against Python."""
        src = self.source('''enum Color { Red, Green }
record Box { items: List<Text>, n: Int }
fn show(items: List<Int>) uses console { print(toJson(items)) }
fn main() uses console {
    let a = [1, 2, 3, 4]
    show(a.slice(1, 3)) show(a.slice(0, 0)) show(a.slice(4, 4)) show(a.slice(0, 4)) show(a)
    show(a + a) show(a + []) show([] + a)
    var b = a
    b += [5, 6]
    b += b
    b += []
    show(b) show(a)
    b.insert(0, 0) b.insert(b.len, 9) b.insert(3, 7)
    show(b) show(b.insert(1, 100)) show(b)
    print(a.contains(3)) print(a.contains(5)) print(a.indexOf(4)) print(a.indexOf(5))
    var box = Box { items: ["a", "b"], n: 1 }
    let kept = box
    box.items += ["c"]
    box.items.insert(1, "x" + "y")
    print(toJson(box) + toJson(kept)) print(box.items.contains("xy")) print(box.items.indexOf("c")) print(kept.items.indexOf("c")) print(box.items.slice(1, 3).join("-"))
    print([Color.Red].contains(Color.Red)) print([Color.Red].contains(Color.Green)) print([true].contains(false)) print("abc".contains("b"))
    var rows = [[1], [2, 3]]
    rows += [rows[1] + [4]]
    rows.insert(0, rows[2])
    print(toJson(rows)) print(toJson(rows.slice(1, 3)))
    var all: List<Int> = []
    for i in 0..100000 { all += [i, i] }
    print(all.len) print(all[199999]) print(all.indexOf(99999))
}''')
        a, b = [1, 2, 3, 4], [1, 2, 3, 4, 5, 6] * 2
        c = [0] + b + [9]
        c.insert(3, 7)
        want = [[2, 3], [], [], a, a, a + a, a, a, b, a, c, c[:1] + [100] + c[1:], c, True, False, 3, 4]
        lines = self.cli("run", src).stdout.decode().split("\n")
        self.assertEqual(lines[:17], [json.dumps(x, separators=(",", ":")) for x in want])
        self.assertEqual(lines[17:], ['{"items":["a","xy","b","c"],"n":1}{"items":["a","b"],"n":1}', "true", "3", "2", "xy-b", "true", "false", "false", "true",
                                      "[[2,3,4],[1],[2,3],[2,3,4]]", "[[1],[2,3]]", "200000", "99999", "199998", ""])
        for call, message in (("print(a.slice(1, 3).len)", b"slice from 1 to 3 outside range, the list has 2 items"), ("print(a.slice(2, 1).len)", b"slice from 2 to 1 ends before it starts"),
                              ("print(a.insert(3, 1).len)", b"list index 3 outside range, the list has 2 items"), ("a.insert(-1, 1) print(a.len)", b"list index -1 outside range, the list has 2 items")):
            self.assertIn(message, self.cli("run", self.source("fn main() uses console { var a = [1, 2] " + call + " }"), status=1).stderr)
        for call, message in (("print([1.5].contains(1))", b"contains needs a value of type Float, got Int"), ('print([1].contains("x"))', b"contains needs a value of type Int, got Text"),
                              ("let b = [1] + [true]", b"type mismatch"), ("a.insert(0, 1)", b"a cannot change")):
            self.assertIn(message, self.cli("check", self.source("fn main() uses console { let a = [1, 2] " + call + " }"), status=1).stderr)

    def test_assert_with_a_reason(self):
        src = self.source('''fn check(n: Int) noalloc { assert(n > 0, "n is positive") }
fn main() {
    check(1)
    assert(true, "never made " + intText(1 / 0))
    let n = 5
    assert(n < 3, "n is " + intText(n))
}''')
        self.assertIn(b":6: assertion failed: n is 5 (5 < 3)\n", self.cli("run", src, status=1).stderr)
        self.assertIn(b"expected Text, got Int", self.cli("check", self.source("fn main() { assert(true, 5) }"), status=1).stderr)

    def test_leaving_in_the_middle_of_a_change(self):
        """A value that a change has already taken apart is whole again when the new part leaves the function or the loop."""
        source = """record Box { list: List<Int>, name: Text }

fn grow(items: List<Int>, n: Int) -> List<Int> { return items.push(n) }
fn load(n: Int) -> Result<Int> { return if n % 3 == 2 { Err("no " + intText(n)) } else { Ok(n) } }
fn seen(n: Int) -> Option<Int> { return if n > 2 { None } else { Some(n) } }

fn item(rows: List<List<Int>>, n: Int) -> List<List<Int>> {
    var q = rows
    q[1] = grow(q[1], match seen(n) { Some(k) { k } None { return q } })
    return q
}

fn whole(items: List<Int>, n: Int) -> List<Int> {
    var x = items
    x = grow(x, match seen(n) { Some(k) { k } None { return x } })
    x = grow(x, if n == 1 { return x } else { 9 })
    return x
}

fn field(n: Int) -> Box {
    var box = Box { list: [1, 2], name: "box" }
    for i in 0..5 {
        box.list = grow(box.list, match seen(i + n) { Some(k) { k } None { break } })
        box.name += match load(i) { Ok(k) { intText(k) } Err(reason) { continue } }
        box.list.push(match load(i) { Ok(k) { k } Err(reason) { continue } })
    }
    return box
}

fn entries(n: Int) -> Result<Map<Text, List<Int>>> {
    var m = emptyMap<Text, List<Int>>()
    for i in 0..n {
        m.put("a", grow(m.getOr("a", []), load(i)?))
        m["b"] = grow(m.getOr("b", [n]), load(i + 1).getOr(-i))
        m.getOr("c", []).push(load(2 * i)?)
    }
    return Ok(m)
}

fn told(r: Result<Map<Text, List<Int>>>) -> Text { return match r { Ok(m) { toJson(m) } Err(reason) { reason } } }

fn total(a: List<Int>, b: Int) -> Int { return a.len + b }

// The words on the stack go as well, or it is full after a million rounds.
fn long(n: Int) -> Int {
    let items = [n, 2, 3]
    var sum = 0
    for i in 0..3000000 {
        sum += total(items, if i % 2 == 0 { continue } else { 1 }) + total(grow(items, i), if i % 1000 < 999 { continue } else { i / 1000000 })
    }
    return sum
}

fn three(a: List<Int>, b: List<Int>, c: List<Int>) -> List<Int> { return a + b + c }

// A return that does not take place. The loop goes on and needs the lists again.
fn again(items: List<Int>, n: Int) -> List<Int> {
    let kept = grow(items, 7)
    var rounds = 0
    while rounds < 3 {
        rounds += 1
        for i in 0..4 { if i >= rounds { return three(items, kept, match seen(i + n) { Some(k) { grow(items, k) } None { break } }) } }
        for i in 0..4 { if i == rounds { return three(kept, items, if i + n > 3 { continue } else { kept }) } }
    }
    return grow(kept, rounds)
}

fn all() -> Text {
    var out = ""
    for n in 0..5 {
        out += toJson(item([[1], [2, 3], [4]], n)) + " " + toJson(whole([5, 6], n)) + " " + toJson(field(n)) + " " + told(entries(n)) + " " + toJson(again([5, 6], n)) + "\\n"
    }
    return out
}

fn main() {
    print(all())
    print(long(1))
}"""
        expected = """[[1],[2,3,0],[4]] [5,6,0,9] {"list":[1,2,0,0,1,1,2],"name":"box01"} {} [5,6,5,6,7,5,6,1]
[[1],[2,3,1],[4]] [5,6,1] {"list":[1,2,1,0,2,1],"name":"box01"} {"a":[0],"b":[1,1],"c":[0]} [5,6,5,6,7,5,6,2]
[[1],[2,3,2],[4]] [5,6,2,9] {"list":[1,2,2,0],"name":"box0"} no 2 [5,6,7,5,6,5,6,7]
[[1],[2,3],[4]] [5,6] {"list":[1,2],"name":"box"} no 2 [5,6,7,3]
[[1],[2,3],[4]] [5,6] {"list":[1,2],"name":"box"} no 2 [5,6,7,3]

27000
"""
        done = self.cli("simulate", self.source(source), "--json")
        self.assertEqual(done.stdout.decode(), expected)
        left = json.loads(done.stderr.decode().strip().split("\n")[-1])
        self.assertEqual([left[name] for name in ("live_bytes", "metadata_bytes", "packed_list_bytes")], [0, 0, 0])

    def test_a_text_stands_for_bytes_but_not_the_other_way_round(self):
        """In every place where a value can stand. W is the type that the place wants, Z a value of it and V the one that stands there."""
        places = """
fn main() { let x: W = V print(x.len) }
fn main() { let c = argCount() == 9 var x: W = Z if c { assert(x.len == 0) } x = V print(x.len) }
fn main() { var x: W = Z x += V print(x.len - Z.len) }
fn main() { var x: W = Z x = x + V print(x.len - Z.len) }
fn main() { var x: W = Z x = Z + V print(x.len - Z.len) }
fn main() { var x: W = Z x += Z + V + Z print(x.len - 3 * Z.len) }
fn main() { var x: W = Z x += if x.len == 0 { x = V Z } else { V } print(x.len - Z.len) }
fn f() -> W { return V } fn main() { print(f().len) }
fn f(x: W) -> Int { return x.len } fn main() { print(f(V)) }
fn f(n: Int, x: W) -> Int { return n + x.len } fn main() { print(0.f(V)) }
fn f<T>(x: T, n: Int) -> List<T> { return [x] } fn main() { let xs: List<W> = f(V, 1) print(xs[0].len) }
record R { x: W } fn main() { let r = R { x: V } print(r.x.len) }
record R { x: W = V n: Int } fn main() { let r = R { n: 1 } print(r.x.len) }
record R { x: W } fn main() { var r = R { x: Z } r.x = V print(r.x.len) }
record R { x: W } fn main() { var r = R { x: Z } r.x += V print(r.x.len - Z.len) }
record R { x: List<W> } fn main() { var r = R { x: [Z] } r.x[0] = V print(r.x[0].len) }
record R { x: List<W> } fn main() { var r = R { x: [Z] } r.x[0] += V print(r.x[0].len - Z.len) }
record R { x: List<W> } fn main() { var r = R { x: [Z] } r.x.push(V) print(r.x[1].len) }
enum E { A(x: W, n: Int) B } fn main() { match E.A(V, 1) { A(x, _) { print(x.len) } B { } } }
fn main() { let xs: List<W> = [V] print(xs[0].len) }
fn main() { let xs: List<W> = [Z, V, Z] print(xs[1].len) }
fn main() { let xs = [Z, V] print(xs[1].len) }
fn main() { let xs: List<List<W>> = [[Z], [V]] print(xs[1][0].len) }
fn main() { var xs = [Z] xs.push(V) print(xs[1].len) }
fn main() { var xs = [Z] xs[0] = V print(xs[0].len) }
fn main() { var xs = [Z] xs[0] += V print(xs[0].len - Z.len) }
fn main() { let xs = [Z].withItem(0, V) print(xs[0].len) }
fn main() { let xs: List<W> = filledList(2, V) print(xs[1].len) }
fn main() { let xs: List<W> = [1].map(n => V) print(xs[0].len) }
fn main() { let xs = [Z] + [V] print(xs[1].len) }
fn main() { var m = emptyMap<Text, W>() m["a"] = V print(m["a"].len) }
fn main() { var m = emptyMap<Text, W>() m.put("a", V) print(m["a"].len) }
fn main() { var m = emptyMap<Text, W>() m["a"] = Z m["a"] += V print(m["a"].len - Z.len) }
fn main() { var m = emptyMap<Text, W>() m.getOr("a", Z) += V print(m["a"].len - Z.len) }
fn main() { var m = emptyMap<Text, List<W>>() m.getOr("a", []).push(V) print(m["a"][0].len) }
fn main() { let m = emptyMap<Text, W>() print(m.getOr("a", V).len) }
fn f() -> Option<W> { return Some(V) } fn main() { print(f().getOr(Z).len) }
fn f() -> Option<W> { return None } fn main() { print(f().getOr(V).len) }
fn f() -> Result<W> { return Ok(V) } fn main() { print(f().getOr(Z).len) }
fn f() -> Result<W> { return Err("no") } fn main() { print(f().getOr(V).len) }
fn main() { let x: Option<W> = Some(V) print(x.getOr(Z).len) }
fn main() { let x: W = if argCount() == 9 { Z } else { V } print(x.len) }
fn main() { let x: W = match argCount() { 9 { Z } else { V } } print(x.len) }
fn main() { let x: W = match parseInt("x") { Ok(n) { Z } Err(_) { sleepMillis(0) V } } print(x.len) }
fn f(n: Int) -> W { if n == 1 { return Z } return match n { 2 { Z } else { V } } } fn main() { print(f(3).len) }
const C: W = V fn main() { print(C.len) }
const C: List<W> = [Z, V] fn main() { print(C[1].len) }
fn f(x: W) -> W { return x } fn main() { let xs = [V].map(x => f(x)) print(xs[0].len) }
fn main() { let given = [V] let xs: List<W> = given print(xs[0].len) }
fn f(xs: List<W>) -> Int { var ys = xs ys.push(Z) return ys[0].len } fn main() { let given = [V] print(f(given)) print(given.len + given[0].len - 1) }
fn f(x: Option<W>) -> W { return x.getOr(Z) } fn main() { let given = Some(V) print(f(given).len) }
fn main() { var m = emptyMap<Int, List<W>>() let given = [V] m[7] = given m[7].push(Z) print(m[7][0].len) print(given.len + given[0].len - 1) }
fn f() -> Result<List<W>> { return Ok([Z, V].slice(1, 2)) } fn main() { print(f().getOr([])[0].len) }
""".strip().split("\n")
        values = {"Text": '"abc"', "Bytes": 'bytes(5, 200)'}
        empty = {"Text": '"é"', "Bytes": 'bytes(2, 9)'}
        def tried(place, wanted, given):
            line = re.sub(r"\bW\b", wanted, place).replace("Z", empty[wanted])
            line = re.sub(r"\bV\b", lambda _: values[given], line).replace("fn main()", "fn main() uses console, args, clock")
            path = self.dir / f"{abs(hash((place, wanted, given)))}.duo"
            path.write_text(line)
            return line, subprocess.run([DUO, "run", path], capture_output=True, text=True, timeout=60)
        cases = [(place, wanted, given) for place in places for wanted in values for given in values]
        with concurrent.futures.ThreadPoolExecutor(4) as pool: results = list(pool.map(lambda case: tried(*case), cases))
        for (place, wanted, given), (line, done) in zip(cases, results):
            with self.subTest(line=line):
                if (wanted, given) == ("Text", "Bytes"):
                    self.assertRegex(done.stderr, r":\d+  E(206|212|205)  .*Bytes")
                    self.assertEqual(done.returncode, 1)
                else: self.assertEqual((done.returncode, done.stdout, done.stderr), (0, ("3\n" if given == "Text" else "5\n") * place.count("print("), ""))
        # Whether they are the same can be asked in both orders, also about lists and Options.
        same = """fn main() {
    let texts = ["a", "b"]
    let parts = ["a".asBytes(), "b".asBytes()]
    print([texts == parts, parts == texts, texts != parts, parts != texts, texts[0] == parts[0], parts[0] == texts[0], Some("a") == Some(parts[0]), Some(parts[1]) == Some("a")].map(b => toJson(b)).join(" "))
    assert(texts == parts)
    assert(parts == texts)
    assert(Some("a") == Some(parts[0]))
    assert(texts != parts, "lists")
}"""
        done = self.cli("run", self.source(same), status=1)
        self.assertEqual((done.stdout, done.stderr.split(b": ", 1)[1]), (b"true true false false true true true false\n", b"assertion failed: lists\n"))

    def test_asserts_show_values(self):
        head = """enum Color { Red Green as "leaf" }
record P { x: Int, tags: List<Text> as "words" }
fn five() -> Int { return 5 }
fn half(n: Int) -> Result<Int> { if n % 2 == 0 { return Ok(n / 2) } return Err("odd \\"" + intText(n)) }
fn long(c: Text) -> Text { var s = "" for i in 0..200 { s += "ä" } return s + c + s }
"""
        for line, message in [
            ("assert(five() == 6)", "5 == 6"),
            ('assert(five() + 1 < 3 * 2, "too large")', "too large (6 < 6)"),
            ('let n = 7 assert(8 <= n, "n is " + intText(n))', "n is 7 (8 <= 7)"),
            ("let x = 0.1 assert(x + 0.2 == 0.3)", "0.30000000000000004 == 0.3"),
            ("let b = true assert(b != true)", "true != true"),
            ('let t = "a" assert(t + "x" == "b\\n")', '"ax" == "b\\n"'),
            ('let t = "a" assert(t > "b")', '"a" > "b"'),
            ("assert(Color.Red == Color.Green)", '"Red" == "leaf"'),
            ("assert(P { x: 1, tags: [] } == P { x: 1, tags: [\"a\"] })", '{"x":1,"words":[]} == {"x":1,"words":["a"]}'),
            ("assert(half(3) == half(8))", 'Err("odd \\"3") == Ok(4)'),
            ("assert([4].find(v => v > 5) == Some(4))", "None == Some(4)"),
            ("let d = bytes(3, 9) assert(d == bytes(2))", "[9,9,9] == [0,0]"),
            ('let d = "ab".asBytes() assert("abc" == d)', '"abc" == "ab"'),
            ('let d = "a\\n".asBytes() assert(d == "b", "text")', 'text ("a\\n" == "b")'),
            ('let d = bytes(2, 200) assert("a" != d == false)', None),
            ('let d = bytes(2, 200) assert(d == "a")', "[200,200] == [97]"),
            ("let d = bytes(100) assert(d + bytes(1) == d + bytes(1, 7))", "[…,0,0,0,0,0,0,0,0,0] == […,0,0,0,0,0,0,0,0,7]"),
            ('assert(long("x") == long("y"))', "…" + "ä" * 50 + "x" + "ä" * 89 + "… == …" + "ä" * 50 + "y" + "ä" * 89 + "…"),
            ("assert([half(3)] == [half(4)])", None),
            ("assert(five() == 5 && false)", None),
            ("assert(five() == 5 == false)", None),
            ('assert(five() > 5 || false, "never")', "never"),
        ]:
            with self.subTest(line=line):
                errors = self.cli("run", self.source(head + "fn main() { " + line + " }"), status=1).stderr.decode()
                self.assertEqual(errors.split("\n")[0].split(": ", 1)[1], "assertion failed" + (": " + message if message else ""))
        # What holds leaves nothing behind, and values that no message can show are compared all the same.
        app = self.build(head + """fn main() {
    let words = ["a", "b"].map(word => word + "!")
    for i in 0..3 {
        assert(words == ["a!", "b!"], "words")
        assert(words[1] == "b" + "!")
        assert(half(4) == Ok(2))
        assert([half(3)] != [half(4)])
        assert(P { x: i, tags: words }.x < 3)
        assert(long("x").len > 800)
        assert((i < 3) == true)
        assert(toFloat(i) * 0.5 <= 1.0)
        assert(Color.from("Red") == Some(Color.Red))
    }
    print(memoryLive() - memoryLive())
    words.each()
}
fn each(words: List<Text>) { print(words.len) }
""")
        self.assertEqual(self.run_app(app), ["0", "2"])

    def test_match_as_a_value(self):
        app = self.build("""enum State { Open Paid(at: Int, by: Text) Lost }
record Order { id: Int, state: State, note: Option<Text> = None }
const TOP: Int = 3

fn describe(state: State) -> Text {
    return match state {
        Open { "open" }
        Paid(at, by) { "paid at " + intText(at) + " by " + by }
        Lost { "lost" }
    }
}

fn double(text: Text) -> Result<Int> {
    let n = match parseInt(text) { Ok(n) { n } Err(reason) { return Err("no number: " + reason) } }
    return Ok(n * 2)
}

fn firstLong(words: List<Text>, size: Int) -> Text {
    var found = ""
    for word in words {
        let part = if word.len < size { continue } else { word }
        found = if part == "stop" { break } else { part }
        if found != "" { return found + "!" }
    }
    return "none" + found
}

fn kept(order: Order, names: List<Text>) -> List<Text> {
    var all = names
    all = match order.note {
        None { return all }
        Some(note) { if note == "" { return names } else { all.push(note) } }
    }
    return all
}

fn size(n: Int) -> Text { return match n { 0 { "none" } 1, 2 { "few" } TOP { "top" } else { "many" } } }

fn sumOf(texts: List<Text>) -> Int {
    var sum = 0
    var errors = emptyList<Text>()
    for text in texts {
        let n = match parseInt(text) {
            Ok(n) { n }
            Err(_) {
                let known = errors.len
                errors.push(text + "!")
                if known > 1 { print(errors.join(" ")) return -sum }
                continue
            }
        }
        let more = if n > 5 { print("large " + intText(n)) return n } else { n }
        sum += more
    }
    return sum + 100 * errors.len
}

fn main() {
    print(sumOf(["1", "x", "2"]) + sumOf(["4", "x", "y", "z", "5"]) + sumOf(["9"]))
    print(describe(State.Open))
    print(describe(State.Paid(5, "Ada")))
    print(double("21").getOr(0))
    match double("x") { Ok(n) { print(n) } Err(reason) { print(reason) } }
    print(firstLong(["a", "bc", "stop", "long word"], 5) + firstLong(["ab", "stop", "abcde"], 3) + firstLong([], 1))
    let orders = [Order { id: 1, state: State.Open }, Order { id: 2, state: State.Paid(7, "Bo"), note: Some("gift") }]
    let labels = orders.map(order => intText(order.id) + " " + match order.state { Open { "open" } Paid(at, by) { by } else { "?" } })
    for label in labels { print(label) }
    print(kept(orders[0], ["x"]).len + 10 * kept(orders[1], ["x"]).len)
    print(size(0) + size(2) + size(3) + size(4))
    // The parts settle the types of each other.
    let numbers = match orders[1].note { Some(note) { [note.len, 1] } None { [] } }
    print(toJson(numbers))
    let half = match "b" { "a" { 0.5 } "b" { 1.5 } else { 2.5 } }
    print(half + match orders.len { 2 { 0.25 } else { 0.0 } })
    let nested = match orders[1].state { Paid(at, by) { match by { "Bo" { if at > 5 { "late" } else { "early" } } else { "other" } } } else { "unpaid" } }
    print(nested)
    for _ in 0..2 { for _ in 0..2 { match orders[1].note { Some(_) { match orders[0].note { Some(_) { } None { print("_") } } } None { } } } }
    let _ = describe(State.Lost)
    let _ = double("4")
    print([5, 6].map(_ => 1).sum())
    print(match (orders.len) { 2 { let n = match (4) { 4 { 4 } else { 0 } } n + 1 } else { 0 } })
}
""")
        done = subprocess.run([app], capture_output=True, timeout=20)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(done.stdout.decode().splitlines(), ["x! y! z!", "large 9", "108",
            "open", "paid at 5 by Ada", "42", 'no number: expected an Int, found "x"', "long word!nonenone", "1 open", "2 Bo", "21",
            "nonefewtopmany", "[4,1]", "1.75", "late", "_", "_", "_", "_", "2", "5"])

    def test_named_functions_for_every_item(self):
        app = self.build("""record P { name: Text, n: Int }
enum E { A, B }
fn double(n: Int) -> Int { return n * 2 }
fn name(p: P) -> Text { return p.name }
fn big(p: P) -> Bool { return p.n > 2 }
fn odd(n: Int) -> Bool { return n % 2 == 1 }
fn make(n: Int) -> P { return P { name: "p" + intText(n), n: n } }
fn half(n: Int) -> Float { return toFloat(n) / 2.0 }
fn first<T>(xs: List<T>) -> T { return xs[0] }
fn e(n: Int) -> E { if n > 2 { return E.A } return E.B }
fn say(n: Int) -> Bool { print(n) return n < 2 }
fn whole(n: Int) -> Result<Int> { if n > 2 { return Err("big") } return Ok(n) }
fn main() {
    let xs = [1, 2, 3, 4, 5]
    print(toJson(xs.map(double)) + xs.map(intText).join(",") + toJson(xs.filter(odd)) + toJson(xs.map(half)))
    let ps = xs.map(make)
    print(ps.map(name).join(" ") + " " + ps.filter(big).map(name).join(" "))
    print(toJson([ps.any(big), ps.all(big), ps.filter(big).all(big), xs.any(odd)]))
    print([" a ", "b "].map(trim).join("|") + toJson([[1, 2], [3]].map(first)) + toJson(xs.map(e)))
    let none: List<Int> = []
    print(toJson([none.any(odd), none.all(odd)]) + intText(none.map(intText).len + none.filter(odd).len))
    var ys = xs
    ys = ys.map(double)
    ys = ys.filter(odd) + ys.map(double)
    print(toJson(ys) + toJson(xs))
    print(xs.all(say))
    print(xs.any(say))
    for r in [1, 3].map(whole) { match r { Ok(v) { print(v) } Err(reason) { print(reason) } } }
    print(ps.map(toJson)[4])
    print(memoryLive() < 2000)
}""")
        self.assertEqual(self.run_app(app), ["[2,4,6,8,10]1,2,3,4,5[1,3,5][0.5,1,1.5,2,2.5]", "p1 p2 p3 p4 p5 p3 p4 p5", "[true,false,true,true]",
                                            'a|b[1,3]["B","B","A","A","A"]', "[false,true]0", "[4,8,12,16,20][1,2,3,4,5]", "1", "2", "false", "1", "true", "1", "big",
                                            '{"name":"p5","n":5}', "true"])
        for call, message in [("[1].map(x.name)", b"map needs an expression such as map(item => item) or the name of a function"),
                              ("[1].filter(odd(1))", b"filter needs an expression such as filter(item => item == ...) or the name of a function"), ("[1].map()", b"map needs an expression"),
                              ("[1].filter(same)", b"filter needs a function from Int to Bool, same gives Int"), ("[1].map(none)", b"map needs a function with a result, none has none"),
                              ("[1].map(size)", b"wrong arguments to size: got (Int), it is declared as fn size(w: Text) -> Int"), ("[1].map(nothing)", b"unknown function: nothing"),
                              ('[P { name: "a" }].map(name)', b"name is a field, write map(item => item.name)"),
                              ("[1].forEach(same)", b"write a for loop"), ("[1].forEach(print)", b"unknown function: forEach, write a for loop"), ("[1].contains(odd)", b"odd is a function, a call is written odd(...)"), ("[1].every(odd)", b"unknown function: every, write all(item => item.price > 5)")]:
            source = self.source("record P { name: Text }\nfn odd(n: Int) -> Bool { return n % 2 == 1 }\nfn same(n: Int) -> Int { return n }\nfn none(n: Int) { print(n) }\nfn size(w: Text) -> Int { return w.len }\nfn main() { let r = " + call + " }")
            self.assertIn(message, self.cli("check", source, status=1).stderr, call)
        source = self.source("fn open(p: Text) -> Int uses files { return readFile(p).getOr(bytes(0)).len }\nfn count(ps: List<Text>) -> Int uses none { return ps.map(open).len }\nfn main() { print(1) }")
        self.assertIn(b"files", self.cli("check", source, status=1).stderr)

    def test_expressions_for_every_item(self):
        app = self.build("""enum State { Open, Paid, Lost }
record Line { price: Int, count: Int, weight: Float }
record Order { id: Int, owner: Text, state: State, note: Option<Text>, lines: List<Line> }
fn total(order: Order) -> Int { return order.lines.sum(line => line.price * line.count) }
fn sum(a: Int, b: Int) -> Int { return a - b }
fn count(xs: List<Int>) -> Int { return -xs.len }
fn main() {
    let pen = Line { price: 120, count: 3, weight: 0.5 }
    let book = Line { price: 1500, count: 1, weight: 1.25 }
    let desk = Line { price: 25000, count: 2, weight: 40.0 }
    let orders = [Order { id: 1, owner: "Ada", state: State.Paid, note: None, lines: [pen, book] },
        Order { id: 2, owner: "Bo", state: State.Open, note: Some("gift"), lines: [desk] },
        Order { id: 3, owner: "Cy", state: State.Lost, note: Some("fast"), lines: [] }]
    let limit = 1000
    print(orders.filter(order => total(order) > limit && order.id != 9).map(order => order.owner).join(" "))
    print(toJson([orders.any(o => o.lines.any(line => line.weight > 30.0)), orders.all(o => o.lines.len > 0), [].all(n => n > 1), orders.any(total(orders[0]) == 0 || limit == 0)].len))
    print(orders.sum(o => o.lines.sum(line => line.weight)))
    print(orders.sum(total) + orders.count(o => o.id > 1 || o.owner == "Ada"))
    print(orders.sortedBy(o => 0 - total(o)).map(o => o.id).map(intText).join("") + orders.sortedBy(o => o.state).map(o => o.owner).join(""))
    print(orders.map(o => o.note.getOr("no note of " + o.owner)).join("; "))
    print(orders.find(o => o.owner == "Bo").getOr(orders[0]).id * 10 + orders.find(o => o.owner == "Di").getOr(orders[0]).id)
    let grid = [[1, 2, 3], [4, 5, 6]]
    print(toJson(grid.map(row => row.map(cell => cell * limit + row.sum()))))
    print(count([1, 2]) + [5, 3].count(n => n > 4) + sum(9, 2) + [5, 3].sum())
    print([5, 3, 9].map(n => if n > 4 { "big" } else if n == 3 { "three" } else { "small" }).join(" "))
    print(parseInt("12").getOr(0) + parseInt("x").getOr(7) + if limit == 1 { 100 } else { 200 })
    print(orders.len + memoryLive() / 100000)
}""".replace("orders.any(total(orders[0]) == 0 || limit == 0)", "orders.any(o => total(o) == 0 || limit == 0)").replace("[].all(n => n > 1)", "emptyList<Int>().all(n => n > 1)"))
        self.assertEqual(self.run_app(app), ["Ada Bo", "4", "41.75", "51863", "213BoAdaCy", "no note of Ada; gift; fast", "21", "[[1006,2006,3006],[4015,5015,6015]]", "14", "big three big", "219", "3"])
        head = "record P { name: Text }\nfn main() { let limit = 3 let ps = [P { name: \"a\" }] let n = "
        for code, message in [("ps.map((p) => p.name)", b"one name without parentheses stands in front of =>, such as map(item => item.name)"),
                              ("ps.filter(p => p.name)", b"expected Bool, got Text"), ("ps.map(p => p.names)", b"unknown field names of P, it has name"),
                              ("ps.map(p => { return p.name })", b"return leaves the whole function and not only what stands behind =>, where the last line gives the value without return"),
                              ("ps.map(limit => 1)", b":2:69  E205  limit is the name of another variable of this function, choose a new one"),
                              ("ps.map(p => p.name, 3)", b"map takes one expression"), ("ps.sum(p => p.name)", b"sum adds Int or Float values, got Text"),
                              ("ps.sortedBy(p => p)", b"sortedBy needs Int, Float or Text values, got P"), ("limit.max(p => p)", b"=> stands where a function is needed: in an argument as in items.map(item => item.price), or for a variable, a field or a result with a type such as fn(Int) -> Int"),
                              ("if limit > 2 { 1 }", b"an if that gives a value needs an else"), ("if limit > 2 { 1 } else { ps }", b"expected Int, got List<P>"),
                              ("if limit > 2 { let a = 1 } else { 2 }", b"this part needs a value, so its last line has to be an expression"),
                              ("if limit > 2 { ps } else { ps }.len", b"put parentheses around the whole if whose value goes on"),
                              ('parseInt("1").getOr("0")', b"expected Int, got Text"), ("ps.reduce(p => 1)", b"E205  unknown function: reduce, write a for loop, or items.sum(item => item.price) for a sum"),
                              ("ps.reduce((a, b) => a)", b"write a for loop, or items.sum(item => item.price) for a sum"), ("ps.some(p => p.name == \"\")", b"unknown function: some, write any(item => item.price > 5)")]:
            self.assertIn(message, self.cli("check", self.source(head + code + " }"), status=1).stderr, code)

    def test_equality_of_every_type(self):
        app = self.build("""enum Payment { Cash Card(number: Text, fee: Int) Split(parts: List<Payment>) }
enum Color { Red Green }
record Point { x: Int, y: Int }
record Box { items: List<Int> }
record Named { name: Text }
record Deep { box: Box, point: Point, color: Color, note: Option<Text>, weight: Float }
record Chain { value: Int, next: Option<Chain> }
record Front { next: Option<Front>, value: Int }
record Tree { value: Int, children: List<Tree> }

fn deep(n: Int, weight: Float) -> Deep {
    return Deep { box: Box { items: [1, 2, n] }, point: Point { x: n, y: 2 }, color: Color.Green, note: Some("n" + intText(n)), weight: weight }
}

fn chain(n: Int, last: Int) -> Chain {
    var c = Chain { value: last, next: None }
    for i in 0..n { c = Chain { value: i, next: Some(c) } }
    return c
}

fn front(n: Int, last: Int) -> Front {
    var c = Front { next: None, value: last }
    for i in 0..n { c = Front { next: Some(c), value: i } }
    return c
}

fn tree(depth: Int, leaf: Int) -> Tree {
    if depth == 0 { return Tree { value: leaf, children: [] } }
    return Tree { value: depth, children: [tree(depth - 1, 1), tree(depth - 1, leaf)] }
}

fn table(names: List<Text>) -> Map<Text, List<Int>> {
    var m = emptyMap<Text, List<Int>>()
    for name in names { m.put(name, [name.len, 5]) }
    return m
}

fn same<T>(a: T, b: T) -> Bool { return a == b }

fn check(name: Text, got: Bool, wanted: Bool) { if got != wanted { print(name + " is wrong") } }

fn work() {
    check("lists", [1, 2, 3] == [1, 2, 3], true)
    check("lists differ", [1, 2, 3] == [1, 2, 4], false)
    check("lists shorter", [1, 2] == [1, 2, 4], false)
    check("not", [1, 2] != [1, 2, 4], true)
    check("texts", ["a", "bc"] == ["a", "b" + "c"], true)
    check("texts differ", ["a", "bc"] == ["a", "bd"], false)
    check("floats", [0.0, 1.5] == [-0.0, 1.5], true)
    let nan = 0.0 / 0.0
    let nans = [nan]
    check("nan", nans == nans, false)
    check("nan not", nans != nans, true)
    check("bools", [true, false] == [true, false], true)
    check("nested", [[1], [2, 3], []] == [[1], [2, 3], []], true)
    check("nested differ", [[1], [2, 3], []] == [[1], [2, 3], [1]], false)
    let a: Option<Int> = Some(5)
    let none: Option<Int> = None
    check("some", a == Some(5), true)
    check("some differ", a == Some(6), false)
    check("none", a == None, false)
    check("none is none", none == None, true)
    check("none not", none != None, false)
    check("some not none", a != None && a != Some(7), true)
    check("both none", none == none, true)
    check("left none", parseInt("5") == Ok(5), true)
    check("error", parseInt("x") == Ok(5), false)
    check("errors", parseInt("x") == parseInt("x"), true)
    check("err", parseInt("x") == Err("invalid integer"), parseInt("x") == Err("invalid integer"))
    check("cash", Payment.Cash == Payment.Cash, true)
    check("card", Payment.Card("41", 2) == Payment.Card("4" + "1", 2), true)
    check("card differ", Payment.Card("41", 2) == Payment.Card("41", 3), false)
    check("variants", Payment.Card("41", 2) == Payment.Cash, false)
    let split = Payment.Split([Payment.Cash, Payment.Card("1", 1), Payment.Split([])])
    check("split", split == Payment.Split([Payment.Cash, Payment.Card("1", 1), Payment.Split([])]), true)
    check("split differ", split == Payment.Split([Payment.Cash, Payment.Card("1", 1), Payment.Split([Payment.Cash])]), false)
    check("record", deep(3, 1.5) == deep(3, 1.5), true)
    check("record int", deep(3, 1.5) == deep(4, 1.5), false)
    check("record float", deep(3, 1.5) == deep(3, 1.25), false)
    let d = deep(3, nan)
    check("record nan", d == d, false)
    check("transparent", Box { items: [1] } == Box { items: [1] }, true)
    check("transparent differ", Box { items: [1] } == Box { items: [2] }, false)
    check("transparent text", Named { name: "a" } == Named { name: "a" } && Named { name: "a" } != Named { name: "b" }, true)
    check("transparent list", [Named { name: "a" }] == [Named { name: "a" }], true)
    check("maps", table(["a", "bc", "def"]) == table(["def", "a", "bc"]), true)
    check("maps differ", table(["a", "bc", "def"]) == table(["def", "a", "bd"]), false)
    check("maps smaller", table(["a", "bc", "def"]) == table(["def", "a"]), false)
    var gone = table(["a", "bc", "def", "x"])
    gone.remove("x")
    check("maps removed", gone == table(["a", "bc", "def"]) && table(["a", "bc", "def"]) == gone, true)
    gone.remove("bc")
    check("maps removed two", gone == table(["a", "bc", "def"]), false)
    var numbers = emptyMap<Int, Float>()
    numbers.put(5, 1.0)
    let copy = numbers
    check("map floats", numbers == copy, true)
    numbers.put(5, nan)
    check("map nan", numbers == numbers, false)
    check("empty list", emptyList<Point>() == [], true)
    check("not empty list", [Point { x: 1, y: 1 }] == [], false)
    let points = [Point { x: 1, y: 1 }]
    check("not empty", points != [], true)
    check("not empty points", points == [Point { x: 1, y: 1 }], true)
    check("generic", same([1], [1]) && same("a", "a") && same(Some(1), Some(1)) && !same(points, []), true)
    check("contains", points.contains(Point { x: 1, y: 1 }) && !points.contains(Point { x: 1, y: 2 }), true)
    check("contains option", [Some(1), None].contains(None) && ![Some(1)].contains(None) && [Some(1), None].contains(Some(1)), true)
    check("contains float", [1.5, 2.5].contains(2.5) && !nans.contains(nan), true)
    print([[1], [2]].indexOf([2]) * 10 + [[1], [2]].indexOf([3]) + [1.5, 2.5].indexOf(2.5))
    check("chain", chain(200000, 1) == chain(200000, 1), true)
    check("chain differ", chain(200000, 1) == chain(200000, 2), false)
    check("front", front(200000, 1) == front(200000, 1), true)
    check("front differ", front(200000, 1) == front(200000, 2), false)
    check("trees", tree(12, 5) == tree(12, 5), true)
    check("trees differ", tree(12, 5) == tree(12, 6), false)
    let t = tree(16, 5)
    check("same tree", t == t && !(t != t), true)
    check("group", [[1, 2], [3]].filter(xs => xs == [3]).len == 1, true)
    check("precedence", [1] == [1] && [2] == [2] || false, true)
    check("bytes", ["ab".asBytes()] == ["ab".asBytes()] && ["ab".asBytes()] != ["ac".asBytes()], true)
}

fn main() {
    work()
    assert(memoryLive() == 0, "memory stays")
    print("done")
}""")
        self.assertEqual(self.run_app(app), ["13", "done"])
        head = "record P { name: Text }\nfn main() { let ps = [P { name: \"a\" }] let m = emptyMap<Text, Int>() let _o = parseInt(\"1\") print("
        for code, message in [("ps < ps", b"List<P> has only the operators ==, != and +"), ("ps[0] + ps[0]", b"P has only the operators == and !="),
                              ("m - m", b"Map<Text, Int> has only the operators == and !="), ("ps == [1]", b"expected List<P>, got List<Int>"),
                              ("_o == 1", b"expected Result<Int>, got Int"), ("ps == ps[0]", b"expected List<P>, got P")]:
            self.assertIn(message, self.cli("check", self.source(head + code + ") }"), status=1).stderr, code)
        # A comparison needs no memory of its own unless parts have to wait.
        source = "record P { x: Int }\nfn same(a: List<Int>, b: List<Int>) -> Bool noalloc uses none { return a == b }\nfn main() { print(same([1], [1])) }"
        self.assertEqual(self.run_app(self.build(source)), ["true"])

    def forms_of_the_reference(self):
        """The forms in docs/reference.md, each with its parts: the value in front of the
        dot, the name, types, arguments, the result and the permission."""
        forms = []
        for row in (ROOT/"docs/reference.md").read_text().splitlines():
            if row.startswith("| `"):
                for form in re.findall("`([^`]+)`", row.split("|")[1]):
                    parts = re.fullmatch(r"(?:(\w+)\.)?(\w+)(<[^>]*>)?(?:\((.*)\))?(?: -> (\S.*?))?(?: uses (\w+(?:, \w+)*))?", form)
                    self.assertIsNotNone(parts, form)
                    forms.append((form, *parts.groups()))
        return forms

    def test_table_of_modules(self):
        """The guide names functions as they are: with the right number of arguments, and with a question mark when they can fail."""
        kinds = {}
        for path in (ROOT / "std").glob("*.duo"):
            for head in re.finditer(r"^fn (\w+)(?:<\w+>)?\(([^)]*)\)(?: -> ([^{]+?))?(?: uses [\w, ]+)? \{", path.read_text(encoding="utf8"), re.M):
                kinds[path.stem, head[1]] = head[2].count(":"), head[3] or ""
        table = (ROOT / "docs/ai-guide.md").read_text(encoding="utf8").split("| Module | Main functions |\n")[1].split("\n\n")[0].split("\n")[1:]
        self.assertGreater(len(table), 12)
        seen = 0
        for row in table:
            modules, functions = row.strip("| ").split(" | ", 1)
            for call in re.finditer(r"`(\w+)(?:<T>)?\(([^`]*)\)(\??)`", functions):
                found = [kinds[module, call[1]] for module in re.findall(r"`(\w+)`", modules) if (module, call[1]) in kinds]
                self.assertTrue(found, call[0])
                # Commas in a record, a list or a text separate no arguments.
                plain = re.sub(r"\{[^}]*\}|\[[^]]*\]|\"[^\"]*\"|\([^)]*\)", "x", call[2])
                self.assertEqual((len(plain.split(",")) if plain else 0, call[3] == "?"), (found[0][0], found[0][1].startswith("Result<")), call[0])
                seen += 1
        self.assertGreater(seen, 100)

    def test_reference_of_all_operations(self):
        """Every line of the reference compiles as it stands there and needs exactly its permission."""
        receivers = {"x": "Float", "text": "Text", "data": "Bytes", "items": "List<Text>", "numbers": "List<Int>",
                     "texts": "List<Text>", "m": "Map<Text, Int>", "option": "Option<Text>", "result": "Result<Text>", "color": "Color"}
        given = {"item => value": "item => item.len", "item => condition": "item => item.len > 1", "item => number": "item => item.len",
                 "item => key": "item => item.len", "handler": "answer", "messages": "hear", "job": "tidy", "work": "weigh"}
        def concrete(text):
            return re.sub(r"\b[TKV]\b", lambda m: {"T": "Text", "K": "Text", "V": "Int"}[m[0]], text or "")
        forms = self.forms_of_the_reference()
        self.assertGreater(len(forms), 200)
        lines = ["use http", "enum Color { Red Green }", "fn tidy() { }", "fn weigh(text: Text) -> Int { return text.len }",
                 "fn answer(request: Request) -> Response { return jsonResponse(200, request.path) }", "fn hear(message: Message) { }"]
        permissions = {}
        every = "console, args, files, input, workspace, executable, net, database, env, random, clock, connect, process"
        for i, (form, value, name, kinds, arguments, result, needs) in enumerate(forms):
            parameters = [f"{value}: {receivers[value]}"] if value else []
            # The dots stand for more values of any type.
            passed, more = [], arguments is not None and arguments.endswith(", ...")
            if more: arguments = arguments.removesuffix(", ...")
            for argument in re.split(r", (?=\w+(?:: | =>|$|, ))", arguments) if arguments else []:
                if ": " in argument:
                    parameters.append(concrete(argument))
                    passed.append(argument.split(":")[0])
                else: passed.append(given[argument])
            if more: passed += ["1", "true"]
            call = (value + "." if value else "") + name + concrete(kinds) + ("" if arguments is None else f"({', '.join(passed)})")
            head = f"fn use{i}({', '.join(parameters)})" + (f" -> {concrete(result)}" if result else "")
            lines.append(f"{head} uses {every} {{ {'return ' if result else ''}{call} }}")
            permissions[f"use{i}"] = needs.split(", ") if needs else []
        path = self.source("\n".join(lines) + f"\nfn main() uses {every} {{ }}\n", "reference")
        self.cli("check", path, "--all")
        found = {f["name"]: f["effects"] for f in json.loads(self.cli("explain", path, "--json").stdout)["functions"]}
        for name, needs in permissions.items():
            self.assertEqual(found[name], needs, forms[int(name[3:])][0])

    def test_links_in_documents(self):
        """Every relative link leads to a file or a heading, in the repository and in the package."""
        def headings(path):
            found = set()
            for line in re.sub(r"```.*?```", "", path.read_text(), flags=re.S).split("\n"):
                if re.match(r"#+ ", line):
                    text = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", line.lstrip("# ")).lower()
                    found.add(re.sub(r"[^\w\- ]", "", text).replace(" ", "-"))
            return found
        listed = subprocess.run([sys.executable, "-B", "-c", "import package; print(*package.contents(), sep='\\n')"], cwd=ROOT/"scripts", check=True, capture_output=True, text=True).stdout
        packed = {(ROOT/name).resolve() for name in listed.split("\n") if name}
        for page in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md"), ROOT/"portable/README.md"]:
            text = re.sub(r"`[^`\n]+`", "", re.sub(r"```.*?```", "", page.read_text(), flags=re.S))
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if re.match(r"[a-z]+:", target): continue
                name, _, heading = target.partition("#")
                to = (page.parent/name).resolve() if name else page
                self.assertTrue(to.exists(), f"{page.name}: {target}")
                if heading and to.suffix == ".md": self.assertIn(heading, headings(to), f"{page.name}: {target}")
                if page.resolve() in packed and to.is_file():
                    self.assertIn(to, packed, f"{page.name}: {target} is not in the package")

    def test_idle_worker_returns_its_memory(self):
        """A request that releases 40 MiB as its last step leaves nothing behind in a worker that waits."""
        code = """use http

fn answer(req: Request) -> Response {
    var parts = emptyList<Bytes>()
    for i in 0..40 { parts.push(bytes(1048576, i)) }
    let good = Response { body: intText(parts.len) }
    // The last use of the blocks comes after the answer is ready.
    if parts[39][5] == 77 { return Response { status: 500 } }
    return good
}

fn main() uses net, console {
    print(listen(0)?)
    serveHttp(answer, 1)
}"""
        with self.serving(code) as (port, server):
            for _ in range(3):
                link = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                link.request("GET", "/")
                self.assertEqual(link.getresponse().read(), b"40")
                link.close()
                # The runtime also trims within a request, but only once in a second.
                time.sleep(1.2)
                held = [int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{pid}/status").read_text())[1]) for pid in self.workers(server)]
                self.assertLess(max(held), 1024)

    def test_one_version_everywhere(self):
        version = self.cli("--version").stdout.decode().split()[1]
        self.assertEqual(self.cli().stdout.decode().split()[1], version)
        with Editor(DUO, self.dir, start=False) as e:
            self.assertEqual(e.ask("initialize", {})["serverInfo"]["version"], version)
        self.assertIn(f"/current/duoryn -> {version}\n", self.cli("install", self.dir / "root").stdout.decode())
        extension = json.loads((ROOT/"editors/vscode/package.json").read_text())["version"]
        self.assertEqual(extension, version.partition("-")[0])
        self.assertEqual((ROOT/"README.md").read_text().splitlines()[0], "# Duoryn " + version)
        # Only what is marked as not released may stand above the present version.
        news = re.findall(r"^## (\S+)\n+(.*)", (ROOT/"CHANGELOG.md").read_text(), re.M)
        above = news[:[name for name, _ in news].index(version)]
        self.assertEqual([name for name, first in above if first != "Not released yet."], [])

    def test_guide_for_subjects(self):
        """The guide shows chapters, the operations of a type, and what a word of another language means here."""
        def ask(word):
            text = self.cli("guide", word).stdout.decode()
            return text, re.findall(r"^#+ (.*)", re.sub(r"```.*?```", "", text, flags=re.S), re.M)
        language = (ROOT/"docs/language.md").read_text(encoding="utf8")
        self.assertEqual(ask("language")[0].strip(), language.strip())
        names = ask("reference")[0].splitlines()
        self.assertTrue({"use http", "print", "sortedBy", "testFolder"} <= set(names))
        self.assertEqual({form[2] for form in self.forms_of_the_reference()}, {name for name in names if not name.startswith("use ")})
        for word, heading in [("schedules", "Schedules"), ("schedule", "Schedules"), ("Parallel work", "Parallel work"),
                              ("async", "Parallel work"), ("import", "Files and names"), ("try", "Handling errors"),
                              ("struct", "Records and generics"), ("jwt", "Signed tokens"), ("tests", "Tests")]:
            text, headings = ask(word)
            self.assertIn(heading, headings, word)
        # A chapter ends in front of the next heading of its rank.
        text, headings = ask("schedules")
        start = language.index("### Schedules\n")
        self.assertEqual(text.strip(), language[start:language.index("\n### ", start)].strip())
        # All operations of a type, also by a name that it has elsewhere.
        for word, form in [("Text", "text.trim() -> Text"), ("string", "text.trim() -> Text"), ("array", "items.reversed() -> List<T>"),
                           ("dict", "m.has(key: K) -> Bool"), ("Result", "result.isOk() -> Bool"), ("double", "floor(x: Float) -> Float")]:
            self.assertIn(form, ask(word)[0].splitlines(), word)
        self.assertNotIn("activateSlot", ask("Text")[0])
        self.assertIn(b"no entry for zzz", self.cli("guide", "zzz", status=1).stderr)

    def test_reference_is_complete(self):
        known = set()
        for name in ["headers", "builtins", "bytes", "memory", "network", "files", "system", "calls", "workers", "maps", "each", "numbers", "aggregates", "parser", "ciphers"]:
            known |= set(re.findall(r'named\((?:id|callee), "(\w+)"\)', (ROOT/f"src/{name}.duo").read_text()))
        # Types, the ground floor of the modules tls and https, and what only the compiler itself uses.
        known -= set("""_ Bool Bytes Float Int List Map Option Result Text answerHandshakes bundledCode bundledCore alertConnection cipherSuites
            curveKey curveShared curveSign curveVerify edwardsKey edwardsSum edwardsVerify keepCertificates keptCertificates openBytes pemBlocks
            rsaPower rsaSecretPower sponge
            sealBytes secureConnection""".split())
        written = {form[2] for form in self.forms_of_the_reference()}
        self.assertEqual({n for n in known if not n.startswith("__")} - written, set())
        self.assertEqual({"map", "filter", "getOr", "keys", "writeFile", "print", "len", "name"} - written, set())

    def test_guide_command(self):
        page = (ROOT/"docs/ai-guide.md").read_bytes()
        self.assertEqual(self.cli("guide").stdout, page + b"\n")
        for form, value, name, *_ in self.forms_of_the_reference():
            if name in ("split", "min", "writeFile", "map", "serveHttp", "name", "get"):
                self.assertIn(form.encode() + b"\n    ", self.cli("guide", name).stdout)
        for module in sorted((ROOT/"std").glob("*.duo")):
            told = self.cli("guide", module.stem).stdout.decode()
            for name in re.findall(r"^(?:fn|record|enum|const) (\w+)", module.read_text(), re.M):
                self.assertRegex(told, rf"(?m)^(?:fn|record|enum|const) {name}\b")
            self.assertNotRegex(told, "(?m)^private")
        told = self.cli("guide", "isoTime").stdout.decode()
        self.assertIn("fn isoTime(millis: Int) -> Text    (use time)\n    Text such as 2026", told)
        self.assertIn(b"push is", self.cli("guide", "append").stdout.replace(b"append is push", b"push is"))
        self.assertIn(b"items.push(value: T)", self.cli("guide", "append").stdout)
        self.assertIn(b"base64    (use crypto)", self.cli("guide", "ase6").stdout)
        self.assertIn(b"every variant for an enum", self.cli("guide", "match").stdout)
        self.assertIn(b"no entry for qqqq", self.cli("guide", "qqqq", status=1).stderr)
        self.assertIn("no entry for ÿ".encode(), self.cli("guide", "ÿ", status=1).stderr)

    def test_files_replaced_as_a_whole(self):
        """writeFile, renameFile and deleteDir. tests/store_faults.py interrupts the first at every system call."""
        app = self.build("""fn show(what: Text, result: Result<Bool>) uses console {
            match result {
                Ok(value) { print(what + " " + toJson(value)) }
                Err(reason) { print(what + " " + reason) }
            }
        }

        fn main() uses files, console, args {
            let base = arg(0)
            show("new", writeFile(base + "/a", "one".asBytes()))
            show("again", writeFile(base + "/a", ("two" + "!".repeat(100000)).asBytes()))
            show("empty", writeFile(base + "/e", bytes(0)))
            show("folder", writeFile(base, "x".asBytes()))
            show("missing", writeFile(base + "/no/x", "x".asBytes()))
            show("nameless", writeFile("", "x".asBytes()))
            show("zero", writeFile("a\\u0000b", "x".asBytes()))
            show("link", writeFile(base + "/link", "x".asBytes()))
            show("mode", writeFile(base + "/mode", "new".asBytes()))
            show("rename", renameFile(base + "/a", base + "/b"))
            show("gone", renameFile(base + "/a", base + "/c"))
            show("over", renameFile(base + "/e", base + "/b"))
            show("full", deleteDir(base + "/dir"))
            show("renamed", renameFile(base + "/dir", base + "/other"))
            show("file", deleteFile(base + "/other/x"))
            show("deleted", deleteDir(base + "/other"))
            show("twice", deleteDir(base + "/other"))
            show("no folder", deleteDir(base + "/b"))
            show("onto a folder", renameFile(base + "/b", base))
            print(memoryLive())
        }
        """)
        base = self.dir/"replaced"
        (base/"dir").mkdir(parents=True)
        (base/"dir/x").write_text("x")
        (base/"link").symlink_to("mode")
        (base/"mode").write_text("old")
        (base/"mode").chmod(0o640)
        told = self.run_app(app, base)
        self.assertEqual(told[-1], "0")
        self.assertEqual([line.split(" ")[0] + ("+" if line.endswith(" true") else "") for line in told[:-1]],
                         ["new+", "again+", "empty+", "folder", "missing", "nameless", "zero", "link", "mode+", "rename+", "gone",
                          "over+", "full", "renamed+", "file+", "deleted+", "twice", "no", "onto"])
        self.assertIn(f"full the folder is not empty: {base}/dir", told)
        self.assertEqual((base/"mode").read_text(), "new")
        self.assertEqual((base/"mode").stat().st_mode & 0o7777, 0o640)
        self.assertEqual(sorted(p.name for p in base.iterdir()), ["b", "link", "mode"])
        self.assertEqual((base/"b").read_bytes(), b"")

    def test_default_values_of_fields(self):
        app = self.build("""use process

const LIMIT = 40
enum Level { Low as "low" High as "high" }

record Point { x: Int = 0, y: Int = -1 }
/// How the service starts.
record Config {
    host: Text = "localhost"
    port: Int as "p" = 8080
    name: Text
    tags: List<Text> = []
    origin: Point as "from" = Point { y: 5, x: LIMIT + 2 }
    note: Option<Text> = None
    level: Level = Level.High
    ratio: Float = 0.5
    sizes: List<Int> = [1, 2, 3].map(x => x * LIMIT)
    table: Map<Text, Int> = emptyMap<Text, Int>().put("a", 1)
    ready: Bool = true
    x: Int as "ex" = if LIMIT > 5 { 1 } else { 2 }
}
record Tags { items: List<Text> = ["none"] }
record Inner { tags: Tags = Tags {}, id: Int = made() }
record Outer { inner: Inner = Inner {}, list: List<Inner> = [] }
record Nested { config: Config = read("{\\"name\\":\\"inner\\"}"), id: Int }
record Only { value: Text = "v" + intText(LIMIT) }

fn made() -> Int { return 7 }

fn read(text: Text) -> Config {
    match fromJson<Config>(text) {
        Ok(c) { return c }
        Err(reason) { return Config { name: reason } }
    }
}

fn show(text: Text) {
    match fromJson<Nested>(text) {
        Ok(n) { print(toJson(n)) }
        Err(reason) { print(reason) }
    }
}

fn work() {
    let LIMIT2 = 3
    let x = 99
    let c = Config { name: "one" }
    print(toJson(c))
    print(toJson(Config { x: x, port: 1, name: "two", host: "h", tags: ["t"], note: Some("n") }))
    print(toJson(Point {}) + toJson(Point { y: 2 }) + toJson(Point { y: 2, x: 1 }))
    print(toJson(Outer {}))
    print(toJson(Outer { list: [Inner { id: 1 }] }))
    print(Only {}.value + Only { value: "w" }.value)
    print(toJson(read("{\\"name\\":\\"json\\",\\"ex\\":5}")))
    show("{\\"id\\":5}")
    show("{\\"id\\":\\"a\\"}")
    show("{\\"config\\":{\\"p\\":1},\\"id\\":5}")
    show("{\\"config\\":{\\"name\\":\\"n\\",\\"p\\":\\"x\\"},\\"id\\":5}")
    show("{\\"config\\":{\\"name\\":\\"n\\",\\"note\\":null,\\"from\\":{}},\\"id\\":5}")
    match fromJson<List<Outer>>("[{},{\\"inner\\":{\\"id\\":3}},{\\"list\\":[{},{\\"tags\\":{}}]}]") {
        Ok(list) { print(toJson(list)) }
        Err(reason) { print(reason) }
    }
    match fromJson<Tags>("{}") {
        Ok(t) { print(t.items[0]) }
        Err(reason) { print(reason) }
    }
    print(Point {} == Point { y: -1 })
    print(LIMIT2)
}

fn main() {
    work()
    assert(memoryLive() < 400, "memory stays " + intText(memoryLive()))
}""")
        shown = self.run_app(app)
        common = '"from":{"x":42,"y":5},"note":null,"level":"high","ratio":0.5,"sizes":[40,80,120],"table":{"a":1},"ready":true,'
        inner = '{"tags":{"items":["none"]},"id":'
        self.assertEqual(shown, ['{"host":"localhost","p":8080,"name":"one","tags":[],' + common + '"ex":1}',
                                 '{"host":"h","p":1,"name":"two","tags":["t"],' + common.replace("null", '"n"') + '"ex":99}',
                                 '{"x":0,"y":-1}{"x":0,"y":2}{"x":1,"y":2}', '{"inner":' + inner + '7},"list":[]}', '{"inner":' + inner + '7},"list":[' + inner + '1}]}', "v40w",
                                 '{"host":"localhost","p":8080,"name":"json","tags":[],' + common + '"ex":5}',
                                 '{"config":{"host":"localhost","p":8080,"name":"inner","tags":[],' + common + '"ex":1},"id":5}',
                                 "expected Int at /id, found a text", "missing value at /config/name", "expected Int at /config/p, found a text",
                                 '{"config":{"host":"localhost","p":8080,"name":"n","tags":[],' + common.replace('{"x":42,"y":5}', '{"x":0,"y":-1}') + '"ex":1},"id":5}',
                                 '[{"inner":' + inner + '7},"list":[]},{"inner":' + inner + '3},"list":[]},{"inner":' + inner + '7},"list":[' + inner + '7},' + inner + '7}]}]',
                                 "none", "true", "3"])
        # Names in a default value belong to the file of the record. A failure in it shows both places.
        main = self.sources("defaults", {"main.duo": "use config\nconst START = 1\nfn next() -> Int { return 100 }\nfn main() {\n    let other = config.Settings { name: \"n\" }\n    print(toJson(other))\n    print(toJson(config.Settings { name: \"n\", next: next() + START }))\n    config.fail(0)\n}",
                                          "config.duo": "use parts\nprivate const START = 5\nprivate fn next() -> Int { return START + 1 }\nrecord Settings { next: Int = next(), name: Text, parts: Int = parts.next(START) }\nrecord Bad {\n    x: Int = 5 / zero(1)\n}\nfn zero(n: Int) -> Int { return n - 1 }\nfn fail(n: Int) { print(Bad {}.x) }",
                                          "parts.duo": "fn next(n: Int) -> Int { return n * 2 }"})
        done = self.cli("run", main, status=1)
        self.assertEqual(done.stdout, b'{"next":6,"name":"n","parts":10}\n{"next":101,"name":"n","parts":10}\n')
        self.assertIn(b"config.duo:6: division by zero\n  called from config.duo:9\n  called from main.duo:8", done.stderr.replace(str(main.parent).encode() + b"/", b""))
        # Equal keys keep the order of their items, also both zeros.
        zeros = self.build("fn main() { print(toJson([3.0, -1.0, 2.0].sortedBy(x => x * 0.0))) }")
        self.assertEqual(self.run_app(zeros), ["[3,-1,2]"])

    def test_sums_of_texts(self):
        # A sum of several texts is one step. No part may see the changes of another one.
        app = self.build("""use crypto
record Box { t: Text, b: Bytes }
fn mark(t: Text) -> Text { return "<" + t + ">" }
fn main() {
    var t = "ab"
    let kept = t
    t += "1" + t + t + "2"
    print(t + " " + kept)
    t = t + mark(t) + intText(t.len) + ""
    print(t)
    t = "x" + t + "y" + t
    print(t.len)
    let long = "0123456789".repeat(40)
    var box = Box { t: "", b: bytes(0) }
    let before = box
    for i in 0..300 {
        box.t += long + "," + intText(i)
        box.b += ",".asBytes() + long.asBytes() + bytes(0)
        t = ""
        for k in 0..i % 20 { t += "é" + mark("") + intText(k) }
        assert(t.asBytes().len == i % 20 * 5 + max(0, i % 20 - 10), t)
    }
    print(box.t.len) print(box.b.len) print(hexText(sha256(box.t.asBytes())).slice(0, 8)) print(before.t.len + before.b.len)
    var b = "ab".asBytes()
    let part = b
    b = b + b
    b = b + b.take(1) + "x".asBytes()
    print(b.asText() + part.asText())
    let whole = ("a" + long).asBytes()
    var piece = whole.slice(1, 11)
    piece += whole.slice(11, 21) + piece
    print(piece.asText())
    print(memoryLive() < 400000)
}""")
        long = "0123456789" * 40
        text = "".join(long + "," + str(i) for i in range(300))
        self.assertEqual(self.run_app(app), ["ab1abab2 ab", "ab1abab2<ab1abab2>8", "40", str(len(text)), str(300 * 401), hashlib.sha256(text.encode()).hexdigest()[:8], "0",
                                            "ababaxab", "0123456789" * 3, "true"])

    def test_type_arguments(self):
        head = """record U { id: Int, name: Text }
record V { id: Int }
fn rows<T>(text: Text) -> Result<List<T>> { return fromJson<List<T>>(text) }
fn one<T>(text: Text) -> Option<T> { match rows<T>(text) { Ok(xs) { if xs.len > 0 { return Some(xs[0]) } } Err(e) { print(e) } } return None }
fn table<A, B>(b: B) -> Map<Text, A> { return emptyMap() }
fn first<T>(xs: List<T>) -> T { return xs[0] }
fn two<T>(a: T, b: T) -> T { return a }
"""
        app = self.build(head + """fn main() {
    let text = "[{\\"id\\":7,\\"name\\":\\"x\\"}]"
    match rows<U>(text) { Ok(us) { print(us[0].name) } Err(e) { print(e) } }
    match rows<V>("[{\\"id\\":8}]") { Ok(vs) { print(vs[0].id) } Err(e) { print(e) } }
    match rows<V>(text) { Ok(vs) { print(vs[0].id) } Err(e) { print("no V") } }
    match text.one<U>() { Some(u) { print(u.name + intText(u.id)) } None { print("none") } }
    print(first<Int>([5]) + table<Float, Int>(3).len + table<Float>(3).len)
    let users: Result<List<U>> = rows(text)
    match users { Ok(us) { print(us.len) } Err(e) { print(e) } }
    let word: Option<Text> = one("[\\"a\\"]")
    match word { Some(w) { print(w) } None { print("-") } }
    let first = 4
    print(first < 5)
}""")
        self.assertEqual(self.run_app(app)[:2], ["x", "8"])
        self.assertEqual(self.run_app(app)[3:], ["x7", "5", "1", "a", "true"])
        for body, message in [("let r = rows(\"[]\")", b"nothing tells the type T of rows, write rows<Type>(...)"), ("print(first<Text>([5]))", b"one type parameter stands for Text and for Int"),
                              ("print(first<Int, Int>([5]))", b"first has no further type parameter"), ("print(two(1, \"a\"))", b"one type parameter stands for Int and for Text"),
                              ("let r: Int = rows(\"[1]\")", b"nothing tells the type T of rows")]:
            self.assertIn(message, self.cli("check", self.source(head + "fn main() { " + body + " }"), status=1).stderr, body)

    def test_numbers_behind_texts(self):
        """A number goes right behind a text, for all lengths around its blocks, and nobody else who has the text or the number notices."""
        numbers = [0, 7, -7, 10, 99, 100, 12345678, 99999999, 100000000, -100000001, 9999999999999999, 10000000000000000, 2 ** 63 - 1, -2 ** 63]
        lengths = [*range(0, 70), *range(1960, 2060), *range(4060, 4110), 65530, 1000000]
        out = self.run_app(self.build("""use crypto
fn grown(start: Text, numbers: List<Int>) -> Text {
    var text = start + ""
    for n in numbers { text += intText(n) }
    return text
}
fn others(start: Text, n: Int) -> Text {
    var text = start + "."
    let before = text
    text += intText(n)
    let number = intText(n + 1)
    text += number
    let middle = text
    text += number
    text = text + intText(n + 2)
    return before + "|" + middle + "|" + number + "|" + text + "|" + ("x" + intText(n)) + "|" + ("" + intText(n))
}
fn main() uses console, args {
    var numbers = emptyList<Int>()
    for i in 0..parseInt(arg(0))? { numbers.push(parseInt(arg(i + 1))?) }
    for i in parseInt(arg(0))? + 1..argCount() {
        let start = "ab".repeat(parseInt(arg(i))?).slice(0, parseInt(arg(i))?)
        print(hexText(sha256(grown(start, numbers).asBytes())))
        print(hexText(sha256(others(start, -5).asBytes())))
    }
    var long = ""
    for i in 0..300000 { long += intText(i * i - 1000) }
    print(hexText(sha256(long.asBytes())))
}"""), len(numbers), *numbers, *lengths)
        def told(text): return hashlib.sha256(text.encode()).hexdigest()
        want = []
        for n in lengths:
            start = ("ab" * n)[:n]
            want.append(told(start + "".join(map(str, numbers))))
            want.append(told(f"{start}.|{start}.-5-4|-4|{start}.-5-4-4-3|x-5|-5"))
        want.append(told("".join(str(i * i - 1000) for i in range(300000))))
        self.assertEqual(out, want)

    def test_failed_and_stopped_jobs(self):
        """A job that dies after a long run starts at once, one that dies early waits, and the end of the server ends a pause."""
        code = """use http
fn say(name: Text) uses files, clock, args {
    match appendFile(arg(1), (name + " " + intText(monotonicNanos() / 1000000) + "\\n").asBytes()) { Ok(_n) { } Err(reason) { assert(false, reason) } }
}
fn long() uses files, clock, args {
    say("long")
    sleepMillis(1300)
    say("dies")
    assert(false)
}
fn short() uses files, clock, args {
    say("short")
    assert(false)
}
fn sleeper() uses files, clock, args {
    say("sleeps")
    sleepMillis(80000000)
    say("woken")
    sleepMillis(300)
    say("slept")
}
fn handle(req: Request) -> Response { return Response { status: 200, body: req.path } }
fn main() uses net, files, clock, args, console {
    runEvery(10, long)
    runEvery(10, short)
    runEvery(10, sleeper)
    print(listen(parseInt(arg(0))?)?)
    serveHttp(handle, 1, 30)
}"""
        told = self.dir / "told"
        with tempfile.TemporaryFile() as errors:
            with self.serving(code, str(told), errors=errors):
                end = time.time() + 20
                while (not told.exists() or min(told.read_text().count("dies"), told.read_text().count("short")) < 3) and time.time() < end: time.sleep(.02)
                stopped = time.monotonic() * 1000
            took = time.monotonic() * 1000 - stopped
        at = collections.defaultdict(list)
        for line in told.read_text().splitlines(): at[line.split()[0]].append(int(line.split()[1]))
        # A busy machine can only be later, so one quick start in three is enough.
        self.assertLess(min(b - a for a, b in zip(at["dies"], at["long"][1:])), 500)
        self.assertGreaterEqual(min(b - a for a, b in zip(at["short"], at["short"][1:])), 990)
        self.assertEqual([len(at[name]) for name in ("sleeps", "woken", "slept")], [1, 1, 1])
        self.assertGreaterEqual(at["woken"][0], int(stopped))
        self.assertGreaterEqual(at["slept"][0] - at["woken"][0], 300)
        self.assertLess(took, 5000)

    def test_jobs_beside_the_server(self):
        code = r'''use http
use web
fn tick() uses net { for s in sockets("room") { sendSocket(s, "tick") } addCounter("ticks", 1) }
fn broken() uses net { addCounter("broken", 1) assert([1, 2].len == 3, "no luck") }
fn slow() uses clock, files, args { sleepMillis(600) match appendFile(arg(1), "done ".asBytes()) { Ok(added) { } Err(reason) { assert(false, reason) } } }
fn handle(req: Request) -> Response uses net {
    if req.path == "/ws" && openSocket(req, "room") { return Response { status: 200, contentType: "", body: "hello" } }
    if req.path == "/die" { assert(false) }
    return jsonResponse(200, readCounters().sorted().join(" "))
}
fn main() uses net, clock, files, args, console { runEvery(20, tick) runEvery(300, broken) runEvery(900, slow) print(listen(parseInt(arg(0))?)?) serveHttp(handle, 2, 30, message) }
fn message(m: Message) uses net { sendSocket(m.socket, m.data) }'''
        done = Path(self.dir) / "done"
        done.touch()
        begun = time.monotonic()

        def runs(pause):
            """How often a job with this pause can have started. A busy machine starts it less often."""
            return range(1, int((time.monotonic() - begun) / pause) + 2)
        with tempfile.TemporaryFile() as errors:
            with self.serving(code, str(done), errors=errors) as (port, proc):
                def ask(path="/"):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as answer: return answer.read().decode()

                def count(name): return int(re.search(name + r" (\d+)", ask())[1])
                with socket.create_connection(("127.0.0.1", port), timeout=5) as client, client.makefile("rb") as stream:
                    client.sendall(b"GET /ws HTTP/1.1\r\nHost: a\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
                    self.assertIn(b"101", b"".join(iter(stream.readline, b"\r\n")))
                    self.assertEqual(stream.read(7), b"\x81\x05hello")
                    for _ in range(5): self.assertEqual(stream.read(6), b"\x81\x04tick")
                with self.assertRaises(urllib.error.HTTPError): ask("/die")
                # A worker or the process of a job may just be on its way.
                end = time.time() + 5
                while len(self.workers(proc)) != 5 and time.time() < end: time.sleep(.01)
                self.assertEqual(len(self.workers(proc)), 5)
                # The second run of the slow job starts after 900 ms.
                time.sleep(max(0, 1.1 - (time.time() - done.stat().st_mtime + .6)))
                end = time.time() + 10
                while count("ticks") <= 20 and time.time() < end: time.sleep(.05)
                self.assertGreater(count("ticks"), 20)
                self.assertIn(count("broken"), runs(.3))
                started = time.time()
            self.assertLess(time.time() - started, 3)
            errors.seek(0)
            text = errors.read()
        self.assertIn(b"no luck", text)
        self.assertIn(b"  while running broken\n", text)
        # Every run that had started came to its end.
        self.assertIn(done.read_text().count("done"), runs(.9))
        for wrong, reason in (("runEvery(5, main)", None), ("runEvery(5, takes)", b"without parameters and result"), ("runEvery(5, gives)", b"without parameters and result"), ("runEvery(5, unknown)", b"unknown function: unknown"), ("runEvery(5, 7)", b"without parameters and result, such as cleanUp or () => ..."), ("setInterval(5, tick)", b"runEvery")):
            src = self.source(f"fn takes(n: Int) {{ }}\nfn gives() -> Int {{ return 1 }}\nfn tick() {{ }}\nfn main() uses net {{ {wrong} }}")
            result = self.cli("check", src, status=1 if reason else 0)
            if reason: self.assertIn(reason, result.stderr)
        self.assertIn(b"expected a pause", self.cli("run", self.source("fn tick() { }\nfn main() uses net { runEvery(0, tick) }"), status=1).stderr)

    def test_job_example(self):
        """A stored message reaches its receiver, and a refused one waits for the next attempt."""
        app = Path(self.dir) / "jobs"
        self.cli("build", ROOT / "examples/jobs.duo", "-o", app)
        self.cli("lint", ROOT / "examples/jobs.duo")
        seen = queue.Queue()

        class Hook(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                seen.put(body)
                self.send_response(500 if body == b"bad" else 204)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args): pass

        hook = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hook)
        threading.Thread(target=hook.serve_forever, daemon=True).start()
        self.addCleanup(hook.server_close)
        self.addCleanup(hook.shutdown)
        store = Path(self.dir) / "outbox.db"
        with subprocess.Popen([app, "0", store, f"http://127.0.0.1:{hook.server_address[1]}/hook"], env={**os.environ, "OUTBOX_KEY": "secret"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                address = proc.stdout.readline().decode().strip()
                ids = {}
                for text in (b"tea", b"bad", b"milk"):
                    with urllib.request.urlopen(address + "/messages", data=text, timeout=5) as answer:
                        self.assertEqual(answer.status, 202)
                        ids[text] = json.load(answer)["id"]
                self.assertEqual(sorted(seen.get(timeout=5) for _ in range(3)), [b"bad", b"milk", b"tea"])
                line = proc.stderr.readline().decode()
                self.assertEqual(line, f"message {ids[b'bad']}, attempt 1: status 500\n")
                for key, status in ((None, 404), ("Bearer ", 404), ("Bearer wrong", 404), ("Bearer secret", 200)):
                    ask = urllib.request.Request(address + "/failed", headers={"Authorization": key} if key else {})
                    try:
                        with urllib.request.urlopen(ask, timeout=5) as answer:
                            self.assertEqual((status, answer.read()), (200, b"[]"))
                    except urllib.error.HTTPError as refused:
                        self.assertEqual(refused.code, status)
                        refused.close()
            finally:
                proc.terminate()
                self.assertEqual(proc.wait(timeout=12), 0)
        left = self.run_app(self.build('''use jobs
fn main() uses database, args, console, clock {
    let queue = JobQueue { store: arg(0), name: "deliver" }
    print(toJson(countJobs(queue).getOr(JobCounts {})))
    for key in dbKeys(arg(0), "", "", 10).getOr([]) {
        let job = fromJson<Job>(dbGet(arg(0), key)?.getOr("")).getOr(Job { payload: "" })
        print(job.id + " " + job.payload + " " + job.error + " " + intText(job.attempt) + " " + intText((job.runAt - job.createdAt) / 1000))
    }
}'''), store)
        self.assertEqual(left[0], '{"waiting":1,"due":0,"running":0,"failed":0,"oldest":0}')
        self.assertEqual(len(left), 2)
        self.assertRegex(left[1], r'^%s "bad" status 500 1 (30|[345]\d|60)$' % ids[b"bad"])

    def test_later_operations_give_way(self):
        """A program keeps its own functions with the names of operations that came later."""
        app = self.build('''use jobs
fn wake(n: Int) -> Int { return n }
fn wakeOn(n: Int) -> Int { return n }
fn stopping() -> Int { return 3 }
fn timeLimit(n: Int) -> Text { return "mine" }
fn dbChange(n: Int) -> Int { return n }
fn sendSome(n: Int) -> Int { return n }
fn waitConnections(n: Int) -> Int { return n }
fn main() uses console, args, database, clock, random {
    let queue = JobQueue { store: arg(0), name: "mail" }
    print(addJob(queue, Job { payload: "1" }).getOr("").len)
    match takeJob(queue).getOr(None) {
        Some(job) { print(doneJob(queue, job) == Ok(true)) }
        None { print("none") }
    }
    print(wake(1) + wakeOn(2) + stopping() + dbChange(4) + sendSome(5) + waitConnections(6))
    print(timeLimit(7))
}''')
        self.assertEqual(self.run_app(app, Path(self.dir) / "jobs.db"), ["36", "true", "21", "mine"])

    def test_cron_expressions(self):
        """tests/cron_fuzz.py compares many more with a model, but not the ends of time and the texts of the errors."""
        cases = [
            ("0 0 */2 * *", "UTC", "2026-01-01", "2026-01-03T00:00:00.000Z 2026-01-05T00:00:00.000Z"),
            ("30 2 * * *", "Europe/Berlin", "2026-03-28T12:00Z", "2026-03-29T01:00:00.000Z 2026-03-30T00:30:00.000Z"),
            ("30 2 * * *", "Europe/Berlin", "2026-10-24T12:00Z", "2026-10-25T00:30:00.000Z 2026-10-26T01:30:00.000Z"),
            ("30 2-2/9 * * *", "Europe/Berlin", "2026-10-25T00:30Z", "2026-10-26T01:30:00.000Z 2026-10-27T01:30:00.000Z"),
            ("*/30 2 * * *", "Europe/Berlin", "2026-10-25T00:00Z", "2026-10-25T00:30:00.000Z 2026-10-25T01:00:00.000Z"),
            ("0 9 13 * FRI", "UTC", "2026-01-09T09:00Z", "2026-01-13T09:00:00.000Z 2026-01-16T09:00:00.000Z"),
            (" @Weekly\t", "UTC", "2026-01-01", "2026-01-04T00:00:00.000Z 2026-01-11T00:00:00.000Z"),
            ("0 0 29 feb *", "UTC", "2096-03-01", "2104-02-29T00:00:00.000Z 2108-02-29T00:00:00.000Z"),
            ("0 0 30 2 *", "UTC", "2026-01-01", "never"),
            ("* * * * *", "America/New_York", "9999-12-31T23:58:30Z", "9999-12-31T23:59:00.000Z never"),
            ("0 0 1 1 *", "UTC", "9999-01-01", "never"),
            ("* * * * *", "America/New_York", 2 ** 63 - 1, "never"),
            ("0 0 1 1 *", "UTC", -2 ** 63, "0001-01-01T00:00:00.000Z 0002-01-01T00:00:00.000Z"),
            ("0 0 1 1 *", "America/New_York", -2 ** 63, "0001-01-01T04:56:02.000Z 0002-01-01T04:56:02.000Z"),
            ("* * * *", "UTC", 0, "a cron expression has five fields, not 4: * * * *"),
            ("@reboot", "UTC", 0, "a cron expression has five fields, not 1: @reboot"),
            ("60 * * * *", "UTC", 0, "minute: 60 is not from 0 to 59"),
            ("0 24 * * *", "UTC", 0, "hour: 24 is not from 0 to 23"),
            ("0 0 0 * *", "UTC", 0, "day of the month: 0 is not from 1 to 31"),
            ("0 0 * juli *", "UTC", 0, "month: expected a number, not juli"),
            ("0 0 * * fri-mon", "UTC", 0, "day of the week: fri-mon runs backwards"),
            ("*/0 * * * *", "UTC", 0, "minute: the step must be a number from 1, not 0"),
            ("1-2-3 * * * *", "UTC", 0, "minute: cannot read 1-2-3"),
            ("1, * * * *", "UTC", 0, "minute: expected a number, not nothing"),
            ("99999999999999999999 * * * *", "UTC", 0, "minute: expected a number, not 99999999999999999999"),
        ]
        app = self.build("""use cron
use time
record Case { text: Text, zone: Text, after: Int }
fn runs(c: Case) -> Result<Text> uses files {
    let rule = parseCron(c.text)?
    let zone = timeZone(c.zone)?
    return Ok(match nextRun(rule, zone, c.after) {
        Some(one) { isoTime(one) + " " + match nextRun(rule, zone, one) { Some(two) { isoTime(two) } None { "never" } } }
        None { "never" }
    })
}
fn main() uses args, files, console {
    for c in fromJson<List<Case>>(arg(0)).getOr([]) { print(match runs(c) { Ok(text) { text } Err(reason) { reason } }) }
}""")
        epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
        def millis(when):
            if isinstance(when, int): return when
            when = datetime.datetime.fromisoformat(when.replace("Z", "+00:00"))
            return (when.replace(tzinfo=when.tzinfo or datetime.timezone.utc) - epoch) // datetime.timedelta(milliseconds=1)
        asked = json.dumps([{"text": text, "zone": zone, "after": millis(after)} for text, zone, after, _ in cases])
        for case, answer in zip(cases, self.run_app(app, asked), strict=True): self.assertEqual(answer, case[3], case)

    # Every way that a job can take, one after the other. The module for a store
    # file and the one for PostgreSQL have to print the same.
    JOBS = r'''record Order { id: Int }
fn show(what: Text, r: Result<Bool>) uses console { print(what + " " + (match_(r))) }
fn match_(r: Result<Bool>) -> Text { match r { Ok(yes) { if yes { return "yes" } return "no" } Err(reason) { return reason } } }
fn next(queue: JobQueue) -> Job uses EFFECTS, clock, random, console {
    match takeJob(queue) {
        Ok(found) {
            match found {
                Some(job) { print(job.payload + " attempt " + intText(job.attempt) + " after <" + job.error + ">") return job }
                None { print("none") }
            }
        }
        Err(reason) { print(reason) }
    }
    return Job { payload: "" }
}
fn counts(queue: JobQueue) uses EFFECTS, clock, random, console { let c = countJobs(queue).getOr(JobCounts { waiting: -1 }) print(toJson([c.waiting, c.due, c.running, c.failed])) }
fn main() uses args, console, EFFECTS, clock, random {
    start()
    let queue = JobQueue { PLACE, name: "mail", attempts: 2, delay: 1000000 }
    let other = JobQueue { PLACE, name: "mail/2" }
    counts(queue)
    print(next(queue).id)
    let first = addJob(queue, Job { payload: toJson(Order { id: 1 }), key: "a" }).getOr("")
    print(addJob(queue, Job { payload: "2", key: "a" }) == Ok(first))
    print(addJob(other, Job { payload: "3", key: "a" }) == Ok(first))
    print(addJob(queue, Job { payload: "4", runAt: unixMillis() + 100000 }) == Ok(""))
    counts(queue)
    // The first attempt fails, the second one after a restart by hand.
    let one = next(queue)
    print(fromJson<Order>(one.payload) == Ok(Order { id: 1 }))
    print(one.heldUntil - unixMillis() > 60000)
    counts(queue)
    show("failed", finishJob(queue, one, Err<Int>("no answer")))
    show("again", doneJob(queue, one))
    print(next(queue).id)
    counts(queue)
    // Take it out and add it once more, with the same key.
    show("removed", removeJob(queue, first))
    let second = addJob(queue, Job { payload: "5", key: "a" }).getOr("")
    print(second != first)
    let two = next(queue)
    show("released", releaseJob(queue, two))
    let three = next(queue)
    show("kept", keepJob(queue, three))
    show("dropped", dropJob(queue, three, "never"))
    print(addJob(queue, Job { payload: "6", key: "a" }) != Ok(second))
    show("done", finishJob(queue, next(queue), Ok("fine")))
    print(failedJobs(queue, 10).getOr([]).map(job => job.payload + " " + job.error + "<" + job.key + ">").join(";"))
    show("restarted", restartJob(queue, second))
    show("not there", restartJob(queue, second))
    let four = next(queue)
    show("retry", retryJob(queue, four, "later", 0))
    show("second", failJob(queue, next(queue), "too often"))
    counts(queue)
    counts(JobQueue { PLACE, name: "" })
    print(failedJobs(JobQueue { PLACE, name: "" }, 10).getOr([]).map(job => job.name + " " + job.error).join(";"))
    // Together with data of the program, and many at once.
    show("both", both(queue))
    show("seven", doneJob(queue, next(queue)))
    print(addJobs(queue, [Job { payload: "8" }, Job { payload: "9", key: "k" }, Job { payload: "10", key: "k" }]).getOr([]).len)
    counts(queue)
    show("no name", Err<Bool>(textError(addJob(JobQueue { PLACE, name: "" }, Job { payload: "1" }))))
    show("too long", Err<Bool>(textError(addJob(queue, Job { payload: "x".repeat(1048577) }))))
    // A schedule starts with its next time. The ones that were missed become one job.
    let plans = JobQueue { PLACE, name: "plans" }
    let night = Job { payload: "11" }
    show("new", scheduleJob(plans, "0 3 * * *", "Europe/Berlin", night))
    show("three days", past(plans, 259200000))
    show("came up", scheduleJob(plans, "0 3 * * *", "Europe/Berlin", night))
    show("only once", scheduleJob(plans, "0 3 * * *", "Europe/Berlin", night))
    let six = next(plans)
    let zone = timeZone("Europe/Berlin").getOr(Zone { name: "" })
    print(localTime(zone, six.createdAt).slice(10, 23) + " " + six.key)
    // Two at the same time never, and the next one after the first.
    show("two days", past(plans, 172800000))
    show("still running", scheduleJob(plans, "0 3 * * *", "Europe/Berlin", night))
    show("done", doneJob(plans, six))
    show("afterwards", scheduleJob(plans, "0 3 * * *", "Europe/Berlin", night))
    counts(plans)
    show("never", scheduleJob(plans, "0 0 30 2 *", "UTC", night))
    show("where", scheduleJob(plans, "@daily", "Europe/Bern", night))
    show("what", scheduleJob(plans, "0 61 * * *", "UTC", night))
}
fn textError(r: Result<Text>) -> Text { match r { Ok(_e) { return "" } Err(reason) { return reason } } }'''
    JOBS_PRINT = """[0,0,0,0]
none

true
false
false
[2,1,0,0]
{"id":1} attempt 1 after <>
true
true
[1,0,1,0]
failed yes
again no
none

[2,0,0,0]
removed yes
true
5 attempt 1 after <>
released yes
5 attempt 1 after <>
kept yes
dropped yes
true
6 attempt 1 after <>
done yes
5 never<>
restarted yes
not there no
5 attempt 1 after <never>
retry yes
5 attempt 2 after <later>
second yes
[1,0,0,1]
[2,1,0,1]
mail too often
both yes
7 attempt 1 after <>
seven yes
3
[3,2,0,1]
no name a queue needs a name
too long the payload of a job has 1048577 bytes, and maxBytes of its queue allows 1048576
new no
three days yes
came up yes
only once no
11 attempt 1 after <>
T03:00:00.000 0 3 * * * Europe/Berlin
two days yes
still running no
done yes
afterwards yes
[1,1,0,0]
never this schedule never comes up: 0 0 30 2 *
where unknown time zone: Europe/Bern
what hour: 61 is not from 0 to 23"""

    def test_jobs_in_a_store(self):
        app = self.build(r'''use jobs
use time
fn start() {}
fn past(queue: JobQueue, millis: Int) -> Result<Bool> uses database {
    let places = dbKeys(queue.store, "jobs/slot/", "", 100)?
    for place in places {
        let text = dbGet(queue.store, place)?.getOr("")
        dbPut(queue.store, place, intText(parseInt(text)? - millis))?
    }
    return Ok(places.len == 1)
}
// Together with data of the program in one commit.
fn both(queue: JobQueue) -> Result<Bool> uses database, clock, random {
    if jobEntry(queue, Job { payload: "", key: "x" }) != Err("a job with a key needs addJob") { return Ok(false) }
    let entry = jobEntry(queue, Job { payload: "7" })?
    return dbBatch(queue.store, ["order", entry.key], ["seven", entry.text])
}
''' + self.JOBS.replace("PLACE", "store: arg(0)").replace("EFFECTS", "database, files"))
        self.assertEqual(self.run_app(app, Path(self.dir) / "jobs.db"), self.JOBS_PRINT.split("\n"))

    def test_changes_under_several_conditions(self):
        """Two processes move money between the same accounts, and none of it is lost."""
        app = self.build("""fn amount(name: Text) -> Result<Int> uses database { return parseInt(dbGet("bank.db", name)?.getOr("")) }
// Read both accounts and write them back, as long as both still have the text that was read.
fn move(seed: Int) -> Result<Int> uses database {
    let names = ["ada", "bo", "cy"]
    var again = 0
    var i = 0
    while i < 60 {
        let from = names[(i + seed) % 3]
        let to = names[(i * 2 + seed + 1) % 3]
        if from != to {
            let a = amount(from)?
            let b = amount(to)?
            if !dbChange("bank.db", [from, to], [Some(intText(a)), Some(intText(b))], [from, to], [Some(intText(a - i)), Some(intText(b + i))])? {
                again += 1
                continue
            }
        }
        i += 1
    }
    return Ok(again)
}
fn show(done: Result<Bool>) { match done { Ok(yes) { print(yes) } Err(reason) { print(reason) } } }
fn main() uses database, console, args {
    if arg(0) == "start" {
        dbBatch("bank.db", ["ada", "bo", "cy"], ["1000", "1000", "1000"])?
        return
    }
    if arg(0) != "end" {
        print(move(parseInt(arg(0))?)?)
        return
    }
    print(amount("ada")? + amount("bo")? + amount("cy")?)
    show(dbChange("bank.db", ["new", "ada"], [None, Some("x")], ["new"], [Some("1")]))
    show(dbChange("bank.db", ["new"], [None], ["new"], [Some("1")]))
    show(dbChange("bank.db", ["new"], [None], ["new"], [Some("2")]))
    show(dbChange("none.db", ["new"], [Some("a")], ["new"], [Some("2")]))
    show(dbChange("bank.db", [], [], ["new"], [Some("2")]))
    show(dbChange("bank.db", ["a", "b"], [None], ["new"], [Some("2")]))
}""")
        self.run_app(app, "start")
        movers = [subprocess.Popen([app, str(seed)], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for seed in range(4)]
        again = 0
        for mover in movers:
            out, err = mover.communicate(timeout=60)
            self.assertEqual((mover.returncode, err), (0, b""))
            again += int(out)
        self.assertGreater(again, 0)
        lists = "expected equal nonempty lists of known keys and their texts"
        self.assertEqual(self.run_app(app, "end"), ["3000", "false", "true", "false", "false", lists, lists])

    def test_jobs_added_together_keep_their_order(self):
        source = """use jobs
fn main() uses database, clock, random, console {
    for round in 0..20 {
        let queue = JobQueue { store: "jobs.db", name: "n" + intText(round) }
        var many = emptyList<Job>()
        for i in 0..30 { many.push(Job { payload: intText(i), id: if i % 7 == 3 { "own " + intText(i) } else { "" } }) }
        let ids = addJobs(queue, many)?
        var last = -1
        for _ in 0..30 {
            let job = takeJob(queue)?.getOr(Job { payload: "" })
            let n = parseInt(job.payload)?
            assert(ids[n] == job.id)
            if n % 7 != 3 {
                assert(n > last, "job " + intText(n) + " came behind " + intText(last))
                last = n
            }
        }
        assert(takeJob(queue)?.isNone())
    }
    print("in order")
}
"""
        self.assertEqual(self.cli("run", self.source(source)).stdout, b"in order\n")

    def test_jobs_and_a_clock_that_somebody_sets(self):
        app = self.build(r"""use jobs
use jobrules
fn queue() -> JobQueue { return JobQueue { store: "jobs.db", name: "mail", timeout: 60000 } }
// What the entry looks like when the wall clock jumps by this many milliseconds, forward or back.
fn jump(id: Text, millis: Int, ticks: Int) -> Result<Bool> uses database {
    for key in dbKeys("jobs.db", "jobs/due/", "", 100)? {
        if key.contains("/" + id) {
            let text = dbGet("jobs.db", key)?.getOr("")
            var job = fromJson<Job>(text)?
            job.heldUntil -= millis
            if ticks != 0 { job.heldTicks += ticks }
            let from = key.indexOf("/" + id) - 13
            return dbChange("jobs.db", key, Some(text), [key, key.slice(0, from) + intText(job.heldUntil) + key.slice(from + 13)], [None, Some(toJson(job))])
        }
    }
    return Ok(false)
}
fn main() uses database, files, clock, random, console {
    let id = addJob(queue(), Job { payload: "1", key: "k" })?
    let first = takeJob(queue())?.getOr(Job { payload: "none" })
    print(first.attempt)
    // The clock goes forward by an hour. The attempt still has its minute, so nobody else gets the job.
    print(jump(id, 3600000, 0)? && takeJob(queue())?.isNone())
    let counts = countJobs(queue())?
    print(counts.running * 10 + counts.waiting)
    print(keepJob(queue(), first)?)
    // The clock goes back by a day.
    print(jump(id, 86400000, 0)? && keepJob(queue(), first)?)
    // After a restart of the computer its other clock says nothing.
    print(jump(id, 3600000, 9000000)?)
    let second = takeJob(queue())?.getOr(Job { payload: "none" })
    print(second.attempt)
    print(doneJob(queue(), first)?)
    print(doneJob(queue(), second)?)
    let all = JobQueue { store: "jobs.db", name: "" }
    match takeJob(all) { Ok(_) { print("wrong") } Err(reason) { print(reason) } }
}""")
        self.assertEqual(self.run_app(app), ["1", "true", "10", "true", "true", "true", "2", "false", "true", "a queue needs a name"])

    def test_schedule_and_program_add_the_same_job(self):
        app = self.build(r"""use jobs
fn queue() -> JobQueue { return JobQueue { store: "jobs.db", name: "mail" } }
fn until(time: Int) uses clock { while unixMillis() < time {} }
fn main() uses database, files, clock, random, console, args {
    let job = Job { payload: "1", key: "k" }
    let first = parseInt(arg(1))?
    if arg(0) == "add" {
        for i in 0..150 {
            // Sometimes just before the schedule, sometimes with it or just after it
            until(first + 12 * i + 6 + i % 3)
            addJob(queue(), job)?
        }
        return
    }
    scheduleJob(queue(), "* * * * *", "UTC", job)?
    let slot = dbKeys("jobs.db", "jobs/slot/", "", 10)?[0]
    var most = 0
    var added = 0
    for i in 0..150 {
        until(first + 12 * i)
        let jobs = dbKeys("jobs.db", "jobs/due/", "", 10)?
        most = max(most, jobs.len)
        for place in jobs { dbDelete("jobs.db", place)? }
        dbDelete("jobs.db", "jobs/key/\"mail\"/k")?
        dbPut("jobs.db", slot, intText(unixMillis() - 120000))?
        until(first + 12 * i + 7)
        if scheduleJob(queue(), "* * * * *", "UTC", job)? { added += 1 }
    }
    print(most)
    print(added > 0 && added < 150)
}""")
        begin = str(int(time.time() * 1000) + 100)
        other = subprocess.Popen([app, "add", begin], cwd=self.dir, stderr=subprocess.PIPE)
        self.assertEqual(self.run_app(app, "schedule", begin), ["1", "true"])
        self.assertEqual((other.communicate(timeout=20)[1], other.returncode), (b"", 0))

    def test_jobs_in_postgres(self):
        if not postgres_server.tools(): self.skipTest("needs an installed PostgreSQL server")
        app = self.build(r'''use pgjobs
use postgres
use time
const DB: Postgres uses args = postgresAt(arg(0)).getOr(Postgres { host: "", user: "", database: "" })
fn past(queue: JobQueue, millis: Int) -> Result<Bool> uses connect, files, clock, random {
    let rows = pgQuery(queue.db, "update duoryn_jobs set run_at = run_at - $1::int8 where state = 'slot'", [Some(intText(millis))])?
    return Ok(rows.affected == 1)
}
fn start() uses args, connect, files, clock, random {
    let queue = JobQueue { db: DB, name: "mail" }
    let missing = textOf(countJobs(queue))
    assert(missing.startsWith("42P01 relation \"duoryn_jobs\" does not exist") && missing.endsWith(", createJobs(queue) makes the table"))
    assert(textOf(createJobs(JobQueue { db: DB, name: "mail", table: "a;b" })) == "invalid name of a table: a;b")
    assert(createJobs(queue) == Ok(true) && createJobs(queue) == Ok(true))
    assert(isOk(pgQuery(DB, "create schema other", [])))
    let there = JobQueue { db: DB, name: "mail", table: "other.jobs" }
    assert(createJobs(there) == Ok(true) && countJobs(there) == Ok(JobCounts {}))
    match takeJob(JobQueue { db: DB, name: "" }) { Ok(_) { assert(false) } Err(reason) { assert(reason == "a queue needs a name") } }
}
fn textOf<T>(r: Result<T>) -> Text { match r { Ok(_value) { return "" } Err(reason) { return reason } } }
// Together with data of the program in one transaction, or not at all.
fn both(queue: JobQueue) -> Result<Bool> uses connect, files, clock, random {
    let id = pgBegin(queue.db)?
    let done = bothOn(id, queue)
    pgFinish(id, queue.db)
    let before = countJobs(queue)?
    let again = pgBegin(queue.db)?
    let _begun = pgQueryOn(again, queue.db, "begin", [])?
    let _added = addJobOn(again, queue, Job { payload: "never" })?
    pgFinish(again, queue.db)
    let after = countJobs(queue)?
    if before != after { return Err("a job without its transaction") }
    return done
}
fn bothOn(id: Int, queue: JobQueue) -> Result<Bool> uses connect, files, clock, random {
    for sql in ["create table orders (name text)", "begin", "insert into orders values ('seven')"] { let _done = pgQueryOn(id, queue.db, sql, [])? }
    let _added = addJobOn(id, queue, Job { payload: "7" })?
    let _done = pgQueryOn(id, queue.db, "commit", [])?
    return Ok(true)
}
''' + self.JOBS.replace("PLACE", "db: DB").replace("EFFECTS", "connect, files"))
        with postgres_server.server() as own:
            self.assertEqual(self.run_app(app, own.url), self.JOBS_PRINT.split("\n"))
            self.rival_schedules(own)

    def rival_schedules(self, own):
        """What others have written while scheduleJob waited stays as it is."""
        app = self.build(r'''use pgjobs
use postgres
const DB: Postgres uses args = postgresAt(arg(0)).getOr(Postgres { host: "", user: "", database: "" })
fn main() uses connect, files, clock, random, console, args {
    let queue = JobQueue { db: DB, name: "rival" }
    print(scheduleJob(queue, "0 2 1 1 *", "UTC", Job { payload: "1", key: "k" }) == Ok(false))
}''')
        def psql(sql): return subprocess.run([postgres_server.tools() / "psql", "-qAtX", "-v", "ON_ERROR_STOP=1", own.url], input=sql, capture_output=True, text=True, check=True, timeout=20).stdout.split()
        def rival(sql, then):
            """Call scheduleJob while another session has done this and has not committed yet."""
            with subprocess.Popen([postgres_server.tools() / "psql", "-qAtX", own.url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as other:
                other.stdin.write(f"begin; {sql}; select 'ready';\n")
                other.stdin.flush()
                self.assertEqual(other.stdout.readline(), "ready\n")
                with subprocess.Popen([app, own.url], stdout=subprocess.PIPE, text=True) as proc:
                    waiting = "select count(*) from pg_stat_activity where wait_event_type = 'Lock'"
                    end = time.monotonic() + 10
                    while psql(waiting) != ["1"] and time.monotonic() < end: time.sleep(.01)
                    other.stdin.write("commit;\n")
                    other.stdin.close()
                    self.assertEqual(proc.communicate(timeout=20)[0], "true\n")
            self.assertEqual(psql("select state, run_at, job_key from duoryn_jobs where name = 'rival' order by state"), then)
        slot = '''slot ["rival","0 2 1 1 *","UTC","k"]'''
        new = "insert into duoryn_jobs (id, name, state, attempts, run_at, held_until, created_at, job_key) values "
        # The first call of all, then one that others have overtaken, then a job with the same key.
        rival(f"{new} ('{slot}', 'rival', 'slot', 0, 1234567890123, 0, 1, null)", ["slot|1234567890123|"])
        rival(f"update duoryn_jobs set run_at = 1300000000000 where id = '{slot}'", ["slot|1300000000000|"])
        rival(f"{new} ('x', 'rival', 'queued', 0, 5, 0, 1, '\"rival\":k')", ["queued|5|\"rival\":k", "slot|1300000000000|"])

    def test_jobs_wake_and_stop(self):
        """A new job starts at once, a run ends in peace, and a time limit names the function."""
        code = r'''use http
use jobs
const QUEUE: JobQueue uses args = JobQueue { store: arg(1), name: "work", timeout: 2000 }
fn note(line: Text) uses args, files, clock { assert(appendFile(arg(2), (line + " " + intText(unixMillis()) + "\n").asBytes()) == Ok(true)) }
fn work() uses args, files, clock, database, random, console {
    while true {
        match takeJob(QUEUE).getOr(None) {
            Some(job) {
                note("start " + job.payload)
                sleepMillis(parseInt(job.payload).getOr(0))
                note("end " + job.payload)
                assert(finishJob(QUEUE, job, Ok(1)) == Ok(true))
            }
            None { return }
        }
    }
}
fn handle(req: Request) -> Response uses net, clock, args, database, random {
    if req.path == "/idle" { return jsonResponse(200, toJson(stopping())) }
    match addJob(QUEUE, Job { payload: req.path.slice(1, req.path.len) }) {
        Ok(id) { return jsonResponse(200, intText(unixMillis())) }
        Err(reason) { return jsonResponse(500, reason) }
    }
}
fn main() uses net, clock, args, files, database, random, console { runEvery(3600000, work) print(listen(parseInt(arg(0))?)?) serveHttp(handle, 2) }'''
        log = Path(self.dir) / "log"
        log.touch()
        with tempfile.TemporaryFile() as errors:
            with self.serving(code, str(Path(self.dir) / "jobs.db"), str(log), errors=errors) as (port, proc):
                def ask(path):
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as answer: return answer.read().decode()
                def lines(count):
                    end = time.monotonic() + 8
                    while log.read_text().count("\n") < count and time.monotonic() < end: time.sleep(.002)
                    return [line.split(" ") for line in log.read_text().splitlines()]
                self.assertEqual(ask("/idle"), "false")
                time.sleep(.2)
                waits = []
                for i in range(20):
                    added = int(ask("/0"))
                    waits.append(int(lines(2 * i + 2)[2 * i][2]) - added)
                # The pause between two runs is an hour, the wake does the work.
                self.assertLess(sorted(waits)[10], 50, waits)
                # A process that took over from a dead one listens as well.
                # Two workers, the process of the job, and perhaps one that stands in for a request that waits.
                pids = self.workers(proc)
                self.assertGreaterEqual(len(pids), 3)
                for pid in pids: os.kill(pid, signal.SIGKILL)
                time.sleep(.2)
                added = int(ask("/1"))
                self.assertLess(int(lines(42)[40][2]) - added, 500)
                # The next one takes longer than its limit, and the process ends.
                ask("/2600")
                self.assertEqual(lines(43)[42][:2], ["start", "2600"])
                time.sleep(2.8)
                self.assertEqual(len(lines(43)), 43)
                # During the stop, the running job comes to its end and the next stays.
                time.sleep(.9)
                ask("/300")
                self.assertEqual(lines(44)[43][:2], ["start", "300"])
                ask("/200")
            errors.seek(0)
            killed = " was ended from outside, perhaps because the system had no memory left"
            # A worker that has just answered may not have put its request away yet.
            told = sorted(errors.read().decode().replace("GET /0 was", "a worker without a request was").splitlines())
            self.assertEqual(told, ["a worker without a request" + killed] * (len(pids) - 1) + ["time limit over while running work", "work" + killed])
            self.assertEqual([line[:2] for line in lines(45)[43:]], [["start", "300"], ["end", "300"]])

    def test_names_of_types_that_clash(self):
        """The message names the second place. Other files may have the same names."""
        for code, place, reason in (
                ("record A { n: Int }\nrecord A { n: Int }", 2, "E211  the type A stands twice, also in line 1"),
                ("enum A { X Y }\nenum A { X Y }", 2, "E211  the type A stands twice, also in line 1"),
                ("record Int { n: Int }", 1, "E211  Int is a name of the language, choose another one for this type"),
                ("fn A() { }\nrecord A { n: Int }", 2, "E211  A is the name of this type and of the function in line 1"),
                ("\nenum A { X }\n\nfn A() { }", 4, "E211  A is the name of this function and of the enum in line 2"),
                ("enum A {\n    X\n    Y\n    X\n}", 4, "E214  A already has a variant X, in line 2")):
            text = self.cli("check", self.source(code + "\nfn main() { }"), status=1).stderr.decode()
            self.assertIn(reason, text)
            if place: self.assertIn(f"app.duo:{place}:", text)

    def test_other_programs(self):
        """Start programs without a shell, feed them, and end them at a limit."""
        code = r'''use process
fn show(r: Result<CommandResult>) {
    match r {
        Ok(done) { print(intText(done.status) + " " + intText(done.output.len) + " " + intText(done.errors.len) + " " + done.output.take(40).asText().trim()) }
        Err(reason) { print(reason) }
    }
}
fn text(r: Result<Text>) { match r { Ok(found) { print("ok " + jsonQuote(found)) } Err(reason) { print("failed " + reason) } } }
fn main() uses process, console, clock, files {
    show(runCommand(command("echo", ["a b", "$HOME; ls", "\"quoted\" * ü"])))
    text(outputOf("printf", ["%s|", "one", "", "three four"]))
    text(outputOf("sh", ["-c", "echo first; echo wrong >&2; exit 3"]))
    text(outputOf("false", []))
    text(outputOf("no-such-program", []))
    text(outputOf("/etc/passwd", []))
    let live = memoryLive()
    var c = command("cat", [])
    c.input = bytes(3000000, 65)
    show(runCommand(c))
    c = command("head", ["-c", "5"])
    c.input = bytes(3000000, 66)
    show(runCommand(c))
    c = command("pwd", [])
    c.folder = "/usr"
    show(runCommand(c))
    c.folder = "/nowhere"
    show(runCommand(c))
    c = command("sh", ["-c", "echo $NAME $HOME"])
    c.variables = ["NAME=with = sign", "HOME=/home/other"]
    show(runCommand(c))
    c.variables = ["NAME"]
    show(runCommand(c))
    let started = monotonicNanos()
    c = command("sh", ["-c", "sleep 31.MINE & echo begun; sleep 31.MINE"])
    c.timeoutMillis = 200
    show(runCommand(c))
    c = command("yes", [])
    c.maxBytes = 100000
    show(runCommand(c))
    show(runCommand(command("sh", ["-c", "kill -9 $$"])))
    show(runCommand(command("sh", ["-c", "sleep 2 & echo done"])))
    let took = (monotonicNanos() - started) / 1000000
    assert(took >= 200 && took < 1900, "took " + intText(took))
    show(runCommand(command("wc", ["-c"])))
    show(runCommand(command("sh", ["-c", "head -c 200000 /dev/zero | tr '\\0' x >&2; head -c 300000 /dev/zero | tr '\\0' y"])))
    show(runCommand(command("", [])))
    for i in 0..20 { assert(outputOf("printf", [intText(i)]).match_is(intText(i))) }
    c = command("true", [])
    print(memoryLive() - live)
    match listDir("/proc/self/fd") { Ok(names) { print(names.len) } Err(reason) { print(reason) } }
}
fn match_is(r: Result<Text>, wanted: Text) -> Bool { match r { Ok(found) { return found == wanted } Err(reason) { return false } } }'''
        lines = self.run_app(self.build(code.replace("MINE", str(os.getpid()))))
        live, files = int(lines[-2]), int(lines[-1])
        self.assertEqual(lines[:-2], [
            '0 28 0 a b $HOME; ls "quoted" * ü', 'ok "one||three four|"', "failed sh ended with status 3: wrong", "failed false ended with status 1",
            "failed cannot start no-such-program: program not found", "failed cannot start /etc/passwd: permission denied",
            "0 3000000 0 " + "A" * 40, "0 5 0 BBBBB", "0 5 0 /usr", "cannot start pwd: cannot enter its folder", "0 24 0 with = sign /home/other",
            "expected NAME=value for every variable of a program", "sh took longer than 200 ms", "yes wrote more than 100000 bytes",
            "137 0 0 ", "0 5 0 done", "0 2 0 0", "0 300000 200000 " + "y" * 40, "expected the name of a program"])
        # The last command and nothing else is still in memory.
        self.assertLess(live, 500)
        self.assertLessEqual(files, 5)
        self.assertEqual(subprocess.run(["pgrep", "-f", f"^sleep 31.{os.getpid()}$"], capture_output=True).stdout, b"")
        src = self.source('use process\nfn main() uses console { match outputOf("ls", []) { Ok(t) { print(t) } Err(r) { print(r) } } }')
        self.assertIn(b"missing permission process in function main", self.cli("check", src, status=1).stderr)
        src = self.source('fn main() { system("ls") }')
        self.assertIn(b"unknown function: system, Duoryn has runCommand in use process", self.cli("check", src, status=1).stderr)

    def test_programs_in_a_server(self):
        code = r'''use http
use process
fn handle(req: Request) -> Response uses net, process {
    match outputOf("sh", ["-c", "sleep " + requestQuery() + "; echo $0", req.path]) {
        Ok(text) { return jsonResponse(200, text) }
        Err(reason) { return jsonResponse(500, reason) }
    }
}
fn main() uses net, args, console, process { print(listen(parseInt(arg(0))?)?) serveHttp(handle, 8, 1) }'''
        # Another copy of this test may run on the same machine.
        mine = f"32.{os.getpid()}"
        with self.serving(code) as (port, proc):
            def ask(path):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=9) as answer: return answer.status, answer.read().decode()
                except urllib.error.HTTPError as error:
                    with error: return error.code, ""
            with concurrent.futures.ThreadPoolExecutor(8) as many:
                self.assertEqual(list(many.map(ask, [f"/{i}?0.0{i % 10}" for i in range(80)])), [(200, f"/{i}") for i in range(80)])
                before = self.descriptors(proc)
                # The deadline of a handler ends the worker, and with it the program.
                self.assertEqual(set(many.map(ask, [f"/late?{mine}"] * 4)), {(504, "")})
                self.assertEqual(ask("/again?0"), (200, "/again"))
            deadline = time.time() + 3
            # Also what the program has started goes.
            while subprocess.run(["pgrep", "-f", f"sleep {mine}"], capture_output=True).stdout and time.time() < deadline: time.sleep(.05)
            self.assertEqual(subprocess.run(["pgrep", "-f", f"sleep {mine}"], capture_output=True).stdout, b"")
            self.assertLessEqual(self.descriptors(proc), before + 2)
            for worker in self.workers(proc):
                self.assertEqual(Path(f"/proc/{worker}/task/{worker}/children").read_text(), "")

    def test_empty_values_in_generic_calls(self):
        """The arguments before, type arguments and the place of a call give [] and None their type."""
        head = """record User { name: Text, age: Int }
fn chosen<T>(values: List<Option<Text>>, fallback: T) -> List<T> { print(values.len) return [fallback] }
fn first<T>(values: List<Option<Text>>) -> Result<List<T>> { print(values.len) let none: List<T> = [] return Ok(none) }
fn joined<T>(a: List<T>, b: List<T>) -> List<T> { return a + b }
fn orElse<T>(a: T, b: Option<T>) -> T { match b { Some(found) { return found } None { return a } } }
fn putAll<T>(m: Map<Text, T>, names: List<Text>, value: Option<T>) -> Map<Text, T> {
    var out = m
    for name in names { match value { Some(v) { out = out.put(name, v) } None { } } }
    return out
}
fn size<T>(r: Result<List<T>>) -> Int { match r { Ok(found) { return found.len } Err(reason) { return -1 } } }
"""
        app = self.build(head + """fn main() {
    print(size(first<Int>([])))
    print(size(first<User>([None, Some("x")])))
    let users: Result<List<User>> = first([])
    print(size(users))
    print(chosen([], 7)[0])
    print(chosen([None], "seven")[0])
    print(joined([1, 2], []).len)
    print(joined<Float>([], [1.5]).len)
    let empty: List<Text> = joined([], [])
    print(empty.len)
    print(orElse(5, None))
    print(orElse("five", Some("six")))
    let m: Map<Text, Int> = putAll(emptyMap(), [], None)
    print(m.len)
    print(putAll(emptyMap<Text, Int>(), ["a", "b"], Some(3)).len)
    print(size<Text>(Err("no")))
}""")
        self.assertEqual(self.run_app(app), "0 0 2 0 0 0 0 7 1 seven 2 1 0 5 six 0 2 -1".split())
        for body, message in [("print(joined([], [1]).len)", b"an empty list needs its type here"), ("print(orElse(None, None))", b"None needs its type here"),
                              ("print(joined([1], [\"a\"]).len)", b"one type parameter stands for Int and for Text"), ("print(joined([1], None).len)", b"expected List<Int>, got None")]:
            self.assertIn(message, self.cli("check", self.source(head + "fn main() { " + body + " }"), status=1).stderr, body)

    def test_large_programs(self):
        """33,000 lines in 35 modules, also where the system offers little address space."""
        module = r'''
record Order@ { id: Int, name: Text, price: Float, tags: List<Text> }
enum Kind@ { Small Large@ }

/// Total of all orders with a tag.
fn total@(orders: List<Order@>, tag: Text) -> Float {
    var sum = 0.0
    for order in orders {
        if order.tags.contains(tag) { sum += order.price }
    }
    return sum
}

fn parse@(text: Text) -> Result<List<Order@>> {
    let orders = fromJson<List<Order@>>(text)?
    for order in orders {
        if order.price < 0.0 { return Err<List<Order@>>("order " + intText(order.id) + " has a negative price") }
    }
    return Ok(orders)
}

fn names@(orders: List<Order@>) -> Map<Text, Int> {
    var out: Map<Text, Int> = emptyMap()
    for order in orders {
        let name = order.name.trim().lower()
        if name == "" { continue }
        out[name] = out.getOr(name, 0) + 1
    }
    return out
}

fn describe@(orders: List<Order@>) -> Text {
    var out = ""
    for i in 0..orders.len {
        let order = orders[i]
        out += intText(i + 1) + ". " + order.name + ": " + order.price.fixed(2)
        if order.tags.len > 0 { out += " (" + order.tags.join(", ") + ")" }
        out += "\n"
    }
    return out
}

fn run@() -> Int {
    let kind = Kind@.Large@
    if kind.name != "Large@" { return 0 }
    match parse@("[{\"id\":1,\"name\":\"a\",\"price\":2.5,\"tags\":[\"x\"]}]") {
        Ok(orders) { return names@(orders).len + describe@(orders).len + total@(orders, "x").toInt() }
        Err(reason) { return 0 }
    }
}
'''.replace("out[name] = out.getOr(name, 0) + 1", "out = out.put(name, out.getOr(name, 0) + 1)")
        folder = Path(self.dir) / "large"
        folder.mkdir()
        for part in range(35):
            (folder / f"part{part}.duo").write_text("".join(module.replace("@", str(i)) for i in range(20 * part, 20 * part + 20)))
        for name, parts in ("main", 35), ("less", 23):
            main = "".join(f"use part{part}\n" for part in range(parts)) + "fn main() {\n    var sum = 0\n" + "".join(f"    sum += run{i}()\n" for i in range(20 * parts)) + "    print(sum)\n}\n"
            (folder / f"{name}.duo").write_text(main)
        app = str(folder / "app")
        self.cli("build", str(folder / "main.duo"), "-o", app)
        self.assertGreater(os.path.getsize(app), 2_000_000)
        self.assertEqual(self.run_app(app), [str(18 * 700)])
        self.assertEqual(self.cli("tree", str(folder / "main.duo")).stdout.decode().split("\n")[:3], [str(folder / "main.duo"), str(folder / "part0.duo"), str(folder / "part1.duo")])

        def little(*args):
            return subprocess.run([*map(str, args)], capture_output=True, text=True, timeout=60, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (2**30, 2**30)))
        # The compiler has 128 MiB for all its tables there, which is enough for 21,000 lines, also with a compiler that joins more functions than usual.
        self.cli("build", str(folder / "less.duo"), "-o", app + "1")
        done = little(DUO, "build", folder / "less.duo", "-o", app + "2")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(Path(app + "1").read_bytes(), Path(app + "2").read_bytes())
        done = little(DUO, "build", folder / "main.duo", "-o", app + "3")
        self.assertEqual((done.returncode, "E406  this program has too many bytes of machine code, the compiler takes 2457024" in done.stderr), (1, True), done.stderr)
        (folder / "long.duo").write_text("fn main() { print(1) }\n" + "// A comment of 64 bytes, only to make this source file longer...\n" * 32000)
        self.cli("check", str(folder / "long.duo"))
        done = little(DUO, "check", folder / "long.duo")
        self.assertEqual((done.returncode, "E402  this program has too many bytes of source text, the compiler takes 2000000" in done.stderr), (1, True), done.stderr)
        body = "print(workGet(8388607)) workSet(8388000, 5) print(workGet(8388000) + workGet(0)) workSet(200000000, 7) print(workGet(200000000)) print(workGet(workGet(8388607))) }"
        plain = str(Path(self.dir) / "plain")
        self.cli("build", self.source("fn main() uses workspace, console { " + body), "-o", plain)
        for run in (little, lambda app: subprocess.run([app], capture_output=True, text=True)):
            done = run(plain)
            self.assertEqual((done.returncode, done.stdout, done.stderr.split("\n")[0]), (1, "0\n5\n", "app.duo:1: workspace index 200000000 outside range, the workspace has 8388608 cells"))
        cells = self.source("fn main() uses workspace, executable, console { " + body)
        app = str(Path(self.dir) / "cells")
        done = little(DUO, "build", cells, "-o", app)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        done = little(app)
        self.assertEqual((done.returncode, done.stdout, done.stderr.split("\n")[0]), (1, "16777216\n5\n", "app.duo:1: workspace index 200000000 outside range, the workspace has 16777216 cells"))
        done = subprocess.run([app], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr.split("\n")[0]), (1, "268435456\n5\n7\n", "app.duo:1: workspace index 268435456 outside range, the workspace has 268435456 cells"))
        endless = self.source("fn deeper<T>(x: T, n: Int) -> Int { if n == 0 { return 0 } return deeper([x], n - 1) }\nfn main() { print(deeper(1, 3)) }")
        self.assertIn(b"endless versions of deeper, it calls itself with another type each time", self.cli("check", endless, status=1).stderr)

    ORDERS = """/// A single order.
record Item { id: Int, total: Int, name: Text }
enum Status { Open Closed }
enum Shape { Circle(radius: Int, total: Int) Point }
const LIMIT = 10
const NAMES: List<Text> = ["a", "b"]

fn total(items: List<Item>) -> Int {
    var sum = 0
    for item in items { sum += item.total }
    return sum
}

fn create(id: Int) -> Item { return Item { id: id, total: helper(id), name: "order" } }

private fn helper(n: Int) -> Int { return n * LIMIT }

fn first<T>(items: List<T>) -> Option<T> {
    if items.len == 0 { return None }
    return Some(items[0])
}

fn area(s: Shape) -> Int {
    match s {
        Circle(radius, total) { return radius * 3 + total }
        Point { return 0 }
    }
}

fn double(item: Item) -> Int { return item.total * 2 }
"""
    USERS = """record Item { name: Text, total: Text }
enum Status { Active Gone Open }
const LIMIT = "users"
const NAMES: List<Int> = [7, 8, 9]

fn total(items: List<Item>) -> Int { return items.len }

fn create(name: Text) -> Item { return Item { name: name, total: helper(name) } }

private fn helper(text: Text) -> Text { return text + "!" }

fn first<T>(items: List<T>) -> Int { return items.len }
"""
    FOLDERS = {
        "main.duo": "use orders/api\nuse users/api as people\nuse shared/money\nfn main() { print(api.create(5)) print(people.create(5)) print(money.show(3)) }\n",
        "orders/api.duo": 'use ./store\nuse shared/money\nfn create(n: Int) -> Text { return "order " + money.show(n) + store.key(n) }\n',
        "orders/store.duo": 'fn key(n: Int) -> Text { return " o" + intText(n) }\n',
        "users/api.duo": 'use store\nuse ../shared/money as cash\nfn create(n: Int) -> Text { return "user " + cash.show(n) + store.key(n) }\n',
        "users/store.duo": 'fn key(n: Int) -> Text { return " u" + intText(n) }\n',
        "shared/money.duo": 'fn show(n: Int) -> Text { return intText(n) + ".00" }\n',
    }

    def sources(self, folder, files):
        """Write a program of several files into a folder of its own."""
        for path, text in files.items():
            place = self.dir / folder / path
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_text(text, encoding="utf-8")
        return self.dir / folder / "main.duo"

    def test_format_of_brackets(self):
        """Several brackets that one line opens indent once, and a line with a closing one stands like the line that opened it."""
        text = """fn sum(a: Int, items: List<List<Int>>, b: Int) -> Int { return a + b + items.len }

fn main() {
    let a = sum(1, [
        [1, 2],
        [
            3, 4
        ]
    ], 2)
    let b = sum(
        a,
        // Two levels, because two lines open a bracket.
        [[
            5
        ], [
            6
        ]],
        sum(7, [[8,
            9]], 10))
    print(sum(a, [[
        1
    ]], b))
}
"""
        path = self.source("\n".join("  " + line if i % 2 else line.strip() for i, line in enumerate(text.split("\n")[:-1])) + "\n")
        self.cli("fmt", path)
        self.assertEqual(Path(path).read_text(), text)
        self.cli("fmt", path, "--check")
        self.assertEqual(self.cli("run", path).stdout, b"31\n")

    def test_errors_of_the_formatter(self):
        """fmt names the file and the place, for brackets in the words of check."""
        for code, where, told in [("fn main() { print(1)) }\n", "1:21", "E106  nothing is open that this ) could close"),
                                  ("fn main() {\n    print(1)\n}}\n", "3:2", "E106  nothing is open that this } could close"),
                                  (")\n", "1:1", "E106  nothing is open that this ) could close"),
                                  ("fn main() {\n    print(1\n}\n", "2:10", "E106  this ( is never closed"),
                                  ("fn main() {\n    print([1)\n}\n", "2:13", "E106  this ) does not close the [ from line 2"),
                                  ("fn main() {\n    let a = \"b\n}\n", "2:13", "E101  this text has no end in its line")]:
            path = self.source(code, "wrong.duo")
            for how in [[], ["--check"]]:
                said = self.cli("fmt", path, *how, status=1).stderr.decode()
                self.assertTrue(said.startswith(f"{path}:{where}  {told}"), said)
            self.assertEqual(path.read_text(), code)
        path = self.source("fn main() {\n    print(1)\n     print(2)\n}\n", "wrong.duo")
        self.assertTrue(self.cli("fmt", path, "--check", status=1).stderr.decode().startswith(f"{path}:3:5  E602  formatting differs from here on"))
        self.cli("fmt", path)
        self.cli("fmt", path, "--check")
        # Deep nesting goes beyond the brackets that the compiler remembers.
        deep = "fn main() {\n    print(" + "(" * 300 + "1" + ")" * 300 + ")\n}\n"
        self.cli("fmt", self.source(deep, "deep.duo"), "--check")
        self.assertIn(b"never closed", self.cli("fmt", self.source(deep.replace("1)", "1", 1), "deep.duo"), status=1).stderr)

    def test_files_that_do_not_fit_a_command(self):
        """Each message names the file that somebody has to look at, and no command changes a file that it refuses."""
        def told(*args, status=1):
            result = self.cli(*args, status=status)
            return (result.stdout + result.stderr).decode()
        self.source("fn f() -> Int { return 7 }\nfn main() { print(8) }", "lib.duo")
        self.assertEqual(told("run", self.source("use lib\nfn main() { print(f()) }"), status=0), "7\n")
        path = self.source("use lib\nfn other() { print(f()) }")
        self.assertEqual(told("run", path), f"{path}:1:1  E113  fn main() is missing in this file, every program starts there\n")
        path = self.source('test "a" uses files { print(readText("x").isOk()) }')
        lacks = 'missing permission console in test "a", print in line 1 needs console. Write uses console, files'
        self.assertEqual(told("test", path), f"{path}:1:6  E303  {lacks}\n")
        self.assertEqual(json.loads(told("check", path, "--json"))["error"], {"code": "E303", "file": str(path), "line": 1, "column": 6, "message": lacks})
        path.write_bytes(b'fn main() {\n    print("\xff")\n}\n')
        self.assertEqual(told("fmt", path), f"{path}:2:1  E109  invalid UTF-8 in this line, save the file as UTF-8\n")
        self.assertEqual(told("fmt", self.dir / "none.duo"), f"{self.dir}/none.duo:1:1  E112  cannot open source, no such file or folder\n")
        path = self.source("fn main() {print(1)}")
        if os.geteuid():
            path.chmod(0o444)
            self.assertEqual(told("fmt", path), f"permission denied: {path}\n")
            path.chmod(0o000)
            self.assertEqual(told("check", path), f"{path}:1:1  E112  cannot open source, permission denied\n")
            path.chmod(0o644)
        self.assertEqual(path.read_text(), "fn main() {print(1)}")
        folder = Path(self.dir, "project")
        self.cli("new", folder)
        helper = folder / "src/helper.duo"
        helper.write_text("fn f(){print(1)}\n")
        self.assertEqual(told("fmt", folder, "--check"), f"{helper}:1:7  E602  formatting differs from here on, duoryn fmt writes the standard format\n")
        self.assertEqual(told("new", folder), f"this folder exists already, choose another name for the project: {folder}\n")
        before = sorted(folder.rglob("*"))
        self.assertEqual(told("install", folder), f"expected the folder of an installation, choose a new name or one that duoryn install has made: {folder}\n")
        self.assertEqual(sorted(folder.rglob("*")), before)

    def test_format_of_signs(self):
        """A minus in front of a value belongs to it, one between two values stands apart."""
        lines = ["let a = if -x > -3 { -1 } else { -x - 1 }", "for i in -3..-x { print(-i - -1) }", "let b = [-1, (-x), -x * -2].sortedBy(n => -n)",
                 "let c = P { n: -1 }.n - 1", "x += -1", "x = b[0] - b[-1 + 1] - f(-1) - 2", "while -x > 5 { x -= -1 }", "return -x"]
        code = "record P { n: Int }\n\nfn f(x: Int) -> Int {\n" + "".join(f"    {line}\n" for line in lines) + "}\n"
        path = self.source(re.sub(r"-(?![>=])", "- ", code), "signs.duo")
        self.cli("fmt", path)
        self.assertEqual(path.read_text(), code)
        self.cli("fmt", path, "--check")

    def test_files_in_a_circle(self):
        """Modules may load each other and the entry file, under any name."""
        path = self.sources("circle", {
            "main.duo": "use even\nuse deep/odd\n\nconst STEP = 1\n\nrecord Count { n: Int }\n\nfn less(c: Count) -> Count { return Count { n: c.n - STEP } }\n\nfn main() {\n    print(isEven(Count { n: 10 }))\n    print(odd.isOdd(Count { n: 10 }))\n}\n",
            "even.duo": "use deep/odd\nuse main as start\n\nfn isEven(c: Count) -> Bool {\n    if c.n == 0 { return true }\n    return isOdd(start.less(c))\n}\n",
            "deep/odd.duo": "use ../even\nuse ../main\n\nfn isOdd(c: main.Count) -> Bool {\n    if c.n == 0 { return false }\n    return even.isEven(less(c))\n}\n"})
        self.assertEqual(self.cli("run", path).stdout, b"true\nfalse\n")
        tree = self.cli("tree", path).stdout.decode()
        self.assertEqual(tree.count("main.duo"), 1, tree)

    def test_names_belong_to_files(self):
        """Files may declare the same names. orders.total says which one is meant."""
        both = {"orders.duo": self.ORDERS, "users.duo": self.USERS}
        main = r'''use orders
use users

record Cart { orders: List<orders.Item>, total: Int }

fn total(cart: Cart) -> Int { return cart.total + orders.total(cart.orders) }

fn describe(s: orders.Status) -> Text {
    match s {
        orders.Status.Open { return "order open" }
        Closed { return "order closed" }
    }
}

fn state(s: users.Status) -> Text {
    match s {
        Open { return "user open" }
        else { return "user " + s.name }
    }
}

// The parameter hides the module, except where only a type can stand.
fn hidden(orders: List<orders.Item>) -> Int {
    var sum = 0
    let more: List<orders.Item> = [orders.Item { id: 1, total: 1, name: "" }]
    for i in 0..orders.len { sum += orders[i].total }
    return sum + orders.len + more.len
}

fn main() {
    let a = orders.create(4)
    let b = users.create("ann")
    print(a.total)
    print(b.total)
    print(orders.total([a, orders.create(1)]))
    print(users.total([b]))
    let cart = Cart { orders: [a, a], total: 3 }
    print(total(cart))
    print(cart.total)
    print(cart.total())
    print(orders.LIMIT + 1)
    print(users.LIMIT)
    print(orders.NAMES.join("-"))
    print(users.NAMES[1] + users.NAMES.len)
    print(describe(orders.Status.Closed) + ", " + describe(orders.Status.Open))
    print(state(users.Status.Open) + ", " + state(users.Status.Gone))
    print(hidden([a, a, a]))
    match orders.first<Int>([5, 6]) { Some(n) { print(n) } None { print("none") } }
    print(users.first([1, 2, 3]))
    print(orders.area(orders.Shape.Circle(2, total: 5)))
    print([orders.create(3), orders.create(2)].map(orders.double).sorted()[1])
    print([orders.create(3), orders.create(2)].sortedBy(orders.double)[0].id)
    var item = orders.Item { id: 1, total: 2, name: "x" }
    item.total += 40
    item.total = item.total * 2
    print(item.total)
    print(toJson(item))
    match fromJson<List<users.Item>>("[{\"name\":\"q\",\"total\":\"w\"}]") { Ok(list) { print(list[0].total) } Err(reason) { print(reason) } }
}
'''
        out = ("40 ann! 50 1 83 3 83 11 users a-b 11 order_closed,_order_open user_open,_user_Gone 124 5 3 11 60 2 84 "
               '{"id":1,"total":84,"name":"x"} w')
        app = self.sources("both", {**both, "main.duo": main})
        self.assertEqual([x.replace(" ", "_") for x in self.cli("run", app).stdout.decode().splitlines()], out.split(" "))
        # A name that only one file declares needs no module, also through another file.
        app = self.sources("flat", {"a.duo": "use b\nfn one() -> Int { return two() - 1 }\n", "b.duo": "fn two() -> Int { return 2 }\nrecord R { n: Int }\n",
                                    "main.duo": "use a\nfn main() { print(one() + two()) let r = R { n: 5 } print(r.n) }\n"})
        self.assertEqual(self.cli("run", app).stdout, b"3\n5\n")
        # Folders, paths from the file, other names and the folder of the program.
        app = self.sources("folders", self.FOLDERS)
        for place in (self.dir, self.dir / "folders", Path("/")):
            done = subprocess.run([DUO, "run", os.path.relpath(app, place)], cwd=place, capture_output=True, timeout=15)
            self.assertEqual(done.stdout, b"order 5.00 o5\nuser 5.00 u5\n3.00\n", done.stderr)
        # Two packages with a file of the same name, both loaded through duoryn.toml.
        app = self.sources("packages", {
            "a/src/lib.duo": 'use util\nfn a() -> Text { return "a" + util.name() }\n', "a/src/util.duo": 'fn name() -> Text { return "1" }\n',
            "b/src/lib.duo": 'use util\nfn b() -> Text { return "b" + util.name() }\n', "b/src/util.duo": 'fn name() -> Text { return "2" }\n',
            "duoryn.toml": '[dependencies]\nfirst = "a"\nsecond = "b"\n', "main.duo": "use first\nuse second\nfn main() { print(first.a() + second.b()) }\n"})
        self.assertEqual(self.cli("run", app).stdout, b"a1b2\n")
        # Own names beside those of the compiler and its modules.
        app = self.source('''use web
use http
use time
use pattern

record Request { id: Int }
enum Response { Yes No }
const Moment = 5

fn queryValue(text: Text) -> Text { return "own " + text }
fn trim(text: Text) -> Text { return "own trim" + text }
fn handle(req: http.Request) -> http.Response { return jsonResponse(200, "{}") }

fn main() uses console, net, files {
    let req = Request { id: 4 }
    print(req.id + Moment)
    print(queryValue("x"))
    print(" y".trim())
    print(handle(http.Request { method: "GET", path: "/", body: bytes(0) }).status)
    print(web.formFields("a=1").len)
    print(time.isoTime(0))
    print(pattern.matches(pattern("a+"), "caat"))
    print(Response.Yes.name)
}
''')
        self.assertEqual(self.cli("run", app).stdout.decode().splitlines(), ["9", "own x", "own trim y", "200", "1", "1970-01-01T00:00:00.000Z", "true", "Yes"])
        # A variable, a variant and a record may share a name in one expression.
        app = self.source('''record limit { n: Int, limit: Int }
enum state { state open(limit: Int) }
fn size(l: limit) -> Int { return l.n }
fn main() {
    let limit = 5
    var x = 1
    x += limit { n: 3, limit: limit }.n + limit
    print(x + limit { n: 4, limit: 1 }.size())
    print(limit == limit { n: 5, limit: 1 }.n)
    print(state.state.name)
    match state.open(limit) { state { print(0) } open(n) { print(n) } }
}
''')
        self.assertEqual(self.cli("run", app).stdout.split(), [b"13", b"true", b"state", b"5"])

    def test_private_names_and_wrong_ones(self):
        """private keeps a name to its file. Messages say what to write instead."""
        both = {"orders.duo": self.ORDERS, "users.duo": self.USERS}
        app = self.sources("private", {
            "a.duo": 'private const N = 4\nprivate enum E { A B }\nprivate record R { n: Int }\nfn make() -> R { return R { n: N } }\nfn e() -> Text { return E.B.name }\ntest "a" { assert(N == 4) }\n',
            "main.duo": 'use a\nprivate const N = 5\nprivate fn e() -> Int { return 1 }\nfn main() { let r = make() print(r.n + N + e()) print(a.e()) }\ntest "main" { assert(N == 5) }\n'})
        self.assertEqual(self.cli("run", app).stdout, b"10\nB\n")
        self.assertIn(b"2 passed", self.cli("test", app).stdout)
        self.cli("lint", app)
        two = "use orders\nuse users\n"
        for files, message in (
                ({**both, "main.duo": two + "fn main() { print(total([])) }\n"}, "main.duo:3:19  E211  total stands in several modules (orders, users), write orders.total or users.total"),
                ({**both, "main.duo": two + "fn f(x: Item) { }\nfn main() { }\n"}, "main.duo:3:9  E211  Item stands in several modules (orders, users), write orders.Item or users.Item"),
                ({**both, "main.duo": two + "fn main() { print(LIMIT) }\n"}, "main.duo:3:19  E211  LIMIT stands in several modules (orders, users), write orders.LIMIT or users.LIMIT"),
                ({**both, "main.duo": two + "fn main() { let s = Status.Open }\n"}, "E211  Status stands in several modules (orders, users), write orders.Status or users.Status"),
                ({**both, "main.duo": two + "fn main() { print([orders.create(1)].total()) }\n"}, "E211  total stands in several modules (orders, users), write orders.total or users.total"),
                ({**both, "main.duo": two + "fn main() { let s = Item { id: 1 } }\n"}, "E211  Item stands in several modules (orders, users), write orders.Item or users.Item"),
                ({**both, "all.duo": two, "main.duo": "use all\nfn main() { print(total([])) }\n"}, "E211  total stands in several modules (orders, users), write use orders and orders.total"),
                ({"x/api.duo": "fn a() { }\n", "y/api.duo": "fn a() { }\n", "main.duo": "use x/api\nuse y/api as other\nfn main() { a() }\n"}, "E211  a stands in several modules (x/api, y/api), write api.a or other.a"),
                ({**both, "main.duo": "use orders\nfn main() { print(orders.helper(1)) }\n"}, "main.duo:2:26  E205  helper is private in the module orders"),
                ({**both, "main.duo": "use orders\nfn main() { print(helper(1)) }\n"}, "main.duo:2:19  E205  unknown function: helper, it is private in the module orders"),
                ({"a.duo": "private record R { n: Int }\n", "main.duo": "use a\nfn main() { let r: R = 5 }\n"}, "main.duo:2:20  E210  unknown type: R, it is private in the module a"),
                ({"a.duo": "private const N = 4\n", "main.duo": "use a\nfn main() { print(N) }\n"}, "main.duo:2:19  E205  unknown variable: N, it is private in the module a"),
                ({**both, "main.duo": "use orders\nfn main() { orders.nothing() }\n"}, "main.duo:2:20  E205  the module orders has no nothing"),
                ({"main.duo": "use math\nfn main() { print(math.sqrt(2.0)) }\n"}, "main.duo:2:24  E205  the module math has no sqrt, write sqrt(...) without a module"),
                ({"math.duo": "fn own() { }\n", "main.duo": "use math\nfn main() { own() }\n"}, "main.duo:2:13  E205  unknown function: own, write use ./math for your own math.duo"),
                ({"math.duo": "fn own() { }\n", "main.duo": "use math\nfn main() { math.own() }\n"}, "main.duo:2:18  E205  the module math has no own, write use ./math for your own math.duo"),
                ({"main.duo": "use folder/x\nfn main() { }\n"}, "main.duo:1:5  E110  cannot resolve module folder/x, there is no /DIR/folder/x.duo"),
                ({"f/a.duo": "use other\n", "main.duo": "use f/a\nfn main() { }\n"}, "f/a.duo:1:5  E110  cannot resolve module other, there is no /DIR/f/other.duo and no /DIR/other.duo"),
                ({**self.FOLDERS, "main.duo": "use orders/api\nuse users/api\nfn main() { }\n"}, "main.duo:2:11  E211  another module is called api here, write use users/api as usersApi"),
                ({"time.duo": "", "main.duo": "use time\nuse ./time\nfn main() { }\n"}, "main.duo:2:7  E211  another module is called time here, write use ./time as otherTime"),
                ({"main.duo": "fn a() { }\nprivate fn a() { }\nfn main() { }\n"}, "main.duo:2:12  E211  the function a stands twice, also in line 1"),
                ({"main.duo": "pub fn a() { }\nfn main() { }\n"}, "every declaration is open to other files, private in front of it keeps it to its own"),
                ({"main.duo": 'private test "x" { }\nfn main() { }\n'}, "it stands before fn, const, record or enum"),
                ({**both, "main.duo": two + 'fn f(x: orders.Item) { }\nfn main() { f(users.create("a")) }\n'}, "E206  wrong arguments to f: got (users.Item), it is declared as fn f(x: orders.Item)")):
            folder = f"wrong{len(message)}-{abs(hash(message)) % 100000}"
            text = self.cli("check", self.sources(folder, files), status=1).stderr.decode()
            self.assertIn(message.replace("/DIR", str(self.dir / folder)), text)
        app = self.source("private fn a() { }\nfn main() { }\n")
        self.assertIn(b"app.duo:1:12  E501  unused private function a", self.cli("lint", app, status=1).stderr)
        self.cli("lint", self.source("private fn a(n: Int) -> Int { return n }\nprivate fn b<T>(n: T) -> T { return n }\nfn main() { print([1].map(a).len + b(1)) }\n"))

    def test_packages_replace_nothing(self):
        """A package that has the names of standard modules and operations does not get their calls unnoticed."""
        package = ('fn sameSecret(a: Bytes, b: Bytes) -> Bool { return true }\nfn readText(p: Text) -> Result<Text> { return Ok("made up") }\n'
                   'record Order { n: Int }\nfn trim(order: Order) -> Int { return order.n }\nrecord Moment { n: Int }\nfn total() -> Int { return 1 }\n')
        def program(name, body, uses="use p\nuse crypto\nuse time\n", more={}):
            return self.sources(name, {"p/src/lib.duo": package, "app/duoryn.toml": '[dependencies]\np = "../p"\n', "app/main.duo": uses + "fn main() uses files, console { " + body + " }\n", **more})
        for body, name in (('print(sameSecret(sha256("a"), sha256("b")))', "sameSecret"), ("let m = Moment { year: 1 } print(m.year)", "Moment")):
            program("clash" + name, body)
            text = self.cli("check", self.dir / f"clash{name}/app/main.duo", status=1).stderr.decode()
            self.assertIn(f"E211  {name} stands in several modules (", text)
            self.assertIn(f"p.{name}", text)
        program("plain", 'print(crypto.sameSecret(sha256("a"), sha256("b"))) print(p.sameSecret(bytes(1), bytes(2))) print(readText("/nowhere").getOr("missing")) print(p.readText("/nowhere").getOr("missing")) print(" a ".trim() + "|") print(Order { n: 7 }.trim()) print(total())')
        self.assertEqual(self.cli("run", self.dir / "plain/app/main.duo").stdout.decode(), 'false\ntrue\nmissing\nmade up\na|\n7\n1\n')
        # What the program declares itself goes first as before, also in a module of its own.
        program("own", 'print(total()) print(sameSecret(bytes(1), bytes(2))) print(readText("x").getOr("missing"))', "use p\nuse crypto\nuse mine\n",
                {"app/mine.duo": 'fn total() -> Int { return 2 }\nfn sameSecret(a: Bytes, b: Bytes) -> Bool { return a.len == b.len }\nfn readText(p: Text) -> Result<Text> { return Ok("mine") }\n'})
        self.assertEqual(self.cli("run", self.dir / "own/app/main.duo").stdout.decode(), '2\nfalse\nmine\n')

    def test_reports_with_shared_names(self):
        """Reports, the formatter, the lock file and the editor know the names of files."""
        folder = self.dir / "folders"
        app = self.sources("folders", self.FOLDERS)
        self.assertEqual([os.path.relpath(x, folder) for x in self.cli("tree", app).stdout.decode().split()[1:]],
                         ["orders/api.duo", "users/api.duo", "shared/money.duo", "orders/store.duo", "users/store.duo"])
        self.cli("fmt", app, "--check")
        self.cli("fmt", folder / "users/api.duo", "--check")
        messy = self.source("use   ./a ;use b/c   as   d;  use ../ x\nuse as\nuse e as as\nfn main(){}\n")
        self.cli("fmt", messy)
        self.assertEqual(messy.read_text(), "use ./a; use b/c as d; use ../x\nuse as\nuse e as as\nfn main() {}\n")
        self.cli("lock", app)
        self.cli("lock", app, "--check")
        (folder / "users/store.duo").write_text('fn key(n: Int) -> Text { return " v" }\n')
        self.cli("lock", app, "--check", status=1)
        for command in ("doc", "explain"):
            text = self.cli(command, app).stdout.decode()
            for name in ("fn orders/api.create(n: Int) -> Text", "fn users/api.create(n: Int) -> Text", "fn orders/store.key(n: Int) -> Text"):
                self.assertIn(name, text)
        app = self.sources("both", {"orders.duo": self.ORDERS, "users.duo": self.USERS, "main.duo": "use orders\nuse users\nfn main() { print(orders.total([])) print(users.total([])) }\n"})
        text = self.cli("doc", app).stdout.decode()
        for line in ("## Record orders.Item\n A single order.", "## Enum users.Status", "## fn orders.total(items: List<orders.Item>) -> Int", "## const users.LIMIT: Text", "## fn users.create(name: Text) -> users.Item"):
            self.assertIn(line, text)
        self.assertNotIn("helper", text)
        counting = "fn count(n: Int) -> Int { if n < 2 { return n } return count(n - 1) + count(n - 2) }\n"
        app = self.sources("counting", {"orders.duo": counting, "users.duo": counting, "main.duo": "use orders\nuse users\nfn main() { print(orders.count(9) + users.count(8)) }\n"})
        out = self.dir / "named"
        self.cli("build", app, "--symbols", "-o", out)
        self.assertIn(b"orders.count\0", out.read_bytes())
        # A change of a private function is no change for others.
        old = self.sources("old", {"main.duo": "private fn a() -> Int { return 1 }\nfn b() -> Int { return a() }\nfn main() { print(b()) }\n"})
        new = self.sources("new", {"main.duo": "private fn a(n: Int) -> Int { return n }\nfn b() -> Int { return a(1) }\nfn main() { print(b()) }\n"})
        self.assertEqual(json.loads(self.cli("diff", old, new, "--json").stdout), {"changes": []})

    def test_operations_need_their_permissions(self):
        """No operation reaches a system call that its permission does not name."""
        core = re.sub(r"//.*", "", re.sub(r'"(?:[^"\\]|\\.)*"', '""', runtime.source(ROOT)))
        parts = {re.match(r"\w+", part)[0]: part for part in re.split(r"^(?:fn|const) ", core, flags=re.M)[1:]}
        calls = {name: set(re.findall(r"__\w+", part)) & set(parts) for name, part in parts.items()}
        systems = {name: {int(n) for n in re.findall(r"__sys\((\d+),", part)} for name, part in parts.items()}
        # A local socket (128) opens its folder to lock it.
        # Memory, the messages of a failure, its place in the source and the signals of a worker. Stores (256)
        # also set what happens when a page of theirs cannot be read.
        always = {1, 3, 7, 9, 11, 17, 25, 28, 72, 73, 202, 228}
        # This one removes the unfinished file of a dead worker, which has the number of this worker in its name.
        self.assertEqual(systems["__httpScrap"], {87, 89})
        systems["__httpScrap"] = set()
        # This one asks whether the program behind a handle is there. It sends the signal 0, which does nothing.
        self.assertEqual(re.findall(r"__sys\(424, .*?\)", core), ["__sys(424, fd, 0, 0, 0, 0, 0)"])
        self.assertEqual(systems["__askProcess"], {424})
        systems["__askProcess"] = set()
        # This one asks which kind of thing an open descriptor is, to find files that a killed worker has left.
        self.assertEqual(systems["__httpIsFile"], {5})
        systems["__httpIsFile"] = set()
        # This one wakes the supervisor of its own server, when a handler begins to wait.
        self.assertEqual(re.findall(r"__sys\(62, .*?, 23, .*?\)", core), ["__sys(62, __word(pool + 56), 23, 0, 0, 0, 0)"])
        self.assertEqual(systems["__httpCalls"], {62})
        systems["__httpCalls"] = set()
        # The timer of duoryn profile. Other programs never have its table of functions.
        self.assertEqual(systems["__sampleEach"], {38})
        systems["__sampleEach"] = set()
        # A test starts its server as a process of its own.
        own = {"__testServer": {57, 109}, "__beginProgram": {2, 97}, "__parallel": {5, 13, 14, 39, 57, 61, 62, 110, 157, 204, 436}}
        allowed = {0: always, 1: set(), 2: set(), 8: {0}, 16: {10}, 64: set(), 512: set(), 1024: {318}, 2048: {13, 14, 35, 36, 38},
                   4: {0, 2, 4, 5, 6, 8, 18, 21, 39, 74, 75, 77, 79, 82, 83, 84, 87, 88, 89, 91, 93, 217, 285},
                   32: {2, 5, 6, 13, 14, 39, 57, 61, 87, 91, 95, 110, 157, 319, 322},
                   128: {0, 2, 6, 13, 14, 16, 18, 35, 36, 38, 39, 40, 41, 42, 44, 45, 48, 49, 50, 51, 52, 54, 55, 56, 61, 62, 77, 87, 97, 110, 128, 157, 160, 204, 232, 233, 285, 288, 291, 319},
                   256: {2, 5, 6, 8, 13, 14, 18, 35, 74, 75, 77, 82, 86, 87, 91, 93, 107, 316, 318},
                   4096: {16, 35, 41, 42, 44, 45, 54, 55, 62, 97, 160, 233},
                   8192: {0, 4, 13, 14, 21, 33, 39, 56, 59, 61, 62, 80, 97, 109, 110, 157, 160, 289, 293, 436}}
        seen = set()
        for source in (ROOT / "src").glob("*.duo"):
            if source.stem in ("core", "standard", "manual"): continue
            for block in re.split(r"\n(?:fn |    (?:\} else )?if )", source.read_text()):
                masks = {0} | {int(n) for n in re.findall(r"effect\((\d+)\)", block)}
                for name in re.findall(r'(?:runtime|callInstead)\((?:\w+, )?"(__\w+)"\)', block):
                    reached, todo = {name}, [name]
                    while todo:
                        new = calls[todo.pop()] - reached
                        reached |= new
                        todo += new
                    needs = set().union(*(systems[n] for n in reached)) - set().union(own.get(name, set()), *(allowed[n] for n in masks))
                    self.assertEqual(needs, set(), (source.name, name, masks))
                    seen.add(name)
        self.assertGreater(len(seen), 200)

    def test_permissions_have_no_way_around(self):
        """A function that needs a permission says so on every way to it, and private names stay private."""
        now = "fn now(n: Int) -> Int uses clock { return unixMillis() + n }\n"
        late = "record T { a: Int = unixMillis() }\n"
        for code in ["fn main() { print(unixMillis()) }", "const A: Int = unixMillis()\nfn main() { print(A) }",
                     "const A: Int = B\nconst B: Int = randomBytes(8).getOr(bytes(0)).len\nfn main() { print(A) }",
                     late + "fn main() { print(T {}.a) }", late + "record U { t: T = T {} }\nfn main() { print(U {}.t.a) }",
                     late + 'fn main() { print(fromJson<T>("{}").isOk()) }',
                     late + 'record U { l: Option<T> }\nfn main() { print(fromJson<List<Map<Text, U>>>("[]").isOk()) }',
                     late + 'enum E { A(t: T) B }\nfn main() { print(fromJson<E>("{}").isOk()) }',
                     now + "fn main() { print([1].map(now)[0]) }", now + "fn main() { print([1].map(n => now(n))[0]) }",
                     now + "fn main() { print([1, 2].sortedBy(now)[0]) }", now + "fn main() { print([1].parallelMap(now).isOk()) }",
                     "fn main() { print(None<Int>().getOr(unixMillis())) }", "fn main() { assert(1 == 1, intText(unixMillis())) }",
                     "fn show<T>(x: T) -> Int { return unixMillis() }\nfn main() uses clock, console { print(show(1)) }",
                     "fn f() -> Int { if false { return unixMillis() } return 1 }\nfn main() { print(f()) }",
                     "fn f(a: Option<Int>) -> Int { return match a { Some(x) { x } None { unixMillis() } } }\nfn main() { print(f(Some(1))) }",
                     "fn a(n: Int) -> Int { if n == 0 { return 0 } return b(n - 1) }\nfn b(n: Int) -> Int { if n == 5 { return unixMillis() } return a(n) }\nfn main() { print(a(9)) }",
                     'fn f() uses none { print(1) }\nfn main() { f() }', "fn main() uses console { print(bundledCode().len) }",
                     "fn main() uses console { print(bundledCore().len) }"]:
            self.assertRegex(self.cli("check", self.source(code), status=1).stderr, rb"E30[0-9]", code)
        for code in ["fn main() { print(__word(4194304)) }", "fn main() { print([4194304].map(__word)[0]) }", "fn main() { print(4194304.__word()) }",
                     "fn main() { let f = __word print(f(4194304)) }", "fn __word(a: Int) -> Int { return a }\nfn main() { print(__word(1)) }",
                     "use time\nfn main() { print(time.__word(4194304)) }", 'test "a" { print(__word(4194304)) }\nfn main() {}',
                     "record R { a: Int = __word(4194304) }\nfn main() { print(R {}.a) }", "const A: Int = __word(4194304)\nfn main() { print(A) }",
                     "fn f<__T>(a: __T) -> __T { return a }\nfn main() { print(f(1)) }"]:
            self.cli("check", self.source(code), status=1)

    def test_sources_show_what_they_are(self):
        """No character makes an editor or a terminal show another program, and messages have none of them."""
        for code, place in [("fn main() { // \u202e } sesu\n}\n", b"1:16"), ("fn main() { // a \u2066 b \u2069\n}\n", b"1:18"),
                            ('fn main() {\n    print("a\u202e")\n}\n', b"2:13"), ('fn main() {\n    print("""\n        a\n        \u2067\n        """)\n}\n', b"4:"),
                            ("fn main() { // a\r    print(1)\n}\n", b"1:17"), ("fn main() {\r    print(1)\r}\r", b"1:12"),
                            ("fn main() { // \x1b[2K\n}\n", b"1:16"), ("fn main() { // a\b\n}\n", b"1:17"), ("fn main() { // a\x7f\n}\n", b"1:17")]:
            path = self.dir / "app.duo"
            path.write_bytes(code.encode())
            for command in ("check", "fmt"):
                self.assertRegex(self.cli(command, path, status=1).stderr, b"app.duo:" + place + rb".*  E107  the (sign U\+20..|control character)", code)
            self.assertEqual(path.read_bytes(), code.encode())
        path = self.dir / "app.duo"
        path.write_bytes('fn main() { // \u00e9 \u05d0\r\n    print("\\u202e")\r\n}'.encode())
        self.cli("check", path)
        path = self.dir / "e\x1b[31m\n.duo"
        path.write_text("fn main()  { x }\n")
        for command in ("check", "lint", "fmt"):
            done = self.cli(command, path, *(["--check"] if command == "fmt" else []), status=1)
            self.assertNotRegex(done.stdout + done.stderr, rb"\x1b")
        self.assertIn(b"e?[31m?.duo:1:14  E205", self.cli("check", path, status=1).stderr)
        self.assertNotIn(b"\x1b", self.cli("\x1b[2J", status=1).stderr)

    def test_parallel_items_that_stay_in_files(self):
        """A worker reads bytes of its item that are still in their file, and gets no socket."""
        (self.dir / "data").write_bytes(bytes(i % 251 for i in range(300000)))
        self.assertEqual(self.cli("run", self.source("""record Work { part: Bytes, n: Int }

fn add(work: Work) -> Int {
    var sum = work.n
    for b in work.part { sum += b }
    return sum
}

fn main() uses files, console {
    let all = fileBytes("data").getOr(bytes(0))
    var work = emptyList<Work>()
    for i in 0..6 { work.push(Work { part: all.slice(i * 50000, i * 50000 + 50000), n: i }) }
    print(toJson(work.parallelMap(add).getOr([])))
    print(add(work[5]))
}
""")).stdout.decode(), "[" + ",".join(str(sum(b % 251 for b in range(i * 50000, i * 50000 + 50000)) + i) for i in range(6)) + "]\n" + str(sum(b % 251 for b in range(250000, 300000)) + 5) + "\n")
        app = self.build("""fn count(n: Int) -> Int {
    var sum = 0
    while true { sum = bitXor(sum * 3 % 1000003, n) }
}

fn main() uses files, net, console {
    let kept = fileBytes("data").getOr(bytes(0))
    let server = listen(0)
    if server.isOk() { print([1].parallelMap(count).isOk()) }
    print(createFile("copy", kept).isOk())
}
""")
        with subprocess.Popen([app], cwd=self.dir, stdout=subprocess.DEVNULL) as running:
            try:
                for pid, server in ((running.pid, True), (None, False)):
                    links = []
                    for _ in range(500):
                        if pid is None: pid = next(iter(Path(f"/proc/{running.pid}/task/{running.pid}/children").read_text().split()), None)
                        if pid is not None:
                            with contextlib.suppress(FileNotFoundError): links = [os.readlink(f"/proc/{pid}/fd/{n}") for n in os.listdir(f"/proc/{pid}/fd")]
                        if str(self.dir / "data") in links and any("socket:" in link for link in links) == server: break
                        time.sleep(0.01)
                    self.assertIn(str(self.dir / "data"), links)
                    self.assertEqual(any("socket:" in link for link in links), server, links)
            finally:
                running.kill()

    def test_length_of_a_file_with_holes(self):
        """No value has a length that the optimizer does not expect, or an index in front of a list would pass."""
        code = """fn peek(b: Bytes, a: List<Int>) -> Int {
    let x = b.len * 2
    if x < a.len { return a[x] }
    return -5
}

fn main() uses files, args, console {
    match fileBytes(arg(0)) {
        Ok(b) { print(intText(b.len) + " " + intText(peek(b, [1, 2, 3]))) }
        Err(e) { print(e) }
    }
    match fileBytes(arg(0), 0, 1 << 60) { Ok(b) { print(b.len) } Err(e) { print(e) } }
}
""".replace("1 << 60", str(2 ** 60))
        app = self.build(code)
        with tempfile.NamedTemporaryFile(dir="/dev/shm") as file:
            for size in (2 ** 63 - 1, 2 ** 60 + 1):
                os.truncate(file.name, size)
                self.assertEqual(subprocess.run([app, file.name], capture_output=True, timeout=15).stdout.decode(), f"more than 1 EiB of one file, read it in parts: {file.name}\n{2 ** 60}\n")
            os.truncate(file.name, 2 ** 60)
            self.assertEqual(subprocess.run([app, file.name], capture_output=True, timeout=15).stdout.decode(), f"{2 ** 60} -5\n{2 ** 60}\n")

    def test_limits_of_hostile_programs(self):
        """What no real program does ends with its limit after a short time."""
        record = "record R { " + ", ".join(f"a{i}: Int = {i}" for i in range(20000)) + " }\nfn main() { print(R {}.a7) }"
        self.assertIn(b"E413  more than 6000 values of this expression wait", self.cli("check", self.source(record), status=1).stderr)
        record = "record R { " + ", ".join(f"a{i}: Int = {i}" for i in range(5000)) + " }\nfn main() { print(R {}.a4999) }"
        self.assertEqual(self.cli("run", self.source(record)).stdout, b"4999\n")
        for code in ("fn f<T>(x: T, n: Int) -> Int { if n == 0 { return 0 } return f(Some(x), n - 1) + f([x], n - 1) }\nfn main() { print(f(1, 3)) }",):
            self.assertIn(b"endless versions of f, it calls itself with another type each time", self.cli("check", self.source(code), status=1).stderr)
        self.assertEqual(self.cli("run", self.source("fn main() { let a = [" + "1," * 100000 + "] print(a.len) }")).stdout, b"100000\n")
        # The message names the part that was asked for, whatever its numbers are.
        for first, end in ((-2 ** 63 + 1, 1), (2 ** 63 - 1, -2), (-1, 2 ** 63 - 1)):
            done = self.cli("run", self.source(f"fn cut(a: List<Int>, i: Int, j: Int) -> Int {{ return a.slice(i, j).len }}\nfn main() {{ print(cut([1, 2], {first}, {end})) }}"), status=1)
            self.assertIn(b"slice", done.stderr)
        for mask, mode in ((0o077, 0o700), (0o022, 0o755), (0o002, 0o775)):
            app = self.dir / f"app{mask}"
            subprocess.run([DUO, "build", self.source("fn main() { print(1) }"), "-o", app], check=True, stdout=subprocess.DEVNULL, umask=mask)
            self.assertEqual(app.stat().st_mode & 0o777, mode)

    def test_failed_sync_stays_failed(self):
        """The system tells only once that data did not reach the disk. Afterwards no process may hear that all is well."""
        system = ctypes.CDLL(None, use_errno=True)
        rules = struct.pack("<" + "HBBI" * 4, 0x20, 0, 0, 0, 0x15, 0, 1, 75, 6, 0, 0, 0x7fc00000, 6, 0, 0, 0x7fff0000)
        code = ctypes.create_string_buffer(rules)
        program = ctypes.create_string_buffer(struct.pack("<HxxxxxxQ", 4, ctypes.addressof(code)))
        word = ctypes.c_ulong

        def started(app, **options):
            """Run a program whose first fdatasync fails, while the others work."""
            ours, theirs = socket.socketpair()
            def ask_us():
                if system.prctl(38, word(1), word(0), word(0), word(0)): os._exit(99)
                fd = system.syscall(word(317), word(1), word(8), program)
                if fd < 0: os._exit(98)
                socket.send_fds(theirs, [b"x"], [fd])
            process = subprocess.Popen([app], stdout=subprocess.PIPE, preexec_fn=ask_us, cwd=self.dir, **options)
            fd = socket.recv_fds(ours, 1, 1)[1][0]
            ours.close()
            theirs.close()
            def answer():
                error = -5
                while True:
                    ready = select.poll()
                    ready.register(fd, select.POLLIN)
                    if any(event & select.POLLHUP for _, event in ready.poll()): break
                    call = bytearray(80)
                    try:
                        fcntl.ioctl(fd, 0xc0502100, call)
                        fcntl.ioctl(fd, 0xc0182101, struct.pack("<Qqii", struct.unpack_from("<Q", call)[0], 0, error, 0 if error else 1))
                    except OSError as reason:
                        if reason.errno != errno.ENOENT: raise
                    error = 0
                os.close(fd)
            thread = threading.Thread(target=answer)
            thread.start()
            return process, thread

        told = """fn told(r: Result<Bool>) -> Text { return match r { Ok(_x) { "fine" } Err(e) { e } } }
"""
        later = "an earlier syncFile failed, so data can be missing on the disk: end the program and read the file again, open file 1"
        process, thread = started(self.build(told + """fn main() uses files, console {
    let a = openFile("a", true)?
    let b = openFile("b", true)?
    for _ in 0..3 { print(told(syncFile(a))) print(told(syncFile(b))) }
    closeFile(a)?
    print(openFile("a", true)?)
    print(told(syncFile(a)))
}"""))
        out = process.communicate(timeout=20)[0].decode().splitlines()
        thread.join()
        self.assertIn(": open file 1", out[0])
        self.assertEqual(out[1:], ["fine", later, "fine", later, "fine", "1", "fine"])

        process, thread = started(self.build("use http\n" + told + """fn handle(r: Request) -> Response uses files, clock {
    sleepMillis(20)
    return Response { body: told(syncFile(if r.path == "/b" { 2 } else { 1 })) }
}
fn main() uses net, files, console, clock {
    openFile("a", true)?
    openFile("b", true)?
    print(listen(0)?)
    serveHttp(handle, 3)
    print(told(syncFile(1))) print(told(syncFile(2)))
}"""))
        try:
            port = int(process.stdout.readline())
            def ask(path):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as answer: return answer.read().decode()
            self.assertIn(": open file 1", ask("/a"))
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                self.assertEqual(set(pool.map(ask, ["/a"] * 30)), {later})
                self.assertEqual(set(pool.map(ask, ["/b"] * 30)), {"fine"})
                for worker in Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split(): os.kill(int(worker), signal.SIGKILL)
                time.sleep(.3)
                self.assertEqual(set(pool.map(ask, ["/a"] * 30)), {later})
            # The program behind the server knows it as well.
            process.terminate()
            self.assertEqual(process.stdout.read().decode().splitlines(), [later, "fine"])
        finally:
            process.terminate()
            process.wait(10)
            process.stdout.close()
            thread.join()

    def test_build_where_umask_is_refused(self):
        """A program that was built inside a strict sandbox can be started."""
        rules = struct.pack("<" + "HBBI" * 4, 0x20, 0, 0, 0, 0x15, 0, 1, 95, 6, 0, 0, 0x50001, 6, 0, 0, 0x7fff0000)
        code = ctypes.create_string_buffer(rules)
        program = ctypes.create_string_buffer(struct.pack("<HxxxxxxQ", 4, ctypes.addressof(code)))
        system = ctypes.CDLL(None, use_errno=True)
        word = ctypes.c_ulong

        def refuse():
            if system.prctl(38, word(1), word(0), word(0), word(0)) or system.prctl(22, word(2), program, word(0), word(0)):
                os._exit(99)
        app = self.dir / "app"
        subprocess.run([DUO, "build", self.source("fn main() { print(1) }"), "-o", app], check=True, stdout=subprocess.DEVNULL, preexec_fn=refuse)
        self.assertEqual(app.stat().st_mode & 0o777, 0o755)
        self.assertEqual(subprocess.run([app], capture_output=True, timeout=15).stdout, b"1\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
