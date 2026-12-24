"""Random programs that update parts of nested values, checked against a Python model.

Aliases, loops, branches and calls are mixed with updates in place. Every
value is printed at the end, and no memory may stay allocated.

    python3 -B tests/update_fuzz.py --seconds 30 --seed 1
"""
import argparse, copy, os, random, subprocess, sys, tempfile, time
from pathlib import Path
from unused import quiet

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--seconds", type=float, default=30)
parser.add_argument("--seed", type=int, default=1)
parser.add_argument("--keep", help="folder for programs that fail")
options = parser.parse_args()
D, seed, secs = os.environ.get("DUORYN", Path(__file__).resolve().parents[1] / "duoryn"), options.seed, options.seconds; r = random.Random(seed)
folder = options.keep or tempfile.mkdtemp(prefix="duoryn-updates-"); os.makedirs(folder, exist_ok=True); W = folder + "/"
REC = {"A": [("n", "Int"), ("t", "Text"), ("xs", ("L", "Int"))],
       "B": [("a", "A"), ("many", ("L", "A")), ("raw", "Bytes")],
       "One": [("ys", ("L", "Text"))],
       "Two": [("one", "One"), ("f", "Float"), ("on", "Bool")],
       "Top": [("two", "Two"), ("deep", ("L", ("L", "Int"))), ("b", "B"), ("ones", ("L", "One")), ("texts", ("L", "Text"))]}
def tn(t): return f"List<{tn(t[1])}>" if isinstance(t, tuple) else t
def managed(t): return t not in ("Int", "Bool", "Float")
def ident(t): return tn(t).replace("<", "_").replace(">", "")
# values: Int int, Bool bool, Float float, Text str, Bytes bytes, list, dict
def value(t, d=0):
    if t == "Int": v = r.randrange(0, 100); return str(v), v
    if t == "Bool": v = r.random() < .5; return ("true" if v else "false"), v
    if t == "Float": v = r.randrange(0, 40) / 4; return repr(v), v
    if t == "Text": v = "".join(r.choice("abcé") for _ in range(r.randrange(0, 4))); return f'"{v}"', v
    if t == "Bytes": n, c = r.randrange(1, 5), r.randrange(0, 200); return f"bytes({n}, {c})", bytes([c]) * n
    if isinstance(t, tuple):
        parts = [value(t[1], d + 1) for _ in range(r.choice([1, 1, 2, 3]))]; return "[" + ", ".join(p[0] for p in parts) + "]", [p[1] for p in parts]
    parts = [(f, value(ft, d + 1)) for f, ft in REC[t]]; return t + " { " + ", ".join(f"{f}: {p[0]}" for f, p in parts) + " }", {f: p[1] for f, p in parts}
def rem(a, b): return abs(a) % b * (1 if a >= 0 else -1)
class Env:
    def __init__(s): s.v = {}; s.n = 0; s.loops = []
    def new(s, t, w): s.n += 1; name = f"v{s.n}"; s.v[name] = (t, w); return name
# a place: (name, [("i", index expression) | ("f", field)], type); index expressions are closures
def index_expr(env, list_text, size):
    k = r.random()
    if k < .35: n = r.randrange(0, 3); return f"{n} % {list_text}.len", lambda st, ln: n % ln
    if k < .6 and env.loops: x = r.choice(env.loops); return f"{x} % {list_text}.len", lambda st, ln: st[x] % ln
    if k < .8: return f"{list_text}.len - 1", lambda st, ln: ln - 1
    return "0", lambda st, ln: 0
def place(env, want=None, writable=True, root=None, deep=True):
    names = [root] if root else [n for n, (t, w) in env.v.items() if managed(t) and (w or not writable) and n not in env.loops]
    for _ in range(60):
        if not names: return None
        name = r.choice(names); t = env.v[name][0]; text = name; steps = []
        while True:
            if want is not None and t == want and (steps or r.random() < .5): return name, text, steps, t
            if want is None and steps and r.random() < .3: return name, text, steps, t
            if isinstance(t, tuple): ix, fn = index_expr(env, text, 0); text += f"[{ix}]"; steps = steps + [("i", fn)]; t = t[1]
            elif t in REC: f, ft = r.choice(REC[t]); text += "." + f; steps = steps + [("f", f)]; t = ft
            else: break
        if (want is None or t == want) and steps: return name, text, steps, t
    return None
