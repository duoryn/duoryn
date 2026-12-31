"""Altered handshakes, records and certificates against the TLS client.

Small servers for TLS 1.3 and 1.2 let a test change every message before or after it
is protected. No change may crash the client, hang it or make it accept what the
signature, the Finished message or the keys protect. Needs the Python package
`cryptography` and the openssl command.

    python3 -B tests/tls_fuzz.py --seconds 60 --seed 1
"""
import argparse
import calendar
import collections
import concurrent.futures
import datetime
import hashlib
import hmac
import ipaddress
import os
from pathlib import Path
import random
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305

import mlkem
from opened import opened

DUO = Path(__file__).resolve().parents[1] / "duoryn"
# The suites of TLS 1.2 for ECDSA, and with 4 more those for RSA, except for the last: there it is 1 less.
OLD = {0xc02b: ("sha256", 16, AESGCM), 0xc02c: ("sha384", 32, AESGCM), 0xcca9: ("sha256", 32, ChaCha20Poly1305)}
OLD |= {suite + (4 if suite < 0xcc00 else -1): what for suite, what in OLD.items()}
SUITES = {0x1301: ("sha256", 16, AESGCM), 0x1302: ("sha384", 32, AESGCM), 0x1303: ("sha256", 32, ChaCha20Poly1305)}


def sized(count, data):
    return len(data).to_bytes(count, "big") + data


def message(kind, body):
    return bytes([kind]) + sized(3, body)


def extension(kind, body):
    return struct.pack(">H", kind) + sized(2, body)


class Mldsa:
    """A key for ML-DSA in the hands of the program beneath, because not every openssl knows such keys."""
    app = None

    def __init__(self, size):
        self.size, self.secret = size, os.urandom(32)
        self.name = wrapped(48, wrapped(6, bytes.fromhex("6086480165030403") + bytes([{65: 18, 87: 19}[size]])))
        self.system = wrapped(48, self.name + wrapped(3, b"\0" + self.ask("open", b"")))

    def ask(self, what, data):
        return subprocess.run([self.app, "mldsa", str(self.size), what, self.secret.hex()], input=data, capture_output=True, check=True, timeout=30).stdout

    def sign(self, data):
        return self.ask("sign", data)


def signed(key, data):
    """The signature within a certificate."""
    if isinstance(key, rsa.RSAPrivateKey):
        return key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return key.sign(data, ec.ECDSA(hashes.SHA256())) if isinstance(key, ec.EllipticCurvePrivateKey) else key.sign(data)


def exchanged(der, key, signer):
    """The certificate with a key or a signature that the package cryptography cannot make."""
    whole = next(elements(der))[1]
    body, at = next(elements(der, whole)), 0
    parts, at = [], whole + body[1]
    while at < whole + body[1] + body[2]:
        _, head, size = next(elements(der, at))
        parts.append(der[at:at + head + size])
        at += head + size
    if isinstance(signer, Mldsa):
        parts[2] = signer.name
    if isinstance(key, Mldsa):
        parts[6] = key.system
    inner = wrapped(48, b"".join(parts))
    return wrapped(48, inner + parts[2] + wrapped(3, b"\0" + signed(signer, inner)))


class Issued:
    """A certificate with its key."""
    def __init__(self, name, by=None, kind="p256", names=("localhost",), authority=False, depth=None, limits=None):
        self.key = (Mldsa(int(kind[5:])) if kind.startswith("mldsa") else rsa.generate_private_key(65537, 2048) if kind == "rsa" else ed25519.Ed25519PrivateKey.generate() if kind == "ed25519" else
                    ec.generate_private_key(ec.SECP384R1() if kind == "p384" else ec.SECP256R1()))
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
        signer, spare = (by or self).key, ec.generate_private_key(ec.SECP256R1())
        now, day = datetime.datetime.now(datetime.timezone.utc), datetime.timedelta(days=1)
        self.first, self.last = now - day, now + 30 * day
        new = (x509.CertificateBuilder().subject_name(subject).issuer_name(by.issued.subject if by else subject)
               .public_key((spare if isinstance(self.key, Mldsa) else self.key).public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(self.first).not_valid_after(self.last)
               .add_extension(x509.BasicConstraints(authority, depth), True)
               .add_extension(x509.KeyUsage(not authority, False, False, False, False, authority, authority, False, False), True))
        if not authority:
            new = new.add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), False)
            new = new.add_extension(x509.SubjectAlternativeName([
                x509.IPAddress(ipaddress.ip_address(n)) if n[0].isdigit() else x509.DNSName(n) for n in names]), False)
        if limits:
            new = new.add_extension(limits, True)
        self.issued = new.sign(spare if isinstance(signer, Mldsa) else signer, None if isinstance(signer, ed25519.Ed25519PrivateKey) else hashes.SHA256())
        self.der = self.issued.public_bytes(serialization.Encoding.DER)
        if isinstance(self.key, Mldsa) or isinstance(signer, Mldsa):
            self.issued = x509.load_der_x509_certificate(exchanged(self.der, self.key, signer))
            self.der = self.issued.public_bytes(serialization.Encoding.DER)
        self.pem = self.issued.public_bytes(serialization.Encoding.PEM)

    def secret(self):
        """The private key as a PEM file."""
        return self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


class Closed(Exception):
    pass


class Refused(Exception):
    """The client sent an alert."""


