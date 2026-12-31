#!/usr/bin/env python3
"""Compare the portable translation of single instructions with the processor.

Builds executables in the layout of the Duoryn compiler that run random
instructions with random operands, once natively and once translated to
WebAssembly. Registers, vectors, memory and all conditions must agree.
Needs Linux x86-64, the GNU assembler and Bun.

    python3 portable/instructions.py [--seed N] [--seconds N]
"""
import argparse
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CELLS = 0x10000000
# Far enough from the start that an address without its offset also lies behind it. No program of
# Duoryn has one that does not, see address in translate.ts.
SCRATCH = CELLS + 0x2100
VALUES = CELLS + 0x2200
RESULTS = CELLS + 0x2400
SIZE = 256
TESTS = 240
REGS = "rax rcx rdx rbx rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
NAMES = {
    8: dict((r, r) for r in REGS),
    4: dict(zip(REGS, "eax ecx edx ebx esi edi r8d r9d r10d r11d r12d r13d r14d r15d".split())),
    2: dict(zip(REGS, "ax cx dx bx si di r8w r9w r10w r11w r12w r13w r14w r15w".split())),
    1: dict(zip(REGS, "al cl dl bl sil dil r8b r9b r10b r11b r12b r13b r14b r15b".split())),
}
POINTER = {1: "byte ptr", 2: "word ptr", 4: "dword ptr", 8: "qword ptr", 16: "xmmword ptr"}
ALL = "o no b ae e ne be a s ns l ge le g".split()
UNORDERED = "b ae e ne be a p np".split()


def word(r):
    kind = r.random()
    if kind < 0.35:
        return r.choice([0, 1, 2, 7, 8, 9, 10, 63, 64, 99, 100, 127, 128, 255, 256, 65535, 65536, 2**31 - 1, 2**31, 2**32 - 1, 2**32,
                         2**63 - 1, 2**63, 2**64 - 1, 2**64 - 2, 2**64 - 128, 2**64 - 2**31, 0x0101010101010101, 0x8080808080808080])
    if kind < 0.6:
        return r.getrandbits(r.choice([4, 8, 16, 31, 32, 33, 48, 63]))
    if kind < 0.7:
        return -r.getrandbits(r.choice([4, 8, 16, 31, 40])) % 2**64
    return r.getrandbits(64)


def number(r):
    """The bits of a binary64 value."""
    x = r.choice([0.0, -0.0, 1.0, -1.0, 0.5, 1.5, 3.0, 1e300, -1e300, 5e-324, float("inf"), float("-inf"), float("nan"), 2.0**63, -(2.0**63), 2.0**53,
                  9.2e18, -9.3e18, r.uniform(-10, 10), r.uniform(-1e6, 1e6), r.random() * 10.0 ** r.randint(-300, 300)])
    return struct.unpack("<Q", struct.pack("<d", x))[0]


