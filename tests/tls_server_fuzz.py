"""Hostile and ordinary clients against the TLS of a server.

An own TLS 1.3 client changes, cuts, repeats and reorders every message and every
record. A model of the rules says for each greeting whether the server has to accept
it, and which alerts are right if not. Other parts check slow and silent clients,
unfinished handshakes, keys that stay in memory, new certificates and other programs:
the openssl command, curl and the ssl module of Python. After each part the server must
answer an ordinary client, and it must not have written anything to its log. Needs the
Python package `cryptography` and the openssl command.

    python3 -B tests/tls_server_fuzz.py --seconds 60 --seed 1
    python3 -B tests/tls_server_fuzz.py --only greetings --seconds 60
"""
import argparse
import collections
import concurrent.futures
import contextlib
import hashlib
import os
from pathlib import Path
import random
import re
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, x25519

import mlkem
from tls_fuzz import DUO, SUITES, Closed, Issued, Refused, Server, extension, message, sized

RAW = serialization.Encoding.Raw, serialization.PublicFormat.Raw
AGAIN = hashlib.sha256(b"HelloRetryRequest").digest()
GROUPS = [4588, 29, 23]
SCHEMES = {0x0403: "p256", 0x0807: "ed25519", 0x0804: "rsa"}
KEM_SECRET = os.urandom(64)
KEM_KEY = mlkem.pair(KEM_SECRET)[0]


def pairs(numbers):
    return b"".join(struct.pack(">H", n) for n in numbers)


class Client(Server):
    """One connection to the server. change() sees a message before it counts for the
    transcript, wire() sees what goes to the socket."""
    def __init__(self, port, suites=(0x1301,), groups=(29,), shares=(29,), name="localhost", protocols=(b"http/1.1",), schemes=tuple(SCHEMES), session=32, wait=5, more=()):
        super().__init__(socket.create_connection(("127.0.0.1", port)), None, None, suites[0], groups[0], wait=wait)
        self.client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.suites, self.groups, self.offered, self.host, self.protocols, self.schemes, self.more = suites, groups, shares, name, protocols, schemes, more
        self.session, self.random, self.secrets, self.sent, self.certificate, self.again = os.urandom(session), os.urandom(32), {}, {}, None, False

    def share(self, group):
        if group == 23:
            self.secrets[23] = ec.generate_private_key(ec.SECP256R1())
            key = self.secrets[23].public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        else:
            self.secrets[group] = x25519.X25519PrivateKey.generate()
            key = (KEM_KEY if group == 4588 else b"") + self.secrets[group].public_key().public_bytes(*RAW)
        self.sent[group] = key
        return key

    def greeting(self, shares):
        """The extensions of a greeting in their order."""
        parts = [(0, sized(2, b"\0" + sized(2, self.host.encode())))] if self.host else []
        parts += [(43, sized(1, pairs([0x7a7a, 0x0304, 0x0303]))), (10, sized(2, pairs(self.groups))), (13, sized(2, pairs(self.schemes)))]
        if self.protocols:
            parts.append((16, sized(2, b"".join(sized(1, p) for p in self.protocols))))
        parts += [(51, sized(2, b"".join(struct.pack(">H", g) + sized(2, self.share(g)) for g in shares))), (45, b"\1\1"), (65281, b"\0")]
        return parts + list(self.more)

    def written(self, parts, suites=None, session=None, packing=b"\0", version=b"\3\3"):
        return message(1, version + self.random + sized(1, self.session if session is None else session) + sized(2, pairs(suites or self.suites))
                       + sized(1, packing) + sized(2, b"".join(extension(k, v) for k, v in parts)))

    def answered(self, change=lambda name, data: data):
        """Read the first message of the server and tell the group that it wants."""
        first = self.handshake()
        at = 39 + first[38]
        assert first[0] == 2 and first[4:6] == b"\3\3" and first[39:at] == self.session, first
        self.suite, more, group, key = int.from_bytes(first[at:at + 2], "big"), {}, None, b""
        self.name, self.size, self.cipher = SUITES[self.suite]
        assert first[at + 2] == 0 and self.suite in self.suites
        at += 5
        while at < len(first):
            kind, size = struct.unpack(">HH", first[at:at + 4])
            assert kind not in more
            more[kind], at = first[at + 4:at + 4 + size], at + 4 + size
        assert set(more) == {43, 51} and more[43] == b"\3\4"
        group, key = int.from_bytes(more[51][:2], "big"), more[51][4:]
        self.again = first[6:38] == AGAIN
        return first, group, key

    def run(self, change=lambda name, data: data, wire=lambda name, data: data):
        shares = self.offered
        self.log = change("hello", self.written(self.greeting(shares)))
        self.client.sendall(wire("hello", b"\x16\3\1" + sized(2, self.log)))
        first, group, key = self.answered()
        if self.again:
            assert len(first) < 100 and group in self.groups and group not in self.offered
            self.log = message(254, self.digest(self.log)) + first
            second = change("second", self.written(self.greeting([group])))
            self.log += second
            if self.session:
                self.client.sendall(b"\x14\3\3\0\1\1")
            self.client.sendall(wire("second", self.plain(22, second)))
            first, chosen, key = self.answered()
            assert not self.again and chosen == group
        self.log += first
        self.chosen = group
        secret = self.secrets[group]
        if group == 23:
            shared = secret.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key))
        else:
            shared = secret.exchange(x25519.X25519PublicKey.from_public_bytes(key[-32:]))
            if group == 4588:
                shared = mlkem.unwrap(KEM_SECRET, key[:-32]) + shared
        none = self.digest(b"")
        n = len(none)
        middle = self.mac(self.expand(self.mac(bytes(n), bytes(n)), b"derived", none, n), shared)
        mark = self.digest(self.log)
        own, theirs = self.expand(middle, b"c hs traffic", mark, n), self.expand(middle, b"s hs traffic", mark, n)
        self.sending, self.receiving = self.keys(own), self.keys(theirs)
        self.check(theirs, n)
        main, mark = self.mac(self.expand(middle, b"derived", none, n), bytes(n)), self.digest(self.log)
        self.known = {"shared secret": shared, "middle secret": middle, "main secret": main}
        for name, secret in [("own handshake", own), ("their handshake", theirs), *((name, self.expand(main, label, mark, n)) for name, label in (("own data", b"c ap traffic"), ("their data", b"s ap traffic")))]:
            self.known |= {f"{name} secret": secret, f"{name} key": self.expand(secret, b"key", b"", self.size), f"{name} iv": self.expand(secret, b"iv", b"", 12)}
        for name, secret in (("own", own), ("their", theirs)):
            self.known[f"{name} finished key"] = self.expand(secret, b"finished", b"", n)
        last = change("finished", message(20, self.mac(self.expand(own, b"finished", b"", n), self.digest(self.log))))
        after = self.keys(self.known["own data secret"])
        self.client.sendall(wire("finished", self.seal(22, last)))
        self.sending, self.receiving = after, self.keys(self.known["their data secret"])
        return self

    def check(self, theirs, n):
        """Everything that the server sends under the key of the handshake."""
        flight, found = b"", []
        while not found or found[-1][0] != 20:
            flight += self.handshake()
            while len(flight) > 3 and len(flight) >= 4 + int.from_bytes(flight[1:4], "big"):
                size = 4 + int.from_bytes(flight[1:4], "big")
                found, flight = found + [flight[:size]], flight[size:]
        assert not flight and [m[0] for m in found] == [8, 11, 15, 20], [m[0] for m in found]
        settings = (extension(0, b"") if self.host else b"") + (extension(16, sized(2, sized(1, b"http/1.1"))) if self.protocols else b"")
        assert found[0] == message(8, sized(2, settings)), found[0]
        self.log += found[0] + found[1]
        size = int.from_bytes(found[1][8:11], "big")
        self.certificate = found[1][11:11 + size]
        proof, scheme, seal = b" " * 64 + b"TLS 1.3, server CertificateVerify\0" + self.digest(self.log), int.from_bytes(found[2][4:6], "big"), found[2][8:]
        from cryptography import x509
        key = x509.load_der_x509_certificate(self.certificate).public_key()
        assert scheme in self.schemes and len(seal) == int.from_bytes(found[2][6:8], "big")
        if scheme == 0x0403:
            key.verify(seal, proof, ec.ECDSA(hashes.SHA256()))
        elif scheme == 0x0807:
            key.verify(seal, proof)
        else:
            key.verify(seal, proof, padding.PSS(padding.MGF1(hashes.SHA256()), 32), hashes.SHA256())
        self.log += found[2]
        assert found[3] == message(20, self.mac(self.expand(theirs, b"finished", b"", n), self.digest(self.log)))
        self.log += found[3]

    def data(self, count):
        """Read so many bytes of data."""
        parts = []
        while count > 0:
            parts.append(self.read())
            count -= len(parts[-1])
        assert count == 0
        return b"".join(parts)

    def request(self, body=b"", path="/"):
        return b"POST " + path.encode() + b" HTTP/1.1\r\nHost: localhost\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body

    def answer(self):
        """The body of one answer."""
        got = b""
        while b"\r\n\r\n" not in got:
            got += self.read()
        head, got = got.split(b"\r\n\r\n", 1)
        size = int(head.lower().split(b"content-length: ")[1].split(b"\r\n")[0])
        return head, got + self.data(size - len(got))

    def works(self, body=b"hello"):
        text = self.request(body)
        self.client.sendall(b"".join(self.seal(23, text[i:i + 16384]) for i in range(0, len(text), 16384)))
        head, got = self.answer()
        assert head.startswith(b"HTTP/1.1 200 ") and got == b"POST %d " % len(body) + body, (head, got[:99])

    def outcome(self, end=True):
        """What the server says in the end: an alert, "closed" or "silent". Behind an
        alert the connection has to end in order and not with a reset."""
        try:
            if end:
                with contextlib.suppress(OSError):
                    self.client.shutdown(socket.SHUT_WR)
            while True:
                self.record()
        except Refused as alert:
            with contextlib.suppress(socket.timeout):
                try:
                    self.client.recv(1)
                except ConnectionResetError:
                    return f"reset behind {alert.args[0]}"
            return alert.args[0]
        except InvalidTag:
            return "wrong tag"
        except socket.timeout:
            return "silent"
        except (Closed, OSError):
            return "closed"
        finally:
            self.client.close()