class Server:
    """One connection. change() sees a message before it counts for the
    transcript, wire() sees the records."""
    def __init__(self, client, chain, key, suite=0x1301, group=29, ask=False, cookie=b"", dummy=True, wait=5):
        client.settimeout(wait)
        self.client, self.chain, self.key, self.suite, self.group = client, chain, key, suite, group
        self.ask, self.cookie, self.dummy = ask, cookie, dummy
        self.name, self.size, self.cipher = (SUITES | OLD)[suite]
        self.held, self.log, self.sending, self.receiving, self.changes, self.asked = b"", b"", None, None, 0, None

    def digest(self, data):
        return hashlib.new(self.name, data).digest()

    def mac(self, key, data):
        return hmac.new(key, data, self.name).digest()

    def expand(self, secret, label, context, size):
        return self.mac(secret, struct.pack(">H", size) + sized(1, b"tls13 " + label) + sized(1, context) + b"\1")[:size]

    def keys(self, secret):
        return [secret, self.cipher(self.expand(secret, b"key", b"", self.size)), self.expand(secret, b"iv", b"", 12), 0]

    def nonce(self, keys):
        value = int.from_bytes(keys[2], "big") ^ keys[3]
        keys[3] += 1
        return value.to_bytes(12, "big")

    def seal(self, kind, data, pad=0):
        inner = data + bytes([kind]) + bytes(pad)
        head = b"\x17\x03\x03" + struct.pack(">H", len(inner) + 16)
        return head + self.sending[1].encrypt(self.nonce(self.sending), inner, head)

    def plain(self, kind, data):
        return bytes([kind]) + b"\x03\x03" + sized(2, data)

    def exact(self, n):
        while len(self.held) < n:
            part = self.client.recv(65536)
            if not part:
                raise Closed
            self.held += part
        part, self.held = self.held[:n], self.held[n:]
        return part

    def record(self):
        head = self.exact(5)
        kind, data = head[0], self.exact(int.from_bytes(head[3:], "big"))
        if kind == 23 and self.receiving:
            inner = self.receiving[1].decrypt(self.nonce(self.receiving), data, head).rstrip(b"\0")
            kind, data = inner[-1], inner[:-1]
        if kind == 21:
            raise Refused(data[1])
        return kind, data

    def handshake(self):
        while True:
            kind, data = self.record()
            if kind == 22:
                return data
            if kind != 20:
                raise ValueError(kind)

    def hello(self):
        data = self.handshake()
        self.log += data
        at = 38
        self.session = data[at + 1:at + 1 + data[at]]
        at += 1 + data[at]
        at += 2 + int.from_bytes(data[at:at + 2], "big")
        at += 1 + data[at] + 2
        self.extensions, self.shares = {}, {}
        while at < len(data):
            kind, size = struct.unpack(">HH", data[at:at + 4])
            self.extensions[kind] = data[at + 4:at + 4 + size]
            at += 4 + size
        shares = self.extensions[51][2:]
        while shares:
            group, size = struct.unpack(">HH", shares[:4])
            self.shares[group], shares = shares[4:4 + size], shares[4 + size:]

    def answer(self, value, extensions):
        return message(2, b"\x03\x03" + value + sized(1, self.session) + struct.pack(">H", self.suite) + b"\0" + sized(2, extensions))

    def run(self, change=lambda name, data: data, wire=lambda name, data: data):
        dummy = self.plain(20, b"\1") if self.dummy else b""
        version, group = extension(43, b"\3\4"), struct.pack(">H", self.group)
        self.hello()
        if self.group not in self.shares or self.cookie:
            wanted = version + (extension(51, group) if self.group not in self.shares else b"")
            if self.cookie:
                wanted += extension(44, sized(2, self.cookie))
            retry = change("retry", self.answer(hashlib.sha256(b"HelloRetryRequest").digest(), wanted))
            self.log = message(254, self.digest(self.log)) + retry
            self.client.sendall(wire("retry", self.plain(22, retry) + dummy))
            self.hello()
        form = serialization.PublicFormat
        if self.group == 29:
            secret = x25519.X25519PrivateKey.generate()
            mine = secret.public_key().public_bytes(serialization.Encoding.Raw, form.Raw)
            shared = secret.exchange(x25519.X25519PublicKey.from_public_bytes(self.shares[29]))
        elif self.group == 4588:
            secret = x25519.X25519PrivateKey.generate()
            sent, shared = mlkem.wrap(self.shares[4588][:1184], os.urandom(32))
            mine = sent + secret.public_key().public_bytes(serialization.Encoding.Raw, form.Raw)
            shared += secret.exchange(x25519.X25519PublicKey.from_public_bytes(self.shares[4588][1184:]))
        else:
            secret = ec.generate_private_key(ec.SECP256R1())
            mine = secret.public_key().public_bytes(serialization.Encoding.X962, form.UncompressedPoint)
            shared = secret.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), self.shares[23]))
        first = change("hello", self.answer(os.urandom(32), version + extension(51, group + sized(2, mine))))
        self.log += first
        none = self.digest(b"")
        n = len(none)
        early = self.mac(bytes(n), bytes(n))
        middle = self.mac(self.expand(early, b"derived", none, n), shared)
        mark = self.digest(self.log)
        theirs, own = self.expand(middle, b"c hs traffic", mark, n), self.expand(middle, b"s hs traffic", mark, n)
        self.sending, self.receiving = self.keys(own), self.keys(theirs)
        start, flight = wire("hello", self.plain(22, first) + dummy), b""
        def add(name, data):
            nonlocal flight
            data = change(name, data)
            self.log += data
            flight += data
        add("settings", message(8, sized(2, extension(0, b"") + extension(16, sized(2, sized(1, b"http/1.1"))))))
        if self.ask:
            add("request", message(13, b"\0" + sized(2, extension(13, b"\0\2\4\3"))))
        add("certificate", message(11, b"\0" + sized(3, b"".join(sized(3, d) + b"\0\0" for d in self.chain))))
        data = b" " * 64 + b"TLS 1.3, server CertificateVerify\0" + self.digest(self.log)
        if isinstance(self.key, rsa.RSAPrivateKey):
            scheme, seal = 0x0804, self.key.sign(data, padding.PSS(padding.MGF1(hashes.SHA256()), 32), hashes.SHA256())
        elif not isinstance(self.key, ec.EllipticCurvePrivateKey):
            scheme, seal = {65: 0x0905, 87: 0x0906}[self.key.size] if isinstance(self.key, Mldsa) else 0x0807, self.key.sign(data)
        else:
            scheme, way = (0x0403, hashes.SHA256()) if self.key.curve.key_size == 256 else (0x0503, hashes.SHA384())
            seal = self.key.sign(data, ec.ECDSA(way))
        add("proof", message(15, struct.pack(">H", scheme) + sized(2, seal)))
        add("finished", message(20, self.mac(self.expand(own, b"finished", b"", n), self.digest(self.log))))
        main, mark = self.mac(self.expand(middle, b"derived", none, n), bytes(n)), self.digest(self.log)
        next_keys = [self.keys(self.expand(main, label, mark, n)) for label in (b"s ap traffic", b"c ap traffic")]
        self.client.sendall(start + wire("flight", b"".join(self.seal(22, flight[i:i + 16000]) for i in range(0, len(flight), 16000))))
        got = b""
        while len(got) < 4 + n + 8 * self.ask:
            got += self.handshake()
        if self.ask:
            assert got[:8] == message(11, bytes(4))
            self.log, got = self.log + got[:8], got[8:]
        assert got == message(20, self.mac(self.expand(theirs, b"finished", b"", n), self.digest(self.log)))
        self.sending, self.receiving = next_keys

    def later(self, keys):
        return self.keys(self.expand(keys[0], b"traffic upd", b"", len(keys[0])))

    def turn(self, ask=False):
        """Change the own key and perhaps ask the client for a new one."""
        self.client.sendall(self.seal(22, message(24, bytes([ask]))))
        self.sending = self.later(self.sending)

    def read(self):
        while True:
            kind, data = self.record()
            if kind == 23:
                return data
            if kind != 22 or data[:4] != b"\x18\0\0\1":
                raise ValueError((kind, data[:20]))
            self.receiving = self.later(self.receiving)
            self.changes, self.asked = self.changes + 1, data[4]


