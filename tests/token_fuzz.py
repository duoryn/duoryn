#!/usr/bin/env python3
"""Compare verifyToken() of std/crypto.duo with a model in Python and OpenSSL.

Random tokens, key documents and rules: other algorithms and keys, claims of
wrong types, times around the limits, altered characters and signatures that
are close to right. The program has to accept the same tokens and no others.
Run: python3 tests/token_fuzz.py --seed 1 --seconds 30
"""
import argparse
import base64
import collections
import hashlib
import hmac
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

SOURCE = '''use crypto

record Question { token: Text, keys: Text, issuer: Text, audience: Text, skew: Int, now: Int, any: Bool }

fn main() uses console, input {
    while true {
        match readLine() {
            Ok(line) {
                if line == None { return }
                let q = fromJson<Question>(line.getOr("")).getOr(Question { token: "", keys: "", issuer: "", audience: "", skew: 0, now: 0, any: false })
                match verifyToken(q.token, q.keys, TokenRules { issuer: q.issuer, audience: q.audience, skew: q.skew, anyAudience: q.any }, q.now) {
                    Ok(payload) { print("ok " + base64(payload.asBytes())) }
                    Err(reason) { print("no " + reason.lines().join(" ")) }
                }
            }
            Err(reason) { print(reason) return }
        }
    }
}
'''
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")
NOW = 1790000000


def b64(data): return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unused(letter):
    """The next letter, which often differs only in bits that no byte needs."""
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    return letters[(letters.find(letter) + 1) % 64]


def number(n, size=0): return n.to_bytes(max(size, (n.bit_length() + 7) // 8), "big")


class Key:
    def __init__(self, name, secret):
        self.name, self.secret, self.rsa = name, secret, isinstance(secret, rsa.RSAPrivateKey)
        self.edwards = isinstance(secret, ed25519.Ed25519PrivateKey)
        self.alg = "RS256" if self.rsa else "EdDSA" if self.edwards else "ES256"
        public = secret.public_key()
        if self.edwards: self.jwk = {"kty": "OKP", "crv": "Ed25519", "x": b64(public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))}
        elif self.rsa:
            n = public.public_numbers()
            self.jwk = {"kty": "RSA", "n": b64(number(n.n)), "e": b64(number(n.e))}
        else:
            n, size = public.public_numbers(), (public.curve.key_size + 7) // 8
            curve = {"secp256r1": "P-256", "secp384r1": "P-384", "secp256k1": "secp256k1"}[public.curve.name]
            self.jwk = {"kty": "EC", "crv": curve, "x": b64(number(n.x, size)), "y": b64(number(n.y, size))}

    def pem(self): return self.secret.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)

    def sign(self, data):
        if self.rsa: return self.secret.sign(data, padding.PKCS1v15(), hashes.SHA256())
        if self.edwards: return self.secret.sign(data)
        size = (self.secret.curve.key_size + 7) // 8
        r, s = decode_dss_signature(self.secret.sign(data, ec.ECDSA(hashes.SHA256())))
        return number(r, size) + number(s, size)

    def raw(self, block):
        """An RSA signature of any block at all."""
        n = self.secret.private_numbers()
        return number(pow(int.from_bytes(block, "big"), n.d, n.public_numbers.n), len(block))


def make_keys(r):
    weak = [Key(f"r{bits}", rsa.generate_private_key(65537, bits)) for bits in (1024, 2047)]
    good = [Key(f"r{i}", rsa.generate_private_key(e, bits)) for i, (e, bits) in enumerate([(65537, 2048), (65537, 2048), (3, 2048), (65537, 3072)])]
    curves = [Key(f"e{i}", ec.generate_private_key(ec.SECP256R1())) for i in range(3)]
    curves += [Key(f"d{i}", ed25519.Ed25519PrivateKey.generate()) for i in range(3)]
    other = [Key("p384", ec.generate_private_key(ec.SECP384R1())), Key("k1", ec.generate_private_key(ec.SECP256K1()))]
    return good * 3 + curves * 4 + weak + other


# The model.
class No(Exception): pass


def decoded(text):
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text) or len(text) % 4 == 1: raise No("base64")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if b64(data) != text: raise No("base64 ending")
    return data


def once(pairs):
    found = dict(pairs)
    if len(found) != len(pairs): raise No("a name twice")
    return found


def loaded(text):
    try: return json.loads(text, object_pairs_hook=once, parse_constant=lambda x: 1 / 0)
    except (ValueError, ZeroDivisionError, RecursionError): raise No("json")


