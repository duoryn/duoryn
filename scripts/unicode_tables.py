"""Write the tables of std/unicode.duo from the Unicode data of this Python."""
import base64
import re
import unicodedata
import zlib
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


def number(n):
    """In groups of seven bits, the lowest first."""
    out = bytearray()
    while n > 127:
        out.append(128 + n % 128)
        n >>= 7
    out.append(n)
    return bytes(out)


# The parts of each character, and the class of each mark. For a character: the distance from the last one, its
# class, 4 times the count of its parts plus 1 for a pair that NFC joins and 2 for parts of NFKC and NFKD only,
# and the parts, each as the difference from the part before with the sign in the lowest bit.
parts_of = bytearray()
before = part = 0
for code in range(0x110000):
    char = chr(code)
    words = unicodedata.decomposition(char).split()
    order = unicodedata.combining(char)
    # The syllables of Korean follow a rule, see withParts.
    if not words and not order or 0xAC00 <= code <= 0xD7A3:
        continue
    only_compatible = bool(words) and words[0].startswith("<")
    codes = [int(word, 16) for word in words[only_compatible:]]
    joins = len(codes) == 2 and not only_compatible and unicodedata.normalize("NFC", char) == char
    parts_of += number(code - before) + number(order) + number(4 * len(codes) + joins + 2 * only_compatible)
    before = code
    for one in codes:
        parts_of += number(2 * (one - part) if one >= part else 2 * (part - one) - 1)
        part = one
deflate = zlib.compressobj(9, zlib.DEFLATED, -15, 9)
packed = base64.b64encode(deflate.compress(bytes(parts_of)) + deflate.flush()).decode()

path = Path(__file__).resolve().parents[1] / "std/unicode.duo"
table = [n for first, last, step, change in ranges for n in (first, last, step or 1, change)]
source = path.read_text(encoding="utf8")
source = re.sub("const PLAIN: List<Int> = .*", f"const PLAIN: List<Int> = {table}", source)
source = re.sub("const PARTS_PACKED: Text = .*", f'const PARTS_PACKED: Text = "{packed}"', source)
source = re.sub("const PARTS_SIZE: Int = .*", f"const PARTS_SIZE: Int = {len(parts_of)}", source)
path.write_text(source, encoding="utf8")