class Older(Server):
    """The same for TLS 1.2. All up to the wish for the client's part leaves without protection."""
    marker = b""

    def spread(self, secret, label, seed, size):
        step = seed = label + seed
        out = b""
        while len(out) < size:
            step = self.mac(secret, step)
            out += self.mac(secret, step + seed)
        return out[:size]

    def parts(self, keys, front=b""):
        """The number of a record, its nonce and what stands in front of the contents."""
        start, number = keys[1], keys[2].to_bytes(8, "big")
        keys[2] += 1
        if len(start) == 12:
            return number, (int.from_bytes(start, "big") ^ int.from_bytes(number, "big")).to_bytes(12, "big"), b""
        return number, start + (front or number), front or number

    def seal(self, kind, data, pad=0):
        number, nonce, front = self.parts(self.sending)
        body = front + self.sending[0].encrypt(nonce, data, number + bytes([kind]) + b"\3\3" + struct.pack(">H", len(data)))
        return bytes([kind]) + b"\3\3" + sized(2, body)

    def record(self):
        head = self.exact(5)
        kind, data = head[0], self.exact(int.from_bytes(head[3:], "big"))
        if self.receiving:
            number, nonce, front = self.parts(self.receiving, data[:8])
            data = data[len(front):]
            data = self.receiving[0].decrypt(nonce, data, number + head[:3] + struct.pack(">H", len(data) - 16))
        if kind == 20 and self.next_keys:
            self.receiving, self.next_keys = self.next_keys, None
        if kind == 21:
            raise Refused(data[1])
        return kind, data

    def run(self, change=lambda name, data: data, wire=lambda name, data: data):
        self.next_keys, flight = None, b""
        self.hello()
        client = self.log[6:38]
        value = os.urandom(24) + (self.marker or os.urandom(8))
        self.session = random.choice([b"", os.urandom(32)])
        def add(name, data):
            nonlocal flight
            data = change(name, data)
            self.log += data
            flight += data
        add("hello", self.answer(value, extension(23, b"") + extension(0xff01, b"\0") + extension(11, b"\1\0") + extension(16, sized(2, sized(1, b"http/1.1")))))
        add("certificate", message(11, sized(3, b"".join(sized(3, d) for d in self.chain))))
        form = serialization.PublicFormat
        if self.group == 29:
            secret = x25519.X25519PrivateKey.generate()
            mine = secret.public_key().public_bytes(serialization.Encoding.Raw, form.Raw)
        else:
            curve = ec.SECP256R1() if self.group == 23 else ec.SECP384R1()
            secret = ec.generate_private_key(curve)
            mine = secret.public_key().public_bytes(serialization.Encoding.X962, form.UncompressedPoint)
        what = b"\3" + struct.pack(">H", self.group) + sized(1, mine)
        way, scheme = random.choice([(hashes.SHA256(), 4), (hashes.SHA384(), 5)] + [(hashes.SHA512(), 6)] * isinstance(self.key, rsa.RSAPrivateKey))
        if isinstance(self.key, ed25519.Ed25519PrivateKey):
            scheme, seal = 0x0807, self.key.sign(client + value + what)
        elif not isinstance(self.key, rsa.RSAPrivateKey):
            scheme, seal = 256 * scheme + 3, self.key.sign(client + value + what, ec.ECDSA(way))
        elif random.random() < .5:
            scheme, seal = 256 * scheme + 1, self.key.sign(client + value + what, padding.PKCS1v15(), way)
        else:
            scheme, seal = 0x800 + scheme, self.key.sign(client + value + what, padding.PSS(padding.MGF1(way), way.digest_size), way)
        add("exchange", message(12, what + struct.pack(">H", scheme) + sized(2, seal)))
        if self.ask:
            add("request", message(13, b"\1\x40" + sized(2, b"\4\3") + sized(2, b"")))
        add("done", message(14, b""))
        size = random.choice([16000, 16000, 1000, 50])
        self.client.sendall(wire("hello", b"".join(self.plain(22, flight[i:i + size]) for i in range(0, len(flight), size))))
        got = b""
        while len(got) < (at := 7 * self.ask) + 5 or len(got) < at + 5 + got[at + 4]:
            got += self.handshake()
        if self.ask:
            assert got[:7] == message(11, bytes(3))
        theirs = got[7 * self.ask:]
        assert theirs[0] == 16 and len(theirs) == 5 + theirs[4], theirs[:5]
        self.log += got
        if self.group == 29:
            shared = secret.exchange(x25519.X25519PublicKey.from_public_bytes(theirs[5:]))
        else:
            shared = secret.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(curve, theirs[5:]))
        main = self.spread(shared, b"extended master secret", self.digest(self.log), 48)
        start = 12 if self.cipher is ChaCha20Poly1305 else 4
        keys, n = self.spread(main, b"key expansion", value + client, 2 * (self.size + start)), self.size
        self.next_keys = [self.cipher(keys[:n]), keys[2 * n:2 * n + start], 0]
        self.sending = [self.cipher(keys[n:2 * n]), keys[2 * n + start:], 0]
        last = self.handshake()
        assert self.receiving and last == message(20, self.spread(main, b"client finished", self.digest(self.log), 12))
        self.log += last
        last = change("finished", message(20, self.spread(main, b"server finished", self.digest(self.log), 12)))
        self.client.sendall(wire("flight", self.plain(20, b"\1") + self.seal(22, last)))

    def read(self):
        kind, data = self.record()
        if kind != 23:
            raise ValueError((kind, data[:20]))
        return data


