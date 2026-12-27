#!/usr/bin/env python3
"""Compare the signatures, key files and derived keys of std/crypto.duo with OpenSSL.

Ed25519, P-256 and RSA signatures must be the same bytes as those of OpenSSL,
and each side has to accept those of the other. Altered signatures, keys and
messages must get the same answer from both. Damaged key files have to give a
reason or a key that works, since only the parts that a signature needs are read.
Run: python3 tests/sign_fuzz.py --seed 1 --seconds 30
"""
import argparse, base64, collections, hashlib, hmac, json, random, struct, subprocess, sys, tempfile, time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa, x25519
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SOURCE = '''use crypto

record Question { op: Text, a: Text = "", b: Text = "", c: Text = "", n: Int = 0 }

fn raw(text: Text) -> Bytes { return fromBase64(text).getOr(bytes(0)) }

fn told(r: Result<Bytes>) -> Text {
    match r {
        Ok(data) { return "ok " + base64(data) }
        Err(reason) { return "no " + reason.lines().join(" ") }
    }
}

fn signed(pem: Text, message: Bytes) -> Result<Bytes> {
    let key = privateKey(pem)?
    return signWith(key, message)
}

fn half(pem: Text) -> Result<Bytes> {
    let key = privateKey(pem)?
    let text = publicJson(key, "one")?
    return Ok(text.asBytes())
}

fn answer(q: Question) -> Text {
    if q.op == "ed-key" { return told(ed25519Key(raw(q.a))) }
    if q.op == "ed-sign" { return told(ed25519Sign(raw(q.a), raw(q.b))) }
    if q.op == "ed-check" { return if ed25519Signed(raw(q.a), raw(q.b), raw(q.c)) { "yes" } else { "no" } }
    if q.op == "p-key" { return told(p256Key(raw(q.a))) }
    if q.op == "p-sign" { return told(p256Sign(raw(q.a), raw(q.b))) }
    if q.op == "p-check" { return if p256Signed(raw(q.a), raw(q.b), raw(q.c)) { "yes" } else { "no" } }
    if q.op == "pem" { return told(signed(q.a, raw(q.b))) }
    if q.op == "half" { return told(half(q.a)) }
    if q.op == "x-key" { return told(exchangeKey(raw(q.a))) }
    if q.op == "x-shared" { return told(sharedSecret(raw(q.a), raw(q.b))) }
    if q.op == "hkdf" { return told(hkdfSha256(raw(q.a), raw(q.b), q.c, q.n)) }
    if q.op == "long" { return told(Ok(sha512(raw(q.a)) + hmacSha512(raw(q.b), raw(q.a)))) }
    if q.op == "code" { return loginCode(raw(q.a), q.n) + " " + base32(raw(q.a)) }
    if q.op == "code-check" { return toJson(loginCodeStep(raw(q.a), q.b, q.n, parseInt(q.c).getOr(0))) }
    return "unknown " + q.op
}

fn main() uses console, input {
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
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
L = 2**252 + 27742317777372353535851937790883648493
RAW = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)
POINT = (serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
PLAIN = serialization.NoEncryption()
b64 = lambda data: base64.b64encode(data).decode()

options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=30)
options = options.parse_args()
rng, root = random.Random(options.seed), Path(__file__).resolve().parents[1]
count, wrong = collections.Counter(), []


def holds(check):
    try: check(); return True
    except (InvalidSignature, ValueError): return False


def altered(data):
    """The same bytes with one small change, or almost none."""
    data = bytearray(data)
    how = rng.random()
    if how < .7 and data: data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
    elif how < .8: return bytes(data[:-1])
    elif how < .9: return bytes(data) + b"\0"
    else: return bytes(rng.randrange(256) for _ in data) if rng.random() < .5 else bytes(len(data))
    return bytes(data)


def scalar():
    """A secret for P-256, often close to a limit."""
    return rng.choice([rng.randrange(1, ORDER), rng.randrange(1, 9), ORDER - rng.randrange(1, 9), 1 << rng.randrange(255)])


def p256_seal(secret, text):
    """The signature of RFC 6979, whose second secret number comes from the first and the digest."""
    digest = hashlib.sha256(text).digest()
    known = secret.to_bytes(32, "big") + (int.from_bytes(digest, "big") % ORDER).to_bytes(32, "big")
    mac = lambda key, data: hmac.digest(key, data, "sha256")
    key = mac(bytes(32), b"\1" * 32 + b"\0" + known)
    value = mac(key, b"\1" * 32)
    key = mac(key, value + b"\1" + known)
    value = mac(key, mac(key, value))
    once = int.from_bytes(value, "big")
    r = ec.derive_private_key(once, ec.SECP256R1()).public_key().public_numbers().x % ORDER
    return r, pow(once, -1, ORDER) * (int.from_bytes(digest, "big") + r * secret) % ORDER


P = 2**256 - 2**224 + 2**192 + 2**96 - 1
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
BASE = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def plus(a, b):
    """The sum of two points of P-256, where None is zero."""
    if a is None or b is None: return a or b
    if a[0] == b[0] and (a[1] + b[1]) % P == 0: return None
    slope = (3 * a[0] ** 2 - 3) * pow(2 * a[1], -1, P) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    x = (slope * slope - a[0] - b[0]) % P
    return x, (slope * (a[0] - x) - a[1]) % P


def times(n, point):
    out = None
    for bit in bin(n)[2:]:
        out = plus(out, out)
        if bit == "1": out = plus(out, point)
    return out


def rare_seal(text):
    """A key and a right signature whose point has an x from the order of the curve on. No signer meets that by chance."""
    while True:
        x = ORDER + rng.randrange(1, P - ORDER)
        y = pow(x**3 - 3 * x + B, (P + 1) // 4, P)
        if y * y % P == (x**3 - 3 * x + B) % P: break
    r, s, z = x - ORDER, rng.randrange(1, ORDER), int.from_bytes(hashlib.sha256(text).digest(), "big")
    key = times(pow(r, -1, ORDER), plus(times(s, (x, y)), times(-z % ORDER, BASE)))
    return b"\4" + b"".join(n.to_bytes(32, "big") for n in key), *((n.to_bytes(32, "big") + s.to_bytes(32, "big")) for n in (r, x))


def message(): return rng.randbytes(rng.choice([0, 1, 31, 32, 63, 64, 111, 112, 127, 128, rng.randrange(5000)]))


def short_key(key):
    """The same primes with another public number, so that the secret one has fewer bytes than the modulus."""
    n = key.private_numbers()
    whole, e = (n.p - 1) * (n.q - 1), 3
    while True:
        try: d = pow(e, -1, whole)
        except ValueError: d = whole
        if d.bit_length() <= key.key_size - 8: break
        e += 2
    public = rsa.RSAPublicNumbers(e, n.public_numbers.n)
    return rsa.RSAPrivateNumbers(n.p, n.q, d, rsa.rsa_crt_dmp1(d, n.p), rsa.rsa_crt_dmq1(d, n.q), rsa.rsa_crt_iqmp(n.p, n.q), public).private_key()


rsa_keys = [rsa.generate_private_key(65537, size) for size in (2048, 2048, 3072, 4096)]
rsa_keys.append(short_key(rsa_keys[0]))
# A few points of small order and numbers above the field, which a careless check mixes up.
ODD_KEYS = [bytes(32), b"\1" + bytes(31), bytes.fromhex("ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"),
            bytes.fromhex("edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"), bytes.fromhex("eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"),
            bytes.fromhex("26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05"), bytes.fromhex("c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a"),
            b"\1" + bytes(30) + b"\x80", b"\xff" * 32]

with tempfile.TemporaryDirectory() as folder:
    source = Path(folder) / "app.duo"
    source.write_text(SOURCE)
    done = subprocess.run([root / "duoryn", "build", source, "-o", Path(folder) / "app"], capture_output=True, text=True)
    if done.returncode: sys.exit(done.stderr)
    app = subprocess.Popen([Path(folder) / "app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def ask(op, a=b"", b=b"", c=b"", n=0):
        asked = json.dumps({"op": op, **{k: v if isinstance(v, str) else b64(v) for k, v in (("a", a), ("b", b), ("c", c))}, "n": n})
        app.stdin.write(asked + "\n")
        app.stdin.flush()
        return asked, app.stdout.readline().rstrip("\n")

    def same(op, want, *args, **more):
        asked, got = ask(op, *args, **more)
        count[op] += 1
        want = want if isinstance(want, str) else "ok " + b64(want)
        if got != want: wrong.append(f"{op}: got {got[:300]!r} instead of {want[:300]!r} for {asked[:700]}")

    end = time.monotonic() + options.seconds
    while time.monotonic() < end and len(wrong) < 5:
        text = message()
        # Ed25519: the key, the signature and the check, also of altered ones.
        secret = rng.randbytes(32)
        own = ed25519.Ed25519PrivateKey.from_private_bytes(secret)
        key, seal = own.public_key().public_bytes(*RAW), own.sign(text)
        same("ed-key", key, secret)
        same("ed-sign", seal, secret, text)
        tries = [(key, text, seal), (altered(key), text, seal), (key, altered(text), seal), (key, text, altered(seal)),
                 (key, text, seal[:32] + (int.from_bytes(seal[32:], "little") + L).to_bytes(32, "little")), (rng.choice(ODD_KEYS), text, rng.choice(ODD_KEYS) + bytes(32)),
                 (rng.choice(ODD_KEYS), text, rng.choice(ODD_KEYS) + rng.randrange(L).to_bytes(32, "little"))]
        for k, m, s in tries:
            right = len(k) == 32 and holds(lambda: ed25519.Ed25519PublicKey.from_public_bytes(k).verify(s, m))
            # OpenSSL reads a y above the field and a zero with a sign. RFC 8032, section 5.1.3, refuses both.
            y, sign = int.from_bytes(k, "little") % 2**255, int.from_bytes(k, "little") >> 255
            if y >= 2**255 - 19 or sign and y in (1, 2**255 - 20): right = False
            count["ed right" if right else "ed refused"] += 1
            same("ed-check", "yes" if right else "no", k, m, s)
        # P-256 in the same way. The signature has two numbers of 32 bytes.
        number = scalar()
        own = ec.derive_private_key(number, ec.SECP256R1())
        key = own.public_key().public_bytes(*POINT)
        r, s = p256_seal(number, text)
        seal = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        same("p-key", key, number.to_bytes(32, "big"))
        same("p-sign", seal, number.to_bytes(32, "big"), text)
        if rng.random() < .1:
            rare, first, second = rare_seal(text)
            same("p-check", "yes", rare, text, first)
            same("p-check", "no", rare, text, second)
        for k, m, z in [(key, text, seal), (altered(key), text, seal), (key, altered(text), seal), (key, text, altered(seal)), (key, text, seal[:32] + (ORDER - s).to_bytes(32, "big"))]:
            right = len(z) == 64 and len(k) == 65 and holds(lambda: ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), k).verify(
                encode_dss_signature(int.from_bytes(z[:32], "big"), int.from_bytes(z[32:], "big")), m, ec.ECDSA(hashes.SHA256())))
            count["p right" if right else "p refused"] += 1
            same("p-check", "yes" if right else "no", k, m, z)
        bad = rng.choice([0, ORDER, ORDER + 1, 2**256 - 1]).to_bytes(32, "big")
        same("p-sign", "no this number is outside of the secrets of P-256, take 32 random bytes", bad, text)
        # Key files of every kind and form.
        kind = rng.choice(["rsa", "ec", "ed"])
        own = {"rsa": rng.choice(rsa_keys), "ec": own, "ed": ed25519.Ed25519PrivateKey.from_private_bytes(secret)}[kind]
        form = serialization.PrivateFormat.PKCS8 if kind == "ed" or rng.random() < .5 else serialization.PrivateFormat.TraditionalOpenSSL
        pem = own.private_bytes(serialization.Encoding.PEM, form, PLAIN).decode()
        if rng.random() < .3: pem = "some words before it\n" + pem.replace("\n", "\r\n")
        seal = own.sign(text, padding.PKCS1v15(), hashes.SHA256()) if kind == "rsa" else own.sign(text) if kind == "ed" else seal
        same("pem", seal, pem, text)
        count[f"pem {kind} {form.name}"] += 1
        asked, got = ask("half", pem)
        web = json.loads(base64.b64decode(got[3:])) if got.startswith("ok ") else {}
        whole = lambda name: base64.urlsafe_b64decode(web.get(name, "") + "==")
        if kind == "rsa":
            numbers = own.public_key().public_numbers()
            fits = web.get("alg") == "RS256" and (int.from_bytes(whole("n"), "big"), int.from_bytes(whole("e"), "big")) == (numbers.n, numbers.e)
        elif kind == "ed": fits = web.get("alg") == "EdDSA" and whole("x") == own.public_key().public_bytes(*RAW)
        else: fits = web.get("alg") == "ES256" and b"\4" + whole("x") + whole("y") == own.public_key().public_bytes(*POINT)
        count["half"] += 1
        if not fits: wrong.append(f"half: {got[:300]} for {pem}")
        # A damaged file: the answer is a reason or a signature of whatever key it holds now.
        lines = pem.replace("\r", "").split("\n")
        body = bytearray(base64.b64decode("".join(l for l in lines if l and "-" not in l and " " not in l)))
        for _ in range(rng.randrange(1, 4)): body[rng.choice([rng.randrange(len(body)), rng.randrange(min(40, len(body)))])] = rng.randrange(256)
        head = next(l for l in lines if "BEGIN" in l)
        broken = f"{head}\n{b64(bytes(body[:rng.randrange(1, len(body) + 1)] if rng.random() < .2 else body))}\n{head.replace('BEGIN', 'END')}\n"
        asked, got = ask("pem", broken, text)
        count["damaged file"] += 1
        if got.startswith("ok "):
            count["damaged file with a key"] += 1
            try: other = serialization.load_pem_private_key(broken.encode(), None, unsafe_skip_rsa_key_validation=True)
            except Exception: other = None
            count["damaged file that only Duoryn reads"] += other is None
        elif not got.startswith("no ") or len(got) < 10: wrong.append(f"damaged file: {got!r} for {asked}")
        # Shared secrets, derived keys, long digests and login codes.
        mine, theirs = x25519.X25519PrivateKey.from_private_bytes(rng.randbytes(32)), x25519.X25519PrivateKey.generate()
        raw = mine.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, PLAIN)
        same("x-key", mine.public_key().public_bytes(*RAW), raw)
        same("x-shared", mine.exchange(theirs.public_key()), raw, theirs.public_key().public_bytes(*RAW))
        # Keys above the field and with the highest bit, which counts for nothing, and all of small order.
        odd = rng.choice([rng.choice(ODD_KEYS), rng.randbytes(31) + b"\xff", (2**255 - 19 + rng.randrange(19)).to_bytes(32, "little"), (2**256 - 1 - rng.randrange(19)).to_bytes(32, "little"),
                          bytes.fromhex("e0eb7a7c3b41b8ae1656e3faf19fc46ada098deb9c32b1fd866205165f49b800"), bytes.fromhex("5f9c95bca3508c24b1d0b1559c83ef5b04445cc4581c8e86d8224eddd09f1157")])
        try: want = mine.exchange(x25519.X25519PublicKey.from_public_bytes(odd))
        except ValueError: want = "no this public key gives everybody the same secret, so it is no real one"
        count["x refused"] += isinstance(want, str)
        same("x-shared", want, raw, odd)
        salt, info, size = rng.randbytes(rng.choice([0, 1, 64, 65, 200])), "".join(rng.choice("abc é") for _ in range(rng.randrange(40))), rng.choice([1, 31, 32, 33, 64, 8160, rng.randrange(1, 8161)])
        same("hkdf", HKDF(hashes.SHA256(), size, salt or None, info.encode()).derive(text), text, salt, info, size)
        same("long", hashlib.sha512(text).digest() + hmac.digest(salt, text, "sha512"), text, salt)
        when, secret = rng.randrange(2**33), rng.randbytes(rng.choice([1, 10, 20, 20, 32, 64, 65]))
        def code(at):
            digest = hmac.digest(secret, struct.pack(">Q", at // 30), "sha1")
            return "%06d" % ((struct.unpack(">I", digest[digest[19] % 16:][:4])[0] & 0x7fffffff) % 10**6)
        same("code", code(when) + " " + base64.b32encode(secret).decode().rstrip("="), secret, n=when)
        when = rng.choice([when, rng.randrange(120)])
        given = rng.choice([code(max(0, when + d)) for d in (-60, -30, 0, 30, 60)] + ["", "12345", "1234567"])
        last = rng.choice([0, 0, max(0, when // 30 + rng.randrange(-3, 3))])
        fits = [step for step in range(when // 30 - 1, when // 30 + 2) if step > last and given == code(30 * step)]
        same("code-check", str(max(fits)) if fits and len(secret) >= 10 else "null", secret, given, str(last), when)
    app.stdin.close()
    if app.wait(timeout=20): wrong.append(f"the program ended with {app.returncode}")

for line in wrong: print("WRONG", line)
print(f"signatures seed {options.seed}: {sum(count[k] for k in count if ' ' not in k)} compared, {len(wrong)} wrong, " + ", ".join(f"{k} {n}" for k, n in sorted(count.items())))
sys.exit(bool(wrong))
