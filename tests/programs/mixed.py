"""Random programs with many live variables of all types and calls of most operations.

Every program exists twice, as Duoryn and as Python with the functions of model.py. A program is a tree, so that shorter.py
can leave parts of it out: functions have statements (S), statements have expressions (E) and blocks. In their texts, «0»
stands for the first expression inside, «1» for the second, and @L for the line in the Duoryn program.
"""
import random
import re

from programs.model import MAXI, f32

SPOT = re.compile("«(\\d+)(?::(\\d+))?»")
WILD = 2 ** 63
P31 = 1000000007


class E:
    # A type, the text in Duoryn and in Python, the expressions inside, the largest size of the value, and how
    # strong the Duoryn text holds together: 9 is a word or a call, 0 needs parentheses.
    __slots__ = ("t", "d", "p", "k", "b", "q")

    def __init__(self, t, d, p, k=(), b=0, q=9):
        self.t, self.d, self.p, self.k, self.b, self.q = t, d, p, list(k), b, q


class S:
    # The pieces of a statement in Duoryn and in Python, its expressions and its blocks. A number among the
    # pieces is one of the blocks.
    __slots__ = ("d", "p", "k", "s")

    def __init__(self, d, p, k=(), s=()):
        self.d, self.p, self.k, self.s = d, p, list(k), [list(x) for x in s]


class F:
    __slots__ = ("name", "head", "params", "body", "tail", "ret", "bound", "cost", "ptypes", "pbounds", "small")


def duo(e):
    def spot(m):
        kid = e.k[int(m[1])]
        text = duo(kid)
        if m[2] and (kid.q < int(m[2]) or m[2] == "9" and text[0].isdigit()): return "(" + text + ")"
        return text
    return SPOT.sub(spot, e.d)


def pyt(e): return SPOT.sub(lambda m: pyt(e.k[int(m[1])]), e.p)


class Out:
    def __init__(self):
        self.duo = []
        self.py = []


def body(stmts, out, di, pi):
    for s in stmts: emit(s, out, di, pi)
    if not stmts: out.py.append(" " * pi + "pass")


def emit(s, out, di, pi):
    first = len(out.duo) + 1
    line = " " * di

    def put(text):
        return duo(E("", text, "", s.k))
    spots = {}
    for piece in s.d:
        if isinstance(piece, int):
            out.duo.append(line)
            # The blocks are written here and kept for Python below.
            sub = Out()
            sub.duo = out.duo
            body(s.s[piece], sub, di + 2, 0)
            spots[piece] = sub.py
            line = " " * di
        else: line += put(piece)
    out.duo.append(line)
    for piece in s.p:
        if isinstance(piece, int):
            last = out.py[-1]
            inner = len(last) - len(last.lstrip()) + (1 if last.endswith(":") else 0)
            for x in spots[piece]: out.py.append(" " * inner + x)
        else:
            text = SPOT.sub(lambda m: pyt(s.k[int(m[1])]), piece)
            out.py.append(" " * pi + text.replace("@L", str(first)))


def program(p):
    out = Out()
    out.duo += p["head_d"]
    out.py += p["head_p"]
    for f in p["functions"]:
        out.duo.append(f.head)
        out.py.append("@function")
        out.py.append("def " + f.name + "(" + ", ".join(n for n in f.params) + "):")
        out.py.append(" tick()")
        body(f.body, out, 2, 1)
        out.duo.append("}")
    return "\n".join(out.duo) + "\n", "\n".join(out.py) + "\n"


INTS = [0, 1, 2, 3, 5, 7, 8, 10, 16, 31, 63, 64, 100, 127, 128, 255, 256, 1000, 1024, 65535, 1000003, 2147483647, 2147483648, 4294967296, 9007199254740993]
FLOATS = ["0.0", "0.5", "1.0", "1.5", "2.0", "0.1", "3.25", "10.0", "0.001", "123.456", "1e-9", "7.0", "1024.0"]
WORDS = ["", "a", "ab", "b", "abc", "tea", "a,b", "x y", "7", "Zz", " q ", "longer text with more than sixteen bytes", ",,"]
MODS = [2, 3, 7, 8, 10, 16, 64, 97, 100, 256, 1000, 4096, 65536, 1000003, 2147483647]
KEYS = ["a", "b", "tea", "x", "k1", "long key of this map"]


class Var:
    def __init__(self, name, t, w, b, n=0):
        self.name, self.t, self.w, self.b, self.n = name, t, w, b, n


