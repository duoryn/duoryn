"""Random HTTP, WebSocket and database traffic against a model of the server.

Clients send valid and invalid input in pieces of every size, several requests
at once, read slowly, disappear and crash handlers. Some handlers start other
programs, and a job runs beside them. Every answer must be exactly the expected
one. With --kill, workers are also killed at random moments. A client may then
lose its request, but no client may wait for nothing, no confirmed write may be
lost and no started program may stay. Memory must return to its start except for
the database index, and no descriptor may stay open.

    python3 -B tests/server_stress.py --seconds 30 --kill
    python3 -B tests/server_stress.py --seconds 30 --kill --tls
    python3 -B tests/server_stress.py --seconds 86400 --kill --status day.json

With --tls everything goes through TLS, cut at any byte. The clients ask for new
keys now and then, and some leave without a word of goodbye. This needs the Python
package `cryptography`.

The store lies in memory, so that a busy disk does not count as a mistake of the
server. Name a folder with --folder to include the disk.

Long runs belong in their own network, because the many short connections can
fill the connection table of the host:

    podman unshare unshare --net sh -c 'ip link set lo up; exec python3 -B ...'
"""
import argparse
import base64
import collections
import contextlib
import gc
import hashlib
import json
import os
from pathlib import Path
import random
import re
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DUO = ROOT / "duoryn"
METHODS = ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"]
INVALID_REQUESTS = [
    b"\r\n\r\n",
    b"GET / HTTP/1.1\r\n\r\n",
    b"G@T / HTTP/1.1\r\nHost: x\r\n\r\n",
    b"GET / HTTP/1.1\r\nHost : x\r\n\r\n",
    b"GET / HTTP/2.0\r\nHost: x\r\n\r\n",
    b"\x16\x03\x01" + bytes(40) + b"\r\n\r\n",
    b"GET / HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n",
    b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\na",
    b"POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n",
]


class Secure:
    """A socket behind TLS that looks like a plain one and cuts the records anywhere."""

    def __init__(self, run, plain):
        self.plain, self.rng, self.held, self.ready = plain, run.rng, b"", False
        self.come, self.go = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.inner = run.context.wrap_bio(self.come, self.go, server_hostname="localhost")
        self.pulled = time.monotonic()
        self.setblocking, self.setsockopt, self.getsockname, self.getsockopt = plain.setblocking, plain.setsockopt, plain.getsockname, plain.getsockopt

    def flush(self):
        """Send what is ready. True when nothing waits any more."""
        self.held += self.go.read()
        while self.held:
            size = self.rng.choice([1, 5, 6, 100, len(self.held), len(self.held)])
            try:
                self.held = self.held[self.plain.send(self.held[:size]):]
            except BlockingIOError:
                return False
        return True

    def pull(self):
        data = self.plain.recv(65536)
        self.pulled = time.monotonic()
        if data:
            self.come.write(data)
        else:
            self.come.write_eof()
        return data

    def begin(self):
        if self.ready:
            return
        while True:
            try:
                self.inner.do_handshake()
                self.ready = True
                return
            except ssl.SSLWantReadError:
                self.flush()
                self.pull()

    def send(self, data):
        if not self.flush():
            raise BlockingIOError
        self.begin()
        sent = self.inner.write(data[:self.rng.choice([1, 100, 16384, 1 << 20])] if self.rng.random() < .2 else data)
        self.flush()
        return sent

    def recv(self, size):
        try:
            self.flush()
        except OSError:
            if not self.ready:
                raise
            # The server has closed. What it has sent before that is still there to be read.
            self.held = b""
        self.begin()
        # What was taken at once can last for many small answers. On a busy machine that is
        # longer than the server waits for a client that takes nothing. The system tells the
        # server about new room only when a good part of its buffer is free, so take all.
        if time.monotonic() - self.pulled > 2:
            with contextlib.suppress(OSError):
                while self.pull():
                    pass
        while True:
            try:
                return self.inner.read(size)
            except ssl.SSLWantReadError:
                self.pull()
            except ssl.SSLZeroReturnError:
                return b""

    def close(self):
        if self.ready and self.rng.random() < .7:
            with contextlib.suppress(OSError):
                self.inner.unwrap()
            with contextlib.suppress(OSError):
                self.flush()
        self.plain.close()