def typed(value, kinds): return any(value is None if kind is None else isinstance(value, kind) and not isinstance(value, bool) for kind in kinds)


def sound(key):
    """Whether the numbers of a JWK are readable and large enough."""
    try:
        if key["kty"] == "RSA": return int.from_bytes(decoded(key.get("n", "")), "big").bit_length() >= 2048 and any(decoded(key.get("e", "")))
        if key["kty"] == "OKP": return len(decoded(key.get("x", ""))) == 32
        return len(decoded(key.get("x", ""))) == 32 == len(decoded(key.get("y", "")))
    except No: return False


def right(key, data, seal):
    """Whether a sound JWK has signed the data."""
    try:
        if key["kty"] == "RSA":
            n, e = (int.from_bytes(decoded(key[x]), "big") for x in "ne")
            if n % 2 == 0 or e < 3 or e % 2 == 0 or len(seal) != (n.bit_length() + 7) // 8: return False
            rsa.RSAPublicNumbers(e, n).public_key().verify(seal, data, padding.PKCS1v15(), hashes.SHA256())
            return True
        if key["kty"] == "OKP":
            if int.from_bytes(decoded(key["x"]), "little") % 2**255 >= 2**255 - 19: return False
            ed25519.Ed25519PublicKey.from_public_bytes(decoded(key["x"])).verify(seal, data)
            return True
        x, y = decoded(key["x"]), decoded(key["y"])
        if len(seal) != 64: return False
        public = ec.EllipticCurvePublicNumbers(int.from_bytes(x, "big"), int.from_bytes(y, "big"), ec.SECP256R1()).public_key()
        public.verify(encode_dss_signature(int.from_bytes(seal[:32], "big"), int.from_bytes(seal[32:], "big")), data, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, No): return False


def usable(key):
    text = lambda *names: all(typed(key.get(name, ""), [str]) for name in names)
    maybe = lambda *names: all(typed(key.get(name), [str, None]) for name in names)
    operations = key.get("key_ops") if isinstance(key, dict) else 0
    return isinstance(key, dict) and isinstance(key.get("kty"), str) and maybe("kid", "use", "alg") and text("crv", "n", "e", "x", "y") and (operations is None or isinstance(operations, list) and all(isinstance(x, str) for x in operations))


def model(q):
    parts = q["token"].split(".")
    if q["issuer"] == "" or q["audience"] == "" and not q["any"] or not 0 <= q["skew"] <= 3600 or len(parts) != 3: raise No("question")
    seal, head = decoded(parts[2]), decoded(parts[0])
    try: head = loaded(head.decode())
    except UnicodeDecodeError: raise No("head")
    if not isinstance(head, dict) or head.get("alg") not in ("RS256", "ES256", "EdDSA") or not typed(head.get("kid"), [str, None]) or "crit" in head: raise No("head")
    keys = loaded(q["keys"])
    if not isinstance(keys, dict) or not isinstance(keys.get("keys"), list): raise No("keys")
    kind = {"RS256": ("RSA", None), "ES256": ("EC", "P-256"), "EdDSA": ("OKP", "Ed25519")}[head["alg"]]
    fitting = [k for k in keys["keys"] if usable(k) and (head.get("kid") is None or k.get("kid") == head["kid"]) and k.get("use") in (None, "sig")
               and k.get("alg") in (None, head["alg"]) and (k.get("key_ops") is None or "verify" in k["key_ops"]) and k["kty"] == kind[0] and kind[1] in (None, k.get("crv"))]
    if not fitting: raise No("unknown key")
    if not any(sound(k) for k in fitting): raise No("weak or damaged key")
    if not any(sound(k) and right(k, f"{parts[0]}.{parts[1]}".encode(), seal) for k in fitting): raise No("signature")
    payload = decoded(parts[1])
    try: claims = loaded(payload.decode())
    except UnicodeDecodeError: raise No("payload")
    if not isinstance(claims, dict) or claims.get("iss") != q["issuer"] or not typed(claims.get("exp"), [int, float]) or not typed(claims.get("nbf"), [int, float, None]): raise No("claims")
    if not q["any"]:
        aud = claims.get("aud")
        if not (aud == q["audience"] or isinstance(aud, list) and all(isinstance(x, str) for x in aud) and q["audience"] in aud): raise No("audience")
    if claims["exp"] + q["skew"] <= q["now"] or (claims.get("nbf") or 0) > q["now"] + q["skew"]: raise No("time")
    return payload