# Records after the handshake. Each case has a program for the server and the
# line that the client prints in the end.
CASES = []


def case(want, *sizes, suite=0x1301, wait=700):
    def add(run):
        CASES.append((run.__name__, want, sizes or (65536,), suite, wait, run))
        return run
    return add


class Peer:
    """Reads what the client sends back while the test goes on."""
    def __init__(self, server):
        self.server, self.got = server, b""
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        try:
            while True:
                self.got += self.server.read()
        except (Refused, Closed, OSError):
            pass

    def expect(self, data):
        end = time.time() + 8
        while len(self.got) < len(data) and time.time() < end and self.thread.is_alive():
            time.sleep(.003)
        assert self.got == data, (len(self.got), len(data))


def goodbye(s):
    s.client.sendall(s.seal(21, b"\1\0"))


def any_sizes(s, peer):
    data = b""
    for _ in range(60):
        part = os.urandom(random.choice([0, 1, 2, 100, 1000, 16383, 16384, random.randrange(1, 16385)]))
        record, data = s.seal(23, part, pad=random.choice([0, 0, 1, 500]) if len(part) < 15000 else 0), data + part
        while record:
            n = random.choice([1, 3, 5, 6, 100, 20000])
            s.client.sendall(record[:n])
            record = record[n:]
    peer.expect(data)
    goodbye(s)


for number in [*SUITES, 0xc02b, 0xc02c, 0xcca9]:
    for reads in ((1048576,), (65536, 16384), (16645,), (16644,), (16646, 3), (1, 7, 100000, 16384), (5000,), (16777216, 1)):
        case("end *", *reads, suite=number, wait=3000)(any_sizes)


@case("end 6", 16384)
def key_change(s, peer):
    s.turn(ask=True)
    s.client.sendall(s.seal(23, b"abc"))
    peer.expect(b"abc")
    assert (s.changes, s.asked) == (1, 0)
    s.turn()
    s.client.sendall(s.seal(23, b"def"))
    peer.expect(b"abcdef")
    goodbye(s)


@case("end 300")
def many_key_changes(s, peer):
    data = b""
    for i in range(100):
        s.turn(ask=i % 3 == 0)
        data += (part := os.urandom(3))
        s.client.sendall(s.seal(23, part))
    peer.expect(data)
    goodbye(s)


@case("end 5")
def tickets_in_pieces(s, peer):
    s.client.sendall(s.seal(22, 2 * message(4, os.urandom(200))) + s.seal(23, b"abc"))
    left = message(4, os.urandom(60000)) + message(4, os.urandom(9))
    while left:
        n = random.choice([1, 2, 3, 5, 1000, 16384])
        s.client.sendall(s.seal(22, left[:n]))
        left = left[n:]
    s.client.sendall(s.seal(23, b"de"))
    peer.expect(b"abcde")
    goodbye(s)


@case("end 3", wait=10000)
def empty_records(s, peer):
    s.client.sendall(b"".join(s.seal(23, b"") for _ in range(900)) + s.seal(23, b"abc"))
    peer.expect(b"abc")
    goodbye(s)


@case("after 3: connection lost")
def cut(s, peer):
    s.client.sendall(s.seal(23, b"abc"))
    peer.expect(b"abc")
    s.client.sendall(s.seal(23, bytes(500))[:200])
    s.client.shutdown(socket.SHUT_WR)


@case("after 3: timed out")
def silence(s, peer):
    s.client.sendall(s.seal(23, b"abc") + s.seal(23, bytes(500))[:200])
    time.sleep(1.2)


def sends(name, want, make, suites=(0x1301,), wait=700):
    """A case that sends some records at once."""
    def run(s, peer):
        s.client.sendall(make(s))
    run.__name__ = name
    for suite in suites:
        case(want, suite=suite, wait=wait)(run)


def altered(record, at):
    return record[:at] + bytes([record[at] ^ 1]) + record[at + 1:] if at >= 0 else altered(record, len(record) + at)


def swapped(s):
    a, b, c = (s.seal(23, part) for part in (b"abc", b"def", b"ghi"))
    return a + c + b


