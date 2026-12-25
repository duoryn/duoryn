"""ML-KEM-768 of FIPS 203 by its definitions, for tests only: slow, and without
the fast transform that std/quantum.duo uses. tests/quantum_fuzz.py compares
this model with OpenSSL where that is new enough."""
import hashlib

Q = 3329
GAMMA = [pow(17, 2 * int(f"{i:07b}"[::-1], 2) + 1, Q) for i in range(128)]
POWERS = [[pow(g, j, Q) for j in range(128)] for g in GAMMA]
BACK = [[pow(GAMMA[i], -j, Q) * 3303 % Q for i in range(128)] for j in range(128)]


def forward(f): return [sum(map(int.__mul__, f[half::2], row)) % Q for row in POWERS for half in (0, 1)]
def inverse(f): return [sum(map(int.__mul__, f[half::2], row)) % Q for row in BACK for half in (0, 1)]
def add(*all): return [sum(x) % Q for x in zip(*all)]


def product(a, b):
    out = []
    for i, g in enumerate(GAMMA):
        (p, q), (r, s) = a[2 * i:2 * i + 2], b[2 * i:2 * i + 2]
        out += [(p * r + q * s * g) % Q, (p * s + q * r) % Q]
    return out


def spread(seed):
    data, out = hashlib.shake_128(seed).digest(3000), []
    for i in range(0, 3000, 3):
        both = int.from_bytes(data[i:i + 3], "little")
        out += [x for x in (both & 4095, both >> 12) if x < Q]
    return out[:256]


def noise(seed, turn):
    bits = int.from_bytes(hashlib.shake_256(seed + bytes([turn])).digest(128), "little")
    return [((bits >> 4 * i & 1) + (bits >> 4 * i + 1 & 1) - (bits >> 4 * i + 2 & 1) - (bits >> 4 * i + 3 & 1)) % Q for i in range(256)]


def pack(f, bits): return sum(x << bits * i for i, x in enumerate(f)).to_bytes(32 * bits, "little")


def unpack(data, bits):
    whole = int.from_bytes(data, "little")
    return [whole >> bits * i & (1 << bits) - 1 for i in range(256)]


def narrow(f, bits): return [((x << bits + 1) + Q) // (2 * Q) % (1 << bits) for x in f]
def wider(f, bits): return [(2 * Q * x + (1 << bits)) >> bits + 1 for x in f]


def pair(secret):
    """The public key, and the secret polynomials after the transform."""
    both = hashlib.sha3_512(secret[:32] + b"\3").digest()
    hidden = [forward(noise(both[32:], i)) for i in range(3)]
    rows = [add(forward(noise(both[32:], 3 + i)), *(product(spread(both[:32] + bytes([j, i])), hidden[j]) for j in range(3))) for i in range(3)]
    return b"".join(pack(r, 12) for r in rows) + both[:32], hidden


def encrypt(key, text, seed):
    once = [forward(noise(seed, i)) for i in range(3)]
    parts = [add(inverse(add(*(product(spread(key[1152:] + bytes([i, j])), once[j]) for j in range(3)))), noise(seed, 3 + i)) for i in range(3)]
    last = add(inverse(add(*(product(unpack(key[384 * i:384 * i + 384], 12), once[i]) for i in range(3)))), noise(seed, 6), wider(unpack(text, 1), 1))
    return b"".join(pack(narrow(p, 10), 10) for p in parts) + pack(narrow(last, 4), 4)


def wrap(key, text):
    """What goes to the owner of the key, and the shared bytes."""
    both = hashlib.sha3_512(text + hashlib.sha3_256(key).digest()).digest()
    return encrypt(key, text, both[32:]), both[:32]


def unwrap(secret, sent):
    key, hidden = pair(secret)
    sums = add(*(product(hidden[i], forward(wider(unpack(sent[320 * i:320 * i + 320], 10), 10))) for i in range(3)))
    text = pack(narrow([(a - b) % Q for a, b in zip(wider(unpack(sent[960:], 4), 4), inverse(sums))], 1), 1)
    again, shared = wrap(key, text)
    return shared if again == sent else hashlib.shake_256(secret[32:] + sent).digest(32)
