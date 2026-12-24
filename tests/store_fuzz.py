#!/usr/bin/env python3
"""Compare random operations on a store with a Python dictionary.

Every step is a fresh process. Between steps the maintenance commands rewrite
the store. Run: python3 tests/store_fuzz.py --seed 1 --seconds 60
"""
import argparse, json, os, random, subprocess, sys, tempfile, time
from pathlib import Path

options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=30)
options = options.parse_args()
DUO = Path(__file__).resolve().parents[1] / "duoryn"

SOURCE = '''fn show(r: Result<Option<Text>>) uses console {
    match r { Ok(found) { match found { Some(v) { print("V " + v) } None { print("N") } } } Err(e) { print("E " + e) } }
}
fn flag(r: Result<Bool>) uses console { match r { Ok(v) { if v { print("T") } else { print("F") } } Err(e) { print("E " + e) } } }
fn list(r: Result<List<Text>>) uses console { match r { Ok(v) { print("K " + toJson(v)) } Err(e) { print("E " + e) } } }
fn main() uses args, console, database {
    let db = arg(0)
    var i = 1
    while i < argCount() {
        let op = arg(i)
        if op == "p" { flag(dbPut(db, arg(i + 1), arg(i + 2))) i += 3 }
        else if op == "g" { show(dbGet(db, arg(i + 1))) i += 2 }
        else if op == "l" { list(dbKeys(db, arg(i + 1), arg(i + 2), parseInt(arg(i + 3))?)) i += 4 }
        else if op == "r" { flag(dbReplace(db, arg(i + 1), arg(i + 2), arg(i + 3))) i += 4 }
        else if op == "d" { flag(dbDelete(db, arg(i + 1))) i += 2 }
        else if op == "c" {
            // How many keys decide, these with their texts, and the changes in the same way.
            let known = keysAt(i + 1)
            let changes = i + 2 + 3 * known.len
            if known.len == 1 && known[0] != "a" { flag(dbChange(db, known[0], textsAt(i + 1)[0], keysAt(changes), textsAt(changes))) }
            else { flag(dbChange(db, known, textsAt(i + 1), keysAt(changes), textsAt(changes))) }
            i = changes + 1 + 3 * keysAt(changes).len
        } else {
            let n = parseInt(arg(i + 1))?
            var keys = emptyList<Text>()
            var values = emptyList<Text>()
            for j in 0..n { keys.push(arg(i + 2 + 2 * j)) values.push(arg(i + 3 + 2 * j)) }
            flag(dbBatch(db, keys, values))
            i += 2 + 2 * n
        }
    }
}
fn keysAt(at: Int) -> List<Text> uses args {
    var keys = emptyList<Text>()
    for j in 0..parseInt(arg(at)).getOr(0) { keys.push(arg(at + 1 + 3 * j)) }
    return keys
}
fn textsAt(at: Int) -> List<Option<Text>> uses args {
    var texts = emptyList<Option<Text>>()
    for j in 0..parseInt(arg(at)).getOr(0) { texts.push(if arg(at + 2 + 3 * j) == "+" { Some(arg(at + 3 + 3 * j)) } else { None }) }
    return texts
}
'''
KEYS = ["a", "b", "k1", "k2", "k10", "ключ", "кл", "x" * 200, ""] + [f"n{i}" for i in range(40)]
PREFIXES = ["", "", "n", "n1", "k", "k1", "к", "x" * 199, "nothing"]
r = random.Random(options.seed)


def text():
    k = r.random()
    if k < .1: return ""
    if k < .2: return "😀" * r.randrange(1, 50)
    if k < .3: return "z" * r.randrange(1, 9000)
    return "".join(r.choice("abcxyz019 ") for _ in range(r.randrange(1, 40)))


def keys(model, prefix, after, limit):
    found = sorted((k for k in model if k.startswith(prefix) and (after == "" or k.encode() > after.encode())), key=str.encode)
    return "K " + json.dumps(found[:limit], ensure_ascii=False, separators=(",", ":"))