def reference(greeting):
    """The rules for a greeting. Without codes for alerts the server has to accept it,
    and then the rest is the suite, the group, whether it asks again, and the name."""
    codes, body = set(), greeting[4:]
    malformed = {50}, None

    def take(data, size):
        """Contents behind their size, and the rest."""
        n = int.from_bytes(data[:size], "big")
        if len(data) < size + n:
            raise ValueError
        return data[size:size + n], data[size + n:]

    def whole(data, size):
        inner, rest = take(data, size)
        if rest:
            raise ValueError
        return inner

    def numbers(data, size):
        data = whole(data, size)
        if len(data) < 2 or len(data) % 2:
            raise ValueError
        return [struct.unpack(">H", data[i:i + 2])[0] for i in range(0, len(data), 2)]
    try:
        if len(body) < 34:
            return malformed
        session, rest = take(body[34:], 1)
        if len(session) > 32:
            return malformed
        suites, rest = take(rest, 2)
        packing, rest = take(rest, 1)
        if len(suites) < 2 or len(suites) % 2 or not packing:
            return malformed
        if not rest:
            return {70}, None
        more, kinds = whole(rest, 2), []
        while more:
            if len(more) < 4:
                return malformed
            kind = int.from_bytes(more[:2], "big")
            value, more = take(more[2:], 2)
            kinds.append((kind, value))
        if len(kinds) > 64 or len({k for k, _ in kinds}) < len(kinds):
            return {47, 50}, None
    except (ValueError, struct.error):
        return malformed
    found, groups, schemes, shares, name, known = dict(kinds), None, None, None, "", True
    for kind, value in kinds:
        try:
            if kind == 43:
                versions = numbers(value, 1)
                if 0x0304 not in versions:
                    codes.add(70)
            elif kind == 10:
                groups = numbers(value, 2)
            elif kind == 13:
                schemes = numbers(value, 2)
            elif kind == 51:
                data, shares = whole(value, 2), []
                while data:
                    if len(data) < 4:
                        raise ValueError
                    group = int.from_bytes(data[:2], "big")
                    key, data = take(data[2:], 2)
                    if not key:
                        raise ValueError
                    shares.append((group, key))
                if len(shares) > 16 or len({g for g, _ in shares}) < len(shares):
                    codes.add(47)
            elif kind == 0:
                data = whole(value, 2)
                if len(data) < 4 or data[0]:
                    raise ValueError
                name = whole(data[1:], 2)
                if not 0 < len(name) < 256:
                    raise ValueError
                if any(not 32 < c < 127 for c in name):
                    codes.add(47)
                name = name.decode("latin-1")
            elif kind == 16:
                data, known = whole(value, 2), False
                if len(data) < 2:
                    raise ValueError
                while data:
                    one, data = take(data, 1)
                    if not one:
                        raise ValueError
                    known = known or one == b"http/1.1"
            elif kind == 41 and (kind, value) != kinds[-1]:
                codes.add(47)
        except (ValueError, struct.error):
            codes.add(50)
    if 43 not in found:
        codes.add(70)
    if packing != b"\0":
        codes.add(47)
    if groups is None or schemes is None or shares is None or 41 in found and 45 not in found:
        codes.add(109)
    if not known:
        codes.add(120)
    if groups and shares and any(g not in groups for g, _ in shares):
        codes.add(47)
    suite = next((s for s in struct.unpack(f">{len(suites) // 2}H", suites) if s in SUITES), None)
    if suite is None or schemes and not set(schemes) & set(SCHEMES) or groups and not set(groups) & set(GROUPS):
        codes.add(40)
    # A certificate for this name whose signature the client can check, or any if there is none for the name.
    named = {"localhost": "p256", "127.0.0.1": "p256", "rsa.test": "rsa", "ed.test": "ed25519"}.get(name.lower(), "rsa" if re.fullmatch(r"[^.]+\.wild\.test", name.lower()) else None)
    if schemes and named and named not in [SCHEMES.get(s) for s in schemes]:
        codes.add(40)
    if codes and codes != {40}:
        return codes, None
    have = dict(shares)
    group = next((g for g in GROUPS if g in have), None)
    again = group is None
    if again:
        group = next((g for g in GROUPS if g in groups), None)
    else:
        key = have[group]
        if len(key) != {4588: 1216, 29: 32, 23: 65}[group]:
            return codes | {47}, None
        if group == 4588 and any(x >= mlkem.Q for i in range(3) for x in mlkem.unpack(key[384 * i:384 * i + 384], 12)):
            return codes | {47}, None
        try:
            if group == 23:
                ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
            else:
                x25519.X25519PrivateKey.generate().exchange(x25519.X25519PublicKey.from_public_bytes(key[-32:]))
        except ValueError:
            return codes | {47}, None
    return codes, None if codes else (suite, group, again, name, schemes)


