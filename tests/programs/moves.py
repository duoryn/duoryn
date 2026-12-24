"""Random programs with few variables of one type, which are read, replaced and left in loops and parts of values.

They aim at the question which read of a variable is the last one, see src/moves.duo.
"""
import random

from programs.mixed import E, F, Mixed, S
from programs.owned import EXTRA, PYEXTRA, bare

KINDS = {
    "T": ("Text", '("t" + intText(«0»))', '("t" + str(«0»))', "return v + intText(n % 10)", "return v + str(n % 10)"),
    "LI": ("List<Int>", "[«0», 2]", "(«0», 2)", "var r = v r.push(n) return r", "return v + (n,)"),
    "LT": ("List<Text>", '["a" + intText(«0»), "b"]', '("a" + str(«0»), "b")', "var r = v r.push(intText(n)) return r", "return v + (str(n),)"),
    "P": ("Point", '(Point { a: «0», x: 0.5, b: true, t: "p" + intText(«0») })', 'Point(«0»,0.5,True,"p" + str(«0»))', "var r = v r.a = n r.t = r.t + \"x\" return r", "return v._replace(a=n, t=v.t + \"x\")"),
    "Q": ("Cart", '(Cart { p: Point { a: 1, x: 0.5, b: true, t: "q" + intText(«0») }, l: [«0»], n: «0» })', 'Cart(Point(1,0.5,True,"q" + str(«0»)),(«0»,),«0»)', "var r = v r.l.push(n) r.p.a += 1 return r", "return v._replace(l=v.l + (n,), p=v.p._replace(a=v.p.a + 1))"),
    "N": ("Node", '(if «0» % 2 == 0 { Node.D([«0»], 5) } else { Node.B(1.5, "n" + intText(«0»)) })', '(("D",(«0»,),5) if «0» % 2 == 0 else ("B",1.5,"n" + str(«0»)))', "match v { D(l, k) { return Node.D(l.push(n), k + 1) } B(x, t) { return Node.B(x, t + \"y\") } else { return Node.A(n) } }", "return (\"D\", v[1] + (n,), v[2] + 1) if v[0] == \"D\" else (\"B\", v[1], v[2] + \"y\") if v[0] == \"B\" else (\"A\", n)"),
    "LL": ("List<List<Int>>", "[[«0»], [2, «0»]]", "((«0»,), (2, «0»))", "var r = v r[0].push(n) return r", "return (v[0] + (n,),) + v[1:]"),
    "ML": ("Map<Text, List<Int>>", 'emptyMap<Text, List<Int>>().put("k" + intText(«0»), [«0»])', '(("k" + str(«0»), («0»,)),)', "var r = v r[\"z\"] = [n] return r", "return mput(v, \"z\", (n,))"),
}


# The body of a loop stands between these lines, for break and continue can also stand inside of its expressions.
TRY, CAUGHT = [" try:"], [" except Break: break", " except Continue: continue"]


