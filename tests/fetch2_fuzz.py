#!/usr/bin/env python3
"""Many outgoing requests over HTTP/2 against servers that send everything the standard allows, and against
others that break it.

A fair server answers in frames of random sizes and in any order, gives little room for the bodies of requests, refuses
some of them and ends others. Each result must be the right one. It also looks whether the client keeps to the
rules. A wild server sends broken frames, or goes in the middle. Then every result is right or an error, in time.
Nothing that is not safe to repeat may be done twice.

    python3 -B tests/fetch2_fuzz.py --seconds 60 --seed 1
"""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import random
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

import hpack_fuzz
from http2_client import ACK, DATA, END, GOAWAY, HEADERS, MORE, PADDED, PING, PRIORITY, PUSH, RESET, SETTINGS, START, WEIGHT, WHOLE, WINDOW, frame, setting

HERE = Path(__file__).resolve().parent
BLOCK = bytes((31 * i + i // 256) % 256 for i in range(65536))
word = lambda n: struct.pack(">I", n)
plans, kinds, failures = {}, collections.Counter(), []


def content(size): return (BLOCK * (size // 65536 + 1))[:size]


def digest(data): return hashlib.sha256(data).hexdigest()


class Gone(Exception): pass


class Plan:
    """What a server does with one request."""
    def __init__(self, r, number, wild):
        self.number, self.wild, self.seen, self.done, self.lied = number, wild, 0, 0, False
        self.method = r.choice(["GET", "GET", "GET", "POST", "POST", "PUT", "DELETE", "HEAD"])
        self.asks = r.choice([0, 1, 1000, 16384, 70000, r.randrange(300000)]) if self.method in ("POST", "PUT") else 0
        self.kind = r.choice(["good"] * 12 + ["early", "reset", "calm", "refused", "never", "large", "silent", "torn", "short"])
        self.body = r.randbytes(r.choice([0, 1, 100, 16384, 70000, r.randrange(400000), r.randrange(3000000) if r.random() < 0.2 else 5]))
        self.status, self.heads, self.behind = r.choice([200, 200, 201, 404, 500]), r.choice([0, 1, 5, 40]), r.choice([0, 0, 1, 3])
        self.counted, self.before, self.wait = r.random() < 0.5, r.random() < 0.1, r.choice([0, 0, 0, r.random() / 20])
        self.most = 1000 if self.kind == "large" else 4 << 20
        self.millis = r.randrange(100, 400) if self.kind == "silent" else 9000
        if self.kind == "large": self.body = r.randbytes(r.randrange(1001, 200000))
        if self.kind in ("torn", "short") and len(self.body) < 2: self.body = b"some bytes"
        if self.method == "HEAD" and self.kind in ("large", "torn", "short"): self.kind = "good"

    def problem(self, got):
        """What is wrong with a result, or None."""
        why = got["problem"]
        if self.method == "POST" and self.done > 1 and not self.lied: return f"done {self.done} times"
        if not why:
            body = b"" if self.method == "HEAD" else self.body
            if self.kind in ("reset", "calm", "never", "large", "silent", "torn", "short"): return "expected an error"
            if (got["status"], got["digest"], got["trailers"]) != (self.status, digest(body), self.behind): return "another answer"
            return None if got["headers"] == self.heads + self.counted else "other headers"
        if self.wild: return None
        wanted = {"reset": "the server ended the request, it has failed", "calm": "the server ended the request, it wants fewer requests", "never": "the server ended the request, it has done nothing for it",
                  "large": "the response is larger than 1000 bytes", "silent": "timed out after", "torn": "the server ended the request, it gave up", "short": "invalid response: it breaks the rules of HTTP/2"}
        return None if self.kind in wanted and why.startswith(wanted[self.kind]) else "an error"


class Server:
    """One connection."""
    def __init__(self, wire, r, wild):
        self.wire, self.r, self.wild, self.data, self.sender = wire, r, wild, b"", hpack_fuzz.Sender(0)
        self.streams, self.ready, self.last, self.first_block = {}, [], 0, True
        self.window, self.first, self.known = 65535, 65535, False
        self.room, self.start_room, self.most = 65535, r.choice([1, 1000, 65535, 1000000]), r.choice([1, 2, 10, 100, 1000])
        self.size, self.lies = r.choice([16384, 16384, 30000]), False
        # An idle connection ends after this time, just as the client may want to use it again.
        self.idle, self.leaves = r.choice([20, 0.3, 0.05, 0.005]), False

    def need(self, true, what):
        if not true: raise AssertionError(what)

    def take(self, size):
        while len(self.data) < size:
            more = self.wire.recv(65536)
            if not more: raise Gone
            self.data += more
        out, self.data = self.data[:size], self.data[size:]
        return out

    def run(self):
        self.wire.settimeout(10)
        self.need(self.take(24) == START, "another beginning")
        if self.wild and self.r.random() < 0.1: return self.wire.sendall(self.r.choice([b"HTTP/1.1 400 Bad\r\n\r\n", self.r.randbytes(50), b""]))
        self.wire.sendall(frame(SETTINGS, 0, 0, setting(3, self.most) + setting(4, self.start_room) + setting(5, self.size) + setting(9, 5)))
        first = True
        while True:
            now = time.monotonic()
            due = [s for s in self.ready if s["at"] <= now and self.can(s)]
            self.wire.settimeout(0.0005 if due else 0.02 if self.ready else 1 if self.leaves else self.idle)
            try:
                more = self.wire.recv(65536)
                if not more: raise Gone
                self.data += more
            except TimeoutError:
                if not self.ready:
                    if self.leaves: raise Gone
                    if all(stream["whole"] and stream["over"] for stream in self.streams.values()):
                        self.leaves = True
                        self.wire.sendall(frame(GOAWAY, 0, 0, word(self.last) + word(0)))
            while len(self.data) >= 9 and len(self.data) >= 9 + int.from_bytes(self.data[:3], "big"):
                head = self.take(9)
                size, kind, flags, number = int.from_bytes(head[:3], "big"), head[3], head[4], int.from_bytes(head[5:], "big")
                self.need(not first or kind == SETTINGS, "no settings at first")
                self.need(size <= self.size, "a frame that is too large")
                first = False
                self.hears(kind, flags, number, self.take(size))
            self.wire.settimeout(10)
            due = [s for s in due if not s["over"]]
            for s in self.r.sample(due, min(len(due), 5)): self.goes(s)
            if self.r.random() < 0.01: self.wire.sendall(self.r.choice([frame(PING, 0, 0, bytes(8)), frame(77, 3, 0, b"new"), frame(SETTINGS, 0, 0)]))
            if self.wild and self.r.random() < 0.02:
                if self.breaks(): return

    def hears(self, kind, flags, number, data):
        if kind == HEADERS:
            self.need(number % 2 == 1 and number > self.last and flags & WHOLE and not flags & (PADDED | WEIGHT), "wrong headers")
            if self.leaves: return
            self.last = number
            fields = hpack_fuzz.reads(data[1:] if data[:1] == b" " else data)
            names = [name for name, _ in fields]
            self.need(names[:4] == [b":method", b":scheme", b":path", b":authority"] and all(name == name.lower() and name[:1] != b":" for name in names[4:]) and b"connection" not in names, fields)
            plan = plans.get(int(dict(fields)[b":path"][1:]))
            # The client has closed this connection already and has its results.
            if not plan: raise Gone
            plan.seen += 1
            plan.lied |= self.lies
            stream = self.streams[number] = {"number": number, "plan": plan, "window": self.first, "room": self.start_room if self.known else 65535, "read": b"", "whole": False, "at": 0, "steps": None, "over": False}
            self.need(sum(not s["over"] for s in self.streams.values()) <= self.most, "too many at once")
            self.need(dict(fields)[b":method"].decode() == plan.method and dict(fields).get(b"content-length") in ([b"%d" % plan.asks] if plan.asks or plan.method in ("POST", "PUT") else [None]), fields)
            if plan.kind == "never" or plan.kind == "refused" and plan.seen == 1: return self.ends(stream, 7)
            if plan.kind in ("early", "reset", "calm", "large") or flags & END: self.begins(stream)
            stream["whole"] = bool(flags & END)
        elif kind == DATA:
            if self.leaves and number > self.last: return
            stream = self.streams[number]
            self.need(not stream["whole"], "more behind the end")
            stream["room"] -= len(data)
            self.room -= len(data)
            self.need((stream["room"] >= 0 or not data) and self.room >= 0, "more than there is room for")
            stream["read"] += data
            if len(data): self.wire.sendall(frame(WINDOW, 0, 0, word(len(data))))
            self.room += len(data)
            if flags & END:
                stream["whole"] = True
                self.need(stream["over"] or stream["read"] == content(stream["plan"].asks), "another body")
                if stream["steps"] is None and not stream["over"]: self.begins(stream)
            elif len(data) and not stream["over"]:
                more = self.r.choice([len(data), len(data), 100000])
                stream["room"] += more
                self.wire.sendall(frame(WINDOW, 0, number, word(more)))
        elif kind == RESET:
            if self.leaves and number > self.last: return
            self.need(number in self.streams, "a reset for nobody")
            stream = self.streams[number]
            stream["over"] = stream["whole"] = True
            if stream in self.ready: self.ready.remove(stream)
        elif kind == WINDOW:
            self.need(int.from_bytes(data, "big") > 0, "no more room")
            if number in self.streams: self.streams[number]["window"] += int.from_bytes(data, "big")
            elif number == 0: self.window += int.from_bytes(data, "big")
        elif kind == SETTINGS:
            if flags & ACK:
                # From now on the client knows the settings, also for requests that have begun.
                if not self.known:
                    for stream in self.streams.values(): stream["room"] += self.start_room - 65535
                self.known = True
                return
            for i in range(0, len(data), 6):
                name, value = struct.unpack(">HI", data[i:i + 6])
                if name == 1: self.need(value == 0, "a table")
                if name == 4: self.first = value
            self.wire.sendall(frame(SETTINGS, ACK, 0))
        else: self.need(kind == PING and flags & ACK, f"a frame {kind}")

    def begins(self, stream):
        plan, r = stream["plan"], self.r
        plan.done += 1
        stream["at"] = time.monotonic() + plan.wait
        head = [(b":status", b"%d" % plan.status), *((b"x-%d" % i, r.randbytes(r.randrange(20)).hex().encode()) for i in range(plan.heads))]
        size = len(plan.body) + (plan.kind == "short")
        if plan.counted: head.append((b"content-length", b"%d" % size))
        elif plan.kind == "short": head.append((b"content-length", b"%d" % size))
        steps = [("head", [(b":status", b"103"), (b"link", b"a")])] if plan.before else []
        body = b"" if plan.method == "HEAD" else plan.body
        if plan.kind == "silent": return
        if plan.kind in ("reset", "calm"): return self.ends(stream, 2 if plan.kind == "reset" else 11)
        steps.append(("head", head))
        if body: steps.append(("data", body[:len(body) // 2] if plan.kind == "torn" else body))
        if plan.kind == "torn": steps.append(("reset", 8))
        elif plan.behind: steps.append(("head", [(b"x-end-%d" % i, b"%d" % i) for i in range(plan.behind)]))
        elif r.random() < 0.2 or plan.method == "HEAD" and r.random() < 0.5: steps.append(("data", b""))
        stream["steps"] = steps
        self.ready.append(stream)

    def can(self, stream): return stream["steps"][0][0] != "data" or not stream["steps"][0][1] or min(self.window, stream["window"]) > 300

    def goes(self, stream):
        r, number = self.r, stream["number"]
        kind, value = stream["steps"].pop(0)
        last = not stream["steps"]
        pad = r.randrange(1, 200) if r.random() < 0.2 else 0
        flags, front, back = (PADDED, bytes([pad]), bytes(pad)) if pad else (0, b"", b"")
        if kind == "reset": return self.ends(stream, value)
        if kind == "head":
            block = (b" " if self.first_block else b"") + b"".join(self.sender.field(r, *field) for field in value)
            self.first_block = False
            if r.random() < 0.2: flags, front = flags | WEIGHT, front + bytes(4) + b"\x10"
            cuts = sorted(r.randrange(len(block) + 1) for _ in range(r.choice([0, 0, 0, 2])))
            parts = [block[a:b] for a, b in zip([0, *cuts], [*cuts, len(block)])]
            out = frame(HEADERS, flags | (0 if cuts else WHOLE) | (END if last else 0), number, front + parts[0] + back)
            for i, part in enumerate(parts[1:], 1): out += frame(MORE, WHOLE if i == len(cuts) else 0, number, part)
        else:
            some = min(len(value), r.choice([1, 100, 16000, 16000, 16000]), max(0, min(self.window, stream["window"]) - 201))
            if some < len(value): stream["steps"].insert(0, ("data", value[some:]))
            last = not stream["steps"]
            out = frame(DATA, flags | (END if last else 0), number, front + value[:some] + back)
            self.window -= len(out) - 9
            stream["window"] -= len(out) - 9
        self.wire.sendall(out)
        if last:
            self.ready.remove(stream)
            stream["over"] = True
            # The body is of no use any more.
            if not stream["whole"] and r.random() < 0.5: self.wire.sendall(frame(RESET, 0, number, word(0)))

    def ends(self, stream, code):
        stream["over"] = True
        if stream in self.ready: self.ready.remove(stream)
        self.wire.sendall(frame(RESET, 0, stream["number"], word(code)))

    def breaks(self):
        """Something that nobody may do. The connection ends when this is true."""
        r, number = self.r, self.r.choice([0, 1, 2, self.last, self.last + 2])
        what = r.randrange(8)
        if what in (0, 1, 4):
            # It may say that it has done nothing, although that is not true.
            self.lies = True
            for stream in self.streams.values(): stream["plan"].lied = True
        if what == 0:
            kind = r.randrange(11)
            # Nobody can tell a wrong body or end from a right one.
            self.wire.sendall(frame(kind, r.randrange(256), r.choice([0, 2, self.last + 2]) if kind == DATA else number, r.randbytes(r.randrange(30))))
        elif what == 1: self.wire.sendall(r.randbytes(r.randrange(1, 100)))
        elif what == 2: self.wire.sendall(b"\xff" * 9)
        elif what == 3: self.wire.sendall(frame(HEADERS, 5, number, b"".join(self.sender.field(r, *f) for f in [r.choice([(b":status", b"200"), (b"X", b"a"), (b"x", b"a\r\nb: c"), (b":status", b"2"), (b"", b"")]) for _ in range(3)])))
        elif what == 4: self.wire.sendall(frame(GOAWAY, 0, 0, word(r.choice([0, 1, self.last])) + word(r.choice([0, 0, 2, 11])) + b"why"))
        elif what == 5: self.wire.sendall(frame(PING, 0, 0, bytes(8)) * 20000)
        elif what == 6: self.wire.sendall(frame(HEADERS, 1, number, b"\x88") + frame(DATA, 1, number, b"x"))
        return what > 4 or r.random() < 0.5


def serve(wire, context, seed, wild):
    r = random.Random(seed)
    try:
        wire.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        wire.settimeout(10)
        if context: wire = context.wrap_socket(wire, server_side=True)
        Server(wire, r, wild).run()
    except (Gone, OSError): pass
    except Exception as e:
        failures.append(f"connection {seed}: {e!r}")
    finally: wire.close()


def listen(context, seed, wild):
    server = socket.create_server(("127.0.0.1", 0), backlog=512)

    def accept():
        count = 0
        while True:
            wire = server.accept()[0]
            count += 1
            threading.Thread(target=serve, args=(wire, context, f"{seed}/{wild}/{count}", wild), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    return server.getsockname()[1]


def batches(place, seed, end, ports, program, roots):
    r, number = random.Random(f"{seed}/{place}"), place * 10 ** 9
    with subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
        while time.time() < end and not failures:
            some, asks = [], []
            wild = r.random() < 0.3
            for _ in range(r.choice([1, 2, 10, 32, 60])):
                number += 1
                plan = plans[number] = Plan(r, number, wild)
                secure = r.random() < 0.3
                some.append(plan)
                asks.append({"method": plan.method, "url": f"http{'s' * secure}://127.0.0.1:{ports[secure, wild]}/{number}", "roots": roots, "size": plan.asks, "millis": plan.millis, "most": plan.most, "http2": True})
            client.stdin.write(json.dumps(asks) + "\n")
            client.stdin.flush()
            line = client.stdout.readline()
            if not line: return failures.append(f"the program ended with {client.wait()}")
            got = json.loads(line)
            for plan, result in zip(some, got["results"], strict=True):
                if problem := plan.problem(result): failures.append(f"seed {seed}/{place}: {plan.kind} {plan.method} {plan.number} wild {plan.wild} got {result}, {problem}, seen {plan.seen}")
                kinds[("wild " if wild else "") + (plan.kind if not wild else "error" if result["problem"] else "right")] += 1
                del plans[plan.number]
            if got["millis"] > 21000: failures.append(f"seed {seed}/{place}: {got['millis']} ms")
        client.stdin.close()
        if client.wait(10): failures.append(f"the program ended with {client.returncode}")


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--seconds", type=float, default=20)
    options.add_argument("--seed", type=int, default=1)
    options = options.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        subprocess.run([HERE.parent / "duoryn", "build", HERE / "client_fuzz.duo", "-o", folder / "client"], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "9", "-subj", "/CN=fuzz", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", folder / "key.pem", "-out", folder / "cert.pem"], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
        context.set_alpn_protocols(["h2"])
        ports = {(secure, wild): listen(context if secure else None, options.seed, wild) for secure in (False, True) for wild in (False, True)}
        end = time.time() + options.seconds
        threads = [threading.Thread(target=batches, args=(i, options.seed, end, ports, folder / "client", str(folder / "cert.pem"))) for i in range(1, 4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
    for failure in failures[:8]: print(failure[:600])
    print(", ".join(f"{name} {count}" for name, count in sorted(kinds.items())))
    print(f"{sum(kinds.values())} requests, {len(failures)} failures")
    sys.exit(bool(failures) or not kinds["good"])


if __name__ == "__main__": main()