# Some versions of the Python library need more than a second for thousands of records.
UNEXPECTED, UNREADABLE, DAMAGED = ("TLS: " + t for t in ("unexpected message", "cannot decode message", "damaged record"))
sends("too many empty records", "after 0: " + UNEXPECTED, lambda s: b"".join(s.seal(23, b"") for _ in range(5000)), wait=10000)
sends("goodbye and more", "end 3", lambda s: s.seal(23, b"abc") + s.seal(21, b"\1\0") + s.seal(23, b"later"))
sends("altered text", "send: connection lost", lambda s: s.seal(23, b"abc") + altered(s.seal(23, b"def"), 7))
sends("altered tag", "after 0: " + DAMAGED, lambda s: altered(s.seal(23, b"def"), -1))
sends("repeated", "send: connection lost", lambda s: 2 * s.seal(23, b"abc"))
sends("swapped", "send: connection lost", swapped)
sends("too short", "after 0: " + DAMAGED, lambda s: b"\x17\x03\x03\0\x10" + bytes(16))
sends("too long", "after 0: TLS: record is too large", lambda s: b"\x17\x03\x03\x41\x01" + bytes(100))
sends("too much inside", "after 0: TLS: record is too large", lambda s: s.seal(23, bytes(16385)))
sends("not protected", "after 0: " + UNEXPECTED, lambda s: b"\x16\x03\x03\0\5abcde")
sends("late dummy", "after 0: " + UNEXPECTED, lambda s: s.plain(20, b"\1"))
sends("no kind", "after 0: " + UNEXPECTED, lambda s: s.seal(0, bytes(50)))
sends("empty message", "after 0: " + UNEXPECTED, lambda s: s.seal(22, b""))
sends("giant ticket", "after 0: " + UNEXPECTED, lambda s: s.seal(22, b"\4\2\0\0"))
sends("late request", "after 0: " + UNEXPECTED, lambda s: s.seal(22, message(13, bytes(3))))
sends("change and more", "after 0: " + UNEXPECTED, lambda s: s.seal(22, message(24, b"\0") + message(4, bytes(20))))
sends("wrong change", "after 0: TLS: illegal parameter", lambda s: s.seal(22, message(24, b"\2")))
sends("long change", "after 0: " + UNREADABLE, lambda s: s.seal(22, message(24, bytes(2))))
sends("long alert", "after 0: " + UNREADABLE, lambda s: s.seal(21, b"\1\0\0"))
sends("alert", "after 0: TLS refused by the server: internal error", lambda s: s.seal(21, b"\2\x50"))


# The same with TLS 1.2, with a nonce in front of the contents and without
BOTH = (0xc02b, 0xcca9)
sends("old: too many empty records", "after 0: " + UNEXPECTED, lambda s: b"".join(s.seal(23, b"") for _ in range(5000)), BOTH, 10000)
sends("old: some empty records", "send: connection lost", lambda s: b"".join(s.seal(23, b"") for _ in range(900)) + s.seal(23, b"abc") + s.seal(24, b""), BOTH, 10000)
sends("old: goodbye and more", "end 3", lambda s: s.seal(23, b"abc") + s.seal(21, b"\1\0") + s.seal(23, b"later"), BOTH)
sends("old: altered text", "send: connection lost", lambda s: s.seal(23, b"abc") + altered(s.seal(23, b"defghijkl"), 14), BOTH)
for place in (0, 2, 4, 5, 12, 13, -1):
    sends(f"old: altered at {place}", "after 0: *", lambda s, place=place: altered(s.seal(23, b"def"), place), BOTH)
sends("old: repeated", "send: connection lost", lambda s: 2 * s.seal(23, b"abc"), BOTH)
sends("old: swapped", "send: connection lost", swapped, BOTH)
sends("old: too short", "after 0: " + DAMAGED, lambda s: b"\x17\x03\x03\0\x0f" + bytes(15), BOTH)
sends("old: only a nonce and a part of the tag", "after 0: " + DAMAGED, lambda s: b"\x17\x03\x03\0\x17" + bytes(23), BOTH)
sends("old: too much inside", "after 0: TLS: record is too large", lambda s: s.seal(23, bytes(16385)), BOTH)
sends("old: not protected", "after 0: " + DAMAGED, lambda s: s.plain(21, b"\1\0"), BOTH)
sends("old: late change", "after 0: " + DAMAGED, lambda s: s.plain(20, b"\1"), BOTH)
sends("old: sealed change", "after 0: " + UNEXPECTED, lambda s: s.seal(20, b"\1"), BOTH)
sends("old: second handshake", "after 0: " + UNEXPECTED, lambda s: s.seal(22, message(0, b"")), BOTH)
sends("old: ticket", "after 0: " + UNEXPECTED, lambda s: s.seal(22, message(4, bytes(50))), BOTH)
sends("old: key change of TLS 1.3", "after 0: " + UNEXPECTED, lambda s: s.seal(22, message(24, b"\0")), BOTH)
sends("old: long alert", "after 0: " + UNREADABLE, lambda s: s.seal(21, b"\1\0\0"), BOTH)
sends("old: alert", "after 0: TLS refused by the server: internal error", lambda s: s.seal(21, b"\2\x50"), BOTH)


def check_records(app, folder, root, leaf):
    def once(entry):
        name, want, sizes, suite, wait, run = entry
        with socket.create_server(("127.0.0.1", 0)) as server:
            args = [app, "echo", str(server.getsockname()[1]), folder / "root.pem", str(wait), *map(str, sizes)]
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
                why = ""
                client = server.accept()[0]
                try:
                    session = (Older if suite in OLD else Server)(client, [leaf.der], leaf.key, suite=suite)
                    session.run()
                    run(session, Peer(session))
                except Exception as error:
                    why = f"{type(error).__name__} {error}"
                try:
                    got = proc.communicate(timeout=20)[0].strip()
                except subprocess.TimeoutExpired:
                    proc.kill()
                    got = "no end"
                client.close()
        if why or not (got == want or want[-1] == "*" and got.startswith(want[:-1])):
            return f"WRONG {name} {sizes}: {got}, expected {want} {why}"
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        wrong = [line for line in pool.map(once, CASES) if line]
    print(*wrong, f"{len(CASES)} record cases, {len(wrong)} wrong", sep="\n")
    return len(wrong)


def alter(data, rng):
    data = bytearray(data)
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        at, way = rng.randrange(len(data)) if data else 0, rng.randrange(8)
        if not data:
            data += rng.randbytes(3)
        elif way < 3:
            data[at] ^= 1 << rng.randrange(8)
        elif way == 3:
            data[at] = rng.choice([0, 1, 2, 3, 4, 5, 6, 8, 11, 13, 15, 19, 20, 22, 23, 24, 48, 49, 127, 128, 129, 130, 132, 160, 163, 255])
        elif way == 4:
            del data[at:at + rng.choice([1, 1, 2, 5, 40])]
        elif way == 5:
            data[at:at] = rng.randbytes(rng.choice([1, 1, 2, 5, 300]))
        elif way == 6:
            other = rng.randrange(len(data))
            data[at:at] = data[other:other + rng.choice([2, 10, 60])]
        else:
            data = data[:at]
    return bytes(data)