# The questions.
def question(r, keys):
    key, skew = r.choice(keys), r.choice([0, 0, 60, 60, 300])
    pick = lambda usual, *rare: r.choice(rare) if r.random() < .05 else usual
    around = lambda: r.choice([-skew, skew]) + r.choice([-1, 0, 1, .5])
    claims = {"iss": pick("https://a.example", "https://a.example/", "", None, 5, ["https://a.example"]), "aud": pick(r.choice(["shop", ["x", "shop"], ["shop"]]), "x", [], ["x"], 7, None, ["shop", 5]),
              "exp": pick(NOW + r.choice([600, 1, 10**9]), "1900000000", None, True, -5, NOW + around(), NOW + around(), 1.8e9, 1e300), "sub": r.choice(["7", "Zoë \u2028 \U0001f600", 'a"b\\'])}
    if r.random() < .3: claims["nbf"] = pick(NOW - r.choice([0, 1, 600]), NOW + around(), NOW + around(), NOW + 10**6, None, "0", 0)
    for name in list(claims):
        if r.random() < .01: del claims[name]
    payload = json.dumps(claims, ensure_ascii=r.random() < .5, separators=r.choice([(",", ":"), (", ", ": ")])).encode()
    if r.random() < .02: payload = r.choice([b"[]", b"5", b"", b'"text"', b"{", b"\xff\xfe", b'{"iss":"https://a.example","iss":"https://a.example","aud":"shop","exp":1900000000}'])

    kid = key.name if r.random() < .85 else None
    head = {"alg": pick(key.alg, "EdDSA", "none", "HS256", "HS512", "RS384", "RS512", "PS256", "ES384", "ES256K", "rs256", "RS256", "ES256", "", None, 5)}
    if kid or r.random() < .2: head["kid"] = pick(kid, "nobody", 5, "", None)
    if r.random() < .5: head["typ"] = r.choice(["JWT", "at+jwt", 5])
    if r.random() < .03: head["crit"] = r.choice([["exp"], [], None, ["b64"]])
    thief = r.choice(keys)
    if r.random() < .05: head.update(jwk=thief.jwk, jku="https://thief.example/keys")
    if r.random() < .01: del head["alg"]
    head = json.dumps(head)
    if r.random() < .02: head = head[:-1] + r.choice([',"crit":["x"],"crit":["x"]}', ',"alg":"RS256"}'])
    text = b64(head.encode()) + "." + b64(payload)
    data = text.encode()

    kind = r.random()
    seal = key.sign(data) if kind < .8 or r.random() < .2 else thief.sign(data)
    if kind > .8:
        trick = r.randrange(12)
        size = len(seal)
        if trick == 0: seal = hmac.digest(r.choice([key.pem(), decoded(key.jwk.get("n", key.jwk.get("x"))), json.dumps(key.jwk).encode()]), data, "sha256")
        elif trick == 1: seal = b""
        elif trick == 2: seal = seal[:-1] if r.random() < .5 else seal + b"\0" if r.random() < .5 else b"\0" + seal
        elif trick == 3: seal = bytes(size) if r.random() < .5 else b"\xff" * size
        elif trick == 4: at = r.randrange(size); seal = seal[:at] + bytes([seal[at] ^ 1 << r.randrange(8)]) + seal[at + 1:]
        elif key.rsa and size == len(key.sign(b"")):
            digest = hashlib.sha256(data).digest()
            full = b"\0\1" + b"\xff" * (size - 54) + b"\0" + SHA256 + digest
            blocks = [full, b"\0\2" + full[2:], full[:10] + b"\0" + full[11:], b"\0\1" + b"\xff" * 8 + b"\0" + SHA256 + digest + bytes(size - 62), b"\0\1" + b"\xff" * (size - 52) + b"\0" + bytes.fromhex("302f300b0609608648016503040201") + bytes.fromhex("0420") + digest,
                      b"\0\1" + b"\xff" * (size - 35) + b"\0" + digest, full[:-1] + bytes([full[-1] ^ 1]), b"\1" + full[1:]]
            if trick < 9: seal = key.raw(r.choice(blocks))
            elif trick == 9: seal = key.secret.sign(data, padding.PSS(padding.MGF1(hashes.SHA256()), 32), hashes.SHA256())
            elif trick == 10: seal = key.secret.sign(data, padding.PKCS1v15(), hashes.SHA384())
            else: n = key.secret.public_key().public_numbers().n; seal = number(int.from_bytes(seal, "big") + n, size)[:size]
        elif not key.rsa and not key.edwards and size == 64:
            one, two = int.from_bytes(seal[:32], "big"), int.from_bytes(seal[32:], "big")
            if trick < 7: seal = number(one, 32) + number((ORDER - two) % ORDER, 32)
            elif trick == 7: seal = encode_dss_signature(one, two)
            elif trick == 8: seal = number((one + ORDER) % 2**256, 32) + number(two, 32)
            elif trick == 9: seal = bytes(32) + number(two, 32) if r.random() < .5 else number(one, 32) + bytes(32)
            else: seal = number(two, 32) + number(one, 32)
    token = text + "." + b64(seal)
    if r.random() < .1:
        at = r.randrange(len(token))
        token = r.choice([token[:at] + r.choice("ABab01_-+/=. \n\u00e9") + token[at + 1:], token[:at] + token[at + 1:], token[:at] + r.choice("Az9.=") + token[at:], token + "=", token + ".", token[:-1] + unused(token[-1]), token.split(".")[0]])

    # The document with the keys, where others may stand before the right one.
    entries = []
    for one in {id(k): k for k in r.sample(keys, r.randrange(4)) + ([key] if r.random() < .97 else [])}.values():
        jwk = dict(one.jwk)
        if r.random() < .9: jwk["kid"] = pick(one.name, "nobody", key.name, 5, None)
        if r.random() < .6: jwk["use"] = pick("sig", "enc", "", None, 1)
        if r.random() < .6: jwk["alg"] = pick(one.alg, "EdDSA", "RS512", "ES256", "RSA-OAEP", None, [])
        if r.random() < .1: jwk["key_ops"] = r.choice([["verify"], ["verify"], ["sign", "verify"], ["encrypt"], [], "verify", None, [5]])
        if r.random() < .3: jwk["x5c"] = [base64.b64encode(r.randbytes(300)).decode()]
        if r.random() < .06:
            name = r.choice([x for x in ("n", "e", "x", "y", "kty", "crv") if x in jwk])
            value = jwk[name]
            jwk[name] = r.choice([value + "=", b64(b"\0" + decoded(value)) if name in "ne" else value[:-1], value[:-1], value[:5] + "A" + value[6:], "", None, 5, {"RSA": "EC", "EC": "OKP", "OKP": "EC"}.get(value, "A" + value)])
            if r.random() < .1: del jwk[name]
        entries.append(jwk)
    if r.random() < .08: entries.append(r.choice([{"kty": "oct", "k": "AAAA", "kid": key.name}, {"kty": "OKP", "crv": "Ed25519", "x": "AAAA"}, {}, 5, None, "key", [], {"kty": 5}]))
    r.shuffle(entries)
    document = {"keys": entries, **({"more": {"keys": 5}} if r.random() < .1 else {})}
    document = json.dumps(document, indent=r.choice([None, 2]))
    if r.random() < .02: document = r.choice(["", "{}", "[]", '{"keys":5}', '{"keys":{}}', document[:-1], document + "x", json.dumps(entries)])
    return {"token": token, "keys": document, "issuer": pick("https://a.example", "", "https://b.example"), "audience": pick("shop", "", "shop2", "x"), "skew": pick(skew, -1, 3601), "now": NOW, "any": r.random() < .1}


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--seconds", type=float, default=30)
    options = options.parse_args()
    duo = os.environ.get("DUORYN", Path(__file__).resolve().parents[1] / "duoryn")
    r, wrong, count = random.Random(options.seed), 0, collections.Counter()
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "app.duo").write_text(SOURCE)
        subprocess.run([duo, "build", Path(folder) / "app.duo", "-o", Path(folder) / "app"], check=True, stdout=subprocess.DEVNULL)
        proc = subprocess.Popen([Path(folder) / "app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        end, renew, keys = time.monotonic() + options.seconds, 0, []
        while time.monotonic() < end and wrong < 5:
            if time.monotonic() > renew: keys, renew = make_keys(r), time.monotonic() + 10
            q = question(r, keys)
            proc.stdin.write(json.dumps(q) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline().rstrip("\n")
            try: want, why = model(q), "accepted"
            except No as reason: want, why = None, str(reason)
            got = base64.b64decode(line[3:]) if line.startswith("ok ") else None
            count[why] += 1
            told = {"unknown key", "weak or damaged key", "signature"} & {why}
            if got != want or not line.startswith(("ok ", "no " + "".join(told))):
                wrong += 1
                print(f"WRONG {line[:200]!r}, the model says {why}\n  {json.dumps(q)[:3000]}")
        proc.stdin.close()
    print(f"tokens seed {options.seed}: {sum(count.values())} compared, {wrong} wrong, " + ", ".join(f"{k} {v}" for k, v in count.most_common()))
    return wrong > 0


if __name__ == "__main__": sys.exit(main())
