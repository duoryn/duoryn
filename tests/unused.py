"""Variables that nothing reads, found without the compiler. Such a program does not compile, so the
random testers put an underscore in front of these names, and compare them now and then."""
import json
import re
import subprocess

# Comments and texts hold no names.
TOKEN = re.compile(r'//[^\n]*|"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"|[A-Za-z_]\w*|\d\w*(?:\.\d\w*)?|\.\.|=>|==|[-+*/%]=|\S', re.S)
CHANGES = ("push", "put", "remove", "dropLast", "insert")


def behind(words, i):
    """The first word of the next statement. Two values side by side belong to two of them."""
    depth, value = 0, False
    while i < len(words):
        word = words[i][0]
        if word in "([{":
            depth, value = depth + 1, False
        elif word in ")]}":
            if not depth:
                break
            depth, value = depth - 1, True
        elif re.match(r'\w|"', word):
            if value and not depth:
                break
            value = True
        elif word != "?":
            value = False
        i += 1
    return i


class Reads:
    """Tells whether a word reads the variable that it names, or only changes it."""

    def __init__(self, words):
        self.words = [m[0] for m in words] + ["", ""]
        self.other, open_ = {}, []
        for i, word in enumerate(self.words):
            if word and word in "([{":
                open_.append(i)
            elif word and word in ")]}" and open_:
                self.other[i] = open_.pop()
                self.other[self.other[i]] = i

    def at(self, i):
        words, end = self.words, i + 1
        while True:
            if words[end] == "[":
                end = self.other[end] + 1
            elif words[end] == "." and words[end + 2] != "(":
                end += 2
            elif words[end] == "." and words[end + 1] == "getOr" and (words[self.other[end + 2] + 1] in (".", "[") or self.assigns(self.other[end + 2] + 1)):
                end = self.other[end + 2] + 1
            else:
                break
        if self.assigns(end):
            return False
        return not (words[end] == "." and words[end + 1] in CHANGES) or self.taken(i, self.other[end + 2] + 1)

    def assigns(self, i):
        return self.words[i] == "=" or len(self.words[i]) == 2 and self.words[i][0] in "+-*/%" and self.words[i][1] == "="

    def taken(self, first, behind):
        """Whether something uses the value of these words."""
        before = self.words[first - 1]
        if before not in "{};)]?" and (not re.match(r'\w|"', before) or before in ("return", "in", "if", "while", "match", "else")):
            return True
        if self.words[behind] in (".", "[", "?") or self.words[behind] in ("+", "-", "*", "/", "%", "==", "<", ">", "&", "|", "!", "="):
            return True
        if self.words[behind] != "}":
            return False
        # The last line of its block. Go back from the brace to the word that the block belongs to.
        close = behind
        i = self.other[close] - 1
        if self.words[i] == "=>":
            return True
        # Another if or match can stand in between, in the head: if match a { 1 { b } else { c } } { d }
        inner = False
        if self.words[i] == "else":
            i = self.other[i - 1] - 1
        while inner or self.words[i] not in ("if", "for", "while", "match", "fn", "test"):
            if self.words[i] in ("if", "match"):
                inner = False
                if self.words[i - 1] == "else":
                    inner, i = True, self.other[i - 2]
            elif self.words[i] == "}":
                i = self.other[i]
                if self.words[i - 1] == "else":
                    i = self.other[i - 2]
                inner = inner or self.words[i + 2] != ":" and self.words[i + 1] != "}"
            elif self.words[i] and self.words[i] in ")]":
                i = self.other[i]
            elif self.words[i] == "{":
                # The list of the arms of a match
                close, inner = self.other[i], False
            i -= 1
        if self.words[i] in ("for", "while", "fn", "test"):
            return False
        while self.words[i - 1] == "else":
            while self.words[i] != "if" or self.words[i - 1] == "else":
                i = self.other[i] - 1 if self.words[i] and self.words[i] in ")]}" else i - 1
        end = close + 1
        while self.words[end] == "else":
            while self.words[end] != "{" or self.words[end + 2] == ":":
                end = self.other[end] + 1 if self.words[end] and self.words[end] in "([{" else end + 1
            end = self.other[end] + 1
        return self.taken(i, end)


def stands(words, i, j):
    """Whether word j is the variable that word i declares. One with a function can be called, also behind a dot."""
    if words[j][0] != words[i][0]:
        return False
    if words[j + 1][0] == "(":
        return words[i + 1][0] == ":" and words[i + 2][0] == "fn"
    return words[j - 1][0] != "." and words[j + 1][0] != ":"


def names(code):
    """The place in the text of every new variable that its block does not read again."""
    words = [m for m in TOKEN.finditer(code) if not m[0].startswith("//")]
    reads = Reads(words)
    # The braces behind a position, to find the end of its block.
    depth, found = 0, []
    depths = []
    for m in words:
        depth += (m[0] == "{") - (m[0] == "}")
        depths.append(depth)
    for i, m in enumerate(words[:-1]):
        if m[0] not in ("let", "var") or not re.match(r"[A-Za-z]", words[i + 1][0]):
            continue
        start = i + 2
        while words[start][0] != "=":
            start += 1
        # The value of the variable cannot use it. The same word there is a module or a field.
        for j in range(behind(words, start + 1), len(words)):
            if depths[j] < depths[i]:
                found.append(words[i + 1].start())
                break
            if stands(words, i + 1, j) and reads.at(j):
                break
    return found


def quiet(code):
    """The program with an underscore in front of these names, also in the lines that change them."""
    words = [m for m in TOKEN.finditer(code) if not m[0].startswith("//")]
    found, places = set(names(code)), set()
    for i, m in enumerate(words):
        if m.start() not in found:
            continue
        depth = 0
        for j in range(i, len(words)):
            depth += (words[j][0] == "{") - (words[j][0] == "}")
            if depth < 0:
                break
            if j == i or stands(words, i, j):
                places.add(words[j].start())
    for at in sorted(places, reverse=True):
        code = code[:at] + "_" + code[at:]
    return code


def agrees(compiler, path):
    """Whether check --all finds the same names in this program, which has no other error."""
    code = path.read_text(encoding="utf8")
    want = sorted((code.count("\n", 0, at) + 1, len(code[code.rfind("\n", 0, at) + 1:at].encode()) + 1) for at in names(code))
    done = subprocess.run([compiler, "check", str(path), "--all", "--json"], capture_output=True, text=True, timeout=60)
    errors = [json.loads(line)["error"] for line in done.stdout.splitlines() if '"error"' in line]
    got = sorted((e["line"], e["column"]) for e in errors if any(words in e["message"] for words in ("nothing uses", "nothing reads", "nothing looks at")))
    # Variables behind => count as parameters. A program that has too many of them is told so in its run as well.
    if got == want and len(got) == len(errors) or any(e["code"] == "E105" for e in errors):
        return True
    others = [e for e in errors if (e["line"], e["column"]) not in want]
    print(f"{path}: the compiler did not tell the unused names at {sorted(set(want) - set(got))}, and it told {others[:20]}", flush=True)
    return False