def check_flights(app, folder, root, middle, leaves, seconds, rng):
    # The limit of 150 ms keeps the rounds with damaged messages short, but a busy machine can need longer for a good
    # connection. The client then says so with the alert 90. Some rounds have only good ones and a long limit, and there
    # every refusal counts.
    results, tally, wrong, total, batch, hybrid, good, slow, older = [], collections.Counter(), 0, 0, 150, [], True, 0, []
    def serve(server):
        while True:
            try:
                client = server.accept()[0]
            except OSError:
                return
            way = 7 if good else rng.randrange(8)
            old = rng.random() < .5
            name = rng.choice(["hello", "certificate", "exchange", "done", "finished", "request"] if old else ["hello", "settings", "certificate", "proof", "finished", "request", "retry"])
            leaf, touched = rng.choice(leaves), []
            # TLS 1.2 has no signatures with ML-DSA.
            while old and isinstance(leaf.key, Mldsa):
                leaf = rng.choice(leaves)
            if old:
                suite = rng.choice([n for n in OLD if (n in (0xc02b, 0xc02c, 0xcca9)) != isinstance(leaf.key, rsa.RSAPrivateKey)])
                s = Older(client, [leaf.der, middle.der], leaf.key, suite=suite, wait=3, group=rng.choice([29, 23, 24]), ask=name == "request" or rng.random() < .1)
                if not good and rng.random() < .05:
                    s.marker = b"DOWNGRD" + rng.choice([b"\0", b"\1"])
                    touched.append("marker")
            else: s = Server(client, [leaf.der, middle.der], leaf.key, suite=rng.choice(list(SUITES)), wait=3,
                       group=23 if name == "retry" or rng.random() < .15 else rng.choice([29, 29, 4588]), ask=name == "request" or rng.random() < .1,
                       cookie=rng.randbytes(rng.choice([1, 40, 2000])) if rng.random() < .1 else b"", dummy=rng.random() < .8)
            def change(at, data):
                if way > 2 or at != name:
                    return data
                new = alter(data, rng) if way < 2 else data[:4] + alter(data[4:], rng)
                if way == 1 and len(new) > 3:
                    new = message(new[0], new[4:])
                if new != data:
                    touched.append(at)
                return new
            def wire(at, data):
                new, late = data, at == "flight"
                if way == 3 and late == (name not in ("hello", "retry")):
                    new = alter(data, rng)
                elif way == 4 and late:
                    new = data[:rng.randrange(len(data))]
                elif way == 5 and at == "hello":
                    new = rng.randbytes(rng.choice([1, 5, 6, 100, 20000]))
                elif way == 6 and late:
                    more = rng.choice([s.seal(22, b""), s.seal(23, b"early"), s.seal(24, b"x"), b"\x17\x03\x03\0\5abcde", b"\x16\x03\x03\0\5abcde",
                                       b"\x15\x03\x03\0\2\2\x28", b"\x17\x03\x03\x40\x11" + bytes(16401), b"\x17\x03\x03\xff\xff" + bytes(100)])
                    if rng.random() < .5:
                        # The handshake is complete before these arrive. Reading fails then.
                        touched.append("later")
                        return data + more
                    new = more + data
                if new != data:
                    touched.append("records of the " + at)
                return new
            accepted, why = False, ""
            try:
                s.run(change, wire)
                accepted = s.read() == b"ping"
                client.sendall(s.seal(23, b"pong"))
                s.read()
                why = "no end"
            except (Refused, Closed, OSError) as error:
                why = f"{type(error).__name__} {error}"
            except Exception as error:
                why = f"{type(error).__name__} {error}"
            finally:
                client.close()
            if accepted and s.group == 4588: hybrid.append(s.suite)
            if accepted and old: older.append(s.suite)
            results.append((touched, accepted, why))
    with socket.create_server(("127.0.0.1", 0), backlog=16) as server:
        threading.Thread(target=serve, args=(server,), daemon=True).start()
        end = time.time() + seconds
        while time.time() < end:
            results.clear()
            args = [app, "hands", str(server.getsockname()[1]), folder / "root.pem", "5000" if good else "150", str(batch)]
            done = subprocess.run(args, capture_output=True, text=True, timeout=120)
            lines = done.stdout.splitlines()
            if done.returncode or len(lines) != batch:
                print("CRASH", done.returncode, done.stderr[:300], results[-1:])
                return 1
            for _ in range(200):
                if len(results) < batch:
                    time.sleep(.01)
            total += batch
            tally.update(lines)
            for touched, accepted, why in results:
                # Changes of the first messages that change nothing are fine.
                free = touched and touched[0].split()[-1] in ("hello", "retry", "settings", "request")
                bad = not free and accepted != (not touched or touched == ["later"])
                if bad and not good and not accepted and why == "Refused 90":
                    slow += 1
                elif bad:
                    wrong += 1
                    print("WRONG", "in a round of good ones" if good else "", touched, "accepted" if accepted else "refused", why)
            good = total // batch % 4 == 0
    print(f"{total} handshakes, {wrong} wrong, {slow} good ones too slow to judge, {len(hybrid)} good ones with ML-KEM and {len(older)} with TLS 1.2:", ", ".join(f"{n} x {line}" for line, n in tally.most_common(6)))
    return wrong


