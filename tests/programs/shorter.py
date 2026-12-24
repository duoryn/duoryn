"""Make a wrong random program shorter as long as it stays wrong in the same way."""
import copy
import time

from programs import owned
from programs.mixed import E, duo

SIMPLE = {"I": ["1", "3", "0"], "F": ["1.5", "0.0"], "B": ["true", "false"], "T": ['"a"', '""'], "LI": ["[7]"], "LF": ["[0.5]"], "LT": ['["a"]']}


class Late(Exception): pass


class Shorter:
    def __init__(self, program, fails, seconds):
        self.p, self.fails, self.end = program, fails, time.monotonic() + seconds
        self.best = copy.deepcopy(program)

    def works(self):
        """Whether the program still shows the fault. Then it is the best one so far."""
        if time.monotonic() > self.end: raise Late()
        try: same = self.fails(self.p)
        # A program without some of its parts can be none at all in Python.
        except Exception: same = False
        if same: self.best = copy.deepcopy(self.p)
        return same

    def blocks(self, lines):
        yield lines
        for s in list(lines):
            for b in s.s: yield from self.blocks(b)

    def leave_out(self, items):
        """Leave out as many items of a list as possible, many at once first."""
        changed, n = False, max(len(items) // 2, 1)
        while n:
            i = 0
            while i < len(items):
                kept = items[i:i + n]
                del items[i:i + n]
                if self.works(): changed = True
                else:
                    items[i:i] = kept
                    i += n
            n //= 2
        return changed

    def unwrap(self, lines):
        """Put the content of a block in the place of its statement."""
        changed, i = False, 0
        while i < len(lines):
            s = lines[i]
            for b in s.s:
                lines[i:i + 1] = b
                if self.works():
                    changed = True
                    break
                lines[i:i + len(b)] = [s]
            i += 1
        return changed

    def simple(self, t):
        for x in SIMPLE.get(t, []):
            yield E(t, x, "(" + x[1:-1] + ",)" if x[0] == "[" else x.capitalize() if t == "B" else x, (), 1)
        if t in owned.Owned.NAMES and t not in SIMPLE: yield owned.Owned(1).atom(t)

    def places(self, kids):
        for i in range(len(kids)):
            yield kids, i
            yield from self.places(kids[i].k)

    def inside(self, e):
        for x in e.k:
            yield x
            yield from self.inside(x)

    def expressions(self, s):
        """Put a simple value, or a part of an expression, in the place of the whole expression."""
        changed = False
        for kids, i in list(self.places(s.k)):
            if i >= len(kids): continue
            old = kids[i]
            size = len(duo(old))
            for x in list(self.simple(old.t)) + sorted((x for x in self.inside(old) if x.t == old.t), key=lambda x: len(duo(x))):
                if len(duo(x)) >= size: continue
                kids[i] = x
                if self.works():
                    changed = True
                    break
                kids[i] = old
        return changed

    def run(self):
        more = True
        while more:
            more = self.leave_out(self.p["functions"])
            for f in self.p["functions"]:
                for step in (self.leave_out, self.unwrap):
                    for lines in list(self.blocks(f.body)): more = step(lines) or more
                for lines in list(self.blocks(f.body)):
                    for s in list(lines): more = self.expressions(s) or more


def shorter(program, fails, seconds):
    work = Shorter(program, fails, seconds)
    try: work.run()
    except Late: pass
    return work.best
