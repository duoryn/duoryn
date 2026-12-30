"""Write the table of std/unicode.duo from the Unicode data of this Python."""
import re
import unicodedata
from pathlib import Path

MARKS = [(0x300, 0x36F), (0x1AB0, 0x1AFF), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF), (0xFE20, 0xFE2F)]


def is_mark(char):
    return any(first <= ord(char) <= last for first, last in MARKS)


# [first, last, step, difference] for characters that change by the same number
ranges = []
for code in range(128, 0x110000):
    parts = unicodedata.normalize("NFD", chr(code))
    if len(parts) == 1 or is_mark(parts[0]) or not all(is_mark(part) for part in parts[1:]):
        continue
    change = ord(parts[0]) - code
    last = ranges[-1] if ranges else [0, 0, 0, 0]
    step = code - last[1]
    if last[3] == change and step in (1, 2) and last[2] in (0, step):
        last[1:3] = code, step
    else:
        ranges.append([code, code, 0, change])
path = Path(__file__).resolve().parents[1] / "std/unicode.duo"
table = [n for first, last, step, change in ranges for n in (first, last, step or 1, change)]
source = path.read_text(encoding="utf8")
path.write_text(re.sub("const PLAIN: List<Int> = .*", f"const PLAIN: List<Int> = {table}", source), encoding="utf8")