def check_every_byte(app, folder, middle, leaf):
    """Somebody between the two changes one byte of what a server with TLS 1.2 sends, each byte once."""
    suite = 0xc02f if isinstance(leaf.key, rsa.RSAPrivateKey) else 0xcca9
    seen, sizes, errors = [], {"hello": 1, "flight": 1}, []
    def serve(server):
        for part in sizes:
            at = 0
            while at < sizes[part]:
                client, what = server.accept()[0], []
                def wire(name, data):
                    if name != part or at >= len(data):
                        return data
                    sizes[part], start = len(data), 0
                    while start + 5 + int.from_bytes(data[start + 3:start + 5], "big") <= at:
                        start += 5 + int.from_bytes(data[start + 3:start + 5], "big")
                    # Only the version in front of a record without protection has no meaning.
                    what.append(at - start in (1, 2) and (part == "hello" or start == 0))
                    return data[:at] + bytes([data[at] ^ random.randrange(1, 256)]) + data[at + 1:]
                accepted = False
                try:
                    s = Older(client, [leaf.der, middle.der], leaf.key, suite=suite, wait=3)
                    s.run(wire=wire)
                    accepted = s.read() == b"ping"
                except (Refused, Closed, OSError, ValueError, AssertionError, InvalidTag):
                    pass
                finally:
                    client.close()
                if accepted and what == [False]:
                    errors.append((part, at))
                seen.append((part, at, accepted))
                at += 1
        server.close()
    with socket.create_server(("127.0.0.1", 0), backlog=16) as server:
        port = str(server.getsockname()[1])
        thread = threading.Thread(target=serve, args=(server,), daemon=True)
        thread.start()
        while thread.is_alive():
            done = subprocess.run([app, "hands", port, folder / "root.pem", "150", "50"], capture_output=True, text=True, timeout=60)
            if done.returncode:
                print("CRASH", done.returncode, done.stderr[:300], seen[-1:])
                return 1
    for part, at in errors:
        print(f"WRONG: accepted with another byte {at} of the {part}")
    passed = sum(accepted for *_, accepted in seen)
    if len(seen) < sum(sizes.values()) or min(sizes.values()) < 40:
        print("WRONG: not every byte was tried", len(seen), sizes)
        return 1
    print(f"{len(seen)} single bytes with TLS 1.2, {len(errors)} wrong, {passed} without a meaning")
    return len(errors)


def elements(data, at=0, end=None):
    """Position, head and size of every element of a DER value."""
    end = len(data) if end is None else end
    while at + 2 <= end:
        head, size = 2, data[at + 1]
        if size > 127:
            head += size - 128
            size = int.from_bytes(data[at + 2:at + head], "big")
        yield at, head, size
        if data[at] & 32 or data[at] == 4 and size > 1 and data[at + head] in (3, 4, 48):
            yield from elements(data, at + head, at + head + size)
        at += head + size


def wrapped(tag, body):
    size = len(body)
    long = (size.bit_length() + 7) // 8
    return bytes([tag]) + (bytes([size]) if size < 128 else bytes([128 + long]) + size.to_bytes(long, "big")) + body


def resigned(der, key, rng):
    """Alter one element, correct all sizes around it and sign again."""
    parts = list(elements(der))
    start, head, size = parts[1]
    body = der[start:start + head + size]
    place, first, count = rng.choice(list(elements(body)))
    old = body[place + first:place + first + count]
    new = rng.choice([alter(old or b"\0", rng), alter(old or b"\0", rng), b"", old + rng.randbytes(2), old[:rng.randrange(count + 1)]])
    tag = body[place] if rng.random() < .8 else rng.randrange(256)
    def build(at, end):
        out = b""
        while at < end:
            here, head, size = next(elements(body, at, end))
            stop = at + head + size
            if at == place:
                out += wrapped(tag, new)
            else:
                out += wrapped(body[at], build(at + head, stop)) if at < place < stop else body[at:stop]
            at = stop
        return out
    return signed_again(der, build(0, len(body)), key)


def signed_again(der, body, key):
    """The certificate with other contents and a signature that belongs to them."""
    # The method stands outside once more.
    start, head, size = list(elements(der))[1]
    outer = [p for p in elements(der) if p[0] == start + head + size][0]
    return wrapped(48, body + der[outer[0]:outer[0] + outer[1] + outer[2]] + wrapped(3, b"\0" + signed(key, body)))