class Mixed:
    # Constants that are worked out at their first use live until the end. So a program has none when somebody
    # counts its memory.
    def __init__(self, seed, constants=True):
        self.r = random.Random(seed)
        self.constants = constants
        self.deep = 0.35 if self.r.random() < 0.2 else 0.12
        self.functions = []
        self.scopes = [[]]
        self.names = 0
        self.mult = 1
        self.loops = 0
        self.cost = 0
        self.types = ["I", "F", "B", "T", "Y", "LI", "LF", "LT", "OI", "OF", "OT", "RI", "P", "Q", "N", "K", "MT", "MI", "W"]
        self.rec = None
        self.loops_open = 0

    # ---- names and variables
    def name(self, c):
        self.names += 1
        return c + str(self.names)

    def all(self, t): return [v for s in self.scopes for v in s if v.t == t]
    def writable(self): return [v for s in self.scopes for v in s if v.w]

    def var(self, t):
        l = self.all(t)
        if not l: return None
        # Mostly the hot ones that stand far outside.
        v = self.r.choice(l)
        return E(t, v.name, v.name, (), v.b)

    # ---- helpers
    def chance(self, p): return self.r.random() < p
    def pick(self, l): return self.r.choice(l)

    def lit(self, n):
        if n < 0: return E("I", str(n), "(" + str(n) + ")", (), -n, 8)
        return E("I", str(n), str(n), (), n)

    def red(self, e, limit):
        # Make an Int smaller than a limit.
        if e.b <= limit: return e
        m = self.pick([x for x in MODS if x - 1 <= limit] or [2])
        return E("I", "«0:6» % " + str(m), "rem(«0»," + str(m) + ",@L)", [e], m - 1, 6)

    def bound(self, e, limit):
        # The same for a Float.
        if e.b <= limit: return e
        if self.chance(0.5): return E("F", "wrapF(«0»)", "wrapF(«0»)", [e], 1024.0)
        return E("F", "min(max(«0», -500.0), 500.0)", "fmin(fmax(«0»,-500.0),500.0)", [e], 500.0)

    def expr(self, t, d):
        if t in ("I", "F") and d > 2 and self.chance(self.deep): return self.chain(t, self.r.randrange(2, 15))
        if t in ("I", "F") and d > 0 or d > 0 and self.chance(0.8):
            for _ in range(8):
                e = getattr(self, "g" + t)(d)
                if e is not None: return e
        return self.atom(t)

    def atom(self, t):
        r = self.r
        if self.chance(0.75):
            v = self.var(t)
            if v: return v
        if t == "I":
            if self.chance(0.1): return self.lit(-self.pick(INTS))
            if self.chance(0.1):
                c = self.pick(["C1", "C2", "C3"])
                return E("I", c, c, (), {"C1": 77, "C2": 1000003, "C3": 4611686018427387904}[c])
            return self.lit(self.pick(INTS))
        if t == "F":
            if self.chance(0.1): return E("F", "FC", "FC", (), 2.5)
            x = self.pick(FLOATS)
            if self.chance(0.1): return E("F", "-" + x, "(-" + x + ")", (), float(x), 8)
            return E("F", x, x, (), float(x))
        if t == "B": return self.boolean()
        if t == "T":
            if self.chance(0.1): return E("T", "TC", "TC", (), 3)
            w = self.pick(WORDS)
            return E("T", '"' + w + '"', '"' + w + '"', (), len(w))
        if t == "Y":
            c = self.pick([0, 1, 2]) if self.constants else 2
            if c == 0: return E("Y", "MAT", "MAT", (), 128)
            if c == 1: return E("Y", "VEC", "VEC", (), 32)
            w = self.pick(WORDS)
            return E("Y", '"' + w + '".asBytes()', 'b"' + w + '"', (), len(w))
        if t == "LI":
            n = r.randrange(1, 5)
            k = [self.lit(self.pick(INTS[:20])) for _ in range(n)]
            return E("LI", "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", k, n)
        if t == "LF":
            n = r.randrange(1, 5)
            k = [E("F", x, x, (), float(x)) for x in (self.pick(FLOATS) for _ in range(n))]
            return E("LF", "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", k, n)
        if t == "LT":
            n = r.randrange(1, 4)
            w = [self.pick(WORDS) for _ in range(n)]
            return E("LT", "[" + ", ".join('"' + x + '"' for x in w) + "]", "(" + "".join('"' + x + '",' for x in w) + ")", (), n)
        if t in ("OI", "OF", "OT"):
            if self.chance(0.3): return E(t, "None<" + {"OI": "Int", "OF": "Float", "OT": "Text"}[t] + ">()", "None")
            return E(t, "Some(«0»)", '("S", «0»)', [self.small(t[1], 0)])
        if t == "RI":
            if self.chance(0.3): return E(t, 'Err<Int>("bad")', '("E", "bad")')
            return E(t, "Ok(«0»)", '("O", «0»)', [self.small("I", 0)])
        if t == "P":
            return E(t, "Point { a: «0», x: «1», b: «2», t: «3» }", "Point(«0»,«1»,«2»,«3»)", [self.small("I", 0), self.small("F", 0), self.boolean(), self.small("T", 0)], 0, 1)
        if t == "Q":
            return E(t, "Cart { p: «0», l: «1», n: «2» }", "Cart(«0»,«1»,«2»)", [self.atom("P"), self.atom("LI"), self.small("I", 0)], 0, 1)
        if t == "N": return self.gN(0)
        if t == "K":
            c = self.pick(["Red", "Green", "Blue"])
            return E(t, "Kind." + c, '"' + c + '"')
        if t == "MT": return E(t, "MTC", "MTC") if self.constants else E(t, 'emptyMap<Text, Int>().put("a", 3)', '(("a",3),)')
        if t == "MI": return E(t, "MIC", "MIC") if self.constants else E(t, "emptyMap<Int, Float>().put(3, 0.75)", "((3,0.75),)")
        if t == "W": return E(t, "One.Of(«0»)", "(«0»,)", [self.small("I", 0)])
        raise Exception(t)

    def boolean(self):
        c = self.pick(["true", "false"])
        return E("B", c, c.capitalize())

    # A value that fits into a field, a list, a variable or a parameter.
    def small(self, t, d, limit=None):
        e = self.expr(t, d)
        if t == "I": return self.red(e, limit or 1000003)
        if t == "F": return self.bound(e, 1024.0)
        return e

    def choice(self, t, d):
        # if and match as a value. The parts may be anything of this type.
        c = self.r.randrange(10)
        a = self.expr(t, d - 1)
        b = self.expr(t, d - 1)
        top = max(a.b, b.b)
        if c == 9: return E(t, "pick2(«0», «1», «2»)", "pick2(«0»,«1»,«2»)", [self.expr("B", d - 1), a, b], top)
        if c < 3: return E(t, "(if «0» { «1» } else { «2» })", "(«1» if «0» else «2»)", [self.expr("B", d - 1), a, b], top)
        if c == 3:
            x = self.expr(t, d - 1)
            return E(t, "(if «0» { «1» } else if «2» { «3» } else { «4» })", "(«1» if «0» else «3» if «2» else «4»)", [self.expr("B", d - 1), a, self.expr("B", d - 1), b, x], max(top, x.b))
        if c == 4:
            o = self.pick(["OI", "OF", "OT"])
            n = self.name("s")
            v = Var(n, o[1], False, {"I": 1000003, "F": 1024.0, "T": 64}[o[1]])
            self.scopes.append([v])
            a = self.use(self.expr(t, d - 1), v, t)
            self.scopes.pop()
            form = "(match «0» { Some(" + n + ") { «1» } None { «2» } })"
            if self.chance(0.4): form = "(match «0» { None { «2» } Some(" + n + ") { «1» } })"
            return E(t, form, "matcho(«0», lambda " + n + ": «1», lambda: «2»)", [self.expr(o, d - 1), a, b], max(a.b, b.b))
        if c == 5:
            n = self.name("s")
            v = Var(n, "I", False, 2 ** 63)
            self.scopes.append([v])
            a = self.use(self.expr(t, d - 1), v, t)
            self.scopes.pop()
            return E(t, "(match «0» { Ok(" + n + ") { «1» } Err(_) { «2» } })", "matchr(«0», lambda " + n + ": «1», lambda _: «2»)", [self.expr("RI", d - 1), a, b], max(a.b, b.b))
        if c == 6:
            x, y = self.r.sample(range(0, 9), 2)
            return E(t, "(match «0» { %d, %d { «1» } else { «2» } })" % (x, y), "(«1» if «0» in (%d, %d) else «2»)" % (x, y), [self.red(self.expr("I", d - 1), 9), a, b], top)
        if c == 7:
            x, y = self.r.sample(WORDS[:8], 2)
            z = self.expr(t, d - 1)
            return E(t, '(match «0» { "%s" { «1» } "%s" { «2» } else { «3» } })' % (x, y), "pickt(«0», \"%s\", \"%s\", lambda: «1», lambda: «2», lambda: «3»)" % (x, y), [self.expr("T", d - 1), a, b, z], max(top, z.b))
        return self.node(t, d, a, b)

    def node(self, t, d, a, b):
        n1, n2, n3, n4, n5 = [self.name("s") for _ in range(5)]
        v1 = Var(n1, "I", False, 1000003)
        self.scopes.append([v1])
        x = self.use(self.expr(t, d - 1), v1, t)
        self.scopes.pop()
        v2, v3 = Var(n2, "F", False, 1024.0), Var(n3, "T", False, 64)
        self.scopes.append([v2, v3])
        y = self.use(self.use(self.expr(t, d - 1), v2, t), v3, t)
        self.scopes.pop()
        v4, v5 = Var(n4, "LI", False, 64), Var(n5, "I", False, 1000003)
        self.scopes.append([v4, v5])
        z = self.use(self.use(self.expr(t, d - 1), v4, t), v5, t)
        self.scopes.pop()
        arms = ["A(" + n1 + ") { «1» }", "B(" + n2 + ", " + n3 + ") { «2» }", "D(" + n4 + ", " + n5 + ") { «3» }", "C { «4» }"]
        self.r.shuffle(arms)
        return E(t, "(match «0» { " + " ".join(arms) + " })", "matchn(«0», lambda " + n1 + ": «1», lambda " + n2 + ", " + n3 + ": «2», lambda: «4», lambda " + n4 + ", " + n5 + ": «3»)", [self.expr("N", d - 1), x, y, z, a], max(x.b, y.b, z.b, a.b))

    def compared(self, t, left, right):
        op, a, b = self.pick(["<", ">=", "==", "!="]), self.expr(t, 1), self.expr(t, 1)
        return E(t, "(if «0:5» " + op + " «1:5» { «2» } else { «3» })", "(«2» if «0» " + op + " «1» else «3»)", [left, right, a, b], max(a.b, b.b))

    # Every name of an arm must be used, so the value mentions it.
    def use(self, e, v, t):
        if re.search(r"\b" + v.name + r"\b", duo(e)): return e
        c = self.about(v)
        if t == "I":
            e = self.red(e, 2 ** 40)
            return E("I", "«0:5» + (if «1» { 1 } else { 0 })", "add(«0»,(1 if «1» else 0),@L)", [e, c], e.b + 1, 5)
        return E(t, "(if «0» { «1» } else { «1» })", "(«1» if «0» else «1»)", [c, e], e.b)

    def about(self, v):
        x = E(v.t, v.name, v.name, (), v.b)
        if v.t == "I": return E("B", "«0:5» > 5", "(«0» > 5)", [x], 0, 4)
        if v.t == "F": return E("B", "«0:5» > 0.5", "(«0» > 0.5)", [x], 0, 4)
        if v.t == "B": return x
        if v.t in ("T", "Y", "LI", "LF", "LT", "MT", "MI"): return E("B", "«0:9».len > 2", "(len(«0») > 2)", [x], 0, 4)
        if v.t in ("OI", "OF", "OT"): return E("B", "«0:9».isSome()", "(«0» is not None)", [x])
        if v.t == "RI": return E("B", "«0:9».isOk()", '(«0»[0] == "O")', [x])
        if v.t == "P": return E("B", "«0:9».a > 5", "(«0».a > 5)", [x], 0, 4)
        if v.t == "Q": return E("B", "«0:9».n > 5", "(«0».n > 5)", [x], 0, 4)
        if v.t == "N": return E("B", '«0:9».name == "A"', '(«0»[0] == "A")', [x], 0, 3)
        if v.t == "K": return E("B", "«0:4» == Kind.Red", '(«0» == "Red")', [x], 0, 3)
        if v.t == "W": return E("B", "«0:4» == One.Of(3)", '(«0» == (3,))', [x], 0, 3)
        raise Exception(v.t)

    # A call of an earlier function with this result.
    def call(self, t, d):
        if self.rec and self.rec[0].ret == t and self.rec[2] > 0 and self.mult == 1 and self.chance(0.6):
            f = self.rec[0]
            self.rec[2] -= 1
            k = [E("I", self.rec[1] + " - 1", "(" + self.rec[1] + " - 1)", (), 4, 5)]
            for p, b in list(zip(f.ptypes, f.pbounds))[1:]: k.append(self.small(p, self.r.randrange(0, max(d, 1)), b if p == "I" else None))
            args = ["«%d»" % i for i in range(len(k))]
            text = f.name + "(" + ", ".join(args) + ")"
            return E(t, text, text, k, f.bound)
        fs = [f for f in self.functions if f.ret == t and f.cost * self.mult < 4000]
        if not fs: return None
        f = self.pick(fs[-6:])
        self.cost += f.cost * self.mult
        k = []
        for p, b in zip(f.ptypes, f.pbounds): k.append(self.small(p, self.r.randrange(0, max(d, 1)), b if p == "I" else None))
        args = ["«%d»" % i for i in range(len(k))]
        if k and self.chance(0.15) and f.name[0] == "f": text = "«0:9»." + f.name + "(" + ", ".join(args[1:]) + ")"
        else: text = f.name + "(" + ", ".join(args) + ")"
        return E(t, text, f.name + "(" + ", ".join(args) + ")", k, f.bound)

    # The body of an arrow over the items of a list.
    def arrow(self, t, item, d, limit=None):
        n = self.name("x")
        v = Var(n, item, False, {"I": 2 ** 40, "F": 1e6, "T": 64, "P": 0}[item])
        self.scopes.append([v])
        keep = self.mult
        self.mult *= 6
        self.loops += 1
        e = self.expr(t, d)
        if t == "I": e = self.red(e, limit or 1000003)
        if t == "F": e = self.bound(e, 1024.0)
        e = self.use(e, v, t)
        self.mult = keep
        self.loops -= 1
        self.scopes.pop()
        return n, e

    # ---- Int
    def gI(self, d):
        r = self.r
        c = r.randrange(46)
        if c < 12:
            # Operators, with the deep part on either side.
            a = self.expr("I", d - 1 if self.chance(0.7) else 0)
            b = self.expr("I", d - 1 if self.chance(0.7) else 0)
            if self.chance(0.001):
                op, fn = self.pick([("+", "add"), ("-", "sub"), ("*", "mul")])
                q = 6 if op == "*" else 5
                return E("I", "«0:%d» %s «1:%d»" % (q, op, q + 1), fn + "(«0»,«1»,@L)", [a, b], WILD, q)
            if c < 8:
                if a.b + b.b > MAXI: a, b = self.red(a, 2 ** 61), self.red(b, 2 ** 61)
                if self.chance(0.6): return E("I", "«0:5» + «1:6»", "add(«0»,«1»,@L)", [a, b], a.b + b.b, 5)
                return E("I", "«0:5» - «1:6»", "sub(«0»,«1»,@L)", [a, b], a.b + b.b, 5)
            if a.b * b.b > MAXI: a = self.red(a, 2 ** 31)
            if a.b * b.b > MAXI: b = self.red(b, 2 ** 31)
            return E("I", "«0:6» * «1:7»", "mul(«0»,«1»,@L)", [a, b], a.b * b.b, 6)
        if c < 15:
            a = self.expr("I", d - 1)
            op, fn = self.pick([("/", "div"), ("%", "rem")])
            k = r.randrange(5)
            if k < 3:
                n = self.pick([1, 2, 3, 4, 5, 7, 8, 9, 10, 13, 16, 60, 64, 100, 255, 256, 1000, 1024, 3600, 65537, 1000000007, 2147483647, 4294967296, 1099511627776])
                if self.chance(0.15): b = self.lit(-n) if n > 1 else self.lit(-3)
                else: b = self.lit(n)
            elif k == 3:
                b = self.expr("I", d - 1)
                if b.b > 2 ** 60: b = self.red(b, 2 ** 60)
                b = E("I", "abs(«0») + 1", "add(iabs(«0»,@L),1,@L)", [b], b.b + 1, 5)
            else: b = E("I", "max(«0», 3)", "max(«0»,3)", [self.expr("I", d - 1)], WILD)
            top = a.b
            if op == "%" and b.b < WILD: top = min(top, b.b)
            return E("I", "«0:6» " + op + " «1:7»", fn + "(«0»,«1»,@L)", [a, b], top, 6)
        if c == 15:
            a = self.expr("I", d - 1)
            if a.b > MAXI: a = self.red(a, 2 ** 40)
            if self.chance(0.5): return E("I", "-«0:9»", "neg(«0»,@L)", [a], a.b, 8)
            return E("I", "abs(«0»)", "iabs(«0»,@L)", [a], a.b)
        if c < 18:
            a, b = self.expr("I", d - 1), self.expr("I", d - 1)
            f = self.pick(["min", "max"])
            if self.chance(0.3): return E("I", "«0:9»." + f + "(«1»)", f + "(«0»,«1»)", [a, b], max(a.b, b.b))
            return E("I", f + "(«0», «1»)", f + "(«0»,«1»)", [a, b], max(a.b, b.b))
        if c < 21:
            a, b, mask = self.expr("I", d - 1), None, WILD
            f, g = self.pick([("bitAnd", "band"), ("bitOr", "bor"), ("bitXor", "bxor")])
            if self.chance(0.4):
                # One bit, all below it, all from there on, or all others, up to the sign
                bit = 2 ** r.randrange(64)
                mask = (self.pick([bit, bit - 1, -bit, ~bit]) + 2 ** 63) % 2 ** 64 - 2 ** 63
                b = self.lit(mask)
            else: b = self.expr("I", d - 1)
            top = mask if f == "bitAnd" and 0 <= mask < WILD else min(WILD, 2 ** max(a.b, b.b).bit_length())
            if self.chance(0.5): a, b = b, a
            return E("I", f + "(«0», «1»)", g + "(«0»,«1»)", [a, b], top)
        if c == 21:
            a, b = self.expr("I", d - 1), self.red(self.expr("I", d - 1), 64)
            f, g = self.pick([("shiftLeft", "shl"), ("shiftRight", "shr")])
            return E("I", f + "(«0», «1»)", g + "(«0»,«1»)", [a, b], WILD)
        if c == 22:
            n = r.randrange(0, 66)
            a = self.expr("I", d - 1)
            if self.chance(0.5):
                top = WILD if a.b << n >= 2 ** 63 or n > 63 else a.b << n
                return E("I", "shiftLeft(«0», %d)" % n, "shl(«0»,%d)" % n, [a], top)
            return E("I", "shiftRight(«0», %d)" % n, "shr(«0»,%d)" % n, [a], WILD if n == 0 or n > 63 else 2 ** (64 - n))
        if c == 23: return E("I", "floatBits(«0»)", "bits(«0»)", [self.expr("F", d - 1)], WILD)
        if c == 24:
            x = self.expr("F", d - 1)
            if x.b > 1e15: x = self.bound(x, 1024.0)
            if self.chance(0.3): return E("I", "toInt(«0»)", "toint(«0»,@L)", [x], int(x.b) + 1)
            return E("I", "«0:9».toInt()", "toint(«0»,@L)", [x], int(x.b) + 1)
        if c == 25:
            e = self.expr("I", d - 1)
            return E("I", "tryToInt(«0»).getOr(«1»)", "getor(ttrunc(«0»), lambda: «1»)", [self.expr("F", d - 1), e], WILD)
        if c == 26:
            e = self.expr("I", d - 1)
            if self.chance(0.5): return E("I", "parseInt(intText(«0»)).getOr(0)", "(«0»)", [e], e.b)
            o = self.expr("I", d - 1)
            return E("I", "parseInt(intText(«0») + «1»).getOr(«2»)", "tint(str(«0») + «1», lambda: «2»)", [e, self.pick([E("T", '""', '""'), E("T", '"x"', '"x"')]), o], max(e.b, o.b))
        if c == 27:
            t = self.pick(["T", "Y", "LI", "LF", "LT", "MT", "MI"])
            return E("I", "«0:9».len", "len(«0»)", [self.expr(t, d - 1)], 100000)
        if c == 28:
            return E("I", "«0:9».indexOf(«1», 0)", "tindex(«0»,«1»,0,@L)", [self.expr("T", d - 1), self.expr("T", 0)], 100000)
        if c == 29:
            v = self.var("LI")
            if not v: return None
            i = self.expr("I", d - 1)
            if i.b > MAXI: i = self.red(i, 2 ** 40)
            o = self.expr("I", d - 1)
            if self.chance(0.002): return E("I", "«0»[«1»]", "at(«0»,«1»,@L)", [v, self.red(i, 9)], 1000003)
            return E("I", "(if «0».len > 0 { «0»[abs(«1») % «0».len] } else { «2» })", "(at(«0»,abs(«1») % len(«0»),@L) if len(«0») > 0 else «2»)", [v, i, o], max(1000003, o.b))
        if c == 30:
            if not self.constants: return None
            e = self.pick(["MAT", "VEC"])
            i = self.red(self.expr("I", d - 1), 1000003)
            return E("I", e + "[abs(«0») % 32]", "byteat(" + e + ",abs(«0») % 32,@L)", [i], 255)
        if c == 31: return E("I", "«0:9».sum()", "sumi(«0»,@L)", [self.expr("LI", d - 1)], 2 ** 40)
        if c == 32:
            l = self.pick(["LI", "LF", "LT"])
            n, e = self.arrow("I", l[1], d - 1)
            return E("I", "«0:9».sum(" + n + " => «1»)", "sumi([«1» for " + n + " in «0»],@L)", [self.expr(l, d - 1), e], 2 ** 50)
        if c == 33:
            l = self.pick(["LI", "LF", "LT"])
            n, e = self.arrow("B", l[1], d - 1)
            return E("I", "«0:9».count(" + n + " => «1»)", "sum([1 for " + n + " in «0» if «1»])", [self.expr(l, d - 1), e], 100000)
        if c == 34:
            n, e = self.arrow("B", "I", d - 1)
            o = self.expr("I", d - 1)
            return E("I", "«0:9».find(" + n + " => «1»).getOr(«2»)", "getor(find(«0», lambda " + n + ": «1»), lambda: «2»)", [self.expr("LI", d - 1), e, o], max(o.b, 1000003))
        if c == 35:
            o = self.expr("I", d - 1)
            if self.chance(0.5): return E("I", "«0:9».getOr(«1», «2»)", "getor(mget(«0»,«1»), lambda: «2»)", [self.expr("MT", d - 1), self.key(d - 1), o], max(o.b, 1000003))
            return E("I", "«0:9».get(«1»).getOr(«2»)", "getor(mget(«0»,«1»), lambda: «2»)", [self.expr("MT", d - 1), self.key(d - 1), o], max(o.b, 1000003))
        if c == 36:
            a, b, o = self.expr("I", d - 1), self.expr("I", d - 1), self.expr("I", d - 1)
            f = self.pick(["tryAdd", "trySub", "tryMul", "tryDiv", "tryRem"])
            return E("I", f + "(«0», «1»).getOr(«2»)", "getor(t" + f[3:].lower() + "(«0»,«1»), lambda: «2»)", [a, b, o], WILD)
        if c < 40: return self.choice("I", d)
        if c < 43: return self.call("I", d)
        if c == 43:
            f, g = self.pick([("P", "a"), ("Q", "n"), ("Q", "p.a")])
            return E("I", "«0:9»." + g, "«0»." + g, [self.expr(f, d - 1)], 1000003)
        if c == 44:
            k = r.randrange(5)
            i = self.red(self.expr("I", 0), 1000003)
            if k == 0: return E("I", "digest(256, «0»)[abs(«1») % 32]", "sha(«0»)[abs(«1») % 32]", [self.expr("Y", d - 1), i], 255)
            if k == 1: return E("I", "keyedDigest(256, «0», «1»)[abs(«2») % 32]", "mac(«0»,«1»)[abs(«2») % 32]", [self.expr("Y", 0), self.expr("Y", d - 1), i], 255)
            if k == 2: return E("I", "digest(512, «0»)[abs(«1») % 64]", "sha512(«0»)[abs(«1») % 64]", [self.expr("Y", d - 1), i], 255)
            if k == 3: return E("I", "note(«0»)", "note(«0»)", [self.red(self.expr("I", d - 1), 2 ** 40)], 2 ** 40)
            return E("I", "memoryLive() % 1", "0", (), 0, 6)
        e = self.expr("RI", d - 1)
        o = self.expr("I", d - 1)
        return E("I", "«0:9».getOr(«1»)", "getor(«0», lambda: «1»)", [e, o], WILD)

    # A value that has to be worked out and then waits for the right operand.
    def held(self, t):
        a, b = self.atom(t), self.atom(t)
        c = self.r.randrange(7)
        if t == "I":
            if c < 3:
                a, b = self.red(a, 2 ** 21), self.red(b, 2 ** 21)
                return E("I", "«0:6» * «1:7»", "mul(«0»,«1»,@L)", [a, b], a.b * b.b, 6)
            if c == 3: return E("I", "«0:5» + «1:6»", "add(«0»,«1»,@L)", [self.red(a, 2 ** 40), self.red(b, 2 ** 40)], 2 ** 41, 5)
            if c == 4: return E("I", "bitXor(«0», «1»)", "bxor(«0»,«1»)", [self.red(a, 2 ** 40), self.red(b, 2 ** 40)], 2 ** 41)
            if c == 5: return E("I", "«0:9».len", "len(«0»)", [self.atom(self.pick(["T", "LI", "LF", "Y"]))], 100000)
            return E("I", "«0:6» % 1000", "rem(«0»,1000,@L)", [a], 999, 6)
        if c < 3: return E("F", "«0:6» * «1:7»", "(«0» * «1»)", [self.bound(a, 1e6), self.bound(b, 1e6)], 1e12, 6)
        if c == 3: return E("F", "«0:5» - «1:6»", "(«0» - «1»)", [self.bound(a, 1e6), self.bound(b, 1e6)], 1e7, 5)
        if c == 4: return E("F", "toFloat(«0»)", "float(«0»)", [self.red(self.atom("I"), 2 ** 40)], 2.0 ** 41)
        if c == 5: return E("F", "sqrt(abs(«0»))", "fsqrt(abs(«0»))", [self.bound(a, 1e6)], 1e6)
        return E("F", "«0:6» / 3.0", "(«0» / 3.0)", [self.bound(a, 1e6)], 1e6, 6)

    # Many of them at the same time: a * b + (c.len - (d * e + ...)).
    def chain(self, t, n):
        if n <= 0:
            e = self.call(t, 2) if self.chance(0.6) else None
            return e or self.expr(t, 2)
        left = self.held(t)
        c = self.r.randrange(12)
        if t == "I":
            if c < 2:
                x = self.bound(self.chain("F", n - 1), 1e9)
                right = E("I", "toInt(«0»)", "toint(«0»,@L)", [x], int(x.b) + 1)
            else: right = self.chain("I", n - 1)
            if c == 2:
                right = self.red(right, 2 ** 60)
                return E("I", "«0:6» % (abs(«1») + 1)", "rem(«0»,add(iabs(«1»,@L),1,@L),@L)", [left, right], left.b, 6)
            if c == 3:
                right = self.red(right, 2 ** 60)
                return E("I", "«0:6» / (abs(«1») + 1)", "div(«0»,add(iabs(«1»,@L),1,@L),@L)", [left, right], left.b, 6)
            if c == 4: return self.compared("I", left, right)
            if c == 5:
                right = self.red(right, 2 ** 20)
                left = self.red(left, 2 ** 40)
                return E("I", "«0:6» * «1:7»", "mul(«0»,«1»,@L)", [left, right], left.b * right.b, 6)
            right = self.red(right, 2 ** 60)
            left = self.red(left, 2 ** 60)
            if c < 9: return E("I", "«0:5» + «1:6»", "add(«0»,«1»,@L)", [left, right], left.b + right.b, 5)
            return E("I", "«0:5» - «1:6»", "sub(«0»,«1»,@L)", [left, right], left.b + right.b, 5)
        if c < 2: right = E("F", "toFloat(«0»)", "float(«0»)", [self.red(self.chain("I", n - 1), 2 ** 40)], 2.0 ** 41)
        else: right = self.bound(self.chain("F", n - 1), 1e30)
        if c == 2: return E("F", "«0:6» / (abs(«1») + 1.0)", "(«0» / (abs(«1») + 1.0))", [left, right], left.b, 6)
        if c == 3: return self.compared("F", left, right)
        if c < 6: return E("F", "«0:6» * «1:7»", "(«0» * «1»)", [left, right], left.b * right.b, 6)
        if c < 9: return E("F", "«0:5» + «1:6»", "(«0» + «1»)", [left, right], left.b + right.b, 5)
        return E("F", "«0:5» - «1:6»", "(«0» - «1»)", [left, right], left.b + right.b, 5)

    def key(self, d):
        if self.chance(0.7):
            w = self.pick(KEYS)
            return E("T", '"' + w + '"', '"' + w + '"', (), len(w))
        return self.expr("T", d)

    # ---- Float
    def gF(self, d):
        r = self.r
        c = r.randrange(40)
        if c < 14:
            a = self.expr("F", d - 1 if self.chance(0.7) else 0)
            b = self.expr("F", d - 1 if self.chance(0.7) else 0)
            if a.b + b.b > 1e300: a, b = self.bound(a, 1e6), self.bound(b, 1e6)
            if c < 9:
                op = self.pick(["+", "+", "-"])
                return E("F", "«0:5» " + op + " «1:6»", "(«0» " + op + " «1»)", [a, b], a.b + b.b, 5)
            if a.b * b.b > 1e300: a, b = self.bound(a, 1e6), self.bound(b, 1e6)
            return E("F", "«0:6» * «1:7»", "(«0» * «1»)", [a, b], a.b * b.b, 6)
        if c < 17:
            a, b = self.expr("F", d - 1), self.expr("F", d - 1)
            if self.chance(0.5): return E("F", "«0:6» / (abs(«1») + 1.0)", "(«0» / (abs(«1») + 1.0))", [a, b], a.b, 6)
            x = self.pick(["2.0", "3.0", "0.7", "10.0"])
            return E("F", "«0:6» / " + x, "(«0» / " + x + ")", [a], a.b * 2, 6)
        if c < 22:
            a = self.expr("F", d - 1)
            f = self.pick(["-", "abs", "sqrt", "floor", "ceil", "round"])
            if f == "-": return E("F", "-«0:9»", "(-«0»)", [a], a.b, 8)
            if f == "sqrt": return E("F", "sqrt(abs(«0»))", "fsqrt(abs(«0»))", [a], a.b + 1)
            g = {"abs": "abs", "floor": "ffloor", "ceil": "fceil", "round": "fround"}[f]
            if self.chance(0.4): return E("F", "«0:9»." + f + "()", g + "(«0»)", [a], a.b + 1)
            return E("F", f + "(«0»)", g + "(«0»)", [a], a.b + 1)
        if c < 24:
            a, b = self.expr("F", d - 1), self.expr("F", d - 1)
            f = self.pick(["min", "max"])
            return E("F", f + "(«0», «1»)", "f" + f + "(«0»,«1»)", [a, b], max(a.b, b.b))
        if c < 27:
            a = self.expr("I", d - 1)
            return E("F", "toFloat(«0»)", "float(«0»)", [a], float(a.b))
        if c == 27:
            a = self.expr("F", d - 1)
            return E("F", "floatFromBits(floatBits(«0»))", "(«0»)", [a], a.b)
        if c == 28:
            a, b = self.expr("F", d - 1), self.expr("F", d - 1)
            return E("F", "parseFloat(floatText(«0»)).getOr(«1»)", "(«0»)", [a, b], a.b)
        if c == 29: return E("F", "«0:9».sum()", "sumf(«0»)", [self.expr("LF", d - 1)], 1e6)
        if c == 30:
            l = self.pick(["LI", "LF", "LT"])
            n, e = self.arrow("F", l[1], d - 1)
            return E("F", "«0:9».sum(" + n + " => «1»)", "sumf([«1» for " + n + " in «0»])", [self.expr(l, d - 1), e], 1e6)
        if c == 31:
            v = self.expr("LF", d - 1)
            return E("F", "packedDot(«0», «1»)", "dot(«0»,«1»,@L)", [v, v], 1e9)
        if c == 32:
            if not self.constants: return None
            k = r.randrange(3)
            if k == 0: return E("F", "dot32(VEC, VEC)", "dot32(VEC,VEC,@L)", (), 1e6)
            i = self.red(self.expr("I", d - 1), 1000003)
            if k == 1: return E("F", "dot32At(MAT, abs(«0») % 4 * 32, VEC)", "dot32at(MAT,abs(«0») % 4 * 32,VEC,@L)", [i], 1e6)
            return E("F", "dot32Rows(MAT, VEC)[abs(«0») % 4]", "rows(MAT,VEC,@L)[abs(«0») % 4]", [i], 1e6)
        if c < 36: return self.choice("F", d)
        if c < 38: return self.call("F", d)
        if c == 38:
            f, g = self.pick([("P", "x"), ("Q", "p.x")])
            return E("F", "«0:9»." + g, "«0»." + g, [self.expr(f, d - 1)], 1024.0)
        o = self.expr("F", d - 1)
        k = r.randrange(4)
        if k == 0:
            v = self.var("LF")
            if not v: return None
            i = self.red(self.expr("I", d - 1), 2 ** 40)
            return E("F", "(if «0».len > 0 { «0»[abs(«1») % «0».len] } else { «2» })", "(at(«0»,abs(«1») % len(«0»),@L) if len(«0») > 0 else «2»)", [v, i, o], max(1024.0, o.b))
        if k == 1: return E("F", "«0:9».getOr(«1», «2»)", "getor(mget(«0»,«1»), lambda: «2»)", [self.expr("MI", d - 1), self.red(self.expr("I", d - 1), 9), o], max(o.b, 1024.0))
        if k == 2: return E("F", "«0:9».getOr(«1»)", "getor(«0», lambda: «1»)", [self.expr("OF", d - 1), o], max(o.b, 1024.0))
        return E("F", "noteF(«0»)", "noteF(«0»)", [self.expr("F", d - 1)], 1e300) if o.b < 0 else E("F", "sin(«0») - sin(«0») + «1:6»", "(0.0 + «1»)", [E("F", "0.75", "0.75", (), 0.75), o], o.b, 5)

    # ---- Bool
    def gB(self, d):
        r = self.r
        c = r.randrange(30)
        if c < 8:
            a, b = self.expr("I", d - 1), self.expr("I", d - 1)
            op = self.pick(["==", "!=", "<", "<=", ">", ">="])
            q = 3 if op in ("==", "!=") else 4
            return E("B", "«0:5» " + op + " «1:5»", "(«0» " + op + " «1»)", [a, b], 0, q)
        if c < 13:
            a, b = self.expr("F", d - 1), self.expr("F", d - 1)
            if self.chance(0.1): a = E("F", "«0:6» / 0.0", "fdiv(«0»,0.0)", [a], 0, 6)
            if self.chance(0.1): b = E("F", "min(«0:6» / 0.0, «1»)", "fmin(fdiv(«0»,0.0),«1»)", [b, a], 0)
            op = self.pick(["==", "!=", "<", "<=", ">", ">="])
            q = 3 if op in ("==", "!=") else 4
            return E("B", "«0:5» " + op + " «1:5»", "(«0» " + op + " «1»)", [a, b], 0, q)
        if c < 17:
            a, b = self.expr("B", d - 1), self.expr("B", d - 1)
            if self.chance(0.5): return E("B", "«0:2» && «1:3»", "(«0» and «1»)", [a, b], 0, 2)
            return E("B", "«0:1» || «1:2»", "(«0» or «1»)", [a, b], 0, 1)
        if c == 17: return E("B", "!«0:9»", "(not «0»)", [self.expr("B", d - 1)], 0, 8)
        if c == 18:
            a, b = self.expr("T", d - 1), self.expr("T", d - 1)
            op = self.pick(["==", "!="])
            return E("B", "«0:5» " + op + " «1:5»", "(«0» " + op + " «1»)", [a, b], 0, 3)
        if c == 19:
            f, g = self.pick([("contains", "has(«0»,«1»)"), ("startsWith", "«0».startswith(«1»)"), ("endsWith", "«0».endswith(«1»)")])
            return E("B", "«0:9»." + f + "(«1»)", g, [self.expr("T", d - 1), self.expr("T", d - 1)])
        if c == 20:
            l = self.pick(["LI", "LF", "LT"])
            n, e = self.arrow("B", l[1], d - 1)
            f = self.pick(["any", "all"])
            return E("B", "«0:9»." + f + "(" + n + " => «1»)", f + "(«1» for " + n + " in «0»)", [self.expr(l, d - 1), e])
        if c == 21:
            l = self.pick(["LI", "LT"])
            return E("B", "«0:9».contains(«1»)", "has(«0»,«1»)", [self.expr(l, d - 1), self.small(l[1], d - 1)])
        if c == 22:
            o = self.pick(["OI", "OF", "OT"])
            return E("B", "«0:9»." + self.pick(["isSome()"]), "(«0» is not None)", [self.expr(o, d - 1)])
        if c == 23: return E("B", "«0:9».isErr()", '(«0»[0] == "E")', [self.expr("RI", d - 1)])
        if c == 24: return E("B", "«0:9».has(«1»)", "(mget(«0»,«1») is not None)", [self.expr("MT", d - 1), self.key(d - 1)])
        if c == 25:
            t = self.pick(["K", "LI", "LF", "LT", "OI", "OT", "P", "N", "B"])
            op = self.pick(["==", "!="])
            return E("B", "«0:9» " + op + " «1:9»", "(«0» " + op + " «1»)", [self.expr(t, d - 1), self.expr(t, d - 1)], 0, 3)
        if c == 26:
            m = 2 ** r.randrange(1, 31)
            op = self.pick(["==", "!="])
            return E("B", "«0:6» % " + str(m) + " " + op + " 0", "(«0» % " + str(m) + " " + op + " 0)", [self.expr("I", d - 1)], 0, 3)
        if c == 27: return self.choice("B", d)
        if c == 28: return self.call("B", d)
        return E("B", "«0:9».b", "«0».b", [self.expr("P", d - 1)])

    # ---- Text and Bytes
    def gT(self, d):
        r = self.r
        c = r.randrange(24)
        if c < 6:
            n = r.randrange(2, 6)
            k = [self.expr("T", d - 1 if self.chance(0.4) else 0) for _ in range(n)]
            return E("T", " + ".join("«%d:6»" % i for i in range(n)), "(" + " + ".join("«%d»" % i for i in range(n)) + ")", k, sum(x.b for x in k), 5)
        if c < 9: return E("T", "intText(«0»)", "str(«0»)", [self.expr("I", d - 1)], 20)
        if c == 9:
            n = r.randrange(0, 7)
            x = self.expr("F", d - 1)
            if x.b > 1e15: x = self.bound(x, 1e15)
            return E("T", "«0:9».fixed(%d)" % n, "fixed(«0»,%d)" % n, [x], 30)
        if c == 10:
            x, y = self.pick([("a", "xy"), ("ab", ""), ("t", "T"), (",", ";")])
            t = self.expr("T", d - 1)
            return E("T", '«0:9».replace("%s", "%s")' % (x, y), '«0».replace("%s","%s")' % (x, y), [t], 2 * t.b)
        if c == 11:
            t = self.expr("T", d - 1)
            f, g = self.pick([("upper", "upper"), ("lower", "lower"), ("trim", "strip")])
            return E("T", "«0:9»." + f + "()", "«0»." + g + "()", [t], t.b)
        if c == 12:
            t = self.expr("T", d - 1)
            n = self.red(self.expr("I", d - 1), 2)
            return E("T", "«0:9».repeat(abs(«1»))", "(«0» * abs(«1»))", [t, n], 3 * t.b)
        if c == 13:
            t = self.expr("T", d - 1)
            n = r.randrange(0, 20)
            f, g = self.pick([("padStart", "True"), ("padEnd", "False")])
            return E("T", '«0:9».%s(%d, "-+")' % (f, n), 'pad(«0»,%d,"-+",%s)' % (n, g), [t], t.b + 2 * n)
        if c == 14:
            l = self.expr("LT", d - 1)
            return E("T", '«0:9».join("/")', '"/".join(«0»)', [l], 600)
        if c == 15:
            n, e = self.arrow("T", "I", d - 1)
            return E("T", '«0:9».map(' + n + ' => «1»).join(",")', '",".join([«1» for ' + n + ' in «0»])', [self.expr("LI", d - 1), e], 2000)
        if c < 19: return self.choice("T", d)
        if c == 19: return self.call("T", d)
        if c == 20:
            f, g = self.pick([("P", "t"), ("Q", "p.t")])
            return E("T", "«0:9»." + g, "«0»." + g, [self.expr(f, d - 1)], 64)
        if c == 21: return E("T", "«0:9».name", "«0»", [self.expr("K", d - 1)], 5)
        if c == 22: return E("T", "«0:9».name", "«0»[0]", [self.expr("N", d - 1)], 1)
        return E("T", "toJson(«0»)", "json(«0»)", [self.expr("LI", d - 1)], 400)

    def gY(self, d):
        c = self.r.randrange(8)
        if c < 3:
            t = self.expr("T", d - 1)
            return E("Y", "«0:9».asBytes()", "«0».encode()", [t], t.b)
        if c == 3:
            n = self.red(self.expr("I", d - 1), 63)
            v = self.red(self.expr("I", d - 1), 255)
            return E("Y", "bytes(abs(«0»), abs(«1»))", "(bytes([abs(«1»)]) * abs(«0»))", [n, v], 64)
        if c == 4:
            b = self.expr("Y", d - 1)
            n = self.red(self.expr("I", d - 1), 63)
            return E("Y", "«0:9».take(abs(«1»))", "«0»[:abs(«1»)]", [b, n], b.b)
        if c == 5:
            a, b = self.expr("Y", d - 1), self.expr("Y", d - 1)
            return E("Y", "«0:5» + «1:6»", "(«0» + «1»)", [a, b], a.b + b.b, 5)
        if c == 6: return E("Y", "digest(256, «0»)", "sha(«0»)", [self.expr("Y", d - 1)], 32)
        return self.choice("Y", d)

    # ---- lists
    def lists(self, t, d):
        r = self.r
        item = t[1]
        c = r.randrange(20)
        if c < 4:
            n = r.randrange(1, 6)
            k = [self.small(item, d - 1) for _ in range(n)]
            return E(t, "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", k, n)
        if c < 7:
            s = self.pick(["LI", "LF", "LT"])
            n, e = self.arrow(item, s[1], d - 1)
            l = self.expr(s, d - 1)
            return E(t, "«0:9».map(" + n + " => «1»)", "tuple([«1» for " + n + " in «0»])", [l, e], l.b)
        if c == 7:
            n, e = self.arrow("B", item, d - 1)
            l = self.expr(t, d - 1)
            return E(t, "«0:9».filter(" + n + " => «1»)", "tuple([" + n + " for " + n + " in «0» if «1»])", [l, e], l.b)
        if c == 8:
            l = self.expr(t, d - 1)
            return E(t, "«0:9».sorted()", "tuple(sorted(«0»))", [l], l.b)
        if c == 9:
            k = self.pick(["I", "F", "T", "B"])
            n, e = self.arrow(k, item, d - 1)
            l = self.expr(t, d - 1)
            return E(t, "«0:9».sortedBy(" + n + " => «1»)", "tuple(sorted(«0», key=lambda " + n + ": «1»))", [l, e], l.b)
        if c == 10:
            l = self.expr(t, d - 1)
            return E(t, "«0:9».reversed()", "«0»[::-1]", [l], l.b)
        if c == 11:
            a, b = self.expr(t, d - 1), self.expr(t, d - 1)
            return E(t, "«0:5» + «1:6»", "(«0» + «1»)", [a, b], a.b + b.b, 5)
        if c == 12:
            n = self.red(self.expr("I", d - 1), 9)
            return E(t, "filledList(abs(«0»), «1»)", "((«1»,) * abs(«0»))", [n, self.small(item, d - 1)], 9)
        if c == 13:
            l = self.expr(t, d - 1)
            return E(t, "«0:9».push(«1»)", "(«0» + («1»,))", [l, self.small(item, d - 1)], l.b + 1)
        if c == 14:
            l = self.expr(t, d - 1)
            return E(t, "[«1»] + «0:6»", "((«1»,) + «0»)", [l, self.small(item, d - 1)], l.b + 1, 5)
        if c == 15:
            if t == "LT": return E(t, "«0:9».split(\",\")", "tuple(«0».split(\",\"))", [self.expr("T", d - 1)], 30)
            if t == "LI": return E(t, "«0:9».values()", "tuple(v for _, v in «0»)", [self.expr("MT", d - 1)], 9)
            if not self.constants: return None
            return E(t, "dot32Rows(MAT, VEC).map(wrapF)", "tuple(wrapF(x) for x in rows(MAT,VEC,@L))", (), 4)
        if c == 16:
            if t == "LT": return E(t, "«0:9».keys()", "tuple(k for k, _ in «0»)", [self.expr("MT", d - 1)], 9)
            if t == "LI": return E(t, "«0:9».l", "«0».l", [self.expr("Q", d - 1)], 64)
            return E(t, "«0:9».values()", "tuple(v for _, v in «0»)", [self.expr("MI", d - 1)], 9)
        if c == 17: return self.call(t, d)
        return self.choice(t, d)

    def gLI(self, d): return self.lists("LI", d)
    def gLF(self, d): return self.lists("LF", d)
    def gLT(self, d): return self.lists("LT", d)

    # ---- the others
    def options(self, t, d):
        item = t[1]
        c = self.r.randrange(8)
        if c < 4: return E(t, "Some(«0»)", '("S", «0»)', [self.small(item, d - 1)])
        if c == 4:
            n, e = self.arrow("B", item, d - 1)
            return E(t, "«0:9».find(" + n + " => «1»)", "find(«0», lambda " + n + ": «1»)", [self.expr("L" + item, d - 1), e])
        if c == 5:
            if t == "OI": return E(t, "«0:9».get(«1»)", "mget(«0»,«1»)", [self.expr("MT", d - 1), self.key(d - 1)])
            if t == "OF": return E(t, "«0:9».get(«1»)", "mget(«0»,«1»)", [self.expr("MI", d - 1), self.red(self.expr("I", d - 1), 9)])
        if c == 6: return self.call(t, d)
        return self.choice(t, d)

    def gOI(self, d): return self.options("OI", d)
    def gOF(self, d): return self.options("OF", d)
    def gOT(self, d): return self.options("OT", d)

    def gRI(self, d):
        c = self.r.randrange(6)
        if c < 2: return E("RI", "Ok(«0»)", '("O", «0»)', [self.expr("I", d - 1)])
        if c == 2: return E("RI", "Err<Int>(«0»)", '("E", «0»)', [self.expr("T", d - 1)])
        if c == 3:
            f = self.pick(["tryAdd", "trySub", "tryMul", "tryDiv", "tryRem"])
            return E("RI", f + "(«0», «1»)", "t" + f[3:].lower() + "(«0»,«1»)", [self.expr("I", d - 1), self.expr("I", d - 1)])
        if c == 4: return self.call("RI", d)
        return self.choice("RI", d)

    def gP(self, d):
        c = self.r.randrange(6)
        if c < 3: return E("P", "Point { a: «0», x: «1», b: «2», t: «3» }", "Point(«0»,«1»,«2»,«3»)", [self.small("I", d - 1), self.small("F", d - 1), self.expr("B", d - 1), self.expr("T", d - 1)], 0, 1)
        if c == 3: return E("P", "«0:9».p", "«0».p", [self.expr("Q", d - 1)])
        if c == 4: return self.call("P", d)
        return self.choice("P", d)

    def gQ(self, d):
        if self.chance(0.6): return E("Q", "Cart { p: «0», l: «1», n: «2» }", "Cart(«0»,«1»,«2»)", [self.expr("P", d - 1), self.expr("LI", d - 1), self.small("I", d - 1)], 0, 1)
        return self.choice("Q", d)

    def gN(self, d):
        c = self.r.randrange(6 if d > 0 else 4)
        d = max(d, 1)
        if c == 0: return E("N", "Node.A(«0»)", '("A", «0»)', [self.small("I", d - 1)])
        if c == 1: return E("N", "Node.B(«0», «1»)", '("B", «0», «1»)', [self.small("F", d - 1), self.expr("T", d - 1)])
        if c == 2: return E("N", "Node.C", '("C",)')
        if c == 3: return E("N", "Node.D(«0», «1»)", '("D", «0», «1»)', [self.expr("LI", d - 1), self.small("I", d - 1)])
        if c == 4: return self.call("N", d)
        return self.choice("N", d)

    def gK(self, d): return self.choice("K", d) if self.chance(0.6) else None
    def gW(self, d): return self.choice("W", d) if self.chance(0.6) else None

    def gMT(self, d):
        c = self.r.randrange(4)
        if c < 2: return E("MT", "«0:9».put(«1», «2»)", "mput(«0»,«1»,«2»)", [self.expr("MT", d - 1), self.key(0), self.small("I", d - 1)])
        if c == 2: return E("MT", "«0:9».remove(«1»)", "mdel(«0»,«1»)", [self.expr("MT", d - 1), self.key(0)])
        return self.choice("MT", d)

    def gMI(self, d):
        c = self.r.randrange(4)
        if c < 2: return E("MI", "«0:9».put(«1», «2»)", "mput(«0»,«1»,«2»)", [self.expr("MI", d - 1), self.red(self.expr("I", d - 1), 9), self.small("F", d - 1)])
        if c == 2: return E("MI", "«0:9».remove(«1»)", "mdel(«0»,«1»)", [self.expr("MI", d - 1), self.red(self.expr("I", d - 1), 9)])
        return self.choice("MI", d)

    # ---- statements
    LIMIT = {"I": 1000003, "F": 1024.0}

    def declare(self, d=None, t=None, w=None):
        r = self.r
        t = t or r.choices(self.types[:19], [12, 12, 4, 4, 1, 3, 3, 1, 1, 1, 1, 1, 2, 1, 2, 1, 1, 1, 1])[0]
        w = self.chance(0.7) if w is None else w
        d = r.randrange(0, 4) if d is None else d
        n = self.name({"I": "i", "F": "f", "B": "b"}.get(t, "v"))
        wild = t == "I" and not w and self.chance(0.2)
        e = self.expr(t, d) if wild else self.small(t, d, self.pick([1000003, 2 ** 40]) if t == "I" and not w else None)
        s = S([("var " if w else "let ") + n + " = «0»"], [n + " = «0»"], [e])
        if t in ("T", "Y", "LI", "LF", "LT") and e.b > 24:
            if w: s2 = self.shorten(n, t)
            else: s2 = None
        else: s2 = None
        v = Var(n, t, w, e.b if not w and t in ("I", "F") else {"I": 1000003, "F": 1024.0}.get(t, 64))
        if t in ("I", "F") and not w and self.chance(0.3): v.b = e.b
        self.scopes[-1].append(v)
        return [s] + ([s2] if s2 else [])

    def shorten(self, n, t):
        return S(["if " + n + ".len > 24 { " + n + " = " + n + ".slice(0, 11) }"], ["if len(" + n + ") > 24: " + n + " = " + n + "[:11]"])

    def assign(self):
        vs = self.writable()
        if not vs: return []
        v = self.pick(vs)
        n = v.name
        d = self.r.randrange(1, 5)
        if v.t == "I":
            c = self.r.randrange(6)
            if c < 3: return [S([n + " = «0»"], [n + " = «0»"], [self.small("I", d)])]
            e = self.small("I", d)
            if c == 3: return [S([n + " += «0»"], [n + " = add(" + n + ",«0»,@L)"], [e]), S([n + " %= 1000003"], [n + " = rem(" + n + ",1000003,@L)"])]
            if c == 4: return [S([n + " -= «0»"], [n + " = sub(" + n + ",«0»,@L)"], [e]), S([n + " %= 1000003"], [n + " = rem(" + n + ",1000003,@L)"])]
            return [S([n + " *= «0»"], [n + " = mul(" + n + ",«0»,@L)"], [e]), S([n + " %= 1000003"], [n + " = rem(" + n + ",1000003,@L)"])]
        if v.t == "F":
            if self.chance(0.6): return [S([n + " = «0»"], [n + " = «0»"], [self.small("F", d)])]
            op = self.pick(["+", "-", "*"])
            return [S([n + " " + op + "= «0»"], [n + " = " + n + " " + op + " «0»"], [self.small("F", d)]), S([n + " = wrapF(" + n + ")"], [n + " = wrapF(" + n + ")"])]
        if v.t in ("LI", "LF", "LT"):
            c = self.r.randrange(6)
            e = self.small(v.t[1], d)
            if c < 2: return [S([n + ".push(«0»)"], [n + " = " + n + " + («0»,)"], [e]), self.shorten(n, v.t)]
            i = self.red(self.expr("I", 1), 1000003)
            if c == 2: return [S(["if " + n + ".len > 0 { " + n + "[abs(«1») % " + n + ".len] = «0» }"], ["if len(" + n + ") > 0: " + n + " = seti(" + n + ", lambda: abs(«1») % len(" + n + "), lambda: «0», @L)"], [e, i])]
            if c == 3 and v.t != "LT":
                f = "add" if v.t == "LI" else "fadd"
                g = "«0» % 1000" if v.t == "LI" else "«0» / 1024.0"
                h = "rem(«0»,1000,@L)" if v.t == "LI" else "(«0» / 1024.0)"
                o = "/= 3" if v.t == "LI" else "/= 3.0"
                j = "div(x,3,@L)" if v.t == "LI" else "(x / 3.0)"
                e.q = min(e.q, 6)
                e2 = E(v.t[1], "«0:6» % 1000" if v.t == "LI" else "«0:6» / 1024.0", h, [e], 1000, 6)
                return [S(["if " + n + ".len > 0 { " + n + "[0] += «0» " + n + "[0] " + o + " }"], ["if len(" + n + ") > 0:", " x = " + f + "(" + n + "[0],«0»,@L)", " " + n + " = (" + j + ",) + " + n + "[1:]"], [e2])]
            if c == 4: return [S(["if " + n + ".len > 1 { " + n + ".remove(0) " + n + ".insert(1, «0») }"], ["if len(" + n + ") > 1:", " " + n + " = " + n + "[1:]", " " + n + " = insert(" + n + ",1,«0»,@L)"], [e])]
            return [S([n + " = «0»"], [n + " = «0»"], [self.expr(v.t, d)]), self.shorten(n, v.t)]
        if v.t == "P":
            c = self.r.randrange(5)
            if c == 0: return [S([n + ".a = «0»"], [n + " = " + n + "._replace(a=«0»)"], [self.small("I", d)])]
            if c == 1: return [S([n + ".x = «0»"], [n + " = " + n + "._replace(x=«0»)"], [self.small("F", d)])]
            if c == 2: return [S([n + ".t = «0»"], [n + " = " + n + "._replace(t=«0»)"], [self.expr("T", d)]), S(["if " + n + ".t.len > 24 { " + n + ".t = " + n + ".t.slice(0, 11) }"], ["if len(" + n + ".t) > 24: " + n + " = " + n + "._replace(t=" + n + ".t[:11])"])]
        if v.t == "Q":
            c = self.r.randrange(4)
            if c == 0: return [S([n + ".l.push(«0»)"], [n + " = " + n + "._replace(l=" + n + ".l + («0»,))"], [self.small("I", d)]), S(["if " + n + ".l.len > 24 { " + n + ".l = " + n + ".l.slice(0, 11) }"], ["if len(" + n + ".l) > 24: " + n + " = " + n + "._replace(l=" + n + ".l[:11])"])]
            if c == 1: return [S([n + ".p.a = «0»"], [n + " = " + n + "._replace(p=" + n + ".p._replace(a=«0»))"], [self.small("I", d)])]
        if v.t == "MT":
            c = self.r.randrange(4)
            k = self.pick(KEYS)
            if c == 0: return [S([n + '["' + k + '"] = «0»'], [n + ' = mput(' + n + ',"' + k + '",«0»)'], [self.small("I", d)])]
            if c == 1: return [S([n + '.getOr("' + k + '", «1») += «0» ' + n + '["' + k + '"] %= 1000003'], ["x = getor(mget(" + n + ',"' + k + '"), lambda: «1»)', n + ' = mput(' + n + ',"' + k + '",rem(add(x,«0»,@L),1000003,@L))'], [self.small("I", 0), self.small("I", 0)])]
            if c == 2: return [S([n + '.remove("' + k + '")'], [n + ' = mdel(' + n + ',"' + k + '")'])]
            return [S([n + " = «0»"], [n + " = «0»"], [self.expr(v.t, d)])]
        e = self.expr(v.t, d)
        s = [S([n + " = «0»"], [n + " = «0»"], [e])]
        if v.t in ("T", "Y"): s.append(self.shorten(n, v.t))
        return s

    # The end of a block mixes its variables into the sum, so all of them count.
    def closing(self, h):
        out = []
        for v in self.scopes[-1]:
            f = {"I": "mixI", "F": "mixF", "B": "mixB", "T": "mixT", "Y": "mixY", "LI": "mixLI", "LF": "mixLF", "LT": "mixLT", "OI": "mixOI", "OF": "mixOF", "OT": "mixOT", "RI": "mixRI", "P": "mixP", "Q": "mixQ", "N": "mixN", "K": "mixK", "MT": "mixMT", "MI": "mixMI", "W": "mixW"}[v.t]
            if v.name == h: continue
            out.append(S([h + " = " + f + "(" + h + ", " + v.name + ")"], [h + " = " + f + "(" + h + "," + v.name + ")"]))
        return out

    def block(self, h, depth, n, extra=(), ret=None):
        self.scopes.append(list(extra))
        out = []
        for _ in range(n): out += self.stmt(h, depth, ret)
        out += self.closing(h)
        self.scopes.pop()
        return out

    def exits(self, h, ret):
        # break, continue or return behind a condition.
        c = self.r.randrange(3)
        k = [self.expr("B", 2)]
        if self.loops_open and c == 0: return [S(["if «0» { break }"], ["if «0»: break"], k)]
        if self.loops_open and c == 1: return [S(["if «0» { continue }"], ["if «0»: continue"], k)]
        if ret and self.chance(0.4): return [S(["if «0» { return «1» }"], ["if «0»: return «1»"], k + [self.small(ret, 2, 1000003)])]
        return []

    def stmt(self, h, depth, ret):
        r = self.r
        c = r.randrange(100)
        if c < 30: return self.declare()
        if c < 62: return self.assign()
        if c < 66: return [S(["print(«0»)"], ["say(«0»)"], [self.expr("I", 3)])]
        if c < 68: return [S(["print(floatBits(«0»))"], ["say(bits(«0»))"], [self.expr("F", 3)])]
        if c < 72: return self.exits(h, ret)
        if c < 75: return self.whole(h, ret)
        if depth <= 0: return self.assign()
        if c < 84:
            k = [self.expr("B", 3)]
            a = self.block(h, depth - 1, r.randrange(1, 4), ret=ret)
            if self.chance(0.5): return [S(["if «0» {", 0, "}"], ["if «0»:", 0], k, [a])]
            b = self.block(h, depth - 1, r.randrange(1, 4), ret=ret)
            if self.chance(0.6): return [S(["if «0» {", 0, "} else {", 1, "}"], ["if «0»:", 0, "else:", 1], k, [a, b])]
            k.append(self.expr("B", 2))
            x = self.block(h, depth - 1, r.randrange(1, 3), ret=ret)
            return [S(["if «0» {", 0, "} else if «1» {", 1, "} else {", 2, "}"], ["if «0»:", 0, "elif «1»:", 1, "else:", 2], k, [a, b, x])]
        if c < 95: return self.loop(h, depth, ret)
        return self.matching(h, depth, ret)

    # let x = match ... with a part that leaves.
    def whole(self, h, ret):
        n, m = self.name("w"), self.name("s")
        leave = ["continue", "break"] if self.loops_open else []
        if ret: leave.append("return")
        if not leave: return []
        e = self.pick(leave)
        t = self.pick(["I", "F", "T", "LI", "P"])
        o = self.pick(["OI", "OF", "OT"])
        v = Var(m, o[1], False, {"I": 1000003, "F": 1024.0, "T": 64}[o[1]])
        self.scopes.append([v])
        a = self.use(self.small(t, 2), v, t)
        self.scopes.pop()
        k = [self.expr(o, 2), a]
        pe = e
        if e == "return":
            k.append(self.small(ret, 1, 1000003))
            e = pe = "return «2»"
        w = self.chance(0.5)
        order = r"let %s = match «0» { Some(%s) { «1» } None { %s } }" % (n, m, e)
        if self.chance(0.4): order = r"let %s = match «0» { None { %s } Some(%s) { «1» } }" % (n, e, m)
        if w: order = "var" + order[3:]
        s = S([order], ["y = «0»", "if y is not None:", " " + m + " = y[1]", " " + n + " = «1»", "else:", " " + pe], k)
        self.scopes[-1].append(Var(n, t, w, a.b if t in ("I", "F") and not w else {"I": 1000003, "F": 1024.0}.get(t, 64)))
        if t == "I" and w and a.b > 1000003: self.scopes[-1][-1].b = 1000004
        if t == "F" and w and a.b > 1024.0: self.scopes[-1][-1].b = a.b
        return [s]

    def loop(self, h, depth, ret):
        r = self.r
        n = r.randrange(1, 5)
        keep, self.mult = self.mult, self.mult * 4
        self.loops_open += 1
        c = r.randrange(10)
        if c < 4:
            i = self.name("k")
            hi = r.randrange(1, 6)
            lo = r.randrange(-1, 2)
            if self.chance(0.3): k = [self.lit(lo), E("I", "«0:6» % 5", "rem(«0»,5,@L)", [self.expr("I", 1)], 4, 6)]
            else: k = [self.lit(lo), self.lit(hi)]
            b = self.block(h, depth - 1, n, [Var(i, "I", False, 100)], ret)
            out = [S(["for " + i + " in «0».. «1» {".replace(".. ", ".."), 0, "}"], ["for " + i + " in range(«0», «1»):", " tick()", 0], k, [b])]
        elif c < 8:
            i = self.name("k")
            cond = self.r.choice([0, 1, 2])
            k = [self.plain()]
            b = self.block(h, depth - 1, n, [Var(i, "I", False, 100)], ret)
            step = S([i + " += 1"], [i + " = " + i + " + 1"])
            hi = str(r.randrange(1, 6))
            test, p = [(i + " < " + hi, i + " < " + hi), (i + " < " + hi + " && «0:3»", i + " < " + hi + " and «0»"), ("«0:3» && " + i + " < " + hi, "«0» and " + i + " < " + hi)][cond]
            out = [S(["var " + i + " = 0"], [i + " = 0"]), S(["while " + test + " {", 0, "}"], ["while " + p + ":", " tick()", 0], k, [[step] + b])]
        else:
            i = self.name("k")
            t = self.pick(["LI", "LF", "LT", "Y"])
            it = {"LI": "I", "LF": "F", "LT": "T", "Y": "I"}[t]
            l = self.expr(t, 1)
            b = self.block(h, depth - 1, n, [Var(i, it, False, {"I": 1000003, "F": 1024.0, "T": 64}[it])], ret)
            out = [S(["for " + i + " in «0:9» {", 0, "}"], ["for " + i + " in «0»[:12]:", " tick()", 0], [E(t, "head" + t + "(«0»)", "(«0»)", [l])], [b])]
        self.mult = keep
        self.loops_open -= 1
        return out

    # A condition without calls, which the compiler puts at the end of the loop.
    def plain(self):
        def num(t):
            a = self.var(t) or self.atom(t)
            b = self.var(t) or self.atom(t)
            if a.b > 2 ** 40 or b.b > 2 ** 40: return a
            op = self.pick(["+", "-", "*"])
            if op == "*" and a.b * b.b > 2 ** 60: op = "+"
            if t == "I": return E("I", "«0:7» " + op + " «1:7»", {"+": "add", "-": "sub", "*": "mul"}[op] + "(«0»,«1»,@L)", [a, b], a.b * b.b + a.b + b.b, 6 if op == "*" else 5)
            return E("F", "«0:7» " + op + " «1:7»", "(«0» " + op + " «1»)", [a, b], a.b * b.b + a.b + b.b, 6 if op == "*" else 5)

        def cond():
            c = self.r.randrange(8)
            op = self.pick(["==", "!=", "<", "<=", ">", ">="])
            q = 3 if op in ("==", "!=") else 4
            if c < 3: return E("B", "«0:5» " + op + " «1:5»", "(«0» " + op + " «1»)", [num("I"), num("I")], 0, q)
            if c < 5: return E("B", "«0:5» " + op + " «1:5»", "(«0» " + op + " «1»)", [num("F"), num("F")], 0, q)
            if c == 5:
                a = num("I")
                return E("B", "«0:6» % 4 == 0", "(rem(«0»,4,@L) == 0)", [a], 0, 3)
            if c == 6: return self.var("B") or self.boolean()
            v = self.var(self.pick(["LI", "T", "LF"]))
            if v: return E("B", "«0».len " + op + " 3", "(len(«0») " + op + " 3)", [v], 0, q)
            return self.boolean()
        a = cond()
        for _ in range(self.r.randrange(0, 4)):
            b = cond()
            if self.chance(0.2): b = E("B", "!«0:9»", "(not «0»)", [b], 0, 8)
            if self.chance(0.5): a = E("B", "«0:2» && «1:3»", "(«0» and «1»)", [a, b], 0, 2)
            else: a = E("B", "«0:1» || «1:2»", "(«0» or «1»)", [a, b], 0, 1)
        return a

    def matching(self, h, depth, ret):
        r = self.r
        n1, n2, n3, n4, n5 = [self.name("s") for _ in range(5)]
        if self.chance(0.4):
            o = self.pick(["OI", "OF", "OT"])
            a = self.block(h, depth - 1, r.randrange(1, 3), [Var(n1, o[1], False, {"I": 1000003, "F": 1024.0, "T": 64}[o[1]])], ret)
            b = self.block(h, depth - 1, r.randrange(1, 3), ret=ret)
            return [S(["match «0» { Some(" + n1 + ") {", 0, "} None {", 1, "} }"], ["z = «0»", "if z is not None:", " " + n1 + " = z[1]", 0, "else:", 1], [self.expr(o, 2)], [a, b])]
        a = self.block(h, depth - 1, r.randrange(1, 3), [Var(n1, "I", False, 1000003)], ret)
        b = self.block(h, depth - 1, r.randrange(1, 3), [Var(n2, "F", False, 1024.0), Var(n3, "T", False, 64)], ret)
        c = self.block(h, depth - 1, r.randrange(1, 3), ret=ret)
        d = self.block(h, depth - 1, r.randrange(1, 3), [Var(n4, "LI", False, 64), Var(n5, "I", False, 1000003)], ret)
        return [S(["match «0» { A(" + n1 + ") {", 0, "} B(" + n2 + ", " + n3 + ") {", 1, "} C {", 2, "} D(" + n4 + ", " + n5 + ") {", 3, "} }"],
                  ["z = «0»", 'if z[0] == "A":', " _, " + n1 + " = z", 0, 'elif z[0] == "B":', " _, " + n2 + ", " + n3 + " = z", 1, 'elif z[0] == "C":', 2, "else:", " _, " + n4 + ", " + n5 + " = z", 3], [self.expr("N", 2)], [a, b, c, d])]

    # ---- functions
    NAMES = {"I": "Int", "F": "Float", "B": "Bool", "T": "Text", "Y": "Bytes", "LI": "List<Int>", "LF": "List<Float>", "LT": "List<Text>", "OI": "Option<Int>", "OF": "Option<Float>", "OT": "Option<Text>", "RI": "Result<Int>", "P": "Point", "Q": "Cart", "N": "Node", "K": "Kind", "MT": "Map<Text, Int>", "MI": "Map<Int, Float>", "W": "One"}

    def signature(self, f, n):
        r = self.r
        f.ptypes = r.choices(self.types[:19], [14, 14, 4, 3, 1, 2, 2, 1, 1, 1, 1, 1, 2, 1, 2, 1, 1, 1, 1], k=n)
        f.pbounds = [{"I": self.pick([1000003, 1000003, 1000003, 2 ** 40, WILD]), "F": 1024.0}.get(t, 64) for t in f.ptypes]
        f.params = [self.name({"I": "a", "F": "g", "B": "c"}.get(t, "u")) for t in f.ptypes]
        self.scopes = [[Var(n, t, False, b) for n, t, b in zip(f.params, f.ptypes, f.pbounds)]]
        f.head = "fn " + f.name + "(" + ", ".join(p + ": " + self.NAMES[t] for p, t in zip(f.params, f.ptypes)) + ") -> " + self.NAMES[f.ret] + " {"
        self.mult = 1
        self.loops_open = 0
        self.cost = 1

    def tiny(self):
        # A function that may stand in the place of its calls.
        f = F()
        f.name = self.name("f")
        f.small = True
        f.ret = self.pick(["I", "I", "F", "F", "B"])
        self.signature(f, self.r.randrange(1, 6))
        for s in self.scopes[0]:
            if s.t == "I" and s.b > 2 ** 40 and self.chance(0.7): s.b = 1000003
        f.pbounds = [v.b for v in self.scopes[0]]
        c = self.r.randrange(4)
        f.body = []
        limit = {"I": 2 ** 40, "F": 1e6}.get(f.ret, None)

        def result(d):
            e = self.expr(f.ret, d)
            if f.ret == "I": return self.red(e, limit)
            if f.ret == "F": return self.bound(e, limit)
            return e
        lets = []
        if c == 0:
            for _ in range(self.r.randrange(1, 3)):
                t = self.pick(["I", "F"])
                f.body += self.declare(1, t, False)
                lets.append(self.scopes[-1][-1])
        if c < 3 and self.chance(0.6): f.body.append(S(["if «0» { return «1» }"], ["if «0»: return «1»"], [self.expr("B", 1), result(1)]))
        e = result(2)
        for v in lets: e = self.use(e, v, f.ret)
        f.body.append(S(["return «0»"], ["return «0»"], [e]))
        # Parameters without a use are allowed.
        f.bound = limit or 0
        f.cost = 1 + self.cost
        self.functions.append(f)

    # A function that calls itself, at most three deep.
    def again(self):
        f = F()
        f.name = self.name("f")
        f.small = True
        f.ret = self.pick(["I", "I", "F", "B", "T"])
        self.signature(f, self.r.randrange(1, 7))
        n = self.name("a")
        f.ptypes = ["I"] + f.ptypes
        f.pbounds = [3] + f.pbounds
        f.params = [n] + f.params
        self.scopes[0].insert(0, Var(n, "I", False, 4))
        f.head = f.head.replace("(", "(" + n + ": Int" + (", " if len(f.params) > 1 else ""), 1)
        f.bound = {"I": 2 ** 40, "F": 1e6}.get(f.ret, 0)

        def result(d):
            e = self.expr(f.ret, d)
            if f.ret == "I": return self.red(e, f.bound)
            if f.ret == "F": return self.bound(e, f.bound)
            return e
        f.body = [S(["if " + n + " <= 0 { return «0» }"], ["if " + n + " <= 0: return «0»"], [result(1)])]
        self.rec = [f, n, 2]
        if self.chance(0.5): f.body.append(S(["if «0» { return «1» }"], ["if «0»: return «1»"], [self.expr("B", 1), result(2)]))
        e = result(3)
        if f.ret in ("I", "F") and self.rec[2] == 2:
            c = self.call(f.ret, 1)
            while c is None or not c.d.startswith(f.name): c = self.call(f.ret, 1)
            x = self.expr(f.ret, 2)
            if f.ret == "I": e = self.red(E("I", "«0:5» + «1:6»", "add(«0»,«1»,@L)", [self.red(x, 2 ** 50), c], 2 ** 51, 5), f.bound)
            else: e = self.bound(E("F", "«0:6» * «1:7»", "(«0» * «1»)", [self.bound(x, 1e6), c], 1e12, 6), f.bound)
        self.rec = None
        f.body.append(S(["return «0»"], ["return «0»"], [e]))
        f.cost = 8 * (1 + self.cost)
        self.functions.append(f)

    def large(self, last=False):
        f = F()
        f.name = self.name("g")
        f.small = False
        f.ret = "I" if last else self.r.choices(["I", "F", "B", "T", "LI", "LF", "LT", "P", "N", "OI", "OF", "OT", "RI"], [8, 6, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1])[0]
        self.signature(f, 0 if last else self.pick([0, 1, 2, 3, 4, 5, 6, 8, 12, 16]))
        h = self.name("h")
        self.scopes.append([Var(h, "I", False, P31)])
        f.body = [S(["var " + h + " = 1"], [h + " = 1"])]
        # Hot variables of both kinds, more than there are registers.
        for _ in range(self.r.randrange(1, 9)): f.body += self.declare(1, "I", True)
        for _ in range(self.r.randrange(1, 9)): f.body += self.declare(1, "F", True)
        for _ in range(self.r.randrange(0, 4)): f.body += self.declare(1)
        for _ in range(self.r.randrange(2, 8)): f.body += self.stmt(h, self.r.randrange(1, 4), f.ret)
        f.body += self.closing(h)
        if last:
            f.body.append(S(["return " + h], ["return " + h]))
        else:
            f.body.append(S(["print(" + h + ")"], ["say(" + h + ")"]))
            f.body.append(S(["return «0»"], ["return «0»"], [self.small(f.ret, 2, 1000003)]))
        f.bound = {"I": 1000003, "F": 1024.0}.get(f.ret, 64)
        f.cost = 40 + self.cost
        self.functions.append(f)
        return f

    def program(self):
        r = self.r
        for _ in range(r.randrange(2, 6)): self.tiny()
        for _ in range(r.randrange(0, 3)): self.large()
        for _ in range(r.randrange(0, 3)): self.tiny()
        for _ in range(r.randrange(0, 3)): self.again()
        last = [self.large(True) for _ in range(r.randrange(1, 3))]
        return self.frame([f.name + "()" for f in last])

    # The program with the common types and functions around the random ones, and a main that makes these calls.
    def frame(self, calls):
        main = F()
        main.name, main.params, main.head, main.ret = "main", [], "fn main() {", None
        main.ptypes, main.pbounds, main.small, main.cost, main.bound = [], [], False, 0, 0
        main.body = [S(["print(" + call + ")"], ["say(" + call + ")"]) for call in calls]
        vec = f32([1.5, -2.25, 0.5, 3.0, 0.0, 8.125, -1.0, 0.75])
        mat = f32([(i * 37 % 11 - 5) / 4.0 for i in range(32)])
        head_d = PRELUDE.replace("%VEC%", " ".join("b[%d] = %d" % (i, b) for i, b in enumerate(vec))).replace("%MAT%", " ".join("b[%d] = %d" % (i, b) for i, b in enumerate(mat))).split("\n")
        head_p = PYPRELUDE.replace("%VEC%", repr(vec)).replace("%MAT%", repr(mat)).split("\n")
        return {"head_d": head_d, "head_p": head_p, "functions": self.functions + [main]}