class Client:
    """One connection. Subclasses fill `out`, `parse` answers and set `done`."""

    def __init__(self, run, receive_buffer=None):
        self.run, self.rng, self.count = run, run.rng, run.count
        self.received, self.done, self.end, self.went = b"", False, "", 0
        self.socket = socket.socket(run.family)
        if receive_buffer:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receive_buffer)
        self.socket.connect(run.address)
        self.socket.setblocking(False)
        if run.port: self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if run.context:
            self.socket = Secure(run, self.socket)
        self.born = self.sent = self.last = time.monotonic()

    def pieces(self, data):
        """Cut data into random segments, from single bytes to one whole."""
        style, parts, at = self.rng.random(), [], 0
        if style < .4:
            return [data] if data else []
        while at < len(data):
            size = self.rng.choice([1, 2, 3, 50, 1000, 20000]) if style < .8 else self.rng.randrange(1, len(data)+1)
            if len(parts) > 60:
                size = len(data)
            parts.append(data[at:at+size])
            at += size
        return parts

    def finish(self, reset=False):
        if reset:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.socket.close()
        self.done = True

    def lose(self):
        self.count["lost with a worker"] += 1
        self.finish()

    def fail(self, why):
        now = time.monotonic()
        with contextlib.suppress(OSError):
            # What the system knows: resent in a row, lost, and for how long nothing has come.
            told = self.socket.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 104) if self.run.port else bytes(104)
            why += f", {len(getattr(self, 'wanted', []))} answers missing, {len(self.received)} bytes of the next one here, nothing has come for {struct.unpack_from('<I', told, 52)[0]} ms, the system {self.run.system()}"
        why += f", {now - self.born:.1f} s old, sent its last bytes {now - self.sent:.1f} s ago, the test looked away for up to {self.run.longest:.1f} s"
        self.run.problems.append(f"{type(self).__name__} {self.kind}: {why}{self.run.record(self.socket.getsockname()[1] if self.run.port else -1)}, {self.run.cut()}, the server says {self.run.told()[:9]}")
        self.finish()

    def may_send(self):
        """How many bytes may go out now."""
        return 1 << 40

    def write(self):
        if not self.out:
            return False
        if len(self.out) > 1 and time.monotonic() - self.born > 4:
            # A request has to be complete in time, also when the rounds are slow.
            self.out = [b"".join(self.out)]
        try:
            room = self.may_send()
            if room <= 0:
                return False
            sent = self.socket.send(self.out[0][:room])
        except BlockingIOError:
            return False
        except OSError:
            self.out = []
            return False
        self.went += sent
        self.out[0] = self.out[0][sent:]
        if not self.out[0]:
            self.out.pop(0)
        if sent > 0:
            self.sent = time.monotonic()
        return sent > 0

    def read(self):
        try:
            data = self.socket.recv(self.rng.choice([1, 100, 65536, 1 << 20]))
        except BlockingIOError:
            return False
        except OSError as reason:
            if not self.run.kill and isinstance(reason, ssl.SSLEOFError):
                self.fail("ended without close_notify")
                return True
            data, self.end = b"", f" by {reason!r}"
        self.received += data
        self.count["bytes"] += len(data)
        self.parse()
        if not data and not self.done:
            self.ended()
        return True

    def step(self):
        moved = self.write()
        if not self.done and not self.leave():
            moved = self.read() or moved
        if moved:
            self.last = time.monotonic()
        elif not self.done and time.monotonic() - self.last > 20:
            self.fail("no progress for 20 seconds")


