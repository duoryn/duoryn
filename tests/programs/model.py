"""The operations of Duoryn in Python. A failure is Stop(line, text) with the text of the runtime, or with ? where the text
is not compared."""
from decimal import Decimal, ROUND_HALF_UP, getcontext
import hashlib
import hmac
import math
import struct

getcontext().prec = 1200
MAXI = 2 ** 63 - 1
MINI = -2 ** 63
OVER = "integer overflow, the result needs more than 64 bits"
ZERO = "division by zero"
INF = float("inf")
NAN = float("nan")


class Stop(Exception):
    def __init__(self, line, text):
        self.line = line
        self.text = text


class Steps(Exception):
    pass


budget = [0]


def tick():
    budget[0] -= 1
    if budget[0] < 0: raise Steps()
    return True


def ck(r, L):
    if r > MAXI or r < MINI: raise Stop(L, OVER)
    return r


def add(a, b, L): return ck(a + b, L)
def sub(a, b, L): return ck(a - b, L)
def mul(a, b, L): return ck(a * b, L)


def div(a, b, L):
    if b == 0: raise Stop(L, ZERO)
    q = abs(a) // abs(b)
    return ck(-q if (a < 0) != (b < 0) else q, L)


def rem(a, b, L):
    if b == 0: raise Stop(L, ZERO)
    if a == MINI and b == -1: raise Stop(L, OVER)
    r = abs(a) % abs(b)
    return -r if a < 0 else r


def neg(a, L): return ck(-a, L)
def iabs(a, L): return ck(abs(a), L)
def s64(x): return ((x + 2 ** 63) % 2 ** 64) - 2 ** 63
def band(a, b): return s64((a & b))
def bor(a, b): return s64((a | b))
def bxor(a, b): return s64((a ^ b))
def shl(a, n): return s64((a % 2 ** 64) << n) if 0 <= n <= 63 else 0
def shr(a, n): return s64((a % 2 ** 64) >> n) if 0 <= n <= 63 else 0
def tadd(a, b): return ("O", a + b) if MINI <= a + b <= MAXI else ("E", OVER)
def tsub(a, b): return ("O", a - b) if MINI <= a - b <= MAXI else ("E", OVER)
def tmul(a, b): return ("O", a * b) if MINI <= a * b <= MAXI else ("E", OVER)


def tdiv(a, b):
    try: return ("O", div(a, b, 0))
    except Stop as stop: return ("E", stop.text)


def trem(a, b):
    try: return ("O", rem(a, b, 0))
    except Stop as stop: return ("E", stop.text)


def fdiv(a, b):
    if b == 0:
        if a == 0 or a != a: return NAN
        return math.copysign(1.0, a) * math.copysign(1.0, b) * INF
    try: return a / b
    except OverflowError: return math.copysign(1.0, a) * math.copysign(1.0, b) * INF


def bits(x):
    if x != x: return 0x7ff8000000000000
    return struct.unpack("<q", struct.pack("<d", x))[0]


def unbits(n): return struct.unpack("<d", struct.pack("<q", n))[0]


def fmin(a, b):
    if a != a or b != b: return NAN
    if a == b: return a if math.copysign(1.0, a) < 0 else b
    return a if a < b else b


def fmax(a, b):
    if a != a or b != b: return NAN
    if a == b: return b if math.copysign(1.0, a) < 0 else a
    return a if a > b else b


def fsqrt(a):
    if a != a or a < 0: return NAN
    return math.sqrt(a) if a != INF else a


def ffloor(a): return a if a != a or abs(a) >= 2 ** 52 else math.copysign(float(math.floor(a)), a)
def fceil(a): return a if a != a or abs(a) >= 2 ** 52 else math.copysign(float(math.ceil(a)), a)


def fround(a):
    if a != a or abs(a) >= 2 ** 52: return a
    t = math.trunc(a)
    if abs(a - t) >= 0.5: t += 1 if a > 0 else -1
    return math.copysign(float(t), a)


def toint(x, L):
    if x != x or abs(x) == INF or not MINI <= math.trunc(x) <= MAXI: raise Stop(L, "does not fit an Int of 64 bits")
    return math.trunc(x)


def ttrunc(x):
    if x != x or abs(x) == INF or not MINI <= math.trunc(x) <= MAXI: return ("E", "?")
    return ("O", math.trunc(x))


