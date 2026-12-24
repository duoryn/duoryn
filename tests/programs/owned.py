"""Random programs with more values that take memory: lists of records, lists of lists, maps of lists and records in Options.

Only some variables count at the end of their block, the others go at their last use somewhere in between.
"""
import re

from programs import mixed
from programs.mixed import E, F, KEYS, S, Var, WILD, duo

NAMES = {"LP": "List<Point>", "LL": "List<List<Int>>", "ML": "Map<Text, List<Int>>", "OQ": "Option<Cart>", "OL": "Option<List<Int>>", "RT": "Result<Text>", "RL": "Result<List<Int>>"}
EXTRA = """fn mixLP(h: Int, l: List<Point>) -> Int { var s = h for x in l { s = mixP(s, x) } return mixI(s, 11) }
fn mixLL(h: Int, l: List<List<Int>>) -> Int { var s = h for x in l { s = mixLI(s, x) } return mixI(s, 12) }
fn mixML(h: Int, m: Map<Text, List<Int>>) -> Int { return mixLL(mixLT(h, m.keys()), m.values()) }
fn mixOQ(h: Int, o: Option<Cart>) -> Int { return match o { Some(x) { mixQ(h, x) } None { mixI(h, 13) } } }
fn mixOL(h: Int, o: Option<List<Int>>) -> Int { return match o { Some(x) { mixLI(h, x) } None { mixI(h, 14) } } }
fn mixRT(h: Int, o: Result<Text>) -> Int { return match o { Ok(x) { mixT(h, x) } Err(e) { mixT(h, e) } } }
fn mixRL(h: Int, o: Result<List<Int>>) -> Int { return match o { Ok(x) { mixLI(h, x) } Err(e) { mixT(h, e) } } }"""
PYEXTRA = """def mixLP(h, l):
 for x in l: h = mixP(h, x)
 return mixI(h, 11)
def mixLL(h, l):
 for x in l: h = mixLI(h, x)
 return mixI(h, 12)
def mixML(h, m): return mixLL(mixLT(h, [k for k, _ in m]), [v for _, v in m])
def mixOQ(h, o): return mixI(h, 13) if o is None else mixQ(h, o[1])
def mixOL(h, o): return mixI(h, 14) if o is None else mixLI(h, o[1])
def mixRT(h, o): return mixT(h, o[1])
def mixRL(h, o): return mixLI(h, o[1]) if o[0] == "O" else mixT(h, o[1])
def upd(l, i, f): return l[:i] + (f(l[i]),) + l[i + 1:]"""


def text(s):
    return " ".join(x for x in s.d if isinstance(x, str)) + " " + " ".join(duo(k) for k in s.k) + " " + " ".join(text(x) for b in s.s for x in b)


def bare(e, r):
    # An if or a match without parentheses where it is the whole value.
    if r.random() < 0.6 and (e.d.startswith("(if ") or e.d.startswith("(match ")) and e.d.endswith(")"): return E(e.t, e.d[1:-1], e.p, e.k, e.b, 0)
    return e