class Test:
    def __init__(self, r):
        self.r = r
        self.regs = {x: word(r) for x in REGS}
        self.vec = [[word(r), word(r)] for _ in range(4)]
        self.memory = [word(r) for _ in range(8)]
        self.lines = []
        self.conditions = []
        self.floats = False
        self.data = ""
        self.build()

    def reg(self, *not_these):
        return self.r.choice([x for x in REGS if x not in not_these])

    def imm(self, size):
        n = word(self.r) & 0xFFFFFFFF if size > 1 else word(self.r) & 0xFF
        if size == 1:
            return n - 256 if n > 127 else n
        if self.r.random() < 0.5:
            return self.r.randint(-128, 127)
        return n - 2**32 if n > 2**31 - 1 else n

    def place(self, size, *not_these):
        """A memory operand that lies in the scratch area."""
        r = self.r
        at = r.randint(0, 64 - size)
        base = self.reg(*not_these)
        shape = r.randint(0, 4)
        if shape == 0:
            self.regs[base] = SCRATCH + at
            return f"[{base}]"
        if shape == 1:
            d = r.choice([-128, -8, 1, 8, 127, 128, 4096, -70000])
            self.regs[base] = SCRATCH + at - d
            return f"[{base}{d:+d}]"
        if shape == 2:
            return f"[{SCRATCH + at}]"
        index = self.reg(base, *not_these)
        scale = r.choice([1, 2, 4, 8])
        n = r.randint(0, 40)
        d = 0 if shape == 3 else r.choice([-9, 5, 300])
        self.regs[index] = n
        self.regs[base] = SCRATCH + at - d - n * scale
        return f"[{base}+{index}*{scale}{d:+d}]" if d else f"[{base}+{index}*{scale}]"

    def build(self):
        r = self.r
        w = r.choice([8, 8, 8, 4, 4, 1])
        self.kind = r.choice(self.kinds)
        getattr(self, self.kind)(r, w, NAMES[w])
        # Often nobody asks for the flags.
        if r.random() < 0.3:
            self.conditions = []

    kinds = """alu alu alu alu alu move extend address exchange push single single shift shift double product product quotient choice choice jump jump
        bit scan order swap fill literal test carry constant constant vector vector vector scalar scalar scalar convert compareFloat memoryVector""".split()

    def operands(self, w, n, name):
        r = self.r
        shape = r.randint(0, 4)
        a = self.reg()
        if shape == 0:
            return f"{name} {n[a]}, {n[self.reg()]}"
        if shape == 1:
            return f"{name} {n[a]}, {POINTER[w]} {self.place(w)}"
        if shape == 2:
            b = self.reg()
            return f"{name} {POINTER[w]} {self.place(w, b)}, {n[b]}"
        i = self.imm(1 if w == 1 else 4)
        if shape == 3:
            return f"{name} {n[a]}, {i}"
        return f"{name} {POINTER[w]} {self.place(w)}, {i}"

    def alu(self, r, w, n):
        name = r.choice("add sub and or xor cmp add sub cmp".split())
        self.lines = [self.operands(w, n, name)]
        self.conditions = ALL if name != "add" else "o no b ae e ne".split()

    def carry(self, r, w, n):
        second = f"adc {self.reg()}, {r.choice([0, self.reg()])}"
        a = self.reg(*re.findall(r"\w+", second))
        self.lines = [f"{r.choice(['add', 'cmp', 'sub'])} {a}, {self.reg()}", second]
        self.conditions = ["b", "ae"]

    def move(self, r, w, n):
        if w == 8 and r.random() < 0.3:
            self.lines = [f"movabs {self.reg()}, {word(r)}"]
        elif w == 1:
            # Smaller parts of a register are only stored.
            b, size = self.reg(), r.choice([1, 2])
            self.lines = [f"mov {POINTER[size]} {self.place(size, b)}, {r.choice([NAMES[size][b], self.imm(1)]) if size == 1 else NAMES[2][b]}"]
        else:
            self.lines = [self.operands(w, n, "mov")]

    def extend(self, r, w, n):
        source = NAMES[1][self.reg()] if r.random() < 0.5 else f"{POINTER[1]} {self.place(1)}"
        self.lines = [r.choice([f"movzx {NAMES[r.choice([4, 8])][self.reg()]}, {source}", "cdqe", "cqo"])]

    def address(self, r, w, n):
        w = r.choice([4, 8])
        base, index = self.reg(), self.reg()
        form = r.choice([f"[{base}]", f"[{base}+{r.randint(-300, 300)}]", f"[{base}+{index}*{r.choice([1, 2, 4, 8])}]", f"[{base}+{index}*{r.choice([1, 2, 4, 8])}+{r.randint(-300, 300)}]",
                         f"[{index}*{r.choice([2, 4, 8])}+{r.randint(-300, 300)}]"])
        self.lines = [f"lea {NAMES[w][self.reg()]}, {form}"]

    def exchange(self, r, w, n):
        # With RAX it has a shorter form, which nobody uses.
        self.lines = [f"xchg {self.reg('rax')}, {self.reg('rax')}"]

    def push(self, r, w, n):
        self.lines = [f"push {r.choice([self.reg(), self.imm(4)])}", f"pop {self.reg()}"]

    def single(self, r, w, n):
        name = r.choice(["inc", "dec", "neg", "not"])
        w = r.choice([4, 8]) if name in ("inc", "dec") else 8
        self.lines = [f"{name} {NAMES[w][self.reg()]}" if r.random() < 0.6 else f"{name} {POINTER[w]} {self.place(w)}"]
        self.conditions = [] if name == "not" else ALL if name == "neg" else "e ne s ns".split()

    def shift(self, r, w, n):
        w = r.choice([8, 8, 4])
        a = NAMES[w][self.reg("rcx")]
        name = r.choice(["shl", "shr", "sar"])
        self.lines = [r.choice([f"ror {self.reg()}, {r.randint(1, 63)}", f"{name} {a}, {r.randint(1, 8 * w - 1)}", f"{name} {a}, {r.randint(1, 8 * w - 1)}", f"{name} {a}, cl"])]

    def double(self, r, w, n):
        self.lines = [f"shld {self.reg()}, {self.reg()}, {r.randint(1, 63)}"]

    def product(self, r, w, n):
        a, b = self.reg(), self.reg()
        b = f"{POINTER[8]} {self.place(8)}" if r.random() < 0.2 else b
        line, conditions = r.choice([(f"mul {b}", ""), (f"imul {b}", ""), (f"imul {a}, {b}", "o no"), (f"imul {a}, {b}, {self.imm(4)}", "o no"),
                                     (f"imul {NAMES[4][a]}, {NAMES[4][self.reg()]}, {self.imm(4)}", "")])
        self.lines, self.conditions = [line], conditions.split()

    def quotient(self, r, w, n):
        b = self.reg("rax", "rdx")
        self.regs[b] = word(r) or 7
        if self.regs["rax"] == 2**63 and self.regs[b] == 2**64 - 1:
            self.regs["rax"] = 5
        self.lines = ["cqo", f"idiv {b}"]

    def compared(self, conditions):
        """Something that sets the flags for one of these conditions."""
        r = self.r
        w = r.choice([8, 8, 4, 1])
        c = r.choice(conditions)
        if c in ("p", "np") or r.random() < 0.15:
            c = r.choice(UNORDERED)
            self.vec = [[number(r), number(r)] for _ in range(4)]
            return f"ucomisd xmm{r.randint(0, 3)}, xmm{r.randint(0, 3)}", c
        if r.random() < 0.3:
            n = NAMES[r.choice([4, 8])]
            a = n[self.reg()]
            return f"test {a}, {r.choice([a, n[self.reg()]])}", c
        return self.operands(w, NAMES[w], r.choice(["cmp", "cmp", "sub"])), c

    def choice(self, r, w, n):
        first, c = self.compared(ALL + ["p", "np"])
        a, w = self.reg(), r.choice([4, 8])
        self.lines = [first] + r.choice([[f"set{c} {NAMES[1][a]}"], [f"set{c} {NAMES[1][a]}", f"movzx {NAMES[4][a]}, {NAMES[1][a]}"], [f"cmov{c} {NAMES[w][a]}, {NAMES[w][self.reg()]}"]])

    def jump(self, r, w, n):
        first, c = self.compared(ALL + ["p", "np"])
        a = self.reg()
        self.lines = [first, f"j{c} 1f", r.choice([f"mov {a}, {self.imm(4)}", f"inc {a}"]), "1:"]

    def bit(self, r, w, n):
        n = NAMES[r.choice([4, 8])]
        a = n[self.reg()]
        self.lines = [r.choice([f"bts {a}, {r.randint(0, 31)}", f"bts {a}, {n[self.reg()]}"])]

    def scan(self, r, w, n):
        w = r.choice([4, 8])
        a, b = self.reg(), self.reg()
        self.lines = [f"tzcnt {a}, {b}"]
        if r.random() < 0.7:
            # The other two leave the result for zero open.
            self.regs[b] |= 1 << r.randrange(8 * w)
            self.lines = [f"{r.choice(['bsf', 'bsr'])} {NAMES[w][a]}, {NAMES[w][b]}"]

    def order(self, r, w, n):
        self.lines = [f"bswap {self.reg()}"]

    def swap(self, r, w, n):
        a, b = self.reg("rax"), self.reg("rax")
        self.regs[a] = SCRATCH
        if r.random() < 0.5:
            self.regs["rax"] = self.memory[0]
        self.lines = [f"lock cmpxchg [{a}], {b}", "sete al", "movzx eax, al"]

    def fill(self, r, w, n):
        size = r.choice([1, 8])
        count = r.randint(0, 32 // size)
        self.regs["rcx"] = count
        self.regs["rdi"] = SCRATCH + r.randint(0, 64 - count * size)
        self.lines = ["rep stosb" if size == 1 else "rep stosq"]

    def literal(self, r, w, n):
        # The start of a program for tests jumps over its texts.
        text = "".join(r.choice("abcXYZ") for _ in range(8))
        self.lines = [".byte 0xe9", ".long 8", f'.ascii "{text}"', "lea rax, [rip-15]", "mov rax, [rax]", f"mov [{SCRATCH}], rax"]

    def constant(self, r, w, n):
        """Data behind the code of the function"""
        self.data = f".quad {number(r)}"
        self.vec = [[number(r), number(r)] for _ in range(4)]
        self.floats = True
        if r.random() < 0.5:
            self.lines = [f"{r.choice(['movsd', 'addsd', 'subsd', 'mulsd', 'divsd'])} xmm{r.randint(0, 3)}, {POINTER[8]} [rip+DATA]"]
        elif r.random() < 0.3:
            self.lines = [f"ucomisd xmm{r.randint(0, 3)}, {POINTER[8]} [rip+DATA]"]
            self.conditions = UNORDERED
        else:
            self.lines = [f"{r.choice(['mov', 'add', 'cmp', 'xor', 'and'])} {self.reg()}, [rip+DATA]"]
            self.conditions = [] if self.lines[0].startswith("mov") else ["e", "ne"]

    def test(self, r, w, n):
        a = n[self.reg()]
        if w > 1 and r.random() < 0.6:
            self.lines = [f"test {r.choice([a, f'{POINTER[w]} {self.place(w)}'])}, {r.choice([a, n[self.reg()]])}"]
        else:
            self.lines = [f"test {r.choice([a, f'{POINTER[w]} {self.place(w)}'])}, {self.imm(1 if w == 1 else 4)}"]
        self.conditions = ALL

    def vector(self, r, w, n):
        a, b = r.randint(0, 3), r.randint(0, 3)
        name = r.choice("""pcmpeqb pcmpgtb paddb paddd pmaddwd pminub pand por pxor punpcklbw punpcklwd punpcklqdq unpcklpd unpckhpd movdqa movapd movaps
            pshufd pmovmskb addpd mulpd movq movd""".split())
        if name in ("pcmpeqb", "pcmpgtb", "pminub", "paddb", "paddd", "pmaddwd"):
            for v in self.vec:
                v[0] = int.from_bytes(bytes(r.choice([0, 34, 92, 31, 127, 128, 255]) for _ in range(8)), "little")
        if name in ("addpd", "mulpd"):
            self.floats = True
            self.vec = [[number(r), number(r)] for _ in range(4)]
        self.lines = [f"{name} xmm{a}, xmm{b}"]
        if name == "pshufd":
            self.lines = [f"pshufd xmm{a}, xmm{b}, {r.randint(0, 255)}"]
        elif name == "pmovmskb":
            self.lines = [f"pmovmskb {NAMES[4][self.reg()]}, xmm{b}"]
        elif name in ("movq", "movd"):
            g = NAMES[8 if name == "movq" else 4][self.reg()]
            self.lines = [r.choice([f"{name} xmm{a}, {g}", f"{name} {g}, xmm{b}"])]

    def memoryVector(self, r, w, n):
        name = r.choice(["movdqu", "movupd", "movsd"])
        p = f"{POINTER[8 if name == 'movsd' else 16]} {self.place(8 if name == 'movsd' else 16)}"
        self.lines = [r.choice([f"{name} xmm{r.randint(0, 3)}, {p}", f"{name} {p}, xmm{r.randint(0, 3)}"])]

    def scalar(self, r, w, n):
        self.floats = True
        self.vec = [[number(r), number(r)] for _ in range(4)]
        a, b = r.randint(0, 3), r.randint(0, 3)
        name = r.choice("addsd subsd mulsd divsd sqrtsd".split())
        if r.random() < 0.3:
            self.memory = [number(r) for _ in range(8)]
            self.lines = [f"{name} xmm{a}, {POINTER[8]} [{SCRATCH + 8 * r.randint(0, 7)}]"]
        else:
            self.lines = [f"{name} xmm{a}, xmm{b}"]

    def convert(self, r, w, n):
        self.floats = True
        self.vec = [[number(r), number(r)] for _ in range(4)]
        a, b = r.randint(0, 3), r.randint(0, 3)
        shape = r.randint(0, 3)
        if shape == 0:
            self.lines = [f"cvtsi2sd xmm{a}, {self.reg()}"]
        elif shape == 1:
            self.lines = [f"cvttsd2si {self.reg()}, xmm{b}"]
        else:
            singles = [struct.unpack("<I", struct.pack("<f", r.choice([0.0, 1.5, -2.25, float("inf"), 1e-40, r.uniform(-9, 9)])))[0] for _ in range(4)]
            self.memory[0] = singles[0] | singles[1] << 32
            self.memory[1] = singles[2] | singles[3] << 32
            self.lines = [r.choice([f"cvtps2pd xmm{a}, {POINTER[8]} [{SCRATCH + r.choice([0, 4, 8])}]", f"cvtss2sd xmm{a}, {POINTER[4]} [{SCRATCH + r.choice([0, 4, 8])}]"])]

    def compareFloat(self, r, w, n):
        self.vec = [[number(r), number(r)] for _ in range(4)]
        self.floats = True
        self.lines = [f"ucomisd xmm{r.randint(0, 3)}, xmm{r.randint(0, 3)}"]
        self.conditions = UNORDERED

    def code(self, at, label):
        out = [f"movabs rax, {n}\nmov [{SCRATCH + 8 * i}], rax" for i, n in enumerate(self.memory)]
        out += [f"movabs rax, {n}\nmov [{VALUES + 8 * i}], rax" for i, n in enumerate(self.vec[0] + self.vec[1] + self.vec[2] + self.vec[3])]
        out += [f"movdqu xmm{i}, [{VALUES + 16 * i}]" for i in range(4)]
        out += [f"movabs {r}, {n}" for r, n in self.regs.items()]
        out += [line.replace("DATA", label) for line in self.lines]
        out += [f"set{c} byte ptr [{at + 240 + i}]" for i, c in enumerate(self.conditions)]
        out += [f"mov [{at + 8 * i}], {r}" for i, r in enumerate(REGS)]
        out += [f"movdqu [{at + 112 + 16 * i}], xmm{i}" for i in range(4)]
        out += [f"mov rax, [{SCRATCH + 8 * i}]\nmov [{at + 176 + 8 * i}], rax" for i in range(8)]
        return "\n".join(out)


def absolute(text):
    # The assembler would otherwise make some of these relative to the code.
    return re.sub(r"\[(\d+)\]", r"ds:[\1]", text)


def build(tests, header, folder):
    # The program takes the place of its cells itself, see elfStart in src/native.duo.
    parts = [f"mov edi, {CELLS}", "mov esi, 0x100000", "mov edx, 3", "mov r10d, 0x100022", "mov r8, -1", "xor r9d, r9d", "mov eax, 9", "syscall"]
    parts += [f"mov [{CELLS}], rsp", "call begin", "xor edi, edi", "mov eax, 60", "syscall", "ud2"]
    groups = [tests[i:i + 8] for i in range(0, len(tests), 8)]
    parts += ["begin: push rbp", "mov rbp, rsp"] + [f"call group{i}" for i in range(len(groups))]
    parts += ["mov eax, 1", "mov edi, 1", f"mov esi, {RESULTS}", f"mov edx, {SIZE * len(tests)}", "syscall", "leave", "ret"]
    at = RESULTS
    for i, group in enumerate(groups):
        parts += [f"group{i}: push rbp", "mov rbp, rsp", "push rbx", "push r12", "push r13", "push r14", "push r15"]
        for k, t in enumerate(group):
            parts.append(t.code(at, f"data{i}_{k}"))
            at += SIZE
        parts += ["pop r15", "pop r14", "pop r13", "pop r12", "pop rbx", "leave", "ret"]
        parts += [f"data{i}_{k}: {t.data}" for k, t in enumerate(group) if t.data]
    source, target, binary = (os.path.join(folder, x) for x in ("a.s", "a.o", "a.bin"))
    with open(source, "w") as f:
        f.write(".intel_syntax noprefix\n.text\n" + absolute("\n".join(parts)) + "\n")
    subprocess.run(["as", "-o", target, source], check=True)
    subprocess.run(["objcopy", "-O", "binary", "-j", ".text", target, binary], check=True)
    code = open(binary, "rb").read()
    image = bytearray(header + code)
    end = len(image)
    image += struct.pack("<q", end) + b"\nDuoryn ELF v1\n"
    struct.pack_into("<Q", image, 96, len(image))
    struct.pack_into("<Q", image, 104, len(image))
    path = os.path.join(folder, "image")
    with open(path, "wb") as f:
        f.write(image)
    os.chmod(path, 0o755)
    return path


def same(a, b, floats):
    if a == b:
        return True
    if not floats or len(a) != 256:
        return False
    # The sign and content of a value that is not a number are open.
    for i in range(0, 256, 8):
        if a[i:i + 8] != b[i:i + 8]:
            x, y = struct.unpack("<d", a[i:i + 8])[0], struct.unpack("<d", b[i:i + 8])[0]
            if not (112 <= i < 176 and x != x and y != y):
                return False
    return True


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--seconds", type=float, default=20)
    p.add_argument("--compiler", default=os.path.join(HERE, "..", "duoryn"))
    options = p.parse_args()
    r = random.Random(options.seed)
    total = wrong = 0
    until = time.monotonic() + options.seconds
    with tempfile.TemporaryDirectory() as folder:
        with open(os.path.join(folder, "empty.duo"), "w") as f:
            f.write("fn main() {}\n")
        sample = os.path.join(folder, "empty")
        subprocess.run([options.compiler, "build", os.path.join(folder, "empty.duo"), "-o", sample], check=True, stdout=subprocess.DEVNULL)
        header = open(sample, "rb").read()[:176]
        script = os.path.join(folder, "run.ts")
        with open(script, "w") as f:
            f.write('import { readFileSync, writeFileSync } from "node:fs";\n'
                    f'import {{ runWasm }} from "{HERE}/host.ts";\n'
                    f'import {{ translate }} from "{HERE}/translate.ts";\n'
                    "const out: Uint8Array[] = [];\n"
                    'const r = runWasm(translate(readFileSync(process.argv[2]!)), "", [], (_, chunk) => void out.push(chunk.slice()));\n'
                    "writeFileSync(process.argv[3]!, Buffer.concat(out));\n"
                    "if (r.stderr) console.error(r.stderr);\n")
        while time.monotonic() < until:
            tests = [Test(r) for _ in range(TESTS)]
            image = build(tests, header, folder)
            native = subprocess.run([image], capture_output=True)
            if native.returncode or len(native.stdout) != SIZE * TESTS:
                raise SystemExit(f"native run failed with {native.returncode} and {len(native.stdout)} bytes")
            out = os.path.join(folder, "out")
            run = subprocess.run(["bun", script, image, out], capture_output=True, text=True)
            if run.returncode or run.stderr:
                raise SystemExit(run.stderr)
            portable = open(out, "rb").read()
            for i, t in enumerate(tests):
                a, b = native.stdout[SIZE * i:SIZE * (i + 1)], portable[SIZE * i:SIZE * (i + 1)]
                total += 1
                if same(a, b, t.floats):
                    continue
                wrong += 1
                if wrong <= 25:
                    changed = [f"{REGS[k]} {struct.unpack_from('<Q', a, 8 * k)[0]:x}/{struct.unpack_from('<Q', b, 8 * k)[0]:x}" for k in range(14) if a[8 * k:8 * k + 8] != b[8 * k:8 * k + 8]]
                    if a[112:176] != b[112:176]:
                        changed.append(f"vectors {a[112:176].hex()}/{b[112:176].hex()}")
                    if a[176:240] != b[176:240]:
                        changed.append(f"memory {a[176:240].hex()}/{b[176:240].hex()}")
                    changed += [f"{c} {a[240 + k]}/{b[240 + k]}" for k, c in enumerate(t.conditions) if a[240 + k] != b[240 + k]]
                    print("; ".join(t.lines), "->", ", ".join(changed))
    print(f"{total} instructions, {wrong} wrong")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