def fixed(x, n):
    if x != x: return "NaN"
    if abs(x) == INF: return "inf" if x > 0 else "-inf"
    if x == 0: x = 0.0
    return format(Decimal(x).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP), "f")


def has(l, x): return x in l


def getor(o, other):
    # Works for both an Option and a Result; other is a function.
    if o is None or o[0] == "E": return other()
    return o[1]


def outside(what, whole, n, unit): return f"{what} outside range, {whole} {n} {unit}" + ("" if n == 1 else "s")


def at(l, i, L):
    if not 0 <= i < len(l): raise Stop(L, outside(f"list index {i}", "the list has", len(l), "item"))
    return l[i]


def byteat(l, i, L):
    if not 0 <= i < len(l): raise Stop(L, outside(f"byte index {i}", "the buffer has", len(l), "byte"))
    return l[i]


def tget(l, i): return ("O", l[i]) if 0 <= i < len(l) else ("E", "?")


def setat(l, i, v, L):
    if not 0 <= i < len(l): raise Stop(L, outside(f"list index {i}", "the list has", len(l), "item"))
    return l[:i] + (v,) + l[i + 1:]


def insert(l, i, v, L):
    if not 0 <= i <= len(l): raise Stop(L, outside(f"list index {i}", "the list has", len(l), "item"))
    return l[:i] + (v,) + l[i:]


def remove(l, i, L):
    if not 0 <= i < len(l): raise Stop(L, outside(f"list index {i}", "the list has", len(l), "item"))
    return l[:i] + l[i + 1:]


def cut(l, a, b, L):
    if not 0 <= a <= b <= len(l): raise Stop(L, "?")
    return l[a:b]


def sumi(l, L):
    r = 0
    for x in l: r = add(r, x, L)
    return r


def sumf(l):
    r = 0.0
    for x in l: r = r + x
    return r


def dot(a, b, L):
    if len(a) != len(b): raise Stop(L, "?")
    r = 0.0
    for x, y in zip(a, b): r = r + x * y
    return r


def f32(l): return b"".join(struct.pack("<f", x) for x in l)
def g32(b): return struct.unpack("<%df" % (len(b) // 4), b)


def eight(a, b, L):
    n = len(a) // 8 * 8
    s = [dot(a[k:n:8], b[k:n:8], L) for k in range(8)]
    r = s[0] + s[2] + (s[4] + s[6]) + (s[1] + s[3] + (s[5] + s[7]))
    for x, y in zip(a[n:], b[n:]): r += x * y
    return r


def dot32(a, b, L):
    if len(a) != len(b) or len(a) % 4: raise Stop(L, "?")
    return eight(g32(a), g32(b), L)


def dot32at(m, o, v, L):
    if len(v) % 4 or o < 0 or o + len(v) > len(m): raise Stop(L, "?")
    return eight(g32(m[o:o + len(v)]), g32(v), L)


def rows(m, v, L):
    if len(v) == 0 or len(v) % 4 or len(m) % len(v): raise Stop(L, "?")
    return tuple(eight(g32(m[i:i + len(v)]), g32(v), L) for i in range(0, len(m), len(v)))


def find(l, f):
    for x in l:
        if f(x): return ("S", x)
    return None


def sortf(l): return tuple(sorted((x for x in l if x == x))) + tuple(x for x in l if x != x)
def index(l, v, start=0):
    for i in range(start, len(l)):
        if l[i] == v: return i
    return len(l)


def tindex(t, p, start, L):
    if not 0 <= start <= len(t): raise Stop(L, "?")
    i = t.find(p, start)
    return i if i >= 0 else len(t)


def mget(m, k): return ("S", dict(m)[k]) if k in dict(m) else None


def mput(m, k, v):
    if k in dict(m): return tuple((a, v if a == k else b) for a, b in m)
    return m + ((k, v),)


def mdel(m, k): return tuple((a, b) for a, b in m if a != k)


def mat(m, k, L):
    for a, b in m:
        if a == k: return b
    raise Stop(L, "?")


def pad(t, n, f, front):
    if len(t) >= n: return t
    fill = (f * n)[:n - len(t)]
    return fill + t if front else t + fill


def sha(b): return hashlib.sha256(b).digest()
def mac(k, b): return hmac.new(k, b, hashlib.sha256).digest()


def sha512(b): return hashlib.sha512(b).digest()


def matcho(o, some, none): return none() if o is None else some(o[1])
def matchr(o, ok, err): return ok(o[1]) if o[0] == "O" else err(o[1])