PRELUDE = """use math
enum Kind { Red Green Blue }
enum Node { A(n: Int) B(x: Float, t: Text) C D(l: List<Int>, n: Int) }
enum One { Of(n: Int) }
record Point { a: Int, x: Float, b: Bool, t: Text }
record Cart { p: Point, l: List<Int>, n: Int }
const C1 = 77
const C2 = 1000 * 1000 + 3
const C3 = 4611686018427387904
const FC = 2.5
const TC = "tea"
const MAT: Bytes = matrix()
const VEC: Bytes = vector()
const MTC: Map<Text, Int> = words()
const MIC: Map<Int, Float> = numbers()
fn vector() -> Bytes { var b = bytes(32) %VEC% return b }
fn matrix() -> Bytes { var b = bytes(128) %MAT% return b }
fn words() -> Map<Text, Int> { var m = emptyMap<Text, Int>() m["tea"] = 5 m["a"] = -9 m["long key of this map"] = 1000 return m }
fn numbers() -> Map<Int, Float> { var m = emptyMap<Int, Float>() m[3] = 0.5 m[0] = -9.25 m[-2] = 1000.0 return m }
fn mixI(h: Int, v: Int) -> Int { return (h * 31 + v % 1000003) % 1000000007 }
fn mixB(h: Int, v: Bool) -> Int { return (h * 3 + if v { 1 } else { 2 }) % 1000000007 }
fn mixF(h: Int, x: Float) -> Int { if x != x { return (h * 7 + 1) % 1000000007 } return mixI(h, floatBits(x)) }
fn mixT(h: Int, t: Text) -> Int { return mixY(h, t.asBytes()) }
fn mixY(h: Int, t: Bytes) -> Int { var s = h for c in t { s = (s * 257 + c) % 1000000007 } return (s * 257 + 256) % 1000000007 }
fn mixLI(h: Int, l: List<Int>) -> Int { var s = h for x in l { s = mixI(s, x) } return mixI(s, 5) }
fn mixLF(h: Int, l: List<Float>) -> Int { var s = h for x in l { s = mixF(s, x) } return mixI(s, 6) }
fn mixLT(h: Int, l: List<Text>) -> Int { var s = h for x in l { s = mixT(s, x) } return mixI(s, 7) }
fn mixOI(h: Int, o: Option<Int>) -> Int { return match o { Some(x) { mixI(h, x) } None { mixI(h, 8) } } }
fn mixOF(h: Int, o: Option<Float>) -> Int { return match o { Some(x) { mixF(h, x) } None { mixI(h, 8) } } }
fn mixOT(h: Int, o: Option<Text>) -> Int { return match o { Some(x) { mixT(h, x) } None { mixI(h, 8) } } }
fn mixRI(h: Int, o: Result<Int>) -> Int { return match o { Ok(x) { mixI(h, x) } Err(_) { mixI(h, 9) } } }
fn mixP(h: Int, p: Point) -> Int { return mixT(mixB(mixF(mixI(h, p.a), p.x), p.b), p.t) }
fn mixQ(h: Int, q: Cart) -> Int { return mixI(mixLI(mixP(h, q.p), q.l), q.n) }
fn mixN(h: Int, e: Node) -> Int { match e { A(n) { return mixI(h, n) } B(x, t) { return mixT(mixF(h, x), t) } C { return mixI(h, 10) } D(l, n) { return mixI(mixLI(h, l), n) } } }
fn mixK(h: Int, k: Kind) -> Int { return mixT(h, k.name) }
fn mixW(h: Int, k: One) -> Int { match k { Of(n) { return mixI(h, n) } } }
fn mixMT(h: Int, m: Map<Text, Int>) -> Int { return mixLI(mixLT(h, m.keys()), m.values()) }
fn mixMI(h: Int, m: Map<Int, Float>) -> Int { return mixLF(mixLI(h, m.keys()), m.values()) }
fn pick2<T>(c: Bool, a: T, b: T) -> T { if c { return a } return b }
fn wrapF(x: Float) -> Float { return x - floor(x / 1024.0) * 1024.0 }
fn note(x: Int) -> Int { print(x) return x }
fn noteF(x: Float) -> Float { print(floatBits(x)) return x }
fn headLI(l: List<Int>) -> List<Int> { return l.slice(0, min(l.len, 12)) }
fn headLF(l: List<Float>) -> List<Float> { return l.slice(0, min(l.len, 12)) }
fn headLT(l: List<Text>) -> List<Text> { return l.slice(0, min(l.len, 12)) }
fn headY(l: Bytes) -> Bytes { return l.slice(0, min(l.len, 12)) }"""

