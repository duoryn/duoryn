"""Write the tables of std/unicode.duo and std/font.duo from the Unicode data of this Python and from
the files of the Unicode Character Database of the same version, whose folder is the argument:
ArabicShaping.txt, BidiBrackets.txt, BidiMirroring.txt, DerivedCoreProperties.txt, GraphemeBreakProperty.txt,
IndicPositionalCategory.txt, IndicSyllabicCategory.txt and emoji-data.txt."""
import base64
import re
import sys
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



def read(name, wanted=None):
    """A value for each character. With `wanted` the lines name it in front of the value."""
    values = {}
    for line in next(Path(sys.argv[1]).rglob(name)).read_text(encoding="utf8").splitlines():
        cells = [cell.strip() for cell in line.split("#")[0].split(";")]
        if len(cells) > 1 and (not wanted or cells[1] == wanted):
            first, _, end = cells[0].partition("..")
            for code in range(int(first, 16), int(end or first, 16) + 1):
                values[code] = cells[-1] if name != "ArabicShaping.txt" else cells[2]
    return values


def spans(value_of, size, codes=range(0x110000)):
    """The first character of each range with the same value, times `size`, plus the value. None joins the one before."""
    out = []
    for code in codes:
        value = value_of(code)
        if value is not None and (not out or out[-1] % size != value):
            out.append(code * size + value)
    return out


# The class for the direction of a text, in the order of the names in std/unicode.duo.
DIRECTIONS = "L R AL EN AN ES ET CS NSM BN B S WS ON LRE RLE LRO RLO PDF LRI RLI FSI PDI".split()
# What begins a new letter as readers count them.
PARTS = ["", "Control", "Extend", "SpacingMark", "Prepend", "L", "V", "T", "LV", "Regional_Indicator", "ZWJ", "Picture",
         "Consonant", "Linker"]
breaks = read("GraphemeBreakProperty.txt")
conjuncts = read("DerivedCoreProperties.txt", "InCB")
pictures = read("emoji-data.txt", "Extended_Pictographic")
brackets = read("BidiBrackets.txt")


def traits(code):
    direction = unicodedata.bidirectional(chr(code))
    if not direction:
        return None
    part = {"CR": "Control", "LF": "Control", "LVT": "LV", None: ""}.get(breaks.get(code), breaks.get(code))
    if code in pictures:
        part = "Picture"
    if conjuncts.get(code) in ("Consonant", "Linker"):
        part = conjuncts[code]
    return DIRECTIONS.index(direction) + 32 * PARTS.index(part) + 512 * " oc".index(brackets.get(code, " "))


mirrors = {code: int(other, 16) for code, other in read("BidiMirroring.txt").items()}
assert all(mirrors[mirrors[code]] == code for code in mirrors)


def steps(numbers):
    """A text with the distance of each number from the one before."""
    return " ".join(str(n - before) for before, n in zip([0, *numbers], numbers))


# What std/font.duo has to know about the letters of scripts that change their form. Scripts that join letters:
# how a letter joins, and 32 times the order of its marks. Others: the class of the letter in its syllable, in the
# order of the names in std/font.duo, and 32 times 1 to 4 for a vowel sign on the left, top, bottom or right.
JOINS = {"R": 1, "D": 2, "L": 3, "C": 4, "T": 5}
# The dots of shin and dagesh come first, then holam, the other vowels and the accents.
HEBREW = [24, 25, 21, 23, 19, 11, 12, 13, 15, 16, 17, 18, 10, 14, 20, 22, 220, 222, 228, 230]
# Signs that change the letter come first, then shadda and the vowels.
ARABIC = [33, 27, 28, 29, 30, 31, 32, 34, 35, 36, 220, 230]
CHANGES = [0x655, 0x6E3, 0x8CF, 0x8D3, 0x654, 0x658, 0x6DC, 0x6E7, 0x6E8, 0x8CA, 0x8CB, 0x8CD, 0x8CE, 0x8F3]
SYLLABLES = {"Consonant": 1, "Consonant_Dead": 1, "Ra": 2, "Vowel_Independent": 3, "Nukta": 4, "Virama": 5,
             "Vowel_Dependent": 6, "Pure_Killer": 6, "Bindu": 7, "Visarga": 7, "Syllable_Modifier": 7,
             "Gemination_Mark": 7, "Cantillation_Mark": 8, "Avagraha": 9, "Consonant_Placeholder": 10, "Number": 10,
             "Consonant_Preceding_Repha": 12, "Consonant_With_Stacker": 13, "Consonant_Medial": 14}