def get(st, name, steps):
    v = st[name]
    for k, x in steps: v = v[x(st, len(v))] if k == "i" else v[x]
    return v
def resolve(st, name, steps):
    v, out = st[name], []
    for k, x in steps: i = x(st, len(v)) if k == "i" else x; out.append(i); v = v[i]
    return out
def put(st, name, path, new):
    # A text that doubles in nested loops would fill the memory of this model.
    if isinstance(new, str) and len(new) > 100000: raise OverflowError
    if not path: st[name] = new; return
    v = st[name]
    for i in path[:-1]: v = v[i]
    v[path[-1]] = new
# expressions: (text, function of state)
def expr(env, t, avoid=0):
    k = r.random()
    if k < .45:
        p = place(env, t, writable=False)
        if p: name, text, steps, _ = p; return text, lambda st: copy.deepcopy(get(st, name, steps))
    s, v = value(t); base = (s, lambda st: copy.deepcopy(v))
    if t == "Int" and k > .8: o, f = expr(env, "Int"); return f"({s} + {o}) % 97", lambda st: rem(v + f(st), 97)
    if t == "Text" and k > .8: o, f = expr(env, "Text"); return f"({s} + {o})", lambda st: v + f(st)
    if managed(t) and t not in ("Text", "Bytes") and k > .75: o, f = expr(env, t); return f"change_{ident(t)}({o})", lambda st: change(t, f(st))
    return base
def change(t, v):
    v = copy.deepcopy(v)
    if isinstance(t, tuple):
        if t[1] == "Int": v.append(len(v)); return v
        if t[1] == "Text": v[0] += "+"; v.append("n"); return v
        v[-1] = change(t[1], v[-1]); return v
    if t == "A": v["n"] = rem(v["n"] + 1, 1000); v["t"] += "x"; v["xs"].append(v["n"]); return v
    if t == "B": v["a"] = change("A", v["a"]); v["many"][0]["xs"].append(5); v["raw"] = v["raw"] + b"\x01"; return v
    if t == "One": v["ys"].append("z"); return v
    if t == "Two": v["one"]["ys"][0] += "w"; v["f"] += 0.5; v["on"] = not v["on"]; return v
    if t == "Top": v["b"]["many"][-1] = change("A", v["b"]["many"][-1]); v["deep"][0].append(3); v["texts"].append("k"); return v
HELP = '''fn change_List_Int(l: List<Int>) -> List<Int> { return l.push(l.len) }
fn change_List_Text(l: List<Text>) -> List<Text> { var x = l x[0] += "+" x.push("n") return x }
fn change_List_List_Int(l: List<List<Int>>) -> List<List<Int>> { var x = l x[x.len - 1] = change_List_Int(x[x.len - 1]) return x }
fn change_List_A(l: List<A>) -> List<A> { let k = l.len - 1 return l.withItem(k, change_A(l[k])) }
fn change_List_One(l: List<One>) -> List<One> { var x = l x[x.len - 1] = change_One(x[x.len - 1]) return x }
fn change_A(a: A) -> A { return A { n: (a.n + 1) % 1000, t: a.t + "x", xs: a.xs.push((a.n + 1) % 1000) } }
fn change_B(b: B) -> B { var x = b x.a = change_A(x.a) x.many[0].xs.push(5) x.raw += bytes(1, 1) return x }
fn change_One(o: One) -> One { var x = o x.ys.push("z") return x }
fn change_Two(o: Two) -> Two { var x = o x.one.ys[0] += "w" x.f += 0.5 x.on = !x.on return x }
fn change_Top(o: Top) -> Top { var x = o let k = x.b.many.len - 1 x.b.many[k] = change_A(x.b.many[k]) x.deep[0].push(3) x.texts.push("k") return x }
'''
def attempt(t, n, o, b, k, failed):
    arms = [f"Ok({b}) {{ {n} = {b} }}", f"Err(e{k}) {{ {failed} }}"]; r.shuffle(arms)
    return f"match try_{ident(t)}({n}, {o}) {{ {arms[0]} {arms[1]} }}"
