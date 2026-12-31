#!/usr/bin/env python3
"""Test with a runtime whose memory is never right by chance.

In a copy of the repository new memory is filled with 90 and released memory with 165. A program that reads memory
before it has written it, or after it has released it, goes wrong there. With the usual runtime the same mistake can stay
hidden, because new memory is often zero and released memory keeps its content for a while. The compiler of the copy is
built with this runtime too, so it is tested in the same way.
Run: python3 -B tests/junk_memory.py --seconds 60 --seed 1
"""
import changed_compiler

# File, how often the text stands there, the text and what replaces it.
CHANGES = [
    ("src/core/memory.duo", 1, "fn __room(n: Int) -> Int {\n", """fn __room(n: Int) -> Int {
    let p = __cleanRoom(n)
    __fill(p, 90, (n + 4095) / 4096 * 4096)
    return p
}

fn __cleanRoom(n: Int) -> Int {
"""),
    # Pages that are known to be clean are not cleared again. Here none is clean.
    ("src/core/memory.duo", 1, "    if __word(__WAITING_BYTES) != known { __fill(p, 0, 4096 * pages) }\n", "    __fill(p, 0, 4096 * pages)\n"),
    ("src/core/memory.duo", 1, "    let known = __word(__WAITING_BYTES)\n    let p = __room(n)\n", "    let p = __room(n)\n"),
    # The same holds for large lists of zeros.
    ("src/core/lists.duo", 1, "if n <= 32764 || __word(__WAITING_BYTES) != known {", "if known >= 0 {"),
    ("src/core/lists.duo", 1, "if n * words <= 32764 || __word(__WAITING_BYTES) != known {", "if known >= 0 {"),
    ("src/core/memory.duo", 1, "fn __alloc(n: Int) -> Int {\n", """fn __alloc(n: Int) -> Int {
    let p = __oldOrNew(n)
    __fill(p, 90, n)
    return p
}

fn __oldOrNew(n: Int) -> Int {
"""),
    ("src/core/memory.duo", 1, "    if __mayWait(size) { __wait(p, size) } else", """    if __mayWait(size) {
        __fill(p, 165, size)
        __wait(p, size)
    } else"""),
    # A small object goes back to the list of its size. RAX is the page and RDI the object.
    # The labels have numbers that no code around these places uses.
    ("src/machine.s", 3, "        mov     rdx, [rax+24]\n        mov     [rdi], rdx\n        mov     [rax+24], rdi\n", """        push    rax
        push    rcx
        push    rdi
        mov     rcx, [rax+40]
        mov     rcx, [rcx+8]
        sub     rcx, 8
        add     rdi, 8
        jmp     72f
71:     mov     byte ptr [rdi], 165
        add     rdi, 1
        sub     rcx, 1
72:     test    rcx, rcx
        jne     71b
        pop     rdi
        pop     rcx
        pop     rax
        mov     rdx, [rax+24]
        mov     [rdi], rdx
        mov     [rax+24], rdi
"""),
    # Larger functions stand in the place of their calls, which makes other code than usual.
    ("src/inline.duo", 1, "const MOST_BODY = 100\n", "const MOST_BODY = 400\n"),
]


if __name__ == "__main__":
    changed_compiler.main(__doc__, CHANGES, "nothing reads memory that it has not written or has released", "with memory full of junk")
