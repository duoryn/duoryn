#!/usr/bin/env python3
"""Compare std/quantum.duo and the digests of SHA-3 with others.

Keys from random secrets, wrapped secrets from random noise and what the owner
of the key makes of them have to be the same bytes, also for wrapped secrets
that were altered on the way. The answers come from the model in tests/mlkem.py,
and OpenSSL checks the model where it has version 3.5 or later. That version
also compares keys and signatures of ML-DSA-65 and ML-DSA-87, right ones and
altered ones. Every second round takes the strongest level of both.
Run: python3 tests/quantum_fuzz.py --seed 1 --seconds 30
"""
import argparse, base64, collections, concurrent.futures, hashlib, json, os, random, subprocess, sys, tempfile, threading, time
from pathlib import Path

import mlkem

SOURCE = '''use crypto
use quantum

record Question { op: Text, a: Text = "", b: Text = "", c: Text = "", n: Int = 0 }

fn raw(text: Text) -> Bytes { return fromBase64(text).getOr(bytes(0)) }

fn told(r: Result<Bytes>) -> Text {
    match r {
        Ok(data) { return "ok " + base64(data) }
        Err(reason) { return "no " + reason }
    }
}

fn wrapped(key: Bytes, noise: Bytes, strong: Bool) -> Result<Bytes> {
    let w = if strong { mlkem1024Wrap(key, noise)? } else { mlkemWrap(key, noise)? }
    return Ok(w.shared + w.sent)
}

fn answer(q: Question) -> Text {
    if q.op == "key" { return told(mlkemKey(raw(q.a))) }
    if q.op == "wrap" { return told(wrapped(raw(q.a), raw(q.b), false)) }
    if q.op == "key-1024" { return told(mlkem1024Key(raw(q.a))) }
    if q.op == "wrap-1024" { return told(wrapped(raw(q.a), raw(q.b), true)) }
    if q.op == "open-1024" { return told(mlkem1024Open(raw(q.a), raw(q.b))) }
    if q.op == "sign-key-87" { return told(mldsa87Key(raw(q.a))) }
    if q.op == "sign-87" { return told(mldsa87Sign(raw(q.a), raw(q.b))) }
    if q.op == "signed-87" { return if mldsa87Signed(raw(q.a), raw(q.b), raw(q.c)) { "ok yes" } else { "no" } }
    if q.op == "open" { return told(mlkemOpen(raw(q.a), raw(q.b))) }
    if q.op == "sign-key" { return told(mldsaKey(raw(q.a))) }
    if q.op == "sign" { return told(mldsaSign(raw(q.a), raw(q.b))) }
    if q.op == "signed" { return if mldsaSigned(raw(q.a), raw(q.b), raw(q.c)) { "ok yes" } else { "no" } }
    if q.op == "sha3-256" { return told(Ok(sponge(136, 6, raw(q.a), 32))) }
    if q.op == "sha3-512" { return told(Ok(sponge(72, 6, raw(q.a), 64))) }
    if q.op == "shake-128" { return told(Ok(sponge(168, 31, raw(q.a), q.n))) }
    if q.op == "shake-256" { return told(Ok(sponge(136, 31, raw(q.a), q.n))) }
    return "unknown " + q.op
}

fn main() uses console, input, clock {
    let first = unixMillis()
    let key = mlkemKey(bytes(64, 1)).getOr(bytes(0))
    let sent = mlkemWrap(key, bytes(32, 2)).getOr(WrappedSecret { sent: bytes(0), shared: bytes(0) }).sent
    for _i in 0..200 { let _shared = mlkemOpen(bytes(64, 1), sent) }
    print(intText((unixMillis() - first) * 5))
    while true {
        match readLine() {
            Ok(line) {
                if line == None { return }
                match fromJson<Question>(line.getOr("")) {
                    Ok(q) { print(answer(q)) }
                    Err(reason) { print(reason) }
                }
            }
            Err(reason) { print(reason) return }
        }
    }
}
'''
# Signs with a limit that is a little too high, so that some signatures break one rule and no other.
CARELESS = '''use crypto
use ./careless

fn main() uses console { for i in 0..40 { match mldsaSign(bytes(32, 5), intText(i).asBytes()) { Ok(seal) { print(base64(seal)) } Err(reason) { print(reason) } } } }
'''
b64 = lambda data: base64.b64encode(data).decode()
options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=30)
options = options.parse_args()
root, DUO = Path(__file__).resolve().parents[1], os.environ.get("DUORYN", Path(__file__).resolve().parents[1] / "duoryn")
count, wrong, lock = collections.Counter(), [], threading.Lock()