class Pool:
    """The running server and what each part needs."""
    def __init__(self, folder, seed, workers=4):
        self.rng, self.folder, self.count, self.problems = random.Random(seed), folder, collections.Counter(), []
        self.root = Issued("Root", authority=True)
        self.leaves = {"p256": Issued("leaf", self.root, "p256", ("localhost", "127.0.0.1")), "rsa": Issued("leaf", self.root, "rsa", ("rsa.test", "*.wild.test")),
                       "ed25519": Issued("leaf", self.root, "ed25519", ("ed.test",))}
        self.files = {}
        for kind, leaf in self.leaves.items():
            self.files[kind] = folder / f"{kind}.pem", folder / f"{kind}.key"
            self.files[kind][0].write_bytes(leaf.pem + self.root.pem)
            self.files[kind][1].write_bytes(leaf.secret())
        (folder / "root.pem").write_bytes(self.root.pem)
        self.context = ssl.create_default_context(cafile=folder / "root.pem")
        self.context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        self.app = folder / "app"
        subprocess.run([DUO, "build", Path(__file__).with_suffix(".duo"), "-o", self.app], check=True, stdout=subprocess.DEVNULL)
        # The server gets its own handle. With a common one its writing would move the place where the test reads.
        self.written = open(folder / "log", "w")
        self.log = open(folder / "log")
        self.server, self.port = self.start([workers, *(f for pair in self.files.values() for f in pair)])

    def start(self, arguments):
        server = subprocess.Popen([self.app, "0", *map(str, arguments)], stdout=subprocess.PIPE, stderr=self.written)
        port = int(server.stdout.readline())
        with self.context.wrap_socket(socket.create_connection(("127.0.0.1", port)), server_hostname="localhost") if len(arguments) > 1 else contextlib.nullcontext():
            pass
        return server, port

    def wrong(self, *what):
        self.problems.append(" ".join(map(str, what)))
        print("WRONG", *what, flush=True)

    def processes(self):
        pid = self.server.pid
        return [pid, *map(int, Path(f"/proc/{pid}/task/{pid}/children").read_text().split())]

    def words(self, place, n):
        with open(f"/proc/{self.server.pid}/mem", "rb", 0) as memory:
            memory.seek(place)
            return struct.unpack(f"<{n}q", memory.read(8 * n))

    def healthy(self, part):
        try:
            with self.context.wrap_socket(socket.create_connection(("127.0.0.1", self.port), timeout=5), server_hostname="localhost") as client:
                client.sendall(b"GET /x HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                got = client.makefile("rb").read()
            assert got.endswith(b"GET 0 "), got
        except (OSError, AssertionError) as reason:
            self.wrong(part, "leaves the server without an answer:", repr(reason))
        if said := self.log.read():
            self.wrong(part, "makes the server write:", said[:600])
        if self.server.poll() is not None:
            self.wrong(part, "ends the server with", self.server.returncode)


def alter(data, rng):
    """Change, cut, stretch or repeat bytes."""
    data, way = bytearray(data), rng.randrange(8)
    at = rng.randrange(len(data) + 1)
    if way < 4 and data:
        for _ in range(rng.choice([1, 1, 1, 2, 5])):
            data[rng.randrange(len(data))] = rng.choice([0, 1, 2, 3, 4, 127, 128, 255, rng.randrange(256)])
    elif way == 4:
        del data[at:at + rng.choice([1, 2, 4, 50])]
    elif way == 5:
        data[at:at] = rng.randbytes(rng.choice([1, 2, 4, 50]))
    elif way == 6:
        data[at:at] = data[at:at + rng.choice([1, 2, 4, 36, 100])]
    else:
        del data[at:]
    return bytes(data)


def odd_parts(parts, client, rng):
    """Change the list of extensions in a way that keeps the sizes around them right."""
    parts, way = list(parts), rng.randrange(9)
    at = rng.randrange(len(parts))
    kind, value = parts[at]
    if way < 3:
        parts[at] = kind, alter(value, rng)
    elif way == 3:
        del parts[at]
    elif way == 4:
        parts.insert(rng.randrange(len(parts) + 1), parts[at])
    elif way == 5:
        rng.shuffle(parts)
    elif way == 6:
        parts.insert(rng.randrange(len(parts) + 1), (rng.choice([0, 1, 5, 10, 13, 16, 18, 21, 23, 41, 42, 43, 44, 45, 50, 51, 0x4469, rng.randrange(65536)]), rng.randbytes(rng.choice([0, 1, 2, 30]))))
    elif way == 7:
        # Numbers in the lists.
        spots = [i for i, (k, _) in enumerate(parts) if k in (10, 13, 43)]
        i = rng.choice(spots)
        size = 1 if parts[i][0] == 43 else 2
        few = [rng.choice([23, 24, 25, 29, 4588, 0x0a0a, 0x0304, 0x0303, 0x0403, 0x0804, 0x0807, 0x0401]) for _ in range(rng.randrange(5))]
        parts[i] = parts[i][0], sized(size, pairs(few))
    else:
        # Shares with a wrong size or a point that is none.
        shares = [(g, rng.choice([bytes(32), bytes(65), bytes(1216), b"\1" + bytes(31), b"\xff" * 1216, b"\4" + rng.randbytes(64), rng.randbytes(32), rng.randbytes(rng.randrange(1, 90))]))
                  for g in rng.sample([23, 24, 29, 4588, 0x0a0a], rng.randrange(1, 4))]
        parts = [(k, sized(2, b"".join(struct.pack(">H", g) + sized(2, s) for g, s in shares))) if k == 51 else (k, v) for k, v in parts]
    return parts


def part_greetings(pool, seconds):
    """Altered greetings against the model of the rules."""
    end, rng, tally = time.monotonic() + seconds, pool.rng, collections.Counter()
    hosts = ["localhost", "rsa.test", "a.wild.test", "ed.test", "unknown.test", "", "LOCALHOST"]
    while time.monotonic() < end:
        groups = rng.sample(GROUPS, rng.randrange(1, 4))
        if rng.random() < .7:
            groups = [g for g in groups if g != 4588] or [29]
        client = Client(pool.port, suites=rng.sample(list(SUITES), rng.randrange(1, 4)), groups=[0x0a0a, *groups, 24], shares=rng.sample(groups, rng.randrange(len(groups) + 1)), name=rng.choice(hosts),
                        protocols=rng.choice([(b"h2", b"http/1.1"), (b"http/1.1",), ()]), schemes=rng.choice([tuple(SCHEMES), tuple(SCHEMES), (0x0804,), (0x0403,), (0x0807, 0x0403)]), session=rng.choice([0, 1, 32]), wait=3)
        way, sent, opening = rng.choice(["parts", "parts", "bytes", "second", "second", "head", "none"]), None, None

        def change(name, data):
            nonlocal sent, opening
            opening = opening or data
            if name == "second":
                client.first = client.session
            if name not in ("hello", "second") or name != ("second" if way == "second" else "hello"):
                return data
            if way == "parts" or way == "second":
                if rng.random() < .3:
                    data = data[:4] + alter(data[4:], rng)
                    data = message(1, data[4:])
                else:
                    shares = client.greeting([g for g in ([sent] if way == "second" and sent else client.offered)])
                    suites = [rng.choice([0x1301, 0x1302, 0x1303, 0x1304, 0xc02f, 0x0a0a]) for _ in range(rng.randrange(1, 4))] if rng.random() < .1 else None
                    data = client.written(odd_parts(shares, client, rng), suites=suites, packing=rng.choice([b"\0"] * 9 + [b"\1\0"]))
            elif way == "bytes":
                data = message(1, alter(data[4:], rng))
            elif way == "head":
                data = rng.choice([b"\2", b"\0", b"\x14", b"\x18"]) + data[1:]
            sent = data
            if data[0] == 1 and not reference(data)[0]:
                # The client has to expect what fits to its altered greeting.
                facts, kinds = reference(data)[1], [k for k, _ in extensions(data)]
                client.session, client.suites, client.host, client.schemes = data[39:39 + data[38]], [facts[0]], facts[3], facts[4]
                client.protocols, client.groups = client.protocols if 16 in kinds else (), [facts[1]]
                if name == "hello":
                    client.offered = [] if facts[2] else client.offered
            return data
        plain = client.greeting
        first = None

        def greeting(shares):
            nonlocal sent, first
            if first is not None:
                sent = shares[0] if way == "second" else sent
            first = first or list(shares)
            return plain(shares)
        client.greeting = greeting
        got, wanted = None, None
        try:
            client.run(change)
            client.works()
            got = "ok"
            client.client.close()
        except Refused as alert:
            got = alert.args[0]
        except (InvalidTag, KeyError):
            got = "other keys"
        except (AssertionError, InvalidSignature) as reason:
            pool.wrong("greetings", way, f"{type(reason).__name__} {reason}", client.log.hex()[:3000])
            break
        except socket.timeout:
            got = "silent"
        except (Closed, OSError) as reason:
            got = repr(reason)
        client.client.close()
        if not isinstance(sent, bytes):
            sent = opening
        if isinstance(sent, bytes):
            codes, facts = reference(sent) if sent[0] == 1 else ({10}, None)
            if sent is not opening and way == "second" and not codes:
                # It has to answer the question of the server.
                suite, group, again, *_ = facts
                shares = [v for k, v in extensions(sent) if k == 51][0]
                one = len(shares) == 6 + int.from_bytes(shares[4:6], "big")
                if again or group != client_wanted(client) or sent[38:39 + sent[38]] != sized(1, client.first) or suite != client.suite or not one or any(k == 42 for k, _ in extensions(sent)):
                    codes = {47}
            elif sent is not opening and way == "second":
                codes = codes | {47}
        else:
            codes = set()
        if codes:
            fine = got in codes
        elif got == "other keys":
            # Right when the share of the client was altered to another valid one.
            fine = not any(k == 51 and client.sent.get(facts[1], b"none") in v for k, v in extensions(sent))
        else:
            # An untouched second greeting can contradict an altered first one.
            fine = got == "ok" or got == 47 and facts[2] and way in ("parts", "bytes")
        tally["accepted" if got == "ok" else f"alert {got}"] += 1
        pool.count["greetings"] += 1
        if not fine:
            pool.wrong("greetings", way, "got", got, "instead of", codes or "ok", client.log.hex()[:200], (sent or b"").hex()[:3000] if isinstance(sent, (bytes, type(None))) else sent)
            break
    print("greetings:", ", ".join(f"{n} x {k}" for k, n in tally.most_common()))


def client_wanted(client):
    return next(g for g in GROUPS if g in client.groups)


def extensions(greeting):
    """The extensions of a greeting that is in order."""
    at = 39 + greeting[38]
    at += 2 + int.from_bytes(greeting[at:at + 2], "big")
    at += 1 + greeting[at] + 2
    while at < len(greeting):
        kind, size = struct.unpack(">HH", greeting[at:at + 4])
        yield kind, greeting[at + 4:at + 4 + size]
        at += 4 + size


def part_choices(pool, seconds):
    """Every suite, group, second try, kind of certificate and name."""
    for suite in SUITES:
        for groups, shares, chosen in [((29,), (29,), 29), ((23,), (23,), 23), ((4588, 29), (4588, 29), 4588), ((29, 23), (), 29), ((24, 4588), (24,), 4588), ((23, 24), (), 23)]:
            for host, kind in [("localhost", "p256"), ("rsa.test", "rsa"), ("b.wild.test", "rsa"), ("Ed.Test", "ed25519"), ("a.b.wild.test", "p256"), ("", "p256"), ("127.0.0.1", "p256")]:
                if 24 in shares:
                    continue
                client = Client(pool.port, suites=(suite,), groups=groups, shares=shares, name=host)
                try:
                    client.run()
                    client.works()
                    client.works(os.urandom(20000).hex().encode())
                    assert client.chosen == chosen and client.suite == suite and client.certificate == pool.leaves[kind].der
                    client.client.sendall(client.seal(21, b"\1\0"))
                    assert client.outcome(False) == 0
                except (Refused, Closed, OSError, AssertionError, InvalidTag, InvalidSignature) as reason:
                    pool.wrong("choices", hex(suite), groups, shares, host, repr(reason))
                    return
                pool.count["choices"] += 1
    for schemes, host, want in [((0x0804,), "localhost", 40), ((0x0403,), "rsa.test", 40), ((0x0401,), "", 40), ((0x0807,), "none.test", "ed25519"), ((0x0804,), "none.test", "rsa")]:
        client = Client(pool.port, schemes=schemes, name=host)
        try:
            client.run()
            got = client.certificate
        except Refused as alert:
            got = alert.args[0]
        client.client.close()
        if got != (pool.leaves[want].der if isinstance(want, str) else want):
            pool.wrong("choices", schemes, host, got, want)


def part_cuts(pool, seconds):
    """Every message in pieces of any size, as records and on the wire."""
    end, rng = time.monotonic() + seconds, pool.rng
    while time.monotonic() < end:
        client = Client(pool.port, groups=rng.choice([(29,), (23,), (4588, 29)]), shares=(), wait=4)
        style = rng.randrange(4)

        def pieces(data, size):
            return [data[i:i + size] for i in range(0, len(data), size)]

        def wire(name, data):
            if name != "finished" and style > 1:
                # Several records for one message. The server takes 64 of them for a whole handshake.
                body = data[5:]
                size = rng.choice([1, 2, 7, 100]) if len(body) < 300 else rng.choice([30, 100, 500])
                size = max(size, len(body) // 25 + 1)
                data = b"".join(b"\x16\3\3" + sized(2, p) for p in pieces(body, size))
            parts = pieces(data, rng.choice([1, 3, 5, 6, 50])) if style % 2 and len(data) < 1500 else [data]
            for part in parts[:-1]:
                client.client.sendall(part)
                if rng.random() < .1:
                    time.sleep(.001)
            return parts[-1]
        try:
            client.run(wire=wire)
            body = rng.randbytes(rng.choice([0, 1, 100, 5000])).hex().encode()
            text = client.request(body)
            sent = b""
            while text:
                n = rng.choice([1, 2, 100, 5000, 16384]) if len(text) < 200 else rng.choice([100, 5000, 16384])
                sent += client.seal(23, text[:n], pad=rng.choice([0, 0, 1, 200]) if n < 16000 else 0)
                text = text[n:]
            for part in pieces(sent, rng.choice([1, 5, 21, 22, 23, 1000]) if len(sent) < 2000 else rng.choice([999, 16405, 20000])):
                client.client.sendall(part)
            got = client.answer()[1]
            assert got == b"POST %d " % len(body) + body, got[:99]
        except (Refused, Closed, OSError, AssertionError, InvalidTag, InvalidSignature) as reason:
            pool.wrong("cuts", style, repr(reason))
            return
        client.client.close()
        pool.count["cuts"] += 1


# Records after the handshake: the name, what the client sends and what has to come back.
def bad_records():
    data = b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"

    def wrong_tag(c):
        record = bytearray(c.seal(23, data))
        record[-1] ^= 1
        return bytes(record)

    def wrong_head(c):
        record = bytearray(c.seal(23, data))
        record[4] -= 1
        return bytes(record) + bytes(9)

    def turned(c):
        one, two = c.seal(23, data), c.seal(23, data)
        return two + one

    def old_key(c):
        first, c.sending[3] = c.sending[3], 5
        out = c.seal(23, data)
        c.sending[3] = first
        return out
    update = lambda ask, extra=b"": message(24, bytes([ask])) + extra
    return [
        ("wrong tag", wrong_tag, 20), ("wrong size in the head", wrong_head, 20), ("order", turned, 20), ("skipped number", old_key, 20),
        ("repeated", lambda c: (lambda r: r + r)(c.seal(23, data[:3])), 20),
        ("short record", lambda c: b"\x17\3\3\0\x10" + bytes(16), 20),
        ("empty record", lambda c: b"\x17\3\3\0\0", 10),
        ("too large", lambda c: b"\x17\3\3" + struct.pack(">H", 16641), 22),
        ("largest size with a wrong tag", lambda c: b"\x17\3\3" + struct.pack(">H", 16640) + bytes(16640), 20),
        ("contents too large", lambda c: c.seal(23, b"a" * 16385), 22),
        ("other version", lambda c: b"\x17\2\3" + c.seal(23, data)[3:], 70),
        ("unknown kind", lambda c: b"\x19\3\3\0\1a", 10), ("plain kind", lambda c: b"\x47ET / HTTP/1.1\r\n\r\n", 10),
        ("inner kind 0", lambda c: c.seal(0, b""), 10), ("only zeros", lambda c: c.seal(0, bytes(500)), 10), ("inner kind 20", lambda c: c.seal(20, b"\1"), 10),
        ("plain data", lambda c: b"\x16\3\3\0\1a", 10), ("late change_cipher_spec", lambda c: b"\x14\3\3\0\1\1", 10),
        ("plain alert", lambda c: b"\x15\3\3\0\2\1\0", 10),
        ("second greeting", lambda c: c.seal(22, c.written(c.greeting((29,)))), 10), ("certificate", lambda c: c.seal(22, message(11, bytes(4))), 10),
        ("finished", lambda c: c.seal(22, message(20, bytes(32))), 10), ("ticket", lambda c: c.seal(22, message(4, bytes(40))), 10),
        ("empty handshake record", lambda c: c.seal(22, b""), 10),
        ("key change 2", lambda c: c.seal(22, update(2)), 47), ("key change of 2 bytes", lambda c: c.seal(22, message(24, b"\0\0")), 50),
        ("data behind a key change", lambda c: c.seal(22, update(0, update(0))), 10),
        ("old key after a change", lambda c: c.seal(22, update(0)) + c.seal(23, data), 20),
        ("alert of 0 bytes", lambda c: c.seal(21, b""), 10), ("alert of 1 byte", lambda c: c.seal(21, b"\1"), 50), ("alert of 3 bytes", lambda c: c.seal(21, b"\1\0\0"), 50),
        ("goodbye", lambda c: c.seal(21, b"\1\0"), 0), ("other alert", lambda c: c.seal(21, b"\2\x32"), "closed"),
        ("data behind the goodbye", lambda c: c.seal(21, b"\1\0") + c.seal(23, data), 0),
        ("65 empty records of data", lambda c: b"".join(c.seal(23, b"") for _ in range(65)), 10),
        ("65 key changes", lambda c: many_changes(c, 65), 10),
        ("half a record", lambda c: c.seal(23, data)[:-1], 0),
    ]


def many_changes(c, count):
    out = b""
    for i in range(count):
        out += c.seal(22, message(24, bytes([i % 2])))
        c.sending = c.later(c.sending)
    return out


def part_records(pool, seconds):
    for name, build, want in bad_records():
        for state in ("fresh", "used", "pieces"):
            client = Client(pool.port, wait=3)
            try:
                client.run()
                if state == "used":
                    client.works()
                data = build(client)
                for i in range(0, len(data), 7 if state == "pieces" and len(data) < 5000 else 1 << 20):
                    client.client.sendall(data[i:i + (7 if state == "pieces" and len(data) < 5000 else 1 << 20)])
            except (Refused, Closed, OSError, AssertionError, InvalidTag) as reason:
                if not isinstance(reason, (BrokenPipeError, ConnectionResetError)):
                    pool.wrong("records", name, state, repr(reason))
                    continue
            got = client.outcome(want in (0, "closed"))
            # What comes behind a goodbye may turn the end into a reset.
            if got != want and not (got in ("closed", "reset behind 0") and name == "data behind the goodbye"):
                pool.wrong("records", name, state, "got", got, "instead of", want)
            pool.count["records"] += 1
    # What is allowed has to work.
    client = Client(pool.port)
    client.run()
    for i in range(3):
        client.client.sendall(many_changes(client, 64) + b"".join(client.seal(23, b"") for _ in range(0)))
        client.works()
    assert client.changes == 3, client.changes
    client.client.sendall(client.seal(21, b"\1\x5a") + client.seal(23, b"", pad=9))
    client.works()
    # After 4,194,304 records with one key the server changes it by itself.
    changes, number, last = client.changes, client.receiving[3], 4194304
    table = pool.words(268438912, 1)[0]
    capacity, highest = pool.words(table + 40, 1)[0], pool.words(table + 32, 1)[0]
    vaults = [place for fd in range(highest + 1) if pool.words(place := table + 4096 + 256 * (capacity + fd), 4)[1:] == (number, client.sending[3], 2)]
    assert len(vaults) == 1, vaults
    with open(f"/proc/{pool.server.pid}/mem", "r+b", 0) as memory:
        memory.seek(vaults[0] + 8)
        memory.write(struct.pack("<q", last - 1))
    client.receiving[3] = last - 1
    client.works()
    assert client.changes == changes and client.receiving[3] == last, client.receiving[3]
    client.works()
    assert client.changes == changes + 1 and client.receiving[3] == 1, client.receiving[3]
    # A goodbye right behind the last request. The client waits for the end.
    client.client.sendall(client.seal(23, client.request(b"last")) + client.seal(21, b"\1\0"))
    got = client.answer()[1], client.outcome(False)
    if got != (b"POST 4 last", 0):
        pool.wrong("records", "goodbye behind a request", got)


def part_handshakes(pool, seconds):
    """Wrong messages and records before the end of the handshake."""
    rng = pool.rng
    plain = lambda kind, data: bytes([kind]) + b"\3\3" + sized(2, data)
    cases = [
        # The name, what replaces the records of a message, and the alert.
        ("two greetings", "hello", lambda c, d: d + d, 10), ("greeting in a record of data", "hello", lambda c, d: b"\x17" + d[1:], 10),
        ("greeting and one byte more", "hello", lambda c, d: plain(22, d[5:] + b"a"), 10), ("change_cipher_spec first", "hello", lambda c, d: b"\x14\3\3\0\1\1" + d, 10),
        ("empty record first", "hello", lambda c, d: plain(22, b"") + d, 10), ("alert first", "hello", lambda c, d: plain(21, b"\2\x28"), "closed"),
        ("greeting with an announced size above 16 KiB", "hello", lambda c, d: plain(22, b"\1\0\x40\1" + bytes(99)), 47),
        ("record too large", "hello", lambda c, d: b"\x16\3\1\x41\1" + bytes(99), 22), ("too large without encryption", "hello", lambda c, d: plain(22, bytes(16385)), 22), ("version 2 of SSL", "hello", lambda c, d: b"\x80\x2e\1\0\2" + bytes(50), 10),
        ("unknown kind of record", "hello", lambda c, d: b"\x18\3\3\0\3\1\0\0", 10), ("other version", "hello", lambda c, d: b"\x16\2\0" + d[3:], 70),
        ("other first message", "hello", lambda c, d: plain(22, b"\x14" + d[6:]), 10),
        ("no last message", "finished", lambda c, d: c.seal(23, b"GET / HTTP/1.1\r\n\r\n"), 20), ("altered last message", "finished", lambda c, d: d[:-1] + bytes([d[-1] ^ 1]), 20),
        ("plain last message", "finished", lambda c, d: plain(22, message(20, bytes(32))), 10),
        ("two change_cipher_spec", "finished", lambda c, d: b"\x14\3\3\0\1\1" * 2 + d, "ok"), ("65 of them", "finished", lambda c, d: b"\x14\3\3\0\1\1" * 65 + d, 10),
        ("change_cipher_spec with other contents", "finished", lambda c, d: b"\x14\3\3\0\1\2" + d, 10), ("change_cipher_spec of 2 bytes", "finished", lambda c, d: b"\x14\3\3\0\2\1\1" + d, 10),
        ("alert in place of the last message", "finished", lambda c, d: plain(21, b"\2\x2a"), "closed"),
    ]
    for name, where, wire, want in cases:
        client = Client(pool.port, wait=3)
        got = tried(client, wire=lambda n, d: wire(client, d) if n == where else d)
        if got != want:
            pool.wrong("handshakes", name, "got", got, "instead of", want)
        pool.count["handshakes"] += 1
    for name, build, want in [
            ("wrong proof", lambda d: d[:-1] + bytes([d[-1] ^ 1]), 51), ("short proof", lambda d: message(20, d[4:-1]), 50), ("long proof", lambda d: message(20, d[4:] + b"a"), 50),
            ("proof and more", lambda d: d + b"a", 10), ("proof twice", lambda d: d + d, 10), ("other message", lambda d: message(24, b"\0"), 10), ("empty proof", lambda d: message(20, b""), 50),
            ("no proof", lambda d: b"", 10)]:
        client = Client(pool.port, wait=3)
        got = tried(client, change=lambda n, d: build(d) if n == "finished" else d)
        if got != want:
            pool.wrong("handshakes", name, "got", got, "instead of", want)
        pool.count["handshakes"] += 1
    # Data that a client sends before the end, as if an earlier server had allowed it.
    ticket = [(42, b""), (41, sized(2, sized(2, b"ticket") + bytes(4)) + sized(2, sized(1, bytes(32))))]
    for shares in ((29,), ()):
        for sizes, want in [((100,), "ok"), ((16000, 16000), "ok"), ((1,) * 40, "ok"), ((16000,) * 4, 20 if shares else 10), ((), "ok")]:
            for late in (False, True):
                client = Client(pool.port, shares=shares, more=ticket, wait=3)
                early = b"".join(b"\x17\3\3" + sized(2, os.urandom(max(n, 17))) for n in sizes)
                retried = client.greeting

                def greeting(shares, retried=retried, client=client):
                    # A second greeting must not announce early data any more.
                    parts = retried(shares)
                    client.more = ticket[1:]
                    return parts
                client.greeting = greeting

                def wire(name, data):
                    if name == "hello":
                        return data + (b"" if late else b"\x14\3\3\0\1\1" + early)
                    if late and name == ("finished" if shares else "second"):
                        return early + data
                    return data
                got = tried(client, wire=wire)
                if got != want:
                    pool.wrong("handshakes", "early data", shares, sizes, late, "got", got, "instead of", want)
                pool.count["handshakes"] += 1
    # Random changes to anything on the wire. Only the outcome of an untouched handshake is known, but nothing altered may pass.
    for _ in range(int(seconds * 20)):
        client = Client(pool.port, shares=rng.choice([(29,), ()]), wait=.3)
        where, touched = rng.choice(["hello", "second", "finished"]), []

        def wire(name, data):
            if name != where:
                return data
            new = alter(data, rng)
            touched.append(new != data)
            return new
        got = tried(client, wire=wire, patient=False)
        # With an altered greeting both sides have different keys.
        if got == "ok" and any(touched) and where == "finished" or got == "silent" or got == "wrong tag" and where == "finished":
            pool.wrong("handshakes", "altered", where, "got", got)
        pool.count["handshakes"] += 1


def tried(client, patient=True, **ways):
    """The outcome of a handshake and one request."""
    try:
        client.run(**ways)
        client.works()
        return "ok"
    except Refused as alert:
        return alert.args[0]
    except socket.timeout:
        return "silent" if patient else client.outcome()
    except AssertionError as reason:
        return f"assertion {reason}"
    except InvalidTag:
        return "wrong tag"
    except (Closed, OSError):
        return "closed"
    finally:
        client.client.close()


def part_plain(pool, seconds):
    """Plain HTTP where TLS is expected, and TLS where it is not."""
    with socket.create_connection(("127.0.0.1", pool.port), timeout=5) as client:
        client.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        got = client.makefile("rb").read()
    if not got.startswith(b"HTTP/1.1 400 Bad Request\r\n") or not got.endswith(b"\r\n\r\nThis port speaks HTTPS, not plain HTTP"):
        pool.wrong("plain", got)
    server, port = pool.start([1])
    start = time.monotonic()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(b"\x16\3\1\2\0\1\0\1\xfc\3\3" + os.urandom(507))
        got = client.makefile("rb").read()
    if not got.startswith(b"HTTP/1.1 400 ") or b"not HTTPS" not in got or time.monotonic() - start > 1:
        pool.wrong("plain", "a greeting for the plain port gets", got)
    server.terminate()
    server.wait(10)
    pool.count["plain"] += 2


def part_patience(pool, seconds):
    """Clients that hold up the handshake. Others must not notice."""
    base = pool.words(pool.words(268438912, 1)[0] + 1088, 2)
    silent = [socket.create_connection(("127.0.0.1", pool.port), timeout=20) for _ in range(300)]
    greeting = b"\x16\3\1" + sized(2, (lambda c: (c.written(c.greeting((29,))), c.client.close())[0])(Client(pool.port)))
    for i, client in enumerate(silent):
        client.sendall(greeting[:i % 7])
    drops = [socket.create_connection(("127.0.0.1", pool.port), timeout=20) for _ in range(20)]
    waits = [Client(pool.port, wait=20) for _ in range(20)]
    for client in waits:
        # This one never sends its last message.
        client.log = client.written(client.greeting((29,)))
        client.client.sendall(client.plain(22, client.log))
    start, longest, sent = time.monotonic(), 0, 0
    ends = {}
    while time.monotonic() - start < 13:
        for client in drops:
            with contextlib.suppress(OSError):
                client.sendall(greeting[sent:sent + 1])
        sent += 1
        before = time.monotonic()
        pool.healthy("patience")
        longest = max(longest, time.monotonic() - before)
        for client in [*silent, *drops, *(w.client for w in waits)]:
            if client not in ends:
                with contextlib.suppress(BlockingIOError):
                    client.setblocking(False)
                    try:
                        if not client.recv(65536):
                            ends[client] = time.monotonic() - start
                    except ConnectionResetError:
                        ends[client] = time.monotonic() - start
        time.sleep(.05)
    late = [t for t in ends.values() if t > 11.5]
    if len(ends) != 340 or late or longest > .5:
        pool.wrong("patience", len(ends), "of 340 ended, late", late[:5], f"longest wait of others {longest:.3f}")
    print(f"patience: 340 clients that do not finish ended after {min(ends.values(), default=0):.1f} to {max(ends.values(), default=0):.1f} s, others waited {1000 * longest:.0f} ms at most")
    for client in ends:
        client.close()
    finished, failed = pool.words(pool.words(268438912, 1)[0] + 1088, 2)
    if failed - base[1] < 340:
        pool.wrong("patience", "the server counts only", failed - base[1], "failed handshakes")
    if waiting := unfinished(pool):
        pool.wrong("patience", "the server still counts", waiting, "unfinished handshakes")
    pool.count["patience"] += 340


def unfinished(pool):
    table = pool.words(268438912, 1)[0]
    return pool.words(table + 1080, 1)[0] + sum(pool.words(pool.words(table + 1184, 1)[0] + 256 * i + 224, 1)[0] for i in range(pool.words(table + 1168, 1)[0]))


def part_memory(pool, seconds):
    """Keys of ended connections must not stay in the memory that the processes share."""
    known = []
    for i in range(12):
        client = Client(pool.port, groups=(23,) if i % 3 == 0 else (4588, 29) if i % 3 == 1 else (29,), shares=() if i % 4 == 0 else (23,) if i % 3 == 0 else (29,), wait=3)
        client.run()
        client.works()
        known += client.known.items()
        if i % 2:
            client.client.sendall(client.seal(21, b"\1\0"))
        client.client.close()
    time.sleep(1)
    shared, private = collections.Counter(), collections.Counter()
    for pid in pool.processes():
        for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
            area, rights, *_ = line.split()
            if "r" not in rights or "[v" in line or "s" in rights and pid != pool.server.pid:
                continue
            start, stop = (int(x, 16) for x in area.split("-"))
            with open(f"/proc/{pid}/mem", "rb", 0) as memory, contextlib.suppress(OSError):
                memory.seek(start)
                data = memory.read(stop - start)
                for name, key in known:
                    if key in data:
                        (shared if "s" in rights else private)[name] += 1
    if shared:
        pool.wrong("memory", "keys stay in the shared memory:", dict(shared))
    # The key for the last message of the client is worth nothing when that has been checked.
    del private["own finished key"]
    if private:
        pool.wrong("memory", "keys stay in the memory of a worker:", dict(private))
    pool.count["memory"] += len(known)


def part_sockets(pool, seconds):
    """WebSocket messages and large answers with changes of the key between them."""
    rng = pool.rng
    client = Client(pool.port, wait=8)
    client.run()
    client.client.sendall(client.seal(23, b"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==\r\n\r\n"))
    got = b""
    while not got.endswith(b"\x81\x07welcome"):
        got += client.read()
    for i in range(60):
        body = rng.randbytes(rng.choice([1, 100, 125])) if i % 5 else rng.randbytes(60000)
        head = b"\x82" + (bytes([128 + len(body)]) if len(body) < 126 else b"\xfe" + struct.pack(">H", len(body)))
        frame, mask = b"", bytes(4)
        data = head + mask + body
        while data:
            n = rng.choice([1, 7, 16384, 16384])
            frame, data = frame + client.seal(23, data[:n]), data[n:]
        client.client.sendall(frame)
        if i % 3 == 0:
            client.turn(ask=i % 2 == 0)
        want = b"\x82" + (bytes([len(body)]) if len(body) < 126 else b"\x7e" + struct.pack(">H", len(body))) + body
        got = client.data(len(want))
        assert got == want
        pool.count["sockets"] += 1
    assert client.changes >= 9, client.changes
    client.client.sendall(client.seal(23, b"\x88\x82\0\0\0\0\3\xe8"))
    assert client.data(4) == b"\x88\2\3\xe8" and client.outcome(False) == 0
    # A large answer to a client that reads late and changes keys meanwhile.
    client = Client(pool.port, wait=8)
    client.client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 20000)
    client.run()
    client.client.sendall(client.seal(23, client.request(path="/big?5000000")))
    time.sleep(.5)
    client.turn(ask=True)
    head, body = client.answer()
    assert body == b"a" * 5000000
    client.works()
    assert client.changes == 1
    client.client.close()
    # A file goes from its descriptor straight into records, and every rest of them waits elsewhere.
    whole = rng.randbytes(5000000)
    (pool.folder / "whole").write_bytes(whole)
    for buffer in (30000, 100000, None):
        client = Client(pool.port, wait=8)
        if buffer:
            client.client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
        client.run()
        client.client.sendall(client.seal(23, client.request(path=f"/file?{pool.folder / 'whole'}")))
        time.sleep(.1)
        head, body = client.answer()
        assert body == whole
        client.works()
        client.client.close()
        pool.count["sockets"] += 1
    # A file that loses its end before the answer. No goodbye may say that this was all.
    client = Client(pool.port, wait=8)
    client.run()
    client.client.sendall(client.seal(23, client.request(path=f"/later?{pool.folder / 'whole'}")))
    time.sleep(.2)
    os.truncate(pool.folder / "whole", 1000)
    got = client.outcome(False)
    said = pool.log.read()
    if got != "closed" or "whole" not in said:
        pool.wrong("sockets", "a file without its end", got, said)
    # Whether the kernel still sends from pages that have new contents already only shows with several clients that take much at a time.
    whole = rng.randbytes(30000000)
    (pool.folder / "whole").write_bytes(whole)

    def fast(_number):
        with pool.context.wrap_socket(socket.create_connection(("127.0.0.1", pool.port), timeout=20), server_hostname="localhost") as client:
            client.sendall(f"GET /file?{pool.folder / 'whole'} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
            return client.makefile("rb").read().split(b"\r\n\r\n", 1)[1] == whole
    with concurrent.futures.ThreadPoolExecutor(4) as many:
        assert all(many.map(fast, range(12)))
    pool.count["sockets"] += 12
    (pool.folder / "whole").unlink()


def run_program(*command, data=None, wait=20):
    return subprocess.run(list(map(str, command)), input=data, capture_output=True, timeout=wait)


def part_programs(pool, seconds):
    """Other programs as clients."""
    root, there = pool.folder / "root.pem", f"127.0.0.1:{pool.port}"
    openssl = ["openssl", "s_client", "-connect", there, "-CAfile", root, "-verify_return_error", "-servername"]
    request = b"POST /x HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 2\r\n\r\nhi"
    known = run_program("openssl", "list", "-kem-algorithms").stdout
    for suite in ("TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256"):
        for group in ("X25519", "P-256", "P-384:X25519", "P-521:P-256") + (("X25519MLKEM768", "P-384:X25519MLKEM768") if b"X25519MLKEM768" in known else ()):
            for host in ("localhost", "rsa.test", "ed.test"):
                done = run_program(*openssl, host, "-verify_hostname", host, "-ciphersuites", suite, "-groups", group, "-alpn", "h2,http/1.1", "-ign_eof", data=request)
                if not done.stdout.count(b"POST 2 hi") or suite.encode() not in done.stdout or b"ALPN protocol: http/1.1" not in done.stdout:
                    pool.wrong("programs", "openssl", suite, group, host, done.stderr[-300:], done.stdout[-300:])
                pool.count["programs"] += 1
    # K changes both keys and k only the own one.
    with subprocess.Popen([*map(str, openssl), "localhost", "-crlf"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as one:
        time.sleep(.5)
        for word in (b"K\n", b"k\n", b"GET / HTTP/1.1\nHost: x\nX: \n", b"K\n", b"X: 1\nConnection: close\n\n"):
            one.stdin.write(word)
            one.stdin.flush()
            time.sleep(.3)
        out = one.communicate(timeout=10)[0]
        if b"GET 0 " not in out or out.count(b"KEYUPDATE") != 3:
            pool.wrong("programs", "openssl with new keys", out[-600:])
    for old in ("-tls1_2", "-tls1_1"):
        done = run_program(*openssl, "localhost", old, "-cipher", "ALL:@SECLEVEL=0", data=request)
        if b"alert protocol version" not in done.stderr:
            pool.wrong("programs", "openssl", old, done.stderr[-300:])
    done = run_program(*openssl, "localhost", "-alpn", "h2", data=request)
    # Older versions have no words for this alert.
    if b"SSL alert number 120" not in done.stderr:
        pool.wrong("programs", "openssl with h2", done.stderr[-300:])
    if shutil.which("curl"):
        (pool.folder / "body").write_bytes(os.urandom(300000).hex().encode())
        for host in ("localhost", "rsa.test", "x.wild.test", "ed.test"):
            done = run_program("curl", "-sS", "--cacert", root, "--resolve", f"{host}:{pool.port}:127.0.0.1", "--data-binary", f"@{pool.folder / 'body'}", f"https://{host}:{pool.port}/", f"https://{host}:{pool.port}/")
            if done.stdout != 2 * (b"POST 600000 " + (pool.folder / "body").read_bytes()):
                pool.wrong("programs", "curl", host, done.stderr, len(done.stdout))
        pool.count["programs"] += 4
    # Many clients at once with the module of Python.
    failed = []

    def loop(number):
        try:
            for i in range(20):
                with pool.context.wrap_socket(socket.create_connection(("127.0.0.1", pool.port), timeout=10), server_hostname="localhost") as client:
                    for j in range(3):
                        body = os.urandom(random.choice([1, 1000, 30000])).hex().encode()
                        client.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                        want = b"POST %d " % len(body) + body
                        got = client.recv(1 << 20)
                        while not got.endswith(want):
                            part = client.recv(1 << 20)
                            assert part, "closed"
                            got += part
        except (OSError, AssertionError) as reason:
            failed.append(repr(reason))
    threads = [threading.Thread(target=loop, args=(i,)) for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if failed:
        pool.wrong("programs", "python", failed[:3])
    pool.count["programs"] += 320


def part_renewal(pool, seconds):
    """New files take effect without a restart, and files that do not fit do not."""
    # Each worker looks at the files with its next handshake, so one worker makes every step certain.
    everything = pool.server, pool.port
    pool.server, pool.port = pool.start([1, *pool.files["p256"]])
    try:
        renewal(pool)
    finally:
        pool.server.terminate()
        pool.server.wait(10)
        pool.server, pool.port = everything
    pool.count["renewal"] += 1


def renewal(pool):
    old = Client(pool.port, wait=20).run()
    old.works()

    def shown():
        client = Client(pool.port).run()
        client.client.close()
        return client.certificate

    def put(which, data, age=60):
        # A new file under the old name, as the usual programs do it.
        path = pool.files["p256"][which]
        fresh = path.with_suffix(".new")
        fresh.write_bytes(data)
        when = time.time() - age
        os.utime(fresh, (when, when))
        fresh.replace(path)
    new = Issued("leaf", pool.root, "p256", ("localhost", "127.0.0.1"))
    put(0, new.pem + pool.root.pem, 50)
    for _ in range(20):
        if shown() != pool.leaves["p256"].der:
            pool.wrong("renewal", "a certificate without its key took effect")
    said = pool.log.read()
    if said.count("goes on with its old certificate: the private key in") != 1:
        pool.wrong("renewal", "the log says", said)
    put(1, new.secret(), 40)
    if any(shown() != new.der for _ in range(20)):
        pool.wrong("renewal", "the new certificate does not take effect")
    put(0, b"nothing", 30)
    pool.files["p256"][1].unlink()
    if any(shown() != new.der for _ in range(20)):
        pool.wrong("renewal", "damaged files take effect")
    put(0, pool.leaves["p256"].pem + pool.root.pem, 20)
    put(1, pool.leaves["p256"].secret(), 0)
    if shown() != new.der:
        pool.wrong("renewal", "a file that has just changed takes effect at once")
    time.sleep(2.3)
    if any(shown() != pool.leaves["p256"].der for _ in range(20)):
        pool.wrong("renewal", "the old certificate does not come back")
    old.works()
    old.client.close()
    pool.log.read()


def part_deaths(pool, seconds):
    """Workers that die in the middle of anything. A client sees whole answers, a cut
    connection or a crash of the handler, but never bytes that do not open."""
    end, rng, tally = time.monotonic() + seconds, pool.rng, collections.Counter()
    stop = threading.Event()

    def killer():
        while not stop.is_set():
            time.sleep(rng.random() * .1)
            with contextlib.suppress(OSError, IndexError):
                os.kill(rng.choice(pool.processes()[1:]), signal.SIGKILL)
                tally["killed workers"] += 1

    def loop(number):
        while time.monotonic() < end:
            client = None
            try:
                client = Client(pool.port, wait=10)
                client.run()
                for i in range(20):
                    size = random.choice([10, 1000, 300000, 3000000])
                    client.client.sendall(client.seal(23, client.request(path=f"/big?{size}")))
                    head, body = client.answer()
                    if head.startswith(b"HTTP/1.1 500 "):
                        tally["answers 500"] += 1
                        break
                    assert body == b"a" * size
                    tally["whole answers"] += 1
            except (Closed, ConnectionError, Refused):
                tally["cut connections"] += 1
            except (AssertionError, InvalidTag, OSError, ValueError) as reason:
                pool.wrong("deaths", repr(reason))
                return
            finally:
                if client:
                    client.client.close()
    threads = [threading.Thread(target=loop, args=(i,)) for i in range(12)]
    deaths = threading.Thread(target=killer)
    for thread in [*threads, deaths]:
        thread.start()
    for thread in threads:
        thread.join()
    stop.set()
    deaths.join()
    time.sleep(1)
    said = [line for line in pool.log.read().splitlines() if "was ended from outside" not in line]
    if said:
        pool.wrong("deaths", "the server says", said[:5])
    if waiting := unfinished(pool):
        pool.wrong("deaths", "the server still counts", waiting, "unfinished handshakes")
    table = pool.words(268438912, 1)[0]
    capacity, highest = pool.words(table + 40, 1)[0], pool.words(table + 32, 1)[0]
    start = time.monotonic()
    while left := [(fd, record) for fd in range(highest + 1) if (record := pool.words(table + 4096 + 128 * fd, 16))[0]]:
        if time.monotonic() - start > 5:
            pool.wrong("deaths", "a connection stays in the table", left[:2], "time", pool.words(table + 16, 1)[0])
            break
        time.sleep(.1)
    tally["ms until the table was empty"] = round(1000 * (time.monotonic() - start))
    print("deaths:", ", ".join(f"{n} {k}" for k, n in tally.items()), f"of {capacity} places")
    pool.count["deaths"] += tally["killed workers"]


PARTS = {name.removeprefix("part_"): part for name, part in list(globals().items()) if name.startswith("part_")}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30, help="how long the random parts take together")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--only", choices=PARTS, action="append", help="run only this part")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="duoryn-tls-server-") as folder:
        pool = Pool(Path(folder), options.seed)
        chosen = options.only or list(PARTS)
        try:
            for name in chosen:
                start = time.monotonic()
                try:
                    PARTS[name](pool, options.seconds / len([n for n in chosen if n in ("greetings", "cuts", "handshakes", "deaths")] or [1]))
                except (Refused, Closed, OSError, AssertionError, InvalidTag, ValueError, KeyError, subprocess.TimeoutExpired) as reason:
                    line = sys.exc_info()[2]
                    while line.tb_next:
                        line = line.tb_next
                    pool.wrong(name, "stops at line", line.tb_lineno, repr(reason))
                pool.healthy(name)
                print(f"{name}: {pool.count[name]} in {time.monotonic() - start:.1f} s", flush=True)
        finally:
            pool.server.terminate()
            if pool.server.wait(15):
                pool.wrong("the server ends with", pool.server.returncode, pool.log.read()[:500])
    print(f"seed {options.seed}: {len(pool.problems)} problems")
    sys.exit(bool(pool.problems))


if __name__ == "__main__":
    main()
