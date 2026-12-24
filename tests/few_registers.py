#!/usr/bin/env python3
"""Test with an optimizer that has hardly any registers.

Most functions find room for all their values in registers, so the forms of the instructions for values in memory are
rare. In a copy of the repository each function may only use up to four registers for whole numbers and up to three for
Floats, others than its neighbour, and everything else stands in the frame. The compiler of the copy is built in this
way too. Run: python3 -B tests/few_registers.py --seconds 60 --seed 1
"""
import changed_compiler

# File, how often the text stands there, the text and what replaces it.
CHANGES = [
    ("src/assign.duo", 1, "        var cost = -workGet(scores + r)\n",
     """        let which = (workGet(SUBJECT) - workGet(1006)) / 64
        if (i * 5 + which) % 13 >= if workGet(group + 14) == 2 { which / 5 % 4 } else { which % 5 } { continue }
        var cost = -workGet(scores + r)
"""),
    # Code with fewer registers is longer, and the same functions shall stand in their callers.
    ("src/inline.duo", 1, "const MOST_BODY = 100\n", "const MOST_BODY = 200\n"),
]

if __name__ == "__main__":
    changed_compiler.main(__doc__, CHANGES, "all results are right with few registers", "a form of an instruction for values in memory is wrong")