def step(model, exists):
    """Arguments for one process, what it has to print, and whether the store exists afterwards."""
    args, want = [], []
    for _ in range(r.randrange(1, 12)):
        key, kind = r.choice(KEYS), r.random()
        if kind < .28:
            value = text(); args += ["p", key, value]; want.append("T"); model[key] = value; exists = True
        elif kind < .5:
            args += ["g", key]; want.append("V " + model[key] if key in model else "N")
        elif kind < .62:
            prefix, after, limit = r.choice(PREFIXES), r.choice(["", r.choice(KEYS)]), r.choice([1, 2, 5, 1000])
            args += ["l", prefix, after, str(limit)]; want.append(keys(model, prefix, after, limit))
        elif kind < .76:
            old = model[key] if key in model and r.random() < .6 else text()
            value = text(); args += ["r", key, old, value]
            if model.get(key) == old: model[key] = value; want.append("T")
            else: want.append("F")
        elif kind < .84:
            known = [key] + [r.choice(KEYS) for _ in range(r.choice([0, 0, 1, 4]))]
            known = [(k, model.get(k) if r.random() < .85 else r.choice([None, text()])) for k in known]
            pairs = [(r.choice(KEYS), r.choice([None, text()])) for _ in range(r.randrange(1, 6))]
            args.append("c")
            for part in (known, pairs):
                args += [str(len(part))] + [x for k, v in part for x in ([k, "-", ""] if v is None else [k, "+", v])]
            if any(model.get(k) != v for k, v in known): want.append("F")
            else:
                for k, v in pairs:
                    if v is None: model.pop(k, None)
                    else: model[k] = v
                want.append("T"); exists = True
        elif kind < .91:
            args += ["d", key]
            want.append("T" if key in model else "F"); model.pop(key, None)
        else:
            pairs = [(r.choice(KEYS), text()) for _ in range(r.randrange(1, 6))]
            args += ["b", str(len(pairs))] + [x for pair in pairs for x in pair]
            model.update(pairs); want.append("T"); exists = True
    return args, want, exists


def maintain(db):
    """Rewrite the store with one of the maintenance commands."""
    command, new = r.choice(["backup", "recover", "verify"]), Path(f"{db}.new")
    done = subprocess.run([DUO, "db", command, db] + ([] if command == "verify" else [new]), capture_output=True, text=True)
    if done.returncode or done.stderr.strip(): return f"{command}: {done.returncode} {done.stderr[:200]}"
    if command != "verify": os.replace(new, db)
    return ""


def main():
    stores = operations = wrong = 0
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "app.duo").write_text(SOURCE)
        subprocess.run([DUO, "build", folder / "app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL)
        end = time.monotonic() + options.seconds
        while time.monotonic() < end and wrong < 3:
            stores += 1
            db, model, exists = folder / f"{stores}.db", {}, False
            for number in range(r.randrange(3, 14)):
                args, want, exists = step(model, exists)
                operations += len(want)
                done = subprocess.run([folder / "app", db, *args], capture_output=True, text=True)
                got = done.stdout.split("\n")[:-1]
                differ = [i for i, (a, b) in enumerate(zip(got, want)) if a != b]
                problem = maintain(db) if exists and r.random() < .35 else ""
                if done.returncode or len(got) != len(want) or differ or problem:
                    wrong += 1
                    i = differ[0] if differ else len(got)
                    print(f"seed {options.seed} store {stores} step {number}: {done.stderr[:200]} {problem} got {got[i:i + 1]} expected {want[i:i + 1]}")
                    break
            db.unlink(missing_ok=True)
    print(f"store shard {options.seed}: {stores} stores, {operations} operations, {wrong} wrong")
    return wrong != 0


if __name__ == "__main__": sys.exit(main())