def openssl(folder, *args):
    done = subprocess.run(["openssl", *map(str, args)], cwd=folder, capture_output=True)
    if done.returncode: raise SystemExit(f"openssl {args[0]} failed: {done.stderr.decode()[:300]}")
    return done.stdout


OPENSSL = b"ML-KEM-768" in subprocess.run(["openssl", "list", "-kem-algorithms"], capture_output=True).stdout


def checked(folder, k, secret, noise, key, sent, others):
    """Whether OpenSSL gets the same key and the same shared bytes as the model."""
    openssl(folder, "genpkey", "-algorithm", f"ML-KEM-{256 * k}", "-pkeyopt", "hexseed:" + secret.hex(), "-out", "key.pem")
    public = openssl(folder, "pkey", "-in", "key.pem", "-pubout", "-outform", "DER")
    (folder / "pub.der").write_bytes(public)
    openssl(folder, "pkeyutl", "-encap", "-inkey", "pub.der", "-pubin", "-pkeyopt", "hexikme:" + noise.hex(), "-out", "sent", "-secret", "shared")
    right = public[-len(key):] == key and (folder / "sent").read_bytes() == sent
    for data, shared in others:
        (folder / "other").write_bytes(data)
        openssl(folder, "pkeyutl", "-decap", "-inkey", "key.pem", "-in", "other", "-secret", "back")
        right = right and (folder / "back").read_bytes() == shared
    return right


def signatures(folder, rng, same, strong):
    name, end = ("ML-DSA-87", "-87") if strong else ("ML-DSA-65", "")
    # Bytes of a key, of the part in front of the hints, and of all, then the most hints there can be.
    keys, front, whole, most = (2592, 4544, 4627, 75) if strong else (1952, 3248, 3309, 55)
    secret, text = rng.randbytes(32), rng.randbytes(rng.choice([1, 2, 32, 136, 5000]))
    openssl(folder, "genpkey", "-algorithm", name, "-pkeyopt", "hexseed:" + secret.hex(), "-out", "sign.pem")
    public = openssl(folder, "pkey", "-in", "sign.pem", "-pubout", "-outform", "DER")
    (folder / "text").write_bytes(text)
    openssl(folder, "pkeyutl", "-sign", "-rawin", "-inkey", "sign.pem", "-in", "text", "-pkeyopt", "deterministic:1", "-out", "seal")
    seal, key = (folder / "seal").read_bytes(), public[-keys:]
    same("sign-key" + end, key, secret)
    same("sign" + end, seal, secret, text)
    for n in range(7):
        k, m, s = bytearray(key), bytearray(text), bytearray(seal)
        # The hints at the end have more than one way to be wrong.
        count, first = s[-1], s[front + most]
        if n == 1: k[rng.randrange(keys)] ^= 1 << rng.randrange(8)
        elif n == 2: m[rng.randrange(len(m))] ^= 1 << rng.randrange(8)
        elif n == 3: s[rng.randrange(front)] ^= 1 << rng.randrange(8)
        elif n == 4: s[rng.randrange(front, whole)] = rng.randrange(256)
        elif n == 5 and count < most: s[rng.randrange(front + count, front + most)] = rng.randrange(1, 256)
        elif n == 6 and first > 1:
            at = front + rng.randrange(first - 1)
            s[at], s[at + 1] = (s[at + 1], s[at]) if rng.random() < .5 else (s[at], s[at])
        (folder / "public.der").write_bytes(public[:-keys] + k)
        (folder / "text").write_bytes(m)
        (folder / "seal").write_bytes(s)
        done = subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", "public.der", "-in", "text", "-sigfile", "seal"], cwd=folder, capture_output=True)
        same("signed" + end, "ok yes" if done.returncode == 0 else "no", bytes(k), bytes(m), bytes(s))
    same("signed" + end, "no", key, text, seal[:-1])