class Http(Client):
    def __init__(self, run):
        kind = run.rng.choices(["valid", "vanish", "invalid", "crash", "slow"], [80, 6, 5, 4, 5])[0]
        super().__init__(run, 4096 if kind == "slow" else None)
        self.kind, self.wanted, self.closes, self.ends = kind, [], False, []
        self.count["HTTP connections"] += 1
        data = b""
        if kind == "invalid":
            data = self.rng.choice(INVALID_REQUESTS)
            self.wanted = [(400, False, None, None)]
        elif kind == "crash":
            data = b"GET /crash HTTP/1.1\r\nHost: x\r\n\r\n"
            self.wanted = [(500, False, None, None)]
        else:
            many = self.rng.choice([1, 1, 2, 3, 8]) if self.rng.random() < .98 else self.rng.choice([64, 200])
            for i in range(1 if kind == "slow" else many):
                self.closes = i == many-1 and self.rng.random() < .5
                data += self.request(self.closes)
                self.ends.append(len(data))
        self.out = self.pieces(data)
        if kind == "vanish":
            self.out = self.out[:self.rng.randrange(len(self.out)+1)]

    def request(self, closes):
        """Bytes of one valid request. The expected answer goes to `wanted`."""
        rng = self.rng
        self.count["requests"] += 1
        method, path, query, key = rng.choice(METHODS), "/" + "".join(rng.choice("abcXYZ019-._~!$&'()*+,;=:@/") for _ in range(rng.randrange(12))), "", None
        want, choice, program = None, rng.random(), False
        if path in ("/ws", "/crash", "/big", "/store", "/load", "/program", "/ticks", "/late"):
            path = "/x"
        if choice < .1:
            size = rng.choice([0, 1, 100, 20000, 32768, 40000, 70000, 300000, rng.randrange(3000000)])
            method, path, query, want = rng.choice(["GET", "GET", "HEAD"]), "/big", f"{size}", b"a" * size
        elif choice < .13:
            key = f"{self.run.round}.{rng.randrange(10**9)}"
            method, path, query, want = "GET", "/store", key, b"stored"
        elif choice < .5:
            query = rng.choice(["", "a=1&b=%20", "z" * rng.randrange(300)])
        elif choice < .52:
            method, path, program = "POST", "/program", True
            self.count["other programs"] += 1
        elif choice < .6:
            path, query = "/late", str(rng.choice([0, 1, 20, 300, 900]))
            self.count["requests that wait"] += 1
        headers = [rng.choice(["Host", "host", "HOST"]) + ": x" + " " * rng.randrange(3)]
        headers += [f"X-{rng.randrange(99)}:{rng.choice(['', ' ', chr(9)])}{'v' * rng.randrange(60)}" for _ in range(rng.randrange(6))]
        if rng.random() < .03:
            headers.append("X-Long: " + "y" * rng.randrange(15000))
        body = sent = b""
        if method not in ("GET", "HEAD"):
            size = rng.choice([0, 1, 5, rng.randrange(200), rng.randrange(5000), rng.randrange(60000)]) if rng.random() < .97 else rng.randrange(1048577)
            body = sent = rng.randbytes(size // 2 + 1).hex()[:size].encode()
            if rng.random() < .4:
                self.count["chunked bodies"] += 1
                headers.append(rng.choice(["Transfer-Encoding: chunked", "transfer-encoding: Chunked"]))
                sent, at = b"", 0
                while at < size:
                    step = min(size-at, rng.choice([1, 2, 7, 100, 5000, 70000]))
                    line = rng.choice(["", "0", "00"]) + rng.choice(["%x", "%X"]) % step + rng.choice(["", "", ";a", ";a=b"])
                    sent += line.encode() + b"\r\n" + body[at:at+step] + b"\r\n"
                    at += step
                sent += b"0\r\n\r\n"
            else:
                headers.append(f"Content-Length: {size}")
            if rng.random() < .05:
                headers.append("Expect: 100-continue")
        if closes:
            headers.append("Connection: " + rng.choice(["close", "Close", "x, close"]))
        rng.shuffle(headers)
        if want is None:
            want = body if program else f"{method} {path}?{query} {len(body)} ".encode() + body
        self.wanted.append((200, method == "HEAD", want, key))
        target = path + ("?" + query if query or rng.random() < .2 else "")
        return "\r\n".join([f"{method} {target} HTTP/1.1", *headers, "", ""]).encode() + sent

    def may_send(self):
        """Further requests go out early, but only 50,000 bytes of them. When a client sends megabytes
        while the server only sends as well, Linux can throw away what tells that the client has room
        again, together with data that finds none. Then both wait for ever, also with plain sockets."""
        if not self.wanted or not self.ends or self.went >= self.ends[-1]:
            return super().may_send()
        first = self.ends[len(self.ends) - len(self.wanted)]
        return max(end for end in self.ends if end <= first + 50000) - self.went

    def leave(self):
        if self.kind == "vanish" and not self.out:
            self.count["clients that vanished"] += 1
            self.finish(self.rng.random() < .5)
        elif self.kind == "slow":
            if self.closes and self.wanted and not self.out and self.rng.random() < .02:
                # What follows the last request must not cost it a part of the answer.
                self.count["bytes behind the last request"] += 1
                self.out.append(b"x")
            return self.rng.random() < .7
        return self.done

    def parse(self):
        while self.wanted and not self.done:
            end = self.received.find(b"\r\n\r\n")
            if end < 0:
                return
            first, *lines = self.received[:end].split(b"\r\n")
            code, headers = int(first.split()[1]), {k.lower(): v for k, v in (line.split(b": ", 1) for line in lines)}
            if code == 100:
                self.received = self.received[end+4:]
                continue
            status, bodiless, want, key = self.wanted[0]
            size = int(headers.get(b"content-length", b"0"))
            present = 0 if bodiless else size
            if len(self.received) < end+4+present:
                return
            body = self.received[end+4:end+4+present]
            if code != status:
                if self.run.kill and code == 500:
                    return self.lose()
                return self.fail(f"status {code} instead of {status}: {body[:80]}")
            if want is not None and (size != len(want) or not bodiless and body != want):
                return self.fail(f"wrong body of {size} bytes, expected {len(want)}")
            closing = headers.get(b"connection") == b"close"
            # The crash was behind the server that this client talks to, unless its own worker was killed just then.
            if closing and self.run.behind and self.run.kill and status == 500 and not self.closes:
                return self.lose()
            ends = status != 200 and not (self.run.behind and status == 500)
            if closing != (ends or self.closes and len(self.wanted) == 1):
                return self.fail(f"connection header {headers.get(b'connection')}")
            if key:
                self.run.stored.append(key)
            self.received = self.received[end+4+present:]
            self.wanted.pop(0)
            self.closes = self.closes or ends
        if not self.wanted and not self.closes and not self.out and not self.done:
            self.finish()

    def ended(self):
        if self.wanted:
            return self.lose() if self.run.kill else self.fail(f"closed with {len(self.wanted)} answers missing{self.end}")
        if self.received or not self.closes:
            return self.fail(f"closed an idle connection or sent extra bytes {self.received[:60]}")
        self.finish()


class WebSocket(Client):
    def __init__(self, run):
        super().__init__(run)
        rng = self.rng
        self.count["WebSocket connections"] += 1
        self.kind = rng.choices(["stay", "invalid", "close", "vanish", "asked", "crash"], [28, 25, 25, 10, 8, 4])[0]
        tag = f"t{rng.randrange(9)}" + "x" * rng.choice([0, 0, 100])
        self.wanted = [(1, b"hi " + tag.encode())]
        self.start(tag)
        data = b"".join(self.message() for _ in range(rng.choice([0, 1, 1, 2, 5, 20])))
        if self.kind == "invalid":
            broken, self.code = self.broken()
            data += broken + rng.choice([b"", b"", rng.randbytes(300)])
        elif self.kind == "close":
            self.code = rng.choice([1000, 1001, 1011, 3000, 4999])
            data += self.frame(8, struct.pack(">H", self.code) + rng.choice([b"", b"bye", "é".encode()]))
        elif self.kind == "asked":
            data, self.code = data + self.frame(1, b"close"), 4001
        elif self.kind == "crash":
            data, self.code = data + self.frame(1, b"crash"), 1011
        self.later = self.pieces(data)
        if rng.random() < .3:
            self.out, self.later = self.out + self.later, []

    def start(self, tag):
        """Ask for the upgrade."""
        rng, key = self.rng, base64.b64encode(self.rng.randbytes(16)).decode()
        self.accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.open, self.code, self.closed = False, None, False
        self.out = ["\r\n".join([f"GET /ws?{tag} HTTP/1.1", "Host: x", "Upgrade: " + rng.choice(["websocket", "WebSocket"]),
                                 "Connection: " + rng.choice(["Upgrade", "keep-alive, Upgrade"]), "Sec-WebSocket-Version: 13",
                                 f"Sec-WebSocket-Key: {key}", "", ""]).encode()]

    def frame(self, op, data, last=True, reserved=0, masked=True):
        size, mask = len(data), self.rng.randbytes(4)
        head = bytes([128*last | reserved << 4 | op])
        if size < 126:
            head += bytes([128*masked | size])
        elif size < 65536:
            head += bytes([128*masked | 126]) + struct.pack(">H", size)
        else:
            head += bytes([128*masked | 127]) + struct.pack(">Q", size)
        if not masked:
            return head + data
        repeated = (mask * (size // 4 + 1))[:size]
        return head + mask + (int.from_bytes(data, "little") ^ int.from_bytes(repeated, "little")).to_bytes(size, "little")

    def message(self):
        """One message in random fragments with pings between them."""
        rng = self.rng
        self.count["messages"] += 1
        op = rng.choice([1, 2])
        size = rng.choice([0, 1, 5, 125, 126, 127, 300, 65535, 65536, rng.randrange(3000), rng.randrange(200000)]) if rng.random() < .98 else rng.choice([1048576, 700000])
        if op == 1:
            text = "".join(rng.choice("abc é日😀 ") for _ in range(min(size, 3000)))
            data = (text * (size // max(1, len(text)) + 1))[:size].encode()[:size].decode(errors="ignore").encode()
        else:
            data = rng.randbytes(size)
        cuts = sorted(rng.randrange(len(data)+1) for _ in range(rng.choice([0, 0, 0, 1, 2, 9])))
        out = b""
        for i, (start, stop) in enumerate(zip([0, *cuts], [*cuts, len(data)])):
            while rng.random() < .15:
                ping = rng.randbytes(rng.choice([0, 1, 125]))
                out += self.frame(9, ping)
                self.wanted.append((10, ping))
            out += self.frame(op if i == 0 else 0, data[start:stop], stop == len(data) and i == len(cuts))
        self.wanted.append((op, data))
        return out

    def broken(self):
        """Input that breaks the protocol and the close code it must get."""
        rng, close = self.rng, lambda code, text=b"": self.frame(8, struct.pack(">H", code) + text)
        return rng.choice([
            (self.frame(3, b"x"), 1002), (self.frame(11, b""), 1002), (self.frame(0, b"x"), 1002),
            (self.frame(1, b"x", reserved=rng.randrange(1, 8)), 1002), (self.frame(1, b"x", masked=False), 1002),
            (self.frame(9, b"", last=False), 1002), (self.frame(1, b"a", last=False) + self.frame(1, b"b"), 1002),
            (self.frame(1, rng.choice([b"\xff", b"\xc3", b"\xed\xa0\x80", b"a\xf4\x90\x80\x80"])), 1007),
            (self.frame(1, b"\xc3", last=False) + self.frame(0, b"("), 1007),
            (b"\x82\xff" + struct.pack(">Q", rng.choice([1048577, 2**62, 2**63+5])) + b"abcdz", 1009),
            (b"\x89\xfe\x00\x80abcd" + b"q" * 128, 1002), (b"\x82\xfe\x00\x7dabcd" + b"q" * 125, 1002),
            (self.frame(8, b"\x03"), 1002), (close(rng.choice([0, 999, 1005, 1006, 2999, 5000])), 1002), (close(1000, b"\xff\xfe"), 1007)])

    def leave(self):
        if self.open and not self.out:
            self.out, self.later = self.later, []
        if self.kind == "vanish" and self.open and self.rng.random() < .1:
            self.count["clients that vanished"] += 1
            self.finish(self.rng.random() < .5)
        return self.done

    def frames(self):
        """The answer to the upgrade and then every whole frame but pings, which get their answer here."""
        if not self.open:
            end = self.received.find(b"\r\n\r\n")
            if end < 0:
                return
            head = self.received[:end]
            if not head.startswith(b"HTTP/1.1 101 ") or self.accept not in head:
                return self.lose() if self.run.kill and b" 500 " in head[:16] else self.fail(f"handshake {head[:80]}")
            self.open, self.received = True, self.received[end+4:]
        at = 0
        while not self.done and len(self.received) >= at+2:
            first, size = self.received[at:at+2]
            wide = {126: 2, 127: 8}.get(size, 0)
            if len(self.received) < at+2+wide:
                break
            if wide:
                size = int.from_bytes(self.received[at+2:at+2+wide], "big")
            if len(self.received) < at+2+wide+size:
                break
            at += 2+wide+size
            if first & 0xf0 != 0x80:
                self.fail(f"frame header {first}")
            elif first & 15 != 9:
                yield first & 15, self.received[at-size:at]
            elif self.code is None:
                # A server drops a quiet client that does not answer. Nothing may follow a close frame.
                self.out.append(self.frame(10, self.received[at-size:at]))
        self.received = self.received[at:]

    def parse(self):
        for op, data in self.frames():
            if op == 8:
                code = int.from_bytes(data[:2], "big")
                if self.wanted or code != self.code:
                    return self.lose() if self.run.kill and (code == 1011 or self.wanted) else self.fail(f"close code {code} instead of {self.code}, {len(self.wanted)} answers missing")
                self.closed = True
                continue
            if not self.wanted or (op, data) != self.wanted[0]:
                return self.fail(f"unexpected frame {op} with {len(data)} bytes")
            self.wanted.pop(0)
        if self.kind == "stay" and not self.done and not self.wanted and not self.out and not self.later:
            self.finish()

    def ended(self):
        if self.kind == "vanish" or self.closed:
            return self.finish()
        return self.lose() if self.run.kill else self.fail(f"ended without a close frame, {len(self.wanted)} answers missing")


class Room:
    """Clients that all get what each of them sends. Some take it slowly or not at
    all, and nobody else may notice. The server stops reading from a client that
    takes nothing, so the messages of a silent one can end early."""

    def __init__(self, run):
        rng = run.rng
        self.tag, (self.each, self.most) = f"room{rng.randrange(10**9)}", rng.choice([(1, 60000), (3, 60000), (10, 60000), (40, 20), (40, 2000), (40, 20000)])
        self.sizes, self.broken, self.last = {}, False, time.monotonic()
        self.members = [Member(run, self, i) for i in range(rng.randrange(2, 8))]
        run.count["rooms"] += 1

    def text(self, member, number):
        """What this member sends there. The number of the byte shows a wrong part."""
        size = self.sizes.setdefault((member, number), self.members[0].rng.randrange(self.most))
        return b"%d:%d:" % (member, number) + (b"%d.%d " % (member, number) * (size // 4 + 1))[:size]

    def over(self):
        return self.broken or all(m.full() for m in self.members)


class Member(WebSocket):
    def __init__(self, run, room, number):
        kind = run.rng.choices(["quick", "slow", "late", "silent"], [50, 20, 15, 15])[0]
        Client.__init__(self, run, None if kind == "quick" else 4096)
        self.kind, self.room, self.number, self.later = kind, room, number, []
        self.seen, self.ready, self.until = [], False, 0
        self.start(room.tag)

    def begin(self):
        """Send as soon as the server knows all of them."""
        self.seen = [0] * len(self.room.members)
        self.later = self.pieces(b"".join(self.frame(2, self.room.text(self.number, i)) for i in range(self.room.each)))
        self.until = time.monotonic() + self.rng.random() * 4

    def step(self):
        # A quick one can wait long for the messages of a slow one, as long as anybody gets on.
        super().step()
        if self.kind != "silent":
            self.room.last = max(self.room.last, self.last)
        self.last = self.room.last

    def full(self):
        """Whether it has got everything that is sure to come."""
        return self.kind == "silent" or bool(self.seen) and all(n == self.room.each or m.kind == "silent" for n, m in zip(self.seen, self.room.members))

    def leave(self):
        room = self.room
        if room.broken and not self.done:
            # A worker died. What the others still get must be right, but nobody knows how much it is.
            self.finish(self.rng.random() < .5)
        elif self.seen and room.over() and self.code is None and not self.done:
            if self.kind == "silent" or self.rng.random() < .3:
                self.finish(self.rng.random() < .5)
            else:
                self.code = 1000
                self.out.append(self.frame(8, struct.pack(">H", 1000)))
        elif not self.seen and all(m.ready for m in room.members):
            for member in room.members:
                member.begin()
        if self.seen and not self.out:
            self.out, self.later = self.later, []
        return self.done or bool(self.seen) and (self.kind == "silent" or self.kind == "slow" and self.rng.random() < .6 or self.kind == "late" and time.monotonic() < self.until)

    def parse(self):
        for op, data in self.frames():
            if op == 1 and data == b"hi " + self.room.tag.encode():
                # The answer to this ping shows that the connection counts.
                self.out.append(self.frame(9, b"here"))
            elif op == 10 and data == b"here":
                self.ready = True
            elif op == 8:
                if int.from_bytes(data[:2], "big") != self.code:
                    return self.lose() if self.run.kill else self.fail(f"close code {data[:2]}")
                self.closed = True
            elif op == 2 and self.seen:
                member, number = map(int, data.split(b":", 2)[:2])
                if number != self.seen[member] or data != self.room.text(member, number):
                    return self.fail(f"got message {number} of member {member} with {len(data)} bytes instead of {self.seen[member]}")
                self.seen[member] += 1
                self.count["messages in rooms"] += 1
            else:
                return self.fail(f"unexpected frame {op} with {len(data)} bytes")

    def lose(self):
        self.room.broken = True
        super().lose()

    def fail(self, why):
        self.room.broken = True
        super().fail(why)

    def ended(self):
        if self.closed:
            return self.finish()
        return self.lose() if self.run.kill else self.fail(f"ended without a close frame at {self.seen}")


class Run:
    def __init__(self, options, build, folder):
        self.rng, self.kill, self.count = random.Random(options.seed), options.kill, collections.Counter()
        self.problems, self.stored, self.confirmed, self.round, self.folder = [], [], 0, 0, folder
        self.mark, self.ticks, self.longest = f"9{os.getpid()}", 0, 0
        self.context, files = None, []
        if options.tls:
            from tls_fuzz import Issued
            issued = Issued("localhost")
            files = [build / "chain.pem", build / "key.pem"]
            files[0].write_bytes(issued.pem)
            files[1].write_bytes(issued.secret())
            self.context = ssl.create_default_context(cadata=issued.pem.decode())
        app = build / "stress"
        subprocess.run([options.compiler, "build", ROOT / "tests/server_stress.duo", "-o", app], check=True, stdout=subprocess.DEVNULL)
        # A file opened twice, because the server and a reader of one open file would share the place in it.
        log = options.log or build / "log"
        written = open(log, "w")
        self.log = open(log)
        slow = [options.pauses] if options.pauses else []
        self.behind = None
        if options.proxy:
            front = build / "front"
            subprocess.run([options.compiler, "build", ROOT / "tests/server_front.duo", "-o", front], check=True, stdout=subprocess.DEVNULL)
            self.behind = subprocess.Popen([app, f"unix:{folder}/behind", str(options.workers), folder / "round", self.mark], stdout=subprocess.PIPE, stderr=open(f"{log}-behind", "w"))
            self.behind.stdout.readline()
            self.server = subprocess.Popen([front, str(options.workers), folder / "behind", *files], stdout=subprocess.PIPE, stderr=written)
        else:
            self.server = subprocess.Popen([app, f"unix:{folder}/socket" if options.local else "0", str(options.workers), folder / "round", self.mark, *files, *slow], stdout=subprocess.PIPE, stderr=written)
        written.close()
        self.port = int(self.server.stdout.readline())
        self.family, self.address = (socket.AF_UNIX, f"{folder}/socket") if options.local else (socket.AF_INET, ("127.0.0.1", self.port))
        time.sleep(.3)
        # A look at the shared tables gives the server their pages, which are no growth.
        self.shared()
        self.descriptors, self.memory = self.usage()
        self.start = self.own
        self.known = self.names()

    def workers(self):
        pid = self.server.pid
        return [int(p) for p in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]

    def record(self, port):
        """What the server and the system know about the connection of the client with this port."""
        return self.present(port) + self.past(port)

    def past(self, port, left=None):
        """The notes that a server of server_pauses.py makes about each connection, or those of one descriptor."""
        found = []
        with contextlib.suppress(OSError), open(f"/proc/{self.server.pid}/mem", "rb", 0) as memory:
            def at(place, n):
                memory.seek(place)
                return struct.unpack(f"<{n}q", memory.read(8 * n))
            table, start = at(268438912, 1)[0], at(268500696, 1)[0]
            for fd in range(at(table + 32, 1)[0] + 1 if start else 0):
                notes = at(table + start + 1024 * fd + 16, 126)
                found += [(when >> 16, fd, note) for note, when in zip(notes[::2], notes[1::2]) if (when % 65536 == port if left is None else when and fd == left)]
        return "".join(f"\n    {when % 10**9 / 1000:.3f} ms descriptor {fd} process {note >> 26} phase {note >> 20 & 15} last {note >> 24 & 3} line {note % 2**20}"
                       for when, fd, note in sorted(found))

    def present(self, port):
        with contextlib.suppress(OSError, ValueError):
            for line in Path("/proc/net/tcp").read_text().splitlines()[1:]:
                words = line.split()
                if words[1].endswith(f":{self.port:04X}") and words[2].endswith(f":{port:04X}"):
                    fd = next((int(name) for name, link in self.names().items() if link == f"socket:[{words[9]}]"), None)
                    known = f", socket state {words[3]}, bytes to send and to read {words[4]}, descriptor {fd}"
                    if fd is None:
                        return known
                    with open(f"/proc/{self.server.pid}/mem", "rb", 0) as memory:
                        def at(place, n):
                            memory.seek(place)
                            return list(struct.unpack(f"<{n}q", memory.read(8 * n)))
                        table = at(268438912, 1)[0]
                        head = at(table, 14)
                        capacity = head[5]
                        return (f"{known}, record {at(table + 4096 + 128 * fd, 16)}, outbox {at(table + 4096 + 512 * capacity + 128 * fd, 16)}, "
                                f"lock {at(table + 4096 + 128 * (capacity + fd), 1)[0]}, table {head}, workers {[at(at(table + 1184, 1)[0] + 256 * i, 5) for i in range(head[10])]}")
        return ", unknown to the server"

    def left(self):
        """The records of the connections that nobody uses any more."""
        with open(f"/proc/{self.server.pid}/mem", "rb", 0) as memory:
            def at(place, n):
                memory.seek(place)
                return struct.unpack(f"<{n}q", memory.read(8 * n))
            table = at(268438912, 1)[0]
            head = at(table, 6)
            found = [fd for fd in range(head[4] + 1) if at(table + 4096 + 128 * fd, 1)[0]]
            return "".join(f"\n  descriptor {fd}, record {at(table + 4096 + 128 * fd, 16)}, outbox {at(table + 4096 + 512 * head[5] + 128 * fd, 16)}, time {head[2]}{self.past(0, fd)}" for fd in found[:3])

    def standing(self):
        """Which system call each process of the server is in, for a server that hangs."""
        calls = []
        for pid in [self.server.pid, *self.workers()]:
            with contextlib.suppress(OSError):
                calls.append(f"{pid}: " + Path(f"/proc/{pid}/syscall").read_text().strip()[:90])
        return f"table {self.shared()}, " + ", ".join(calls)

    def names(self):
        names = {}
        for link in Path(f"/proc/{self.server.pid}/fd").iterdir():
            with contextlib.suppress(OSError):
                names[link.name] = os.readlink(link)
        return names

    def usage(self):
        """Open descriptors and proportional memory of the whole pool in KiB."""
        self.each = []
        for pid in [self.server.pid, *self.workers()]:
            with contextlib.suppress(OSError):
                lines = Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()
                self.each.append(int(next(line.split()[1] for line in lines if line.startswith("Pss:"))))
                if pid == self.server.pid:
                    # What belongs to it alone and to the workers that it starts.
                    self.own = int(next(line.split()[1] for line in lines if line.startswith("Anonymous:")))
        return len(list(Path(f"/proc/{self.server.pid}/fd").iterdir())), sum(self.each)

    def ask(self, path):
        with socket.socket(self.family) as client:
            client.settimeout(10)
            client.connect(self.address)
            if self.context:
                client = self.context.wrap_socket(client, server_hostname="localhost")
            client.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
            return client.makefile("rb").read().split(b"\r\n\r\n", 1)[1]

    def traffic(self, seconds):
        end, live = time.monotonic() + seconds, []
        next_kill = before = time.monotonic()
        while (time.monotonic() < end or live) and not self.problems:
            while len(live) < 60 and time.monotonic() < end:
                kind = self.rng.choices([Http, WebSocket, Room], [66, 33, 1])[0]
                live += kind(self).members if kind is Room else [kind(self)]
            for client in self.rng.sample(live, len(live)):
                client.step()
            live = [client for client in live if not client.done]
            self.longest, before = max(self.longest, time.monotonic() - before), time.monotonic()
            if self.kill and next_kill < time.monotonic() < end:
                next_kill = time.monotonic() + self.rng.random() * .3
                with contextlib.suppress(ProcessLookupError, IndexError):
                    os.kill(self.rng.choice(self.workers()), signal.SIGKILL)
                    self.count["workers killed"] += 1

    def shared(self):
        """Open connections and stored bytes, from the table that the processes of the server share."""
        with open(f"/proc/{self.server.pid}/mem", "rb", 0) as memory:
            def words(place, n):
                memory.seek(place)
                return struct.unpack(f"<{n}q", memory.read(8 * n))
            table = words(268438912, 1)[0]
            # When a process leaves, its part moves to the total. Read again if that happened in between.
            head = stored = None
            while head is None or words(table, 150)[3] != head[3]:
                head = words(table, 150)
                stored = head[3] + sum(words(head[148], 32 * head[146])[27::32])
            return sum(owner != 0 for owner in words(table + 4096, 16 * (head[4] + 1))[::16]), stored

    def system(self):
        """What the kernel has counted since the start of this test, in a network of its own or not."""
        lines = Path("/proc/net/netstat").read_text().splitlines()
        found = {}
        for names, values in zip(lines[::2], lines[1::2]): found.update(zip(names.split()[1:], values.split()[1:]))
        return ", ".join(f"{name} {found.get(name)}" for name in ("TCPTimeouts", "RcvPruned", "TCPRcvQDrop", "TCPMemoryPressures"))

    def cut(self):
        """How many clients the server has dropped for which reason. Those that take nothing are among them."""
        with open(f"/proc/{self.server.pid}/mem", "rb", 0) as memory:
            memory.seek(268438912)
            memory.seek(struct.unpack("<q", memory.read(8))[0] + 1040)
            slow, waiting, _, _, silent = struct.unpack("<5q", memory.read(40))
        return f"dropped so far: {slow} took nothing, {waiting} had too much waiting, {silent} gave no answer to a ping"

    def told(self):
        """What the server has written since the last look, without the crashes that belong to the test."""
        lines = self.log.read().splitlines()
        known = r"server_stress\.duo:\d+: assertion failed|  (called from server_stress\.duo:\d+|while answering GET /crash|while answering a message from t\d+x*)$"
        # Some clients send too much, and the log names the limit. A 408 would be a fault here.
        known += r"|a request was refused with (413|431), because its (body is larger than bodyLimit|headers are larger than headerLimit)\(\d+\)$"
        known += r"|a WebSocket was closed with 1009, because a message of the client is larger than messageLimit\(\d+\)$"
        if self.kill:
            known += r"|.* was ended from outside, perhaps because the system had no memory left$"
        return [line for line in lines if not re.match(known, line)]

    def left_running(self):
        """Programs that handlers have started and that are still there."""
        count = 0
        for process in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                command = (process / "cmdline").read_bytes().split(b"\0")
                count += self.mark.encode() in command and command[0] in (b"sh", b"sleep")
        return count

    def settle(self, seconds):
        """With no client left, everything must be back where it started."""
        # The connections of a room know each other, and Python would keep them for hours.
        gc.collect()
        time.sleep(3)
        if left := self.left_running():
            self.problems.append(f"{left} started programs still run")
        before, self.ticks = self.ticks, int(self.ask("/ticks").split()[1])
        if self.ticks - before < seconds / 10:
            self.problems.append(f"the job ran {self.ticks - before} times in {seconds:.0f} seconds")
        # With TLS a client is done at the goodbye, before the server has closed its end.
        time.sleep(.5)
        descriptors, memory = self.usage()
        extra = [name for link, name in self.names().items() if self.known.get(link) != name]
        kept = len(extra) if self.behind else 0
        extra = extra[kept:]
        if extra:
            self.problems.append(f"descriptors still open: {extra[:9]}")
        if lines := self.told():
            self.problems.append(f"the server says: {lines[:9]}")
        if (counts := self.shared())[0] > kept or counts[1]:
            self.problems.append("the server counts %d open connections and %d stored bytes" % counts + self.left())
        if memory > self.memory + 512 * len(self.workers()):
            self.problems.append(f"memory grew from {self.memory} to {memory} KiB, in each process {self.each}")
        if self.own > self.start + 128:
            self.problems.append(f"the supervisor grew from {self.start} to {self.own} KiB")
        for key in self.stored:
            if self.ask(f"/load?{key}") != f"value of {key}".encode():
                self.problems.append(f"confirmed write {key} is missing")
        self.confirmed, self.stored = self.confirmed + len(self.stored), []
        (self.folder / f"round{self.round}").unlink(missing_ok=True)
        self.round += 1
        return descriptors, memory


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=random.SystemRandom().randrange(10**6))
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--kill", action="store_true")
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--local", action="store_true", help="a local socket instead of a port")
    parser.add_argument("--proxy", action="store_true", help="a second server passes everything on, and it is the one that loses its workers")
    parser.add_argument("--compiler", type=Path, default=DUO, help="another compiler than the one of this folder")
    parser.add_argument("--pauses", metavar="PLACES", help="the runtime of this compiler comes from server_pauses.py, and these places are slow")
    parser.add_argument("--status", type=Path)
    parser.add_argument("--log", type=Path, help="keep here what the server writes to standard error")
    parser.add_argument("--folder", default="/dev/shm" if os.access("/dev/shm", os.W_OK) else None)
    options = parser.parse_args()
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as build, tempfile.TemporaryDirectory(prefix="duoryn-stress-", dir=options.folder) as folder:
        run = Run(options, Path(build), Path(folder))
        try:
            while not run.problems and (left := options.seconds - (time.monotonic()-start)) > 0:
                run.traffic(min(left, 60))
                if run.problems:
                    run.problems += run.told()[:9]
                    descriptors, memory = run.usage()
                else:
                    descriptors, memory = run.settle(min(left, 60))
                report = {"state": "running", "seed": options.seed, "elapsed_s": round(time.monotonic()-start),
                          "compiler_sha256": hashlib.sha256(options.compiler.read_bytes()).hexdigest(), **run.count,
                          "confirmed writes": run.confirmed, "descriptors": descriptors,
                          "memory_kib": [run.memory, memory], "job runs": run.ticks, "longest round in s": round(run.longest, 1), "process": run.server.pid, "problems": run.problems[:20]}
                if options.status:
                    options.status.write_text(json.dumps(report, indent=2) + "\n")
        finally:
            run.server.terminate()
            if run.behind:
                run.behind.terminate()
            try:
                code = run.server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                run.problems.append(f"the server does not end, {run.standing()}")
                run.server.kill()
                code = 0
    if code:
        run.problems.append(f"server ended with status {code}")
    report.update(state="failed" if run.problems else "passed", problems=run.problems[:20])
    if options.status:
        options.status.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    sys.exit(bool(run.problems))


if __name__ == "__main__":
    main()