class Moves:
    def __init__(self, seed, constants=True):
        self.r = random.Random(seed)
        self.names = 0
        self.functions = []
        # The ways out of an expression at this place: none behind => and only return in the first line of a loop.
        self.ways = []

    def name(self, c):
        # Names with an underscore may stay unused.
        self.names += 1
        return ("_" if c in "vws" else "") + c + str(self.names)

    def chance(self, p): return self.r.random() < p
    def pick(self, l): return self.r.choice(l)

    def program(self):
        r = self.r
        self.t = self.pick(list(KINDS))
        self.duo, self.lit, self.plit, grow, pgrow = KINDS[self.t]
        T = self.duo
        mix = "mix" + self.t
        head = ["fn size(v: %s) -> Int { var s = %s(1, v) for i in 0..1 { s += i } return abs(s) }" % (T, mix),
                "fn grow(v: %s, n: Int) -> %s { for i in 0..0 { print(i) } %s }" % (T, T, grow),
                "fn same(v: %s) -> %s { for i in 0..0 { print(i) } return v }" % (T, T),
                "fn both(v: %s, w: %s, n: Int) -> %s { for i in 0..0 { print(i) } if n %% 2 == 0 { return v } return w }" % (T, T, T),
                "fn maybe(v: %s, n: Int) -> Option<%s> { for i in 0..0 { print(i) } if (size(v) + n) %% 3 == 0 { return None<%s>() } return Some(v) }" % (T, T, T),
                "fn check(v: %s, n: Int) -> Result<%s> { for i in 0..0 { print(i) } if (size(v) + n) %% 3 == 0 { return Err<%s>(\"no\") } return Ok(v) }" % (T, T, T),
                "fn some(v: %s, n: Int) -> Option<Int> { for i in 0..0 { print(i) } if (size(v) + n) %% 3 == 0 { return None<Int>() } return Some(size(v) %% 1000) }" % T,
                "fn sure(v: %s, n: Int) -> Result<Int> { for i in 0..0 { print(i) } if (size(v) + n) %% 3 == 0 { return Err<Int>(\"no\") } return Ok(size(v) %% 1000) }" % T,
                "record Holder { v: %s, n: Int, w: Option<%s> }" % (T, T),
                "enum Wrap { One(v: %s) Two(v: %s, w: %s) Zero }" % (T, T, T)]
        phead = ["def size(v): return abs(%s(1, v))" % mix, "def grow(v, n): " + pgrow, "def same(v): return v", "def both(v, w, n): return v if n % 2 == 0 else w",
                 "def maybe(v, n): return None if (size(v) + n) % 3 == 0 else (\"S\", v)", "def check(v, n): return (\"E\", \"no\") if (size(v) + n) % 3 == 0 else (\"O\", v)",
                 "def some(v, n): return None if (size(v) + n) % 3 == 0 else (\"S\", size(v) % 1000)", "def sure(v, n): return (\"E\", \"no\") if (size(v) + n) % 3 == 0 else (\"O\", size(v) % 1000)",
                 "Holder = namedtuple(\"Holder\", \"v n w\")",
                 "def matchwr(v, a, b, c): return {\"One\": a, \"Two\": b, \"Zero\": c}[v[0]](*v[1:])"]
        n = r.randrange(1, 4)
        for i in range(n): self.function(i == n - 1)
        last = self.functions[-1].name
        p = Mixed(1).frame([last + "(1)", last + "(2)"])
        p["head_d"] += EXTRA.split("\n") + head
        p["head_p"] += PYEXTRA.split("\n") + phead
        p["functions"] = self.functions + p["functions"]
        return p

    # ---- functions
    def function(self, last):
        r = self.r
        f = F()
        f.name = self.name("f")
        f.small = False
        f.ret = "I" if last else self.pick(["V", "V", "O", "R", "I"])
        self.ret = f.ret
        n = 0 if last else r.randrange(1, 4)
        self.vars = []      # name, kind, writable
        f.params = ["n0"]
        for _ in range(n):
            p = self.name("p")
            f.params.append(p)
            self.vars.append((p, "V", False))
        T = self.duo
        f.head = "fn " + f.name + "(" + ", ".join(["n0: Int"] + [p + ": " + T for p in f.params[1:]]) + ") -> " + {"I": "Int", "V": T, "O": "Option<" + T + ">", "R": "Result<" + T + ">"}[f.ret] + " {"
        self.loops, self.ways = 0, ["return"]
        f.body = [S(["var h = 1"], ["h = 1"])]
        for _ in range(r.randrange(1, 4)): f.body.append(self.var())
        f.body += self.statements(r.randrange(3, 9), 3)
        for v, k, w in self.vars:
            if self.chance(0.7): f.body.append(self.show(v, k))
        f.body.append(S(["print(h)"], ["say(h)"]))
        f.body.append(S(["return «0»"], ["return «0»"], [self.result()]))
        f.ptypes, f.pbounds = ["I"] + ["V"] * n, [0] * (n + 1)
        f.cost, f.bound = 0, 0
        self.functions.append(f)

    def result(self):
        if self.ret == "I": return self.int(1)
        if self.ret == "V": return self.value(2)
        if self.ret == "O": return self.option(1)
        return self.res(1)

    def show(self, v, k):
        if k == "H": return S(["h = mixI(h, size(" + v + ".v)) h = mixI(h, " + v + ".n)"], ["h = mixI(mixI(h, size(" + v + ".v)), " + v + ".n)"])
        if k == "W":
            a, b, c = self.name("x"), self.name("x"), self.name("x")
            return S(["h = mixI(h, match " + v + " { One(" + a + ") { size(" + a + ") } Two(" + b + ", " + c + ") { size(" + b + ") * 3 + size(" + c + ") } Zero { 5 } })"], ["h = mixI(h, matchwr(" + v + ", lambda x: size(x), lambda x, y: size(x) * 3 + size(y), lambda: 5))"])
        if k == "I": return S(["h = mixI(h, " + v + ")"], ["h = mixI(h, " + v + ")"])
        return S(["h = mixI(h, size(" + v + "))"], ["h = mixI(h, size(" + v + "))"])

    # ---- values
    def some(self, k): return [v for v, x, _ in self.vars if x == k]

    def int(self, d):
        c = self.r.randrange(8)
        if d > 0 and c < 3: return E("I", "size(«0»)", "size(«0»)", [self.value(d - 1)])
        if d > 0 and c == 3: return E("I", "some(«0», «1»).getOr(7)", "getor(some(«0»,«1»), lambda: 7)", [self.value(d - 1), self.num()])
        v = self.some("I")
        if v and c < 6:
            v = self.pick(v)
            return E("I", v, v)
        return self.num()

    def num(self):
        c = self.r.randrange(4)
        if c == 0: return E("I", "n0", "n0")
        if c == 1: return E("I", "h % 7", "rem(h,7,0)", (), 0, 6)
        x = str(self.r.randrange(0, 9))
        return E("I", x, x)

    def value(self, d):
        r = self.r
        vs = self.some("V")
        hs = self.some("H")
        if vs and (d <= 0 or self.chance(0.45)):
            v = self.pick(vs)
            return E("V", v, v)
        if d > 0 and self.ways and self.chance(0.12):
            if self.chance(0.5): return self.left(d)
            # A value waits on the stack while the other one leaves.
            first = E("V", "grow(«0», «1»)", "grow(«0»,«1»)", [self.value(d - 1), self.num()])
            return E("V", "both(«0», «1», «2»)", "both(«0»,«1»,«2»)", [first, self.left(d), self.num()])
        c = r.randrange(16)
        if c < 3 or d <= 0: return E("V", self.lit, self.plit, [self.num()])
        if c == 3: return E("V", "same(«0»)", "same(«0»)", [self.value(d - 1)])
        if c == 4: return E("V", "grow(«0», «1»)", "grow(«0»,«1»)", [self.value(d - 1), self.num()])
        if c == 5: return E("V", "both(«0», «1», «2»)", "both(«0»,«1»,«2»)", [self.value(d - 1), self.value(d - 1), self.num()])
        if c == 6: return E("V", "maybe(«0», «1»).getOr(«2»)", "getor(maybe(«0»,«1»), lambda: «2»)", [self.value(d - 1), self.num(), self.value(d - 1)])
        if c == 7: return E("V", "(if «0» { «1» } else { «2» })", "(«1» if «0» else «2»)", [self.cond(d - 1), self.value(d - 1), self.value(d - 1)])
        if c == 8: return self.taken(d)
        if c == 9 and hs:
            v = self.pick(hs)
            return E("V", v + ".v", v + ".v")
        if c == 10 and self.done_functions("V"):
            f = self.pick(self.done_functions("V"))
            k = [self.num()] + [self.value(d - 1) for _ in f.params[1:]]
            t = f.name + "(" + ", ".join("«%d»" % i for i in range(len(k))) + ")"
            return E("V", t, t, k)
        if c == 11: return E("V", "[«0», «1»][«2» % 2]", "(«0», «1»)[abs(«2») % 2]", [self.value(d - 1), self.value(d - 1), E("I", "abs(h)", "abs(h)")])
        if c == 12:
            x = self.name("x")
            return E("V", "[«0», «1»].map(" + x + " => grow(" + x + ", 3))[1]", "[grow(x, 3) for x in («0», «1»)][1]", [self.value(d - 1), self.value(d - 1)])
        if c == 13 and vs:
            v = self.pick(vs)
            x = self.name("x")
            ways, self.ways = self.ways, []
            inner = self.value(d - 1)
            self.ways = ways
            return E("V", "[1, 2].map(" + x + " => both(" + v + ", «0», " + x + "))[0]", "[both(" + v + ", «0», " + x + ") for " + x + " in (1, 2)][0]", [inner])
        return E("V", self.lit, self.plit, [self.num()])

    def left(self, d):
        """A choice in the middle of an expression. One of its parts leaves the loop or the function."""
        way = self.pick(self.ways)
        k = [self.option(d - 1) if self.chance(0.5) else self.cond(d - 1), self.value(d - 1)]
        word, py = way, "leave(" + way.capitalize() + ")"
        if way == "return":
            word, py = "return «2»", "leave(Return, «2»)"
            k.append(self.int(d - 1) if self.ret == "I" else self.value(d - 1) if self.ret == "V" else self.option(d - 1) if self.ret == "O" else self.res(d - 1))
        if k[0].t == "B":
            if self.chance(0.5): return E("V", "(if «0» { «1» } else { " + word + " })", "(«1» if «0» else " + py + ")", k)
            return E("V", "(if «0» { " + word + " } else { «1» })", "(" + py + " if «0» else «1»)", k)
        s = self.name("s")
        a = self.pick(["%s", "same(%s)", "grow(%s, 1)"]).replace("%s", s)
        if self.chance(0.3):
            a = E("V", "both(" + s + ", «0», 1)", "both(" + s + ", «0», 1)", [k[1]])
            k[1] = a
        else: k[1] = E("V", a, a)
        return E("V", "(match «0» { Some(" + s + ") { «1» } None { " + word + " } })", "matcho(«0», lambda " + s + ": «1», lambda: " + py + ")", k)

    def taken(self, d):
        s = self.name("s")
        a = self.pick(["%s", "same(%s)", "grow(%s, 1)", "both(%s, %s, 1)"]).replace("%s", s)
        return E("V", "(match «0» { Some(" + s + ") { " + a + " } None { «1» } })", "matcho(«0», lambda " + s + ": " + a + ", lambda: «1»)", [self.option(d - 1), self.value(d - 1)])

    def done_functions(self, k): return [f for f in self.functions if f.ret == k]

    def option(self, d):
        c = self.r.randrange(5)
        if c == 0: return E("O", "Some(«0»)", '("S", «0»)', [self.value(d - 1)])
        if c == 1 and self.done_functions("O"):
            f = self.pick(self.done_functions("O"))
            k = [self.num()] + [self.value(d - 1) for _ in f.params[1:]]
            t = f.name + "(" + ", ".join("«%d»" % i for i in range(len(k))) + ")"
            return E("O", t, t, k)
        return E("O", "maybe(«0», «1»)", "maybe(«0»,«1»)", [self.value(d - 1), self.num()])

    def res(self, d):
        if self.chance(0.3): return E("R", "Ok(«0»)", '("O", «0»)', [self.value(d - 1)])
        if self.chance(0.3) and self.done_functions("R"):
            f = self.pick(self.done_functions("R"))
            k = [self.num()] + [self.value(d - 1) for _ in f.params[1:]]
            t = f.name + "(" + ", ".join("«%d»" % i for i in range(len(k))) + ")"
            return E("R", t, t, k)
        return E("R", "check(«0», «1»)", "check(«0»,«1»)", [self.value(d - 1), self.num()])

    def cond(self, d):
        c = self.r.randrange(4)
        if c == 0 and d > 0: return E("B", "size(«0») % 3 == «1»", "(size(«0») % 3 == «1»)", [self.value(d - 1), E("I", "1", "1")])
        if c == 1 and d > 0: return E("B", "maybe(«0», «1»).isSome()", "(maybe(«0»,«1») is not None)", [self.value(d - 1), self.num()])
        x = str(self.r.randrange(2, 4))
        return E("B", "h % " + x + " == 0", "(rem(h," + x + ",0) == 0)")

    def bare(self, e): return bare(e, self.r)

    # ---- statements
    def var(self):
        v = self.name("v")
        c = self.r.randrange(10)
        w = self.chance(0.75)
        word = "var " if w else "let "
        if c < 7:
            s = S([word + v + " = «0»"], [v + " = «0»"], [self.bare(self.value(2))])
            k = "V"
        elif c < 9:
            s = S([word + v + " = Holder { v: «0», n: «1», w: «2» }"], [v + " = Holder(«0»,«1»,«2»)"], [self.value(1), self.num(), self.option(1)])
            k = "H"
        else:
            s = S([word + v + " = Wrap.Two(«0», «1»)"], [v + ' = ("Two", «0», «1»)'], [self.value(1), self.value(1)])
            k = "W"
        self.vars.append((v, k, w))
        return s

    def statements(self, n, d):
        out = []
        for _ in range(n): out += self.statement(d)
        return out

    def block(self, n, d, extra=()):
        keep = list(self.vars)
        self.vars += [(v, k, False) for v, k in extra]
        out = [self.show(v, k) for v, k in extra if self.chance(0.7) or k == "I"]
        if len(out) < len(extra): out = [self.show(v, k) for v, k in extra]
        body = self.statements(n, d)
        for v, k, w in self.vars[len(keep) + len(extra):]:
            body.append(self.show(v, k))
        self.vars = keep
        if self.chance(0.5): return out + body
        return body + out

    def leave(self):
        l = ["return «9»"]
        if self.loops: l += ["continue", "break"] * 2
        return self.pick(l)

    def statement(self, d):
        r = self.r
        c = r.randrange(40)
        ws = [v for v, k, w in self.vars if k == "V" and w]
        if c < 5: return [self.var()]
        if c < 14 and ws:
            v = self.pick(ws)
            return [S([v + " = «0»"], [v + " = «0»"], [self.bare(self.value(2))])]
        if c < 17: return [S(["h = mixI(h, «0»)"], ["h = mixI(h, «0»)"], [self.int(2)])]
        if c < 25: return self.guarded()
        if c == 25:
            hs = [v for v, k, w in self.vars if k == "H" and w]
            if hs:
                v = self.pick(hs)
                x = r.randrange(3)
                if x == 0: return [S([v + ".v = «0»"], [v + " = " + v + "._replace(v=«0»)"], [self.value(1)])]
                if x == 1: return [S([v + ".w = «0»"], [v + " = " + v + "._replace(w=«0»)"], [self.option(1)])]
                return [S([v + " = Holder { v: «0», n: 1, w: None }"], [v + " = Holder(«0»,1,None)"], [self.value(1)])]
        if c == 26:
            xs = [v for v, k, w in self.vars if k == "W" and w]
            if xs:
                v = self.pick(xs)
                return [S([v + " = Wrap.One(«0»)"], [v + ' = ("One", «0»)'], [self.value(1)])]
        if c < 29:
            # An ordinary exit.
            e = self.leave()
            k = [self.cond(1)] + [E("", "", "")] * 8 + [self.result()] if "«9»" in e else [self.cond(1)]
            return [S(["if «0» { " + e + " }"], ["if «0»: " + e], k)]
        if d <= 0: return [S(["h = mixI(h, «0»)"], ["h = mixI(h, «0»)"], [self.int(1)])]
        if c < 32:
            k = [self.cond(2)]
            a = self.block(r.randrange(1, 4), d - 1)
            if self.chance(0.5): return [S(["if «0» {", 0, "}"], ["if «0»:", 0], k, [a])]
            b = self.block(r.randrange(1, 4), d - 1)
            return [S(["if «0» {", 0, "} else {", 1, "}"], ["if «0»:", 0, "else:", 1], k, [a, b])]
        if c < 37:
            i = self.name("k")
            ways = self.ways
            self.ways = ["return"]
            first = [self.value(1), self.value(1)]
            self.loops += 1
            self.ways = ["return", "break", "continue"]
            n = r.randrange(2, 5)
            x = r.randrange(3)
            if x == 0:
                b = self.block(r.randrange(2, 5), d - 1)
                out = [S(["for " + i + " in 0..%d {" % n, "h = mixI(h, " + i + ")", 0, "}"], ["for " + i + " in range(%d):" % n, " tick()", " h = mixI(h, " + i + ")"] + TRY + [0] + CAUGHT, (), [b])]
            elif x == 1:
                b = self.block(r.randrange(2, 5), d - 1)
                out = [S(["var " + i + " = 0"], [i + " = 0"]), S(["while " + i + " < %d {" % n, i + " += 1", 0, "}"], ["while " + i + " < %d:" % n, " tick()", " " + i + " += 1"] + TRY + [0] + CAUGHT, (), [b])]
            else:
                b = self.block(r.randrange(2, 5), d - 1, [(i, "V")])
                out = [S(["for " + i + " in [«0», «1»] {", 0, "}"], ["for " + i + " in («0», «1»):", " tick()"] + TRY + [0] + CAUGHT, first, [b])]
            self.loops -= 1
            self.ways = ways
            return out
        s = self.name("s")
        a = self.block(r.randrange(1, 4), d - 1, [(s, "V")])
        b = self.block(r.randrange(1, 4), d - 1)
        if self.chance(0.6): return [S(["match «0» { Some(" + s + ") {", 0, "} None {", 1, "} }"], ["z = «0»", "if z is not None:", " " + s + " = z[1]", 0, "else:", 1], [self.option(2)], [a, b])]
        return [S(["match «0» { Err(_) {", 1, "} Ok(" + s + ") {", 0, "} }"], ["z = «0»", 'if z[0] == "O":', " " + s + " = z[1]", 0, "else:", 1], [self.res(2)], [a, b])]

    # let x = ... with a part that leaves, or a question mark.
    def guarded(self):
        r = self.r
        x, s = self.name("w"), self.name("s")
        e = self.leave()
        w = self.chance(0.4)
        word = "var " if w else "let "
        k = [None] * 9 + [self.result()]
        c = r.randrange(6)
        blank = E("", "", "")
        before, pbefore = "", []
        if self.chance(0.3):
            before, pbefore = "h = mixI(h, 77) ", [" h = mixI(h, 77)"]
        if self.ret == "R" and c < 3:
            if c == 0: s2, kind, value = "check(«0», «1»)?", "V", "check(«0»,«1»)"
            else: s2, kind, value = "sure(«0», «1»)?", "I", "sure(«0»,«1»)"
            out = S(["let " + x + " = " + s2], ["y = " + value, 'if y[0] == "E": return y', x + " = y[1]"], [self.value(2), self.num()])
            self.vars.append((x, kind, False))
            return [out]
        if c < 2:
            kind = "I"
            k[0], k[1] = self.value(2), self.num()
            if self.chance(0.5): d, p = "match some(«0», «1») { Some(" + s + ") { " + s + " } None { " + before + e + " } }", ["y = some(«0»,«1»)", "if y is not None: " + x + " = y[1]", "else:"]
            else: d, p = "match sure(«0», «1») { Err(_) { " + before + e + " } Ok(" + s + ") { " + s + " } }", ["y = sure(«0»,«1»)", 'if y[0] == "O": ' + x + " = y[1]", "else:"]
        elif c < 4:
            kind = "V"
            k[0] = self.option(2)
            d, p = "match «0» { Some(" + s + ") { " + s + " } None { " + before + e + " } }", ["y = «0»", "if y is not None: " + x + " = y[1]", "else:"]
        elif c == 4:
            kind = "V"
            k[0], k[1] = self.cond(2), self.value(2)
            d, p = "if «0» { «1» } else { " + before + e + " }", ["if «0»: " + x + " = «1»", "else:"]
        else:
            kind = "V"
            k[0], k[1] = self.cond(2), self.value(2)
            d, p = "if «0» { " + before + e + " } else { «1» }", ["if not («0»): " + x + " = «1»", "else:"]
        k = [y or blank for y in k]
        self.vars.append((x, kind, w))
        ws = [v for v, q, z in self.vars if q == "V" and z and v != x]
        if ws and self.chance(0.25):
            # The value of an assignment can leave as well.
            if kind == "V":
                self.vars.pop()
                v = self.pick(ws)
                return [S([v + " = " + d], [q.replace(x + " = ", v + " = ") for q in p] + pbefore + [" " + e], k)]
        out = [S([word + x + " = " + d], p + pbefore + [" " + e], k)]
        if ws and self.chance(0.5):
            v = self.pick(ws)
            out.append(S([v + " = «0»"], [v + " = «0»"], [self.value(1)]))
        return out