def tries(t): return f"fn try_{ident(t)}(v: {tn(t)}, n: Int) -> Result<{tn(t)}> {{ if n % 3 == 2 {{ return Err<{tn(t)}>(\"no\") }} return Ok(change_{ident(t)}(v)) }}\n"
CH = [("L", "Int"), ("L", "Text"), ("L", ("L", "Int")), ("L", "A"), ("L", "One"), "A", "B", "One", "Two", "Top"]
# statements return (text, function(state) -> None or "stop")
def statement(env, depth):
    k = r.random()
    if k < .5:
        p = place(env)
        if not p: return None
        name, text, steps, t = p
        if t == "Int":
            op = r.choice(["=", "+=", "-=", "*=", "%="]); o, f = expr(env, "Int")
            if op == "*=": o, f = "3", lambda st: 3
            if op == "%=": o, f = "7", lambda st: 7
            def go(st):
                path = resolve(st, name, steps); new = f(st); old = get2(st, name, path)
                val = {"=": new, "+=": old + new, "-=": old - new, "*=": old * 3, "%=": int(abs(old) % 7) * (1 if old >= 0 else -1)}[op]
                put(st, name, path, val)
            return f"{text} {op} {o} if {text} > 100000 || {text} < -100000 {{ {text} = 1 }}", lambda st: (go(st), clamp(st, name, steps))[0]
        if t == "Bool": o, f = expr(env, "Bool"); return f"{text} = {o}", setter(name, steps, f)
        if t == "Float":
            op = r.choice(["=", "+=", "-="]); s, v = value("Float")
            def go(st): path = resolve(st, name, steps); old = get2(st, name, path); put(st, name, path, {"=": v, "+=": old + v, "-=": old - v}[op])
            return f"{text} {op} {s}", go
        if t == "Text":
            op = r.choice(["=", "+=", "same"]); o, f = expr(env, "Text")
            if op == "same": return f'{text} = {text} + "q"', lambda st: put(st, name, resolve(st, name, steps), get(st, name, steps) + "q")
            def go(st): path = resolve(st, name, steps); new = f(st); put(st, name, path, new if op == "=" else get2(st, name, path) + new)
            return f"{text} {op} {o}", go
        if t == "Bytes":
            o = r.random(); v = r.randrange(0, 50)
            if o < .4:
                def go(st): path = resolve(st, name, steps); b = bytearray(get2(st, name, path)); b[len(b) - 1] = v; put(st, name, path, bytes(b))
                return f"{text}[{text}.len - 1] = {v}", go
            if o < .6:
                def go(st): path = resolve(st, name, steps); b = bytearray(get2(st, name, path)); b[0] = b[0] % 100; b[0] += v; put(st, name, path, bytes(b))
                return f"{text}[0] = {text}[0] % 100 {text}[0] += {v}", go
            s, w = value("Bytes")
            if o < .8: return f"{text} = {s}", lambda st: put(st, name, resolve(st, name, steps), w)
            def go(st): path = resolve(st, name, steps); b = get2(st, name, path); put(st, name, path, b[:200] + w)
            return f"{text} = {text}.take(200) {text} += {s}", go
        if isinstance(t, tuple) and r.random() < .55:
            o, f = expr(env, t[1])
            def go(st): path = resolve(st, name, steps); new = f(st); get2(st, name, path).append(new)
            return (f"{text}.push({o})" if r.random() < .6 else f"{text} = {text}.push({o})"), go
        if r.random() < .5 and "%" not in text or r.random() < .2:
            def go(st): path = resolve(st, name, steps); put(st, name, path, change(t, get2(st, name, path)))
            return f"{text} = change_{ident(t)}({text})", go
        o, f = expr(env, t); return f"{text} = {o}", setter(name, steps, f)
    if k < .56:
        # A part leaves its place, changes and goes back, with other statements between.
        p = place(env)
        if not p or p[3] not in CH: return None
        name, text, steps, t = p; mine = env.new(t, True); between = block(env, depth + 1, r.randrange(0, 3)) if depth < 3 else ("", lambda st: None)
        def go(st):
            st[mine] = copy.deepcopy(get(st, name, steps))
            if between[1](st) == "stop": return "stop"
            st[mine] = change(t, st[mine]); put(st, name, resolve(st, name, steps), copy.deepcopy(st[mine]))
        return f"var {mine} = {text}\n{between[0]}\n{mine} = change_{ident(t)}({mine}) {text} = {mine}", go
    if k < .62:
        t = r.choice(CH + ["Text", "Bytes"]); o, f = expr(env, t); w = r.random() < .6; name = env.new(t, w)
        def go(st): st[name] = f(st)
        return f"{'var' if w else 'let'} {name} = {o}", go
    if k < .7:
        c = [n for n, (t, w) in env.v.items() if w and isinstance(t, tuple) and t in CH and managed(t[1]) and t[1] != "Text"]
        if not c: return None
        n = r.choice(c); t = env.v[n][0]; ix = r.choice(["0", "last"])
        def go(st): i = 0 if ix == "0" else len(st[n]) - 1; st[n][i] = change(t[1], st[n][i])
        if ix == "0": return f"{n} = {n}.withItem(0, change_{ident(t[1])}({n}[0]))", go
        env.n += 1; return f"let k{env.n} = {n}.len - 1 {n} = {n}.withItem(k{env.n}, change_{ident(t[1])}({n}[k{env.n}]))", go
    if k < .78:
        c = [n for n, (t, w) in env.v.items() if w and t in CH]
        if not c: return None
        n = r.choice(c); t = env.v[n][0]; env.n += 1; b = f"m{env.n}"; o, f = expr(env, "Int"); form = r.randrange(3)
        if form == 0:
            def go(st): st[n] = st[n] if rem(f(st), 3) == 2 else change(t, st[n])
            return attempt(t, n, o, b, env.n, ""), go
        if form == 1:
            s, v = value(t)
            def go(st): st[n] = copy.deepcopy(v) if rem(f(st), 3) == 2 else change(t, st[n])
            return attempt(t, n, o, b, env.n, f"{n} = {s}"), go
        def go(st):
            if rem(f(st), 3) == 2: st["stopped"] = True; return "stop"
            st[n] = change(t, st[n])
        return attempt(t, n, o, b, env.n, 'return "stopped"'), go
    if depth < 3:
        saved = dict(env.v); loops = list(env.loops)
        if k < .89:
            env.n += 1; x = f"i{env.n}"; n = r.randrange(1, 5); env.loops.append(x); env.v[x] = ("Int", False); body = block(env, depth + 1, r.randrange(1, 5)); env.v = saved; env.loops = loops
            out = r.random() < .2; o, f = ("", None)
            if out: o = f" if {x} == 1 {{ break }}"
            def go(st):
                for i in range(n):
                    st[x] = i
                    if body[1](st) == "stop": return "stop"
                    if out and i == 1: break
            return f"for {x} in 0..{n} {{ {body[0]}{o} }}", go
        o, f = expr(env, "Int"); a = block(env, depth + 1, r.randrange(1, 4)); env.v = dict(saved); b = block(env, depth + 1, r.randrange(0, 4)); env.v = saved
        return f"if {o} % 2 == 0 {{ {a[0]} }} else {{ {b[0]} }}", lambda st: (a if math_even(f(st)) else b)[1](st)
    return None