PYPRELUDE = """from collections import namedtuple
Point = namedtuple("Point", "a x b t")
Cart = namedtuple("Cart", "p l n")
C1, C2, C3, FC, TC = 77, 1000003, 4611686018427387904, 2.5, "tea"
MAT, VEC = %MAT%, %VEC%
MTC = (("tea", 5), ("a", -9), ("long key of this map", 1000))
MIC = ((3, 0.5), (0, -9.25), (-2, 1000.0))
class Break(Exception): pass
class Continue(Exception): pass
class Return(Exception): pass
def leave(way, *value): raise way(*value)
def function(f):
 def run(*values):
  try: return f(*values)
  except Return as way: return way.args[0]
 return run
def say(x): OUT.append(str(x) if not isinstance(x, bool) else str(x).lower())
def note(x):
 say(x)
 return x
def noteF(x):
 say(bits(x))
 return x
def tint(t, other):
 return other() if t.endswith("x") else int(t)
def json(l): return "[" + ",".join(str(x) for x in l) + "]"
def pickt(v, x, y, a, b, c): return a() if v == x else b() if v == y else c()
def matchn(v, a, b, c, d): return {"A": a, "B": b, "C": c, "D": d}[v[0]](*v[1:])
def matchw(v, a): return a(*v)
def fadd(a, b, L): return a + b
def pick2(c, a, b): return a if c else b
def seti(l, i, v, L):
 i = i()
 return setat(l, i, v(), L)
def mixI(h, v): return rem(h * 31 + rem(v, 1000003, 0), 1000000007, 0)
def mixB(h, v): return rem(h * 3 + (1 if v else 2), 1000000007, 0)
def mixF(h, x): return rem(h * 7 + 1, 1000000007, 0) if x != x else mixI(h, bits(x))
def mixT(h, t): return mixY(h, t.encode())
def mixY(h, t):
 for c in t: h = rem(h * 257 + c, 1000000007, 0)
 return rem(h * 257 + 256, 1000000007, 0)
def mixLI(h, l):
 for x in l: h = mixI(h, x)
 return mixI(h, 5)
def mixLF(h, l):
 for x in l: h = mixF(h, x)
 return mixI(h, 6)
def mixLT(h, l):
 for x in l: h = mixT(h, x)
 return mixI(h, 7)
def mixOI(h, o): return mixI(h, 8 if o is None else o[1])
def mixOF(h, o): return mixI(h, 8) if o is None else mixF(h, o[1])
def mixOT(h, o): return mixI(h, 8) if o is None else mixT(h, o[1])
def mixRI(h, o): return mixI(h, o[1] if o[0] == "O" else 9)
def mixP(h, p): return mixT(mixB(mixF(mixI(h, p.a), p.x), p.b), p.t)
def mixQ(h, q): return mixI(mixLI(mixP(h, q.p), q.l), q.n)
def mixN(h, e):
 if e[0] == "A": return mixI(h, e[1])
 if e[0] == "B": return mixT(mixF(h, e[1]), e[2])
 if e[0] == "C": return mixI(h, 10)
 return mixI(mixLI(h, e[1]), e[2])
def mixK(h, k): return mixT(h, k)
def mixW(h, k): return mixI(h, k[0])
def mixMT(h, m): return mixLI(mixLT(h, [k for k, _ in m]), [v for _, v in m])
def mixMI(h, m): return mixLF(mixLI(h, [k for k, _ in m]), [v for _, v in m])
def wrapF(x): return x - ffloor(x / 1024.0) * 1024.0"""
