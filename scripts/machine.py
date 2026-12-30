#!/usr/bin/env python3
"""Assemble src/machine.s and write src/machine.duo. With --check, only compare.

The compiler contains machine code as hexadecimal text, so building it needs no
assembler. This script proves that the text is what the assembler source says.

A NOP behind the instructions that take the parameters from the stack tells the
optimizer the length of the rest in two bytes and then which registers hold the
parameters: one bit each for RAX to RDI, and 128 with one bit each for R8 to R10.
The rest starts with another NOP: four bytes with one bit for each register that
the routine changes, first RAX to R15 and then XMM0 to XMM15.
"""
import pathlib, re, subprocess, sys, tempfile
import runtime

ROOT = pathlib.Path(__file__).resolve().parents[1]
REGISTERS = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10".split()


# What an instruction changes besides the registers that it names. A function of the
# kernel may change all that the C convention does not make it keep.
IMPLICIT = {"mul": "rax rdx", "cdqe": "rax", "cpuid": "rax rcx rdx", "xgetbv": "rax rdx", "rep": "rcx rsi rdi",
            "syscall": "rax rcx r11",
            "call": "rax rcx rdx rsi rdi r8 r9 r10 r11 " + " ".join(f"xmm{i}" for i in range(16))}
# The instructions that change nothing else. With one operand IMUL does, see changes.
PLAIN = set("""adc add and bsf bsr bswap bts cmova cmovae cmove cmp dec imul inc lea mov movzx neg not or pop push ror sar seta setbe sete shl shld shr
    sub test tzcnt xchg xor ja jae jb jbe je jg jl jle jmp jne jnp jns jp js prefetcht0 vzeroupper
    addpd addsd cvtps2pd cvtsi2sd cvtss2sd cvttsd2si movapd movaps movd movdqa movdqu movq movsd movupd mulpd mulsd paddb paddd pand pcmpeqb pcmpgtb
    pmaddwd pminub pmovmskb por pshufd punpcklbw punpcklqdq punpcklwd pxor subsd ucomisd unpckhpd unpcklpd vmovdqa vmovdqu""".split())


def leading(power, bits):
    """The leading bits of a power of ten, cut off."""
    size = (10**abs(power)).bit_length()
    if power >= 0:
        return 10**power << bits >> size
    return (1 << size + bits - 1) // 10**-power


def tens():
    """The table of __tenBits, after a check of what it computes for every power."""
    fives = [leading(j, 64) for j in range(27)]
    steps = [leading(27 * i, 192) for i in range(-13, 13)]
    for power in range(-342, 325):
        i, j = divmod(power + 351, 27)
        product = steps[i] * fives[j] >> 64
        assert product << 192 - product.bit_length() >> 64 == leading(power, 128)
    words = fives + [step >> shift & 2**64 - 1 for step in steps for shift in (0, 64, 128)]
    return "".join(f"\n        .quad   {word:#x}" for word in words)


def changes(text):
    """One bit for each register that some instruction names or changes. Those that a routine gives back do not count."""
    full = {}
    for i, r in enumerate(REGISTERS + ["r11", "r12", "r13", "r14", "r15"]):
        names = [r, r + "d", r + "w", r + "b"] if i >= 8 else [r, "e" + r[1:], r[1:], r[1:] + "l" if i > 3 else r[1] + "l"]
        for name in names + ([r[1] + "h"] if i < 4 else []): full[name] = i
    for i in range(16): full[f"xmm{i}"] = full[f"ymm{i}"] = 16 + i
    mask = 0
    for name in re.findall(r"^\s*(?:\d+:)?\s*([a-z]\w*)", text, re.M): assert name in PLAIN or name in IMPLICIT or name in ("scale", "tens"), f"what does {name} change?"
    for word in re.findall(r"[a-z]\w*", text):
        if word in full: mask |= 1 << full[word]
        for r in IMPLICIT.get(word, "").split(): mask |= 1 << full[r]
    # With one operand RDX gets the upper half.
    if re.search(r"\bimul\s+(\w+|\w+ ptr \[[^]]*\]|\[[^]]*\])\s*$", text, re.M): mask |= 1 << 0 | 1 << 2
    return mask & ~(1 << 3 | 1 << 4 | 1 << 5 | 15 << 12)


def announced(name, signature, body, code):
    """The code with a NOP behind the pops. Returns the number of parameters too."""
    taken = re.match(r"(?:\s*#.*\n|\s*pop\s+\w+\n)*", body).group()
    taken = [REGISTERS.index(r) for r in re.findall(r"pop\s+(\w+)", taken)]
    count = len(signature.split(" -> ")[0].split(","))
    assert len(taken) == count and not {3, 4, 5} & set(taken), f"{name} does not pop its parameters first"
    pops = b"".join(bytes([88 + r]) if r < 8 else bytes([65, 80 + r]) for r in taken)
    assert code.startswith(pops), name
    rest = bytes([0x0F, 0x1F, 0x84, 0]) + changes(re.sub(r"#.*", "", body)).to_bytes(4, "little") + code[len(pops):]
    mask = sum(1 << r for r in taken)
    return pops + bytes([0x0F, 0x1F, 0x84, 0]) + len(rest).to_bytes(2, "little") + bytes([mask & 255, 128 + (mask >> 8)]) + rest, count


def main():
    source = (ROOT / "src/machine.s").read_text()
    head, *parts = re.split(r"(?m)^# (__\w+): (.*)$", source)
    routines = []
    core = runtime.source()
    for name in parts[::3]:
        assert f"fn {name}(" not in core, f"the runtime already has a function {name}"
    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        for name, signature, body in zip(parts[::3], parts[1::3], parts[2::3]):
            code = re.sub(r"#.*", "", body)
            for register in set(re.findall(r"\b(rbx|rbp|r1[2-5])\b", code)):
                kept = re.search(rf"push\s+{register}\b", code) and re.search(rf"pop\s+{register}\b", code)
                assert kept, f"{name} changes {register}"
            (folder / "a.s").write_text(".intel_syntax noprefix\n" + re.sub(r"\btens$", lambda _: tens(), body, flags=re.M))
            subprocess.run(["as", "-o", folder / "a.o", folder / "a.s"], check=True)
            subprocess.run(["objcopy", "-O", "binary", "-j", ".text", folder / "a.o", folder / "a.bin"], check=True)
            code, count = announced(name, signature, body, (folder / "a.bin").read_bytes())
            routines.append((name, signature, count, code))
    lines = ["// Written by scripts/machine.py from src/machine.s. Do not edit.", "",
             "// Returns whether the routine has a result, or -1 for another name.",
             "fn machineCode(id: Int, signature: Int) -> Int uses workspace, console {"]
    for i, (name, signature, count, code) in enumerate(routines):
        lines.append(f"    // {name}: {signature}")
        lines.append(f'    if named(id, "{name}") {{')
        lines.append(f'        checkType(signature, {"1" * count})')
        for k in range(0, len(code), 32):
            lines.append('        emit("' + code[k:k + 32].hex(" ") + '")')
        lines.append(f"        return {int('->' in signature)}")
        lines.append("    }")
    lines.append("    return -1")
    lines.append("}")
    text = "\n".join(lines) + "\n"
    target = ROOT / "src/machine.duo"
    if "--check" in sys.argv:
        if target.read_text() != text:
            sys.exit("src/machine.duo does not match src/machine.s, run scripts/machine.py")
        print(f"{len(routines)} routines match their assembler source")
    else:
        target.write_text(text)
        print(f"{len(routines)} routines, {sum(len(r[3]) for r in routines)} bytes")


main()