def math_even(v): return v % 2 == 0
def clamp(st, name, steps):
    path = resolve(st, name, steps); v = get2(st, name, path)
    if v > 100000 or v < -100000: put(st, name, path, 1)
def get2(st, name, path):
    v = st[name]
    for i in path: v = v[i]
    return v
def setter(name, steps, f):
    def go(st): path = resolve(st, name, steps); new = f(st); put(st, name, path, new)
    return go
def block(env, depth, n):
    out = []
    for _ in range(n):
        s = statement(env, depth)
        if s: out.append(s)
    def go(st):
        for _, f in out:
            if f(st) == "stop": return "stop"
    return "\n".join(s for s, _ in out), go
def show_py(t, v):
    if t == "Int": return str(v)
    if t == "Bool": return "T" if v else "F"
    if t == "Float": return str(int(v * 4))
    if t == "Text": return "'" + v + "'"
    if t == "Bytes": return "<" + "".join(f"{b}." for b in v) + ">"
    if isinstance(t, tuple): return "[" + "".join(show_py(t[1], x) + "," for x in v) + "]"
    return "{" + "".join(show_py(ft, v[f]) + ";" for f, ft in REC[t]) + "}"
SH = {"Int": "intText(%s)", "Bool": "showBool(%s)", "Float": "showFloat(%s)", "Text": '"\'" + %s + "\'"', "Bytes": "showBytes(%s)"}
def shown(t, x): return SH[t] % x if t in SH else f"show_{ident(t)}({x})"
SHOW = '''fn showBool(b: Bool) -> Text { if b { return "T" } return "F" }
fn showFloat(f: Float) -> Text { match tryToInt(f * 4.0) { Ok(n) { return intText(n) } Err(e) { return e } } }
fn showBytes(b: Bytes) -> Text { var o = "<" for x in b { o += intText(x) + "." } return o + ">" }
''' + "".join(f"fn show_{ident(t)}(v: {tn(t)}) -> Text {{ var o = \"[\" for x in v {{ o += {shown(t[1], 'x')} + \",\" }} return o + \"]\" }}\n" for t in CH if isinstance(t, tuple)) + "".join(f"fn show_{t}(v: {t}) -> Text {{ return \"{{\" + " + " + ".join(f"{shown(ft, 'v.' + f)} + \";\"" for f, ft in REC[t]) + " + \"}\" }\n" for t in REC)
HEAD = "".join(f"record {n} {{ " + " ".join(f"{f}: {tn(t)}" for f, t in fs) + " }\n" for n, fs in REC.items()) + HELP + "".join(tries(t) for t in CH) + SHOW
def program():
    env = Env(); lines, first = [], []
    for t in r.sample(CH, 4) + ["Top"]:
        s, v = value(t); name = env.new(t, True); lines.append(f"var {name} = {s}"); first.append((name, v))
    body = block(env, 0, r.randrange(6, 22)); keep = list(env.v.items())
    tail = "return " + " + \"|\" + ".join(shown(t, n) for n, (t, w) in keep)
    text = HEAD + "fn work() -> Text {\n" + "\n".join(lines) + "\n" + body[0] + "\n" + tail + "\n}\nfn main() uses console { print(work()) print(memoryLive()) }\n"
    st = {n: copy.deepcopy(v) for n, v in first}
    end = body[1](st); want = "stopped" if end == "stop" else "|".join(show_py(t, st[n]) for n, (t, w) in keep)
    return text, want