RA = [0x930, 0x9B0, 0x9F0, 0xA30, 0xAB0, 0xB30, 0xBB0, 0xC30, 0xCB0, 0xD30]
joins = read("ArabicShaping.txt")
syllables = read("IndicSyllabicCategory.txt")
sides = read("IndicPositionalCategory.txt")


def forms(code):
    order = unicodedata.combining(chr(code))
    if 0x590 <= code < 0x600:
        return 32 * (HEBREW.index(order) + 1) if order else 0
    if 0x600 <= code < 0x900:
        join = JOINS.get(joins.get(code), 5 if unicodedata.category(chr(code)) in ("Mn", "Me", "Cf") else 0)
        return join + 32 * (0 if not order else 1 + (order == 230) if code in CHANGES else ARABIC.index(order) + 3)
    if 0xE00 <= code < 0xF00:
        return 32 * {103: 1, 118: 1, 9: 2, 107: 3, 122: 3}.get(order, 0)
    side = sides.get(code, "")
    place = next((n + 1 for n, name in enumerate(["Left", "Top", "Bottom", "Right"]) if side == name), 4)
    kind = SYLLABLES.get("Ra" if code in RA else syllables.get(code), 0)
    return kind + 32 * place * (kind == 6)


shaped = [*range(0x590, 0xF01), *range(0x1CD0, 0x1D01), *range(0xA8E0, 0xA901)]
# Letters with two parts, which a font may have as one: -letter for one that stays whole when it can, and the parts.
splits = []
for code in range(0x600, 0xD80):
    words = unicodedata.decomposition(chr(code)).split()
    parts = [int(word, 16) for word in words if "<" not in words[0]]
    if len(parts) == 2 and code not in (0x9DC, 0x9DD, 0xB94):
        whole = unicodedata.combining(chr(parts[1])) and unicodedata.normalize("NFC", chr(code)) == chr(code)
        splits += [-code if (whole or code == 0x9DF) and parts[0] not in sides else code, *parts]

path = Path(__file__).resolve().parents[1] / "std/unicode.duo"
table = [n for first, last, step, change in ranges for n in (first, last, step or 1, change)]
source = path.read_text(encoding="utf8")
source = re.sub("const PLAIN: List<Int> = .*", f"const PLAIN: List<Int> = {table}", source)
source = re.sub("const PARTS_PACKED: Text = .*", f'const PARTS_PACKED: Text = "{packed}"', source)
source = re.sub("const PARTS_SIZE: Int = .*", f"const PARTS_SIZE: Int = {len(parts_of)}", source)
source = re.sub("const TRAITS_TEXT: Text = .*", f'const TRAITS_TEXT: Text = "{steps(spans(traits, 2048))}"', source)
pairs = [n for code, other in mirrors.items() if code < other for n in (code, other)]
source = re.sub("const MIRRORS_TEXT: Text = .*", f'const MIRRORS_TEXT: Text = "{steps(pairs)}"', source)
path.write_text(source, encoding="utf8")
path = path.with_name("font.duo")
source = path.read_text(encoding="utf8")
source = re.sub("const FORMS_TEXT: Text = .*", f'const FORMS_TEXT: Text = "{steps(spans(forms, 1024, shaped))}"', source)
source = re.sub("const SPLITS: List<Int> = .*", f"const SPLITS: List<Int> = {splits}", source)
path.write_text(source, encoding="utf8")