def odd_extensions(leaf, middle):
    """Certificates with a proper signature and every pair of small parts in each extension that the client reads."""
    parts = [b"", b"\0\0", b"\1\0", b"\1\1\0", b"\1\1\xff", b"\1\2\0\0", b"\2\0", b"\2\1\0", b"\2\1\x80", b"\3\0", b"\3\1\0", b"\3\2\7\x80",
             b"\4\0", b"\5\0", b"\6\0", b"\6\1\x80", b"\x0c\1\xff", b"\x30\0", b"\x82\0", b"\x82\1a", b"\x87\0", b"\xa0\0", b"\xa4\0", b"\xa4\2\x30\0", b"\x81\x80", b"\1", b"\x30\x84"]
    issued = leaf.issued
    for kind in (15, 17, 19, 30, 37):
        name = x509.ObjectIdentifier(f"2.5.29.{kind}")
        for tag in (0, 1, 3, 4, 16, 48, 49, 73, 160, 163):
            for one in parts:
                for two in parts:
                    new = (x509.CertificateBuilder().subject_name(issued.subject).issuer_name(issued.issuer).public_key(issued.public_key())
                           .serial_number(issued.serial_number).not_valid_before(leaf.first).not_valid_after(leaf.last))
                    for old in issued.extensions:
                        if old.oid != name:
                            new = new.add_extension(old.value, old.critical)
                    new = new.add_extension(x509.UnrecognizedExtension(name, wrapped(tag, one + two)), True)
                    yield new.sign(middle.key, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def passed_over(*chain):
    """Rare names and extensions that openssl reads and the client skips."""
    skipped = [b"\6\3\x55\x1d" + bytes([n]) for n in (14, 31, 35)]
    return sum(der[at] in (160, 163, 165) or der[at:at + 5] in skipped for der in chain for at, _, _ in elements(der))


def check_chains(app, folder, seconds, rng):
    sets, hosts = [], ["www.example.com", "x.example.org", "10.1.2.3"]
    limits = x509.NameConstraints([x509.DNSName("example.com"), x509.DNSName("example.org"),
                                   x509.IPAddress(ipaddress.ip_network("10.0.0.0/8"))], None)
    knows = "ML-DSA" in subprocess.run(["openssl", "list", "-signature-algorithms"], capture_output=True, text=True).stdout
    for kind in ("p256", "rsa", "p384", "ed25519", "mldsa65", "mldsa87"):
        root = Issued("Root", kind=kind, authority=True, limits=limits)
        middle = Issued("Middle", root, kind, authority=True, depth=0)
        leaf = Issued("www", middle, kind, [hosts[0], "*.example.org", hosts[2]])
        (folder / f"{kind}.pem").write_bytes(root.pem)
        sets.append((folder / f"{kind}.pem", root, middle, leaf))
    originals = {path: (leaf.der, middle.der) for path, _, middle, leaf in sets}
    end, tally, wrong, compared = time.time() + seconds, collections.Counter(), 0, 0
    now = struct.pack(">I", int(time.time()))
    # Without a change every kind passes, also with an authority of another kind.
    planned = [(True, True, hosts[0], path, leaf.der, middle.der) for path, _, middle, leaf in sets]
    for path, root, *_ in sets:
        for kind in ("p256", "ed25519", "mldsa65"):
            middle = Issued("Middle", root, kind, authority=True, depth=0)
            planned.append((True, True, hosts[0], path, Issued("www", middle, "rsa" if kind == "p256" else "p256", hosts[:1]).der, middle.der))
    path, root, middle, leaf = sets[0]
    planned += [(True, False, hosts[0], path, one, middle.der) for one in odd_extensions(leaf, middle)]
    # Every day of the calendar and none beside it
    start, head, size = list(elements(leaf.der))[1]
    body, first = leaf.der[start:start + head + size], leaf.first.strftime("%y%m%d%H%M%SZ").encode()
    for year in (0, 24, 25):
        for month in range(14):
            for day in (0, 1, 28, 29, 30, 31, 32):
                real = 1 <= month <= 12 and 1 <= day <= calendar.monthrange(2000 + year, month)[1]
                one = signed_again(leaf.der, body.replace(first, b"%02d%02d%02d120000Z" % (year, month, day), 1), middle.key)
                planned.append((real, real, hosts[0], path, one, middle.der))
    while planned or time.time() < end:
        cases, planned = planned[:2000], planned[2000:]
        while len(cases) < 2000:
            path, root, middle, leaf = rng.choice(sets)
            way, one, two = rng.randrange(6), leaf.der, middle.der
            if way in (0, 2):
                one = alter(one, rng)
            if way in (1, 2):
                two = alter(two, rng)
            if way == 3:
                one = resigned(one, middle.key, rng)
            if way == 4:
                two = resigned(two, root.key, rng)
            for _ in range(rng.choice([0, 0, 1, 2]) if way in (3, 4) else 0):
                # More than one part is wrong.
                try:
                    one, two = (resigned(one, middle.key, rng), two) if way == 3 else (one, resigned(two, root.key, rng))
                except (IndexError, StopIteration):
                    break
            # Only an untouched or a newly signed chain may pass.
            cases.append((way > 2 or (one, two) == (leaf.der, middle.der), way > 4, rng.choice(hosts), path, one, two))
        data = b"".join(sized(4, b"".join(sized(4, p) for p in (now, host.encode(), str(path).encode(), one, two)))
                        for _, _, host, path, one, two in cases)
        done = subprocess.run([app, "chains"], input=data, capture_output=True, timeout=120)
        lines = done.stdout.decode().splitlines()
        if done.returncode or len(lines) != len(cases):
            may, must, host, path, one, two = cases[len(lines)] if len(lines) < len(cases) else cases[-1]
            print("CRASH", done.returncode, done.stderr[:300], host, one.hex(), two.hex())
            return 1
        tally.update(lines)
        for line, (may, must, host, path, one, two) in zip(lines, cases):
            if line == "ok" and not may or line != "ok" and must:
                wrong += 1
                print("WRONG", line, host, one.hex(), two.hex())
            elif line == "ok" and not must and rng.random() < .1 and (knows or "mldsa" not in path.name):
                # What passes with a change has to pass in openssl as well.
                compared += 1
                (folder / "one.der").write_bytes(one)
                (folder / "two.der").write_bytes(two)
                other = subprocess.run(["openssl", "verify", "-no-CApath", "-no-CAstore", "-purpose", "sslserver",
                                        "-verify_ip" if host[0] == "1" else "-verify_hostname", host, "-CAfile", path,
                                        "-untrusted", folder / "two.der", folder / "one.der"], capture_output=True, text=True)
                # A key that is no point of its curve fails later, with the proof of the server.
                rare = passed_over(one, two) > passed_over(*originals[path])
                if other.returncode and "X509_PUBKEY_get0" not in other.stderr and not rare:
                    wrong += 1
                    print("OPENSSL REFUSES", " ".join(other.stderr.split())[:200], host, one.hex(), two.hex())
    print(f"{tally.total()} chains, {wrong} wrong, {compared} accepted changes compared with openssl:",
          ", ".join(f"{n} x {line}" for line, n in tally.most_common(4)))
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args()
    rng = random.Random(options.seed)
    with tempfile.TemporaryDirectory(prefix="duoryn-tls-") as folder:
        folder = Path(folder)
        app = folder / "app"
        opened(folder, "tls")
        program = folder / "tls_fuzz.duo"
        program.write_bytes(Path(__file__).with_suffix(".duo").read_bytes())
        subprocess.run([DUO, "build", program, "-o", app], check=True, stdout=subprocess.DEVNULL)
        Mldsa.app = app
        root = Issued("Root", authority=True)
        middle = Issued("Middle", root, authority=True)
        leaves = [Issued("leaf", middle, kind) for kind in ("p256", "rsa", "p384", "ed25519", "mldsa65", "mldsa87")]
        (folder / "root.pem").write_bytes(root.pem)
        wrong = check_records(app, folder, root, Issued("leaf", root))
        wrong += check_flights(app, folder, root, middle, leaves, options.seconds / 2, rng)
        wrong += sum(check_every_byte(app, folder, middle, leaf) for leaf in leaves[:2])
        wrong += check_chains(app, folder, options.seconds / 2, rng)
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