def worker(number, top, end):
    rng, folder = random.Random(f"{options.seed}-{number}"), Path(top) / str(number)
    folder.mkdir()
    app = subprocess.Popen([Path(top) / "app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    pause = int(app.stdout.readline())

    def same(op, want, a=b"", b=b"", c=b"", n=0):
        asked = json.dumps({"op": op, "a": b64(a), "b": b64(b), "c": b64(c), "n": n})
        app.stdin.write(asked + "\n")
        app.stdin.flush()
        got, want = app.stdout.readline().rstrip("\n"), want if isinstance(want, str) else "ok " + b64(want)
        with lock:
            count[op if want[:2] == "ok" else op + " refused"] += 1
            if got != want: wrong.append(f"{op}: got {got[:120]!r} instead of {want[:120]!r} for {asked[:400]}")

    if number == 0:
        code = (root / "std/quantum.duo").read_text()
        rule = "if dsaLargest(z) >= 524288 - reach { fits = false }"
        if code.count(rule) != 1: raise SystemExit("std/quantum.duo has another rule for the size of a signature now")
        (folder / "careless.duo").write_text(code.replace(rule, rule.replace("- reach", "- 88")))
        (folder / "app.duo").write_text(CARELESS)
        done = subprocess.run([DUO, "run", folder / "app.duo"], capture_output=True, text=True)
        if done.returncode: raise SystemExit(done.stderr)
        app.stdin.write(json.dumps({"op": "sign-key", "a": b64(b"\5" * 32)}) + "\n")
        app.stdin.flush()
        key, bad = base64.b64decode(app.stdout.readline()[3:]), 0
        for i, line in enumerate(done.stdout.split()):
            seal = base64.b64decode(line)
            numbers = [524288 - (int.from_bytes(seal[48:3248], "little") >> 20 * n & 1048575) for n in range(1280)]
            wide = max(map(abs, numbers)) >= 524092
            bad += wide
            same("signed", "no" if wide else "ok yes", key, str(i).encode(), seal)
        if not 5 < bad < 35: wrong.append(f"{bad} signatures of 40 break the rule for the size")
    round = number
    while time.monotonic() < end and not wrong:
        round += 1
        k, level = (4, "-1024") if round % 2 else (3, "")
        secret, noise = rng.randbytes(64), rng.randbytes(32)
        key = mlkem.pair(secret, k)[0]
        sent, shared = mlkem.wrap(key, noise)
        others = [(sent, shared)]
        same("key" + level, key, secret)
        same("wrap" + level, shared + sent, key, noise)
        same("open" + level, shared, secret, sent)
        for _ in range(3):
            other = bytearray(sent)
            for _ in range(rng.choice([1, 1, 5])): other[rng.randrange(len(sent))] ^= 1 << rng.randrange(8)
            if rng.random() < .1: other = rng.randbytes(len(sent))
            back = mlkem.unwrap(secret, bytes(other), k)
            others.append((bytes(other), back))
            with lock: count["altered"] += back != shared
            same("open" + level, back, secret, bytes(other))
        if OPENSSL:
            right = checked(folder, k, secret, noise, key, sent, others)
            with lock:
                count["model checked with OpenSSL"] += 1
                if not right: wrong.append(f"the model and OpenSSL differ for {secret.hex()} {noise.hex()}")
            signatures(folder, rng, same, k == 4)
        # A number of the key that is 3329 or more, at any of its places.
        bad, place = bytearray(key), rng.randrange(256 * k)
        wide, at = rng.randrange(3329, 4096), 3 * (place // 2)
        if place % 2: bad[at + 1], bad[at + 2] = bad[at + 1] % 16 + wide % 16 * 16, wide // 16
        else: bad[at], bad[at + 1] = wide % 256, bad[at + 1] // 16 * 16 + wide // 256
        same("wrap" + level, "no the public key of ML-KEM is damaged", bytes(bad), noise)
        same("wrap" + level, f"no a public key of ML-KEM-{256 * k} has {len(key)} bytes, found {len(key) - 1}", key[:-1], noise)
        same("open" + level, f"no a wrapped secret of ML-KEM-{256 * k} has {len(sent)} bytes, found {len(sent) + 1}", secret, sent + b"\0")
        for _ in range(20):
            data, size = rng.randbytes(rng.choice([0, 1, 7, 8, 71, 72, 135, 136, 137, 167, 168, 169, rng.randrange(3000)])), rng.choice([1, 32, 136, 168, 169, rng.randrange(1, 2000)])
            same("sha3-256", hashlib.sha3_256(data).digest(), data)
            same("sha3-512", hashlib.sha3_512(data).digest(), data)
            same("shake-128", hashlib.shake_128(data).digest(size), data, n=size)
            same("shake-256", hashlib.shake_256(data).digest(size), data, n=size)
    app.stdin.close()
    if app.wait(timeout=20): wrong.append(f"the program ended with {app.returncode}")
    return pause


with tempfile.TemporaryDirectory() as top:
    (Path(top) / "app.duo").write_text(SOURCE)
    done = subprocess.run([DUO, "build", Path(top) / "app.duo", "-o", Path(top) / "app"], capture_output=True, text=True)
    if done.returncode: sys.exit(done.stderr)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        end = time.monotonic() + options.seconds
        pauses = list(pool.map(lambda n: worker(n, top, end), range(4)))
for line in wrong[:5]: print("WRONG", line)
if not count["altered"]: wrong.append("no wrapped secret was altered")
print(f"quantum seed {options.seed}: {sum(count.values()) - count['altered']} compared, {len(wrong)} wrong, {min(pauses)} us to open a wrapped secret, " + ", ".join(f"{k} {n}" for k, n in sorted(count.items())))
sys.exit(bool(wrong))