class Owned(mixed.Mixed):
    NAMES = mixed.Mixed.NAMES | NAMES

    def __init__(self, seed, constants=True):
        super().__init__(seed, constants)
        self.types += list(NAMES)
        self.weights = [6, 2, 2, 8, 2, 8, 1, 4, 2, 1, 3, 2, 6, 5, 5, 1, 3, 1, 4, 5, 4, 4, 3, 3, 3, 2]

    def atom(self, t):
        if t in NAMES and not (self.chance(0.75) and self.all(t)):
            if t == "LP":
                n = self.r.randrange(1, 4)
                return E(t, "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", [self.atom("P") for _ in range(n)], n)
            if t == "LL":
                n = self.r.randrange(1, 4)
                return E(t, "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", [self.atom("LI") for _ in range(n)], n)
            if t == "ML":
                k = self.pick(KEYS[:3])
                return E(t, 'emptyMap<Text, List<Int>>().put("%s", «0»)' % k, '(("%s", «0»),)' % k, [self.atom("LI")])
            if t == "OQ": return E(t, "Some(«0»)", '("S", «0»)', [self.atom("Q")]) if self.chance(0.7) else E(t, "None<Cart>()", "None")
            if t == "OL": return E(t, "Some(«0»)", '("S", «0»)', [self.atom("LI")]) if self.chance(0.7) else E(t, "None<List<Int>>()", "None")
            if t == "RT": return E(t, "Ok(«0»)", '("O", «0»)', [self.atom("T")]) if self.chance(0.7) else E(t, 'Err<Text>("none")', '("E", "none")')
            if t == "RL": return E(t, "Ok(«0»)", '("O", «0»)', [self.atom("LI")]) if self.chance(0.7) else E(t, 'Err<List<Int>>("no list")', '("E", "no list")')
        if t in NAMES: return self.var(t)
        return super().atom(t)

    def about(self, v):
        x = E(v.t, v.name, v.name, (), v.b)
        if v.t in ("LP", "LL", "ML"): return E("B", "«0:9».len > 2", "(len(«0») > 2)", [x], 0, 4)
        if v.t in ("OQ", "OL"): return E("B", "«0:9».isSome()", "(«0» is not None)", [x])
        if v.t in ("RT", "RL"): return E("B", "«0:9».isOk()", '(«0»[0] == "O")', [x])
        return super().about(v)

    # ---- values
    def gT(self, d):
        c = self.r.randrange(12)
        if c == 0:
            o = self.expr("T", d - 1)
            return E("T", "«0:9».getOr(«1»)", "getor(«0», lambda: «1»)", [self.expr("OT", d - 1), o], max(o.b, 64))
        if c == 1:
            n = self.name("s")
            v = Var(n, "T", False, 64)
            self.scopes.append([v])
            a = self.use(self.expr("T", d - 1), v, "T")
            self.scopes.pop()
            m = self.name("s")
            w = Var(m, "T", False, 64)
            self.scopes.append([w])
            b = self.use(self.expr("T", d - 1), w, "T")
            self.scopes.pop()
            return E("T", "(match «0» { Ok(" + n + ") { «1» } Err(" + m + ") { «2» } })", "matchr(«0», lambda " + n + ": «1», lambda " + m + ": «2»)", [self.expr("RT", d - 1), a, b], a.b + b.b)
        if c == 2:
            v = self.var("LP")
            if v: return E("T", "(if «0».len > 1 { «0»[1].t } else { «1» })", "(«0»[1].t if len(«0») > 1 else «1»)", [v, self.expr("T", d - 1)], 100)
        return super().gT(d)

    def gI(self, d):
        c = self.r.randrange(30)
        if c == 0:
            v = self.var("LP")
            if v: return E("I", "(if «0».len > 0 { «0»[0].a } else { «1» })", "(«0»[0].a if len(«0») > 0 else «1»)", [v, self.small("I", d - 1)], 1000003)
        if c == 1:
            v = self.var("LL")
            if v: return E("I", "(if «0».len > 1 { «0»[1].len } else { «1» })", "(len(«0»[1]) if len(«0») > 1 else «1»)", [v, self.small("I", d - 1)], 1000003)
        if c == 2:
            n, e = self.arrow("I", "P", d - 1)
            return E("I", "«0:9».sum(" + n + " => «1»)", "sumi([«1» for " + n + " in «0»],@L)", [self.expr("LP", d - 1), e], 2 ** 50)
        if c == 3: return E("I", "«0:9».len", "len(«0»)", [self.expr(self.pick(["LP", "LL", "ML"]), d - 1)], 1000)
        return super().gI(d)

    def gLI(self, d):
        c = self.r.randrange(12)
        if c == 0:
            o = self.expr("LI", d - 1)
            if self.chance(0.5): return E("LI", "«0:9».getOr(«1», «2»)", "getor(mget(«0»,«1»), lambda: «2»)", [self.expr("ML", d - 1), self.key(0), o], 64)
            return E("LI", "«0:9».getOr(«1»)", "getor(«0», lambda: «1»)", [self.expr("OL", d - 1), o], 64)
        if c == 1:
            v = self.var("LL")
            if v: return E("LI", "(if «0».len > 0 { «0»[0] } else { «1» })", "(«0»[0] if len(«0») > 0 else «1»)", [v, self.expr("LI", d - 1)], 64)
        if c == 2: return E("LI", "«0:9».getOr(«1»)", "getor(«0», lambda: «1»)", [self.expr("RL", d - 1), self.expr("LI", d - 1)], 64)
        if c == 3:
            n, e = self.arrow("I", "P", d - 1)
            return E("LI", "«0:9».map(" + n + " => «1»)", "tuple([«1» for " + n + " in «0»])", [self.expr("LP", d - 1), e], 64)
        return super().gLI(d)

    def gP(self, d):
        c = self.r.randrange(8)
        if c == 0:
            v = self.var("LP")
            if v: return E("P", "(if «0».len > 0 { «0»[«0».len - 1] } else { «1» })", "(«0»[-1] if len(«0») > 0 else «1»)", [v, self.expr("P", d - 1)])
        return super().gP(d)

    def gLP(self, d):
        c = self.r.randrange(10)
        if c < 3:
            n = self.r.randrange(1, 4)
            return E("LP", "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", [self.expr("P", d - 1) for _ in range(n)], n)
        if c == 3: return E("LP", "«0:9».push(«1»)", "(«0» + («1»,))", [self.expr("LP", d - 1), self.expr("P", d - 1)], 9)
        if c == 4:
            n, e = self.arrow("B", "P", d - 1)
            return E("LP", "«0:9».filter(" + n + " => «1»)", "tuple([" + n + " for " + n + " in «0» if «1»])", [self.expr("LP", d - 1), e], 9)
        if c == 5:
            n, e = self.arrow(self.pick(["I", "T"]), "P", d - 1)
            return E("LP", "«0:9».sortedBy(" + n + " => «1»)", "tuple(sorted(«0», key=lambda " + n + ": «1»))", [self.expr("LP", d - 1), e], 9)
        if c == 6: return E("LP", "«0:5» + «1:6»", "(«0» + «1»)", [self.expr("LP", d - 1), self.expr("LP", d - 1)], 9, 5)
        if c == 7: return self.call("LP", d)
        return self.choice("LP", d)

    def gLL(self, d):
        c = self.r.randrange(8)
        if c < 3:
            n = self.r.randrange(1, 4)
            return E("LL", "[" + ", ".join("«%d»" % i for i in range(n)) + "]", "(" + "".join("«%d»," % i for i in range(n)) + ")", [self.expr("LI", d - 1) for _ in range(n)], n)
        if c == 3: return E("LL", "«0:9».push(«1»)", "(«0» + («1»,))", [self.expr("LL", d - 1), self.expr("LI", d - 1)], 9)
        if c == 4: return E("LL", "«0:9».values()", "tuple(v for _, v in «0»)", [self.expr("ML", d - 1)], 9)
        if c == 5:
            n, e = self.arrow("LI", "I", d - 1)
            return E("LL", "«0:9».map(" + n + " => «1»)", "tuple([«1» for " + n + " in «0»])", [self.expr("LI", d - 1), e], 9)
        if c == 6: return self.call("LL", d)
        return self.choice("LL", d)

    def gML(self, d):
        c = self.r.randrange(6)
        if c < 3: return E("ML", "«0:9».put(«1», «2»)", "mput(«0»,«1»,«2»)", [self.expr("ML", d - 1), self.key(0), self.expr("LI", d - 1)])
        if c == 3: return E("ML", "«0:9».remove(«1»)", "mdel(«0»,«1»)", [self.expr("ML", d - 1), self.key(0)])
        if c == 4: return self.call("ML", d)
        return self.choice("ML", d)

    def gOQ(self, d):
        if self.chance(0.6): return E("OQ", "Some(«0»)", '("S", «0»)', [self.expr("Q", d - 1)])
        return self.call("OQ", d) if self.chance(0.4) else self.choice("OQ", d)

    def gOL(self, d):
        c = self.r.randrange(6)
        if c < 3: return E("OL", "Some(«0»)", '("S", «0»)', [self.expr("LI", d - 1)])
        if c == 3: return E("OL", "«0:9».get(«1»)", "mget(«0»,«1»)", [self.expr("ML", d - 1), self.key(0)])
        if c == 4: return self.call("OL", d)
        return self.choice("OL", d)

    def gRT(self, d):
        c = self.r.randrange(6)
        if c < 3: return E("RT", "Ok(«0»)", '("O", «0»)', [self.expr("T", d - 1)])
        if c == 3: return E("RT", "Err<Text>(«0»)", '("E", «0»)', [self.expr("T", d - 1)])
        if c == 4: return self.call("RT", d)
        return self.choice("RT", d)

    def gRL(self, d):
        c = self.r.randrange(6)
        if c < 3: return E("RL", "Ok(«0»)", '("O", «0»)', [self.expr("LI", d - 1)])
        if c == 3: return E("RL", "Err<List<Int>>(«0»)", '("E", «0»)', [self.expr("T", d - 1)])
        if c == 4: return self.call("RL", d)
        return self.choice("RL", d)

    # ---- statements
    def declare(self, d=None, t=None, w=None):
        t = t or self.r.choices(self.types, self.weights)[0]
        out = super().declare(d, t, w)
        out[0].k[0] = bare(out[0].k[0], self.r)
        return out

    def assign(self):
        vs = [v for v in self.writable() if v.t in NAMES or v.t in ("Q", "P", "LT")]
        if not vs or self.chance(0.4):
            out = super().assign()
            if len(out) and len(out[0].k) == 1 and out[0].d[0].endswith("= «0»") and out[0].d[0].count("=") == 1 and "+=" not in out[0].d[0]: out[0].k[0] = bare(out[0].k[0], self.r)
            return out
        v = self.pick(vs)
        n = v.name
        d = self.r.randrange(1, 4)
        c = self.r.randrange(5)
        if v.t == "LP":
            cut = S(["if " + n + ".len > 6 { " + n + " = " + n + ".slice(0, 2) }"], ["if len(" + n + ") > 6: " + n + " = " + n + "[:2]"])
            if c == 0: return [S([n + ".push(«0»)"], [n + " = " + n + " + («0»,)"], [self.expr("P", d)]), cut]
            if c == 1: return [S(["if " + n + ".len > 0 { " + n + "[0].t = «0» }"], ["if len(" + n + ") > 0:", " x = «0»", " " + n + " = upd(" + n + ", 0, lambda q: q._replace(t=x))"], [self.expr("T", d)])]
            if c == 2: return [S(["if " + n + ".len > 0 { " + n + "[" + n + ".len - 1].a = «0» }"], ["if len(" + n + ") > 0:", " x = «0»", " " + n + " = " + n + "[:-1] + (" + n + "[-1]._replace(a=x),)"], [self.small("I", d)])]
            if c == 3: return [S(["if " + n + ".len > 0 { " + n + "[0] = «0» }"], ["if len(" + n + ") > 0: " + n + " = seti(" + n + ", lambda: 0, lambda: «0», @L)"], [self.expr("P", d)])]
            return [S([n + " = «0»"], [n + " = «0»"], [bare(self.expr("LP", d), self.r)]), cut]
        if v.t == "LL":
            cut = S(["if " + n + ".len > 6 { " + n + " = " + n + ".slice(0, 2) }"], ["if len(" + n + ") > 6: " + n + " = " + n + "[:2]"])
            if c == 0: return [S([n + ".push(«0»)"], [n + " = " + n + " + («0»,)"], [self.expr("LI", d)]), cut]
            if c == 1: return [S(["if " + n + ".len > 0 { " + n + "[0].push(«0») if " + n + "[0].len > 9 { " + n + "[0] = " + n + "[0].slice(0, 3) } }"], ["if len(" + n + ") > 0:", " x = «0»", " " + n + " = upd(" + n + ", 0, lambda q: (q + (x,)) if len(q) < 9 else (q + (x,))[:3])"], [self.small("I", d)])]
            if c == 2:
                m = self.name("v")
                return [S(["if " + n + ".len > 0 { var " + m + " = " + n + "[0] " + m + ".push(«0») " + n + "[0] = " + m + ".slice(0, 1) }"], ["if len(" + n + ") > 0:", " x = «0»", " " + n + " = upd(" + n + ", 0, lambda q: (q + (x,))[:1])"], [self.small("I", d)])]
            return [S([n + " = «0»"], [n + " = «0»"], [bare(self.expr("LL", d), self.r)]), cut]
        if v.t == "ML":
            k = self.pick(KEYS[:4])
            if c == 0: return [S([n + '["' + k + '"] = «0»'], [n + ' = mput(' + n + ',"' + k + '",«0»)'], [self.expr("LI", d)])]
            if c == 1: return [S([n + '.getOr("' + k + '", []).push(«0») if ' + n + '["' + k + '"].len > 9 { ' + n + '["' + k + '"] = [] }'], ["x = «0»", "y = getor(mget(" + n + ',"' + k + '"), lambda: ()) + (x,)', n + ' = mput(' + n + ',"' + k + '", y if len(y) <= 9 else ())'], [self.small("I", d)])]
            if c == 2: return [S([n + '.remove("' + k + '")'], [n + ' = mdel(' + n + ',"' + k + '")'])]
            return [S([n + " = «0»"], [n + " = «0»"], [bare(self.expr("ML", d), self.r)])]
        if v.t == "Q":
            if c == 0: return [S([n + ".p = «0»"], [n + " = " + n + "._replace(p=«0»)"], [self.expr("P", d)])]
            if c == 1: return [S([n + ".l = «0»"], [n + " = " + n + "._replace(l=«0»)"], [self.expr("LI", d)]), S(["if " + n + ".l.len > 24 { " + n + ".l = " + n + ".l.slice(0, 11) }"], ["if len(" + n + ".l) > 24: " + n + " = " + n + "._replace(l=" + n + ".l[:11])"])]
            if c == 2: return [S([n + ".p.t = «0»"], [n + " = " + n + "._replace(p=" + n + ".p._replace(t=«0»))"], [self.expr("T", d)])]
        return [S([n + " = «0»"], [n + " = «0»"], [bare(self.expr(v.t, d), self.r)])] + ([self.shorten(n, v.t)] if v.t == "LT" else [])

    # Only some variables count at the end of their block. The others are given
    # away or released at their last use somewhere in between.
    def block(self, h, depth, n, extra=(), ret=None):
        self.scopes.append(list(extra))
        out = []
        for _ in range(n): out += self.stmt(h, depth, ret)
        self.thin(out, h)
        self.scopes.pop()
        return out

    def thin(self, out, h):
        words = [text(s) for s in out]
        keep = []
        for v in self.scopes[-1]:
            spots = [i for i, w in enumerate(words) if re.search(r"\b" + v.name + r"\b", w)]
            uses = sum(len(re.findall(r"\b" + v.name + r"\b(?! [-+*/%]?= )", w)) for w in words)
            declared = any(re.search(r"\b(let|var) " + v.name + r"\b", w) for w in words)
            if uses - (1 if declared else 0) > 0 and self.chance(0.6): continue
            keep.append(v)
        full = self.scopes[-1]
        self.scopes[-1] = keep
        out += self.closing(h)
        self.scopes[-1] = full

    def closing(self, h):
        out = []
        for v in list(self.scopes[-1]):
            if v.t in NAMES: out.append(S([h + " = mix" + v.t + "(" + h + ", " + v.name + ")"], [h + " = mix" + v.t + "(" + h + "," + v.name + ")"]))
        full = self.scopes[-1]
        self.scopes[-1] = [v for v in full if v.t not in NAMES]
        out += super().closing(h)
        self.scopes[-1] = full
        self.r.shuffle(out)
        return out

    def exits(self, h, ret):
        if ret and ret[0] == "R" and self.chance(0.5):
            # A question mark: the failure leaves with the same text.
            n = self.name("w")
            t, item = self.pick([("RI", "I"), ("RT", "T"), ("RL", "LI")])
            f = self.call(t, 2)
            e = f or self.expr(t, 2)
            if e.q < 9 or e.d[0] in "(\"" or not re.match(r"[a-zA-Z]", e.d): return []
            v = Var(n, item, False, {"I": WILD}.get(item, 64))
            self.scopes[-1].append(v)
            return [S(["let " + n + " = «0»?"], ["y = «0»", 'if y[0] == "E": return y', n + " = y[1]"], [e])]
        return super().exits(h, ret)

    def whole(self, h, ret):
        c = self.r.randrange(4)
        if c < 2: return super().whole(h, ret)
        n, m = self.name("w"), self.name("s")
        leave = ["continue", "break"] if self.loops_open else []
        if ret: leave.append("return")
        if not leave: return []
        e = pe = self.pick(leave)
        t = self.pick(["T", "LI", "P", "LT", "Q", "LP"])
        w = self.chance(0.5)
        k = []
        if c == 2:
            k = [self.expr("B", 2), self.expr(t, 2)]
            head, py = "if «0» { «1» } else { %s }", ["if «0»:", " " + n + " = «1»", "else:", " "]
        else:
            o, it = self.pick([("OQ", "Q"), ("OL", "LI"), ("RT", "T"), ("RL", "LI")])
            v = Var(m, it, False, 64)
            self.scopes.append([v])
            a = self.use(self.expr(t, 2), v, t)
            self.scopes.pop()
            k = [self.expr(o, 2), a]
            if o[0] == "O": head, py = "match «0» { Some(" + m + ") { «1» } None { %s } }", ["y = «0»", "if y is not None:", " " + m + " = y[1]", " " + n + " = «1»", "else:", " "]
            else: head, py = "match «0» { Ok(" + m + ") { «1» } Err(_) { %s } }", ["y = «0»", 'if y[0] == "O":', " " + m + " = y[1]", " " + n + " = «1»", "else:", " "]
        first, pfirst = "", []
        if e == "return":
            k.append(self.small(ret, 1, 1000003))
            e = pe = "return «2»"
        if self.chance(0.3):
            vs = self.all("LI") + self.all("T")
            if vs:
                x = self.pick(vs)
                f = "mix" + x.t
                first = h + " = " + f + "(" + h + ", " + x.name + ") "
                pfirst = [" " + h + " = " + f + "(" + h + "," + x.name + ")"]
        s = S([("var " if w else "let ") + n + " = " + head % (first + e)], py[:-1] + pfirst + [" " + pe], k)
        self.scopes[-1].append(Var(n, t, w, 64))
        return [s]

    def loop(self, h, depth, ret):
        if self.chance(0.75): return super().loop(h, depth, ret)
        n = self.r.randrange(1, 4)
        keep, self.mult = self.mult, self.mult * 4
        self.loops_open += 1
        i = self.name("k")
        t, it = self.pick([("LP", "P"), ("LL", "LI"), ("LT", "T")])
        l = self.expr(t, 1)
        b = self.block(h, depth - 1, n, [Var(i, it, False, 64)], ret)
        out = [S(["for " + i + " in «0:9» {", 0, "}"], ["for " + i + " in «0»:", " tick()", 0], [l], [b])]
        self.mult = keep
        self.loops_open -= 1
        return out

    def signature(self, f, n):
        super().signature(f, n)
        r = self.r
        f.ptypes = r.choices(self.types, self.weights, k=n)
        f.pbounds = [{"I": 1000003, "F": 1024.0}.get(t, 64) for t in f.ptypes]
        f.params = [self.name({"I": "a", "F": "g", "B": "c"}.get(t, "u")) for t in f.ptypes]
        self.scopes = [[Var(n, t, False, b) for n, t, b in zip(f.params, f.ptypes, f.pbounds)]]
        f.head = "fn " + f.name + "(" + ", ".join(p + ": " + self.NAMES[t] for p, t in zip(f.params, f.ptypes)) + ") -> " + self.NAMES[f.ret] + " {"

    def large(self, last=False):
        f = F()
        f.name = self.name("g")
        f.small = False
        f.ret = "I" if last else self.r.choices(["I", "T", "LI", "LT", "P", "Q", "N", "OI", "OT", "RI", "LP", "LL", "ML", "OQ", "OL", "RT", "RL"], [3, 3, 3, 1, 3, 3, 3, 1, 1, 2, 2, 2, 2, 2, 2, 4, 3])[0]
        self.signature(f, 0 if last else self.pick([0, 1, 2, 3, 4, 5, 6, 8]))
        h = self.name("h")
        self.scopes.append([Var(h, "I", False, mixed.P31)])
        f.body = [S(["var " + h + " = 1"], [h + " = 1"])]
        for _ in range(self.r.randrange(2, 9)): f.body += self.declare(1, None, True)
        for _ in range(self.r.randrange(3, 9)): f.body += self.stmt(h, self.r.randrange(1, 4), f.ret)
        if last:
            f.body += self.closing(h)
            f.body.append(S(["return " + h], ["return " + h]))
        else:
            e = bare(self.small(f.ret, 2, 1000003), self.r)
            tail = [S(["print(" + h + ")"], ["say(" + h + ")"]), S(["return «0»"], ["return «0»"], [e])]
            self.scopes[-1] = [v for v in self.scopes[-1] if v.name != h]
            body = f.body
            self.thin(body, h)
            f.body = body + tail
        f.bound = {"I": 1000003, "F": 1024.0}.get(f.ret, 64)
        f.cost = 40 + self.cost
        self.functions.append(f)
        return f

    def program(self):
        r = self.r
        for _ in range(r.randrange(1, 4)): self.tiny()
        for _ in range(r.randrange(1, 5)): self.large()
        last = [self.large(True) for _ in range(r.randrange(1, 3))]
        p = self.frame([f.name + "()" for f in last])
        p["head_d"] += EXTRA.split("\n")
        p["head_p"] += PYEXTRA.split("\n")
        return p