end = time.time() + secs; n = bad = skipped = copied = 0; reasons = {}
while time.time() < end:
    state = r.getstate()
    try: text, want = program(); text = quiet(text)
    except (RecursionError, OverflowError): skipped += 1; continue
    if len(want) > 200000: skipped += 1; continue
    p = W + f"p{n % 8}"; open(p + ".duo", "w").write(text); b = subprocess.run([D, "build", p + ".duo", "-o", p], capture_output=True, text=True)
    if b.returncode: m = b.stderr.strip()[-160:]; key = " ".join(m.split()[1:9]); reasons[key] = reasons.get(key, 0) + 1; open(W + "rejected.duo", "w").write(text); n += 1; continue
    x = subprocess.run([p], capture_output=True, text=True, timeout=60); n += 1
    if x.returncode or x.stdout != want + "\n0\n":
        bad += 1; open(W + f"bad{bad}.duo", "w").write(text); open(W + f"bad{bad}.want", "w").write(want + "\n0\n"); open(W + f"bad{bad}.got", "w").write(x.stdout + x.stderr)
        if bad >= 5: break
print(f"{n} programs, {bad} wrong, {len(reasons)} rejected", *reasons, f"see {folder}" if bad or reasons else "")
if not options.keep and not bad and not reasons:
    for name in os.listdir(folder): os.unlink(W + name)
    os.rmdir(folder)
sys.exit(bool(bad or reasons))
