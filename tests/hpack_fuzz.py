#!/usr/bin/env python3
"""Compare the module hpack with a model in Python: random headers with all forms of the standard and a
table that changes its size, and broken blocks, which must give an error and never stop the program.

    python3 tests/hpack_fuzz.py --seed 1 --seconds 30
"""
import argparse
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).parents[1]
SOURCE = '''use hpack
use crypto
use web

fn main() uses console, input {
    var table = HpackTable {}
    while true {
        let line = match readLine().getOr(None) { Some(text) { text } None { return } }
        match hpackRead(table, fromHex(line).getOr(""), 60000) {
            Ok(head) {
                table = head.table
                print("ok", head.size, table.size, head.fields.map(f => hexText(f.name) + "=" + hexText(f.value)).join(";"), head.fields.map(f => hexText(hpackWrite(lossyText(f.name), f.value))).join(""))
            }
            Err(why) {
                table = HpackTable {}
                print("error", why)
            }
        }
    }
}
'''
MODULE = (ROOT / "std/hpack.duo").read_text()
STATIC = [tuple(entry.encode().split(b": ", 1)) for entry in re.findall(r'"([^"]+: [^"]*)"', MODULE.split("HPACK_STATIC: List<Text> = [")[1].split("\n]")[0])]
CODES, code, last = {}, 0, 0
for size, letter in sorted((ord(c) - 60, i) for i, c in enumerate(re.search(r'HPACK_LENGTHS = "([^"]+)"', MODULE)[1])):
    code <<= size - last
    CODES[letter] = f"{code:0{size}b}"
    code, last = code + 1, size
LETTERS = {bits: letter for letter, bits in CODES.items()}


def number(first, bits, value):
    most = 2 ** bits - 1
    if value < most: return bytes([first + value])
    out, value = [first + most], value - most
    while value >= 128:
        out.append(128 + value % 128)
        value //= 128
    return bytes([*out, value])


def text(data, short):
    if not short: return number(0, 7, len(data)) + data
    bits = "".join(CODES[byte] for byte in data)
    bits += "1" * (-len(bits) % 8)
    data = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
    return number(128, 7, len(data)) + data


class Sender:
    def __init__(self, limit=4096): self.table, self.limit = [], limit

    def size(self): return sum(32 + len(n) + len(v) for n, v in self.table)

    def cut(self):
        while self.size() > self.limit: self.table.pop()

    def resize(self, limit):
        self.limit = limit
        self.cut()
        return number(32, 5, limit)

    def field(self, r, name, value):
        known = STATIC + self.table
        whole = [i + 1 for i, field in enumerate(known) if field == (name, value)]
        named = [i + 1 for i, field in enumerate(known) if field[0] == name]
        if whole and r.random() < 0.9: return number(128, 7, r.choice(whole))
        first, bits = r.choice([(64, 6), (64, 6), (0, 4), (16, 4)])
        out = number(first, bits, r.choice(named)) if named and r.random() < 0.9 else number(first, bits, 0) + text(name, r.random() < 0.5)
        if first == 64:
            self.table.insert(0, (name, value))
            self.cut()
        return out + text(value, r.random() < 0.6)


def reads(block):
    """The headers of a block of hpackWrite, which uses no table."""
    out, at = [], 0
    def take(bits):
        nonlocal at
        value, most = block[at] % 2 ** bits, 2 ** bits - 1
        at += 1
        if value == most:
            shift = 0
            while True:
                value += block[at] % 128 << shift
                at, shift = at + 1, shift + 7
                if block[at - 1] < 128: break
        return value
    def word():
        nonlocal at
        assert block[at] < 128
        size = take(7)
        at += size
        return block[at - size:at]
    while at < len(block):
        if block[at] >= 128:
            out.append(STATIC[take(7) - 1])
            continue
        assert block[at] < 16
        known = take(4)
        name = STATIC[known - 1][0] if known else word()
        out.append((name, word()))
    return out


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--seconds", type=float, default=30)
    options = options.parse_args()
    r, end, blocks, broken = random.Random(options.seed), time.time() + options.seconds, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "main.duo").write_text(SOURCE)
        subprocess.run([ROOT / "duoryn", "build", Path(folder) / "main.duo", "-o", Path(folder) / "main"], check=True, stdout=subprocess.DEVNULL)
        program = subprocess.Popen([Path(folder) / "main"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        def ask(block):
            program.stdin.write(block.hex() + "\n")
            program.stdin.flush()
            line = program.stdout.readline()
            assert line, f"the program has ended with {block.hex()}"
            return line.rstrip("\n")
        # The end of a text has bits that are all 1, and the number of a table is a part of a header or an error.
        for wrong in ["80", "be", "4001", "40", "3fe21f", "8220", "008100", "0083ffffff", "0085fffffffff000", "7fffffffffff7f", "00" + "ff" * 9]:
            assert ask(bytes.fromhex(wrong)).startswith("error"), wrong
        sender = Sender()
        while time.time() < end:
            fields, block = [], b""
            if r.random() < 0.1:
                for _ in range(r.randrange(1, 3)): block += sender.resize(r.choice([0, 40, 100, 1000, 4096, r.randrange(4097)]))
            for _ in range(r.choice([0, 1, 3, 10, 40])):
                kind = r.random()
                name, value = r.choice(STATIC) if kind < 0.4 or not sender.table else r.choice(sender.table)
                if kind > 0.6: value = r.randbytes(r.choice([0, 1, 5, 30, 300])) if r.random() < 0.5 else bytes(r.choice(b"abcdefgh0123456789 -/=") for _ in range(r.choice([1, 10, 127, 128, 5000])))
                if kind > 0.8: name = bytes(r.choice(b"abcdefghijklmnopqrstuvwxyz-") for _ in range(r.choice([1, 2, 10, 150])))
                fields.append((name, value))
                block += sender.field(r, name, value)
            size = sum(32 + len(n) + len(v) for n, v in fields)
            state, total, table, *rest = ask(block).split(" ")
            assert (state, int(total), int(table)) == ("ok", size, sender.size()), (state, total, table, rest, size, sender.size(), block.hex())
            if size <= 60000:
                assert rest[0] == ";".join(n.hex() + "=" + v.hex() for n, v in fields), block.hex()
                assert reads(bytes.fromhex(rest[1])) == fields, rest[1]
            blocks += 1
            if r.random() < 0.2:
                # Something else in one place, or an end too early. Any answer is good, but there has to be one.
                other = bytearray(block or b"\x82")
                for _ in range(r.randrange(1, 4)): other[r.randrange(len(other))] = r.randrange(256)
                ask(bytes(other[:r.randrange(len(other) + 1)]))
                broken += 1
                # An error makes a new table, and nothing else does.
                ask(b"\x80")
                sender = Sender()
        program.stdin.close()
        assert program.wait(10) == 0
    print(f"{blocks} blocks of headers read right, {broken} broken ones survived")


if __name__ == "__main__": main()
