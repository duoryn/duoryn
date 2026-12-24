#!/usr/bin/env python3
"""Compare the routine that moves all memory with Python, for every size and many overlaps.

The machine code comes from src/machine.duo and runs in this process, once as on a processor with registers of 32 bytes
and once as on one without them.
Run: python3 -B tests/moves.py --seconds 5 --seed 1
"""
import argparse
import ctypes
from pathlib import Path
import random
import re
import time

ROOT = Path(__file__).resolve().parents[1]
CELL = 268500976  # the word that says what the processor offers
SIZE = 100_000


def routine():
    """The machine code behind its parameters, as a function of the C library's calling convention, and its word."""
    text = (ROOT / "src/machine.duo").read_text()
    text = re.search(r'named\(id, "__moveCode"\) \{(.*?)return', text, re.S)[1]
    code = bytes.fromhex(" ".join(re.findall(r'emit\("([0-9a-f ]+)"\)', text)))
    pops = bytes([0x59, 0x5E, 0x5F])
    assert code.startswith(pops + bytes([0x0F, 0x1F, 0x84, 0]))
    # Python's third argument is in RDX and belongs into RCX.
    code = bytes([0x48, 0x89, 0xD1]) + code[len(pops) + 8:] + bytes([0xC3])
    library = ctypes.CDLL(None, use_errno=True)
    library.mmap.restype = ctypes.c_void_p
    library.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    # A page for the code and one for the word, private and below 2 GiB, because the code names the word with 32 bits.
    page = library.mmap(None, 8192, 7, 0x62, -1, 0)
    assert page and page < 1 << 31, "cannot map memory for machine code"
    assert CELL.to_bytes(4, "little") in code
    code = code.replace(CELL.to_bytes(4, "little"), (page + 4096).to_bytes(4, "little"))
    ctypes.memmove(page, code, len(code))
    return ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(page), ctypes.c_int.from_address(page + 4096)


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seconds", type=float, default=5)
    options.add_argument("--seed", type=int, default=1)
    options = options.parse_args()
    move, offers = routine()
    r = random.Random(options.seed)
    fresh = r.randbytes(SIZE)
    memory = (ctypes.c_char * SIZE).from_buffer(bytearray(fresh))
    start = ctypes.addressof(memory)
    count = 0

    def check(size, to, source):
        nonlocal count
        low, high = max(0, min(to, source) - 200), min(SIZE, max(to, source) + size + 200)
        expected = bytearray(memory[low:high])
        expected[to - low:to - low + size] = memory[source:source + size]
        move(start + to, start + source, size)
        if memory[low:high] != expected: raise SystemExit(f"wrong: {size} bytes from {source} to {to}, the processor counts as {offers.value}")
        count += 1

    ways = set()
    end = time.monotonic() + options.seconds
    # The first long move asks the processor. A processor with the large registers must do without them as well.
    for way in (0, 2):
        offers.value = way
        for size in range(1300):
            for near in (-200, -64, -33, -8, -1, 0, 1, 8, 31, 64, 200):
                source = 1000 + r.randrange(64)
                check(size, source + near + r.randrange(-3, 4), source)
            check(size, 5000 + r.randrange(64), 1000 + r.randrange(64))
        ways.add(offers.value)
    while time.monotonic() < end:
        offers.value = r.choice(sorted(ways))
        size = r.choice((r.randrange(100), r.randrange(3000), r.randrange(SIZE // 2)))
        source = r.randrange(SIZE - size + 1)
        to = max(0, min(SIZE - size, source + r.randrange(-300, 300))) if r.randrange(2) else r.randrange(SIZE - size + 1)
        check(size, to, source)
    print(f"{count:,} moves right, {'with and ' if 1 in ways else ''}without registers of 32 bytes")


main()
