#!/usr/bin/env python3
"""Test with an optimizer that checks each of its conclusions while the programs run.

The optimizer leaves out reads of words that it knows, checks that can not fail and ways that are never taken. In a copy
of the repository all of them stay in the program: the word is read and compared, and when a conclusion was wrong, the
program ends at once with "Illegal instruction". The compiler of the copy is built in this way too, so it checks itself.
Run: python3 -B tests/checked_conclusions.py --seconds 60 --seed 1
"""
import changed_compiler

# File, how often the text stands there, the text and what replaces it.
CHANGES = [
    # A check without a failure function ends the program with UD2, and so does a sum with the number -1 there.
    ("src/encode.duo", 1, "        jumpTo(workGet(n + 5), failureCell(workGet(n + 6), workGet(n + 3), workGet(n + 4)))\n",
     "        if workGet(n + 6) == 0 { stopWhen(workGet(n + 5)) } else { jumpTo(workGet(n + 5), failureCell(workGet(n + 6), workGet(n + 3), workGet(n + 4))) }\n"),
    ("src/encode.duo", 1, "fn checkFit(n: Int) uses workspace, console { if workGet(n + 6) != 0 {",
     """fn stopWhen(condition: Int) uses workspace, console {
    out(112 + bitXor(condition, 1))
    out(2)
    out(15)
    out(11)
}

fn checkFit(n: Int) uses workspace, console { if workGet(n + 6) == -1 { stopWhen(0) } else if workGet(n + 6) != 0 {"""),
    ("src/reuse.duo", 1, "// Words that are the same in every run:", """// The address of something in the program gets a register for a comparison.
fn giveRegisters() uses workspace, console {
    for i in 0..workGet(ORDERED) {
        var n = workGet(orderedBlock(i) + 2)
        while n != 0 {
            if workGet(n) == CHECK && workGet(n + 6) == 0 {
                for j in n + 1..n + 3 {
                    let value = standsFor(workGet(j))
                    if workGet(value) == LITERAL || workGet(value) == FUNCTION {
                        let copy = newNode(COPY, value, 0)
                        placeBefore(copy, n)
                        workSet(j, copy)
                    }
                }
            }
            n = workGet(n + 7)
        }
    }
}

// The program ends when this condition holds in front of a node. A value that no way
// to this place sets can be anything.
fn insist(condition: Int, left: Int, right: Int, next: Int) uses workspace, console {
    if workGet(left) == UNKNOWN || workGet(right) == UNKNOWN { return }
    let n = newNode(CHECK, left, right)
    workSet(n + 5, condition)
    placeBefore(n, next)
}

// Read a word that is known already, and compare it.
fn replaceLoad(n: Int, value: Int) uses workspace, console {
    let again = newNode(LOAD, workGet(n + 1), workGet(n + 2))
    workSet(again + 5, workGet(n + 5))
    workSet(again + 6, workGet(n + 6))
    placeBefore(again, n)
    var word = again
    if workGet(n + 5) == 16 {
        // A part of a file that was read since then may still count as unread: it only takes the longer way.
        word = newNode(CHOOSE, value, known(-6))
        workSet(word + 3, value)
        workSet(word + 4, again)
        workSet(word + 5, 4)
        placeBefore(word, n)
    }
    insist(5, word, value, n)
    replace(n, value)
}

// Words that are the same in every run:"""),
    ("src/reuse.duo", 1, "    settle()\n    keepUsed()\n", "    settle()\n    giveRegisters()\n    keepUsed()\n"),
    ("src/reuse.duo", 1, "        replace(n, fixed)\n", "        replaceLoad(n, fixed)\n"),
    ("src/reuse.duo", 1, "    if value != 0 { replace(n, value) } else if kind != FIXED_KIND", "    if value != 0 { replaceLoad(n, value) } else if kind != FIXED_KIND"),
    ("src/reuse.duo", 1, "        if verdict(workGet(n + 5), left, right, b, 0) == 0 { takeOut(n) } else {",
     """        if verdict(workGet(n + 5), left, right, b, 0) == 0 {
            workSet(n + 3, 0)
            workSet(n + 4, 0)
            workSet(n + 6, 0)
        } else {"""),
    ("src/reuse.duo", 1, "                workSet(n + 6, 0)\n                workSet(n + 18, 1)\n", "                workSet(n + 6, -1)\n                workSet(n + 18, 1)\n"),
    ("src/reuse.duo", 1, "        let found = verdict(workGet(n + 5), workGet(n + 1), right, b, 0)\n", """        let found = verdict(workGet(n + 5), workGet(n + 1), right, b, 0)
        if found >= 0 { insist(bitXor(workGet(n + 5), found), workGet(n + 1), right, n) }
"""),
    ("src/reuse.duo", 1, "        if k == -1 || k >= 0 && bitAnd(k, lower) == lower && greatest(left) <= k && least(left) >= 0 { return left }\n",
     """        if k == -1 { return left }
        if k >= 0 && bitAnd(k, lower) == lower && greatest(left) <= k && least(left) >= 0 {
            insist(7, left, right, n)
            return left
        }
"""),
    ("src/reuse.duo", 1, " && surely(0, left, 0, b) {\n        if k == 63", " && surely(0, left, 0, b) {\n        insist(12, left, known(0), n)\n        if k == 63"),
    # A value whose owner is not counted must have another one when this owner goes.
    ("src/lending.duo", 1, "                    for end in range.ends { takeOut(end) }\n                    takeOut(n)\n",
     "                    for end in range.ends { insistOnOwner(value, end) }\n"),
    ("src/lending.duo", 1, "// One owner more, and one less on every way from there:", """// The program ends when a value has only the owner that goes with the next node.
fn insistOnOwner(value: Int, next: Int) uses workspace, console {
    if isImmortal(value) { return }
    let owners = newNode(LOAD, value, 0)
    workSet(owners + 5, 8)
    workSet(owners + 6, 1)
    placeBefore(owners, next)
    insist(4, owners, known(1), next)
}

// One owner more, and one less on every way from there:"""),
    # Next to the steps for a division stands the division of the processor.
    ("src/divide.duo", 1, "fn divide(n: Int) uses workspace, console {\n", """fn divide(n: Int) uses workspace, console {
    let next = workGet(n + 7)
    let divisor = newNode(COPY, workGet(n + 2), 0)
    let exact = newNode(workGet(n), workGet(n + 1), divisor)
    let compared = newNode(CHECK, n, exact)
    workSet(compared + 5, 5)
    divideInSteps(n)
    var last = n
    for made in [divisor, exact, compared] {
        workSet(last + 7, made)
        workSet(made + 8, last)
        workSet(made + 9, workGet(n + 9))
        last = made
    }
    workSet(last + 7, next)
    if next == 0 { workSet(workGet(n + 9) + 3, last) } else { workSet(next + 8, last) }
}

fn divideInSteps(n: Int) uses workspace, console {
"""),
    ("src/reuse.duo", 1, "    if found < 0 { return }\n    let yes = workGet(b + 4)\n", """    if found < 0 { return }
    insist(bitXor(workGet(n + 5), found), workGet(n + 1), workGet(n + 2), n)
    let yes = workGet(b + 4)
"""),
    # A way that passes by a question gets a block that asks it all the same.
    ("src/ways.duo", 1, "    workSet(BROUGHT, 0)\n", "    workSet(BROUGHT, 0)\n    workSet(ANSWERS_USED, 0)\n"),
    ("src/ways.duo", 1, "// Where the way goes on behind a block that only asks,", """// The answers that a way relies on: the next one, where the way starts, and what must not hold
const ANSWERS_USED = 3700099

fn noteAnswer(from: Int, to: Int, condition: Int, left: Int, right: Int) uses workspace, console {
    let answer = irSpace(6)
    for at in 0..6 { workSet(answer + at, [workGet(ANSWERS_USED), from, to, condition, left, right][at]) }
    workSet(ANSWERS_USED, answer)
}

fn askAgain(origin: Int, from: Int, to: Int) uses workspace, console {
    var answer = workGet(ANSWERS_USED)
    while answer != 0 {
        if workGet(answer + 1) == from && workGet(answer + 2) == to && workGet(workGet(answer + 4)) != UNKNOWN && workGet(workGet(answer + 5)) != UNKNOWN {
            workSet(nodeIn(origin, CHECK, workGet(answer + 4), workGet(answer + 5)) + 5, workGet(answer + 3))
        }
        answer = workGet(answer)
    }
}

// Where the way goes on behind a block that only asks,"""),
    ("src/ways.duo", 1, "    if answer < 0 { workSet(b + 19, 0) }\n", "    if answer < 0 { workSet(b + 19, 0) } else { noteAnswer(from, to, bitXor(workGet(last + 5), answer), left, right) }\n"),
    ("src/ways.duo", 1, "        if answer < 0 { return 0 }\n", "        if answer < 0 { return 0 }\n        noteAnswer(from, to, bitXor(workGet(n + 5), answer), left, right)\n"),
    ("src/ways.duo", 1, "        if workGet(from + 19) == TAKEN || workGet(from + if first { 5 } else { 4 }) == goal {\n", "        if from != 0 {\n"),
    ("src/ways.duo", 1, "            workSet(origin + 9, workGet(from + 9))\n", "            workSet(origin + 9, workGet(from + 9))\n            askAgain(origin, from, b)\n"),
]

if __name__ == "__main__":
    changed_compiler.main(__doc__, CHANGES, "every conclusion of the optimizer was right", "a conclusion of the optimizer may be wrong")
