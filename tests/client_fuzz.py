"""Many outgoing requests at once against servers that misbehave.

A server knows for every path what to answer: a body by its length, in chunks
or up to the end of the connection, in pieces, late, cut, or before it has read
the request. The program sends lists of such requests with fetchAll(), over
plain connections and TLS. Each result must belong to its own request, a slow
or broken one must not touch the others, and nothing that is not safe to repeat
may arrive twice. Needs the openssl command.

    python3 -B tests/client_fuzz.py --seconds 60 --seed 1
"""
import argparse
import collections
import contextlib
import hashlib
import itertools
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

HERE = Path(__file__).resolve().parent
BLOCK = bytes((31 * i + i // 256) % 256 for i in range(65536))
BEFORE, WITHIN = "connection closed before the response", "connection closed within the response"
numbers = itertools.count(1)
plans = {}
kinds = collections.Counter()


def content(size):
    return (BLOCK * (size // 65536 + 1))[:size]


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Plan:
    """What the server does with one request, and what may come of it."""
    def __init__(self, rng, secure, port, client):
        self.number, self.client, self.seen, self.secure = next(numbers), client, 0, secure
        self.method = rng.choice(["GET", "GET", "GET", "POST", "PUT", "DELETE", "HEAD"])
        self.size, self.millis, self.most, self.delay = 0, 8000, 4 << 20, rng.choice([0, 0, 0, rng.randrange(30)]) / 1000
        self.headers = [f"X-{i}: {'v' * rng.randrange(40)}" for i in range(rng.choice([0, 1, 3, 25]))]
        self.early, self.end, self.stall, self.slow, self.greet = b"", "keep", None, False, 0
        self.host = "127.0.0.1"
        size = rng.choice([0, 1, 5, 100, 4095, 4096, 4097, 16384, rng.randrange(70000), rng.randrange(1500000)])
        self.body, self.status = rng.randbytes(size), rng.choice([200, 200, 201, 404, 500])
        self.kind = kind = rng.choice([
            "counted", "counted", "counted", "chunked", "chunked", "closing", "nothing", "informed", "upload", "upload", "upload",
            "cut", "torn", "silent", "late", "garbage", "large", "chunk", "refused", "answered", "stalled", "greeting", "stranger"])
        if self.method in ("GET", "HEAD", "DELETE") and rng.random() < .8:
            self.size = 0
        elif self.method != "HEAD":
            self.size = rng.choice([1, 1000, rng.randrange(100000)])
        if kind in ("greeting", "stranger") and not secure:
            kind = self.kind = "counted"
        if kind in ("chunked", "closing", "chunk", "large", "cut") and self.method == "HEAD":
            self.method = "GET"
        length = [rng.choice(["Content-Length: %d", "content-length:%d", "CONTENT-LENGTH: \t%d "]) % len(self.body)]
        good = None
        if kind in ("upload", "answered", "stalled"):
            # A large body for a server that reads slowly, answers early or stops reading.
            self.method, self.size = rng.choice(["POST", "PUT"]), rng.choice([200000, rng.randrange(1, 3000000)])
            self.slow = rng.random() < .5
            if kind == "upload":
                self.body = digest(content(self.size)).encode()
            if kind == "answered":
                self.size += 3000000
                self.status, self.body, self.end = 413, b"too large", "drain"
            if kind == "stalled":
                self.size += 6000000
                self.stall, self.millis = rng.randrange(20000), rng.randrange(60, 200)
            length = [f"Content-Length: {len(self.body)}"]
        data = self.body
        if kind in ("chunked", "chunk"):
            length, data, at = [rng.choice(["Transfer-Encoding: chunked", "transfer-encoding: Chunked"])], b"", 0
            while at < len(self.body):
                n = rng.choice([1, 100, 4096, rng.randrange(1, 100000)])
                part = self.body[at:at + n]
                data += rng.choice([b"%x", b"%X", b"0%x;a=b"]) % len(part) + b"\r\n" + part + b"\r\n"
                at += n
            data += b"0\r\n" + rng.choice([b"", b"X-Sum: 1\r\n"]) + b"\r\n"
        if kind == "chunk":
            data = rng.choice([b"zz\r\n", b"\r\n", b"5\r\nhelloXY", b"123456789\r\n", b"5\n", b"a" * 9000])
            good = {"invalid response chunk"} if data[:4] != b"1234" else {"invalid response chunk", "the response is larger than"}
        if kind == "closing":
            length, self.end = rng.choice([[], ["Connection: close"]]), "close"
        if kind == "nothing":
            self.status, self.body, data = rng.choice([204, 304]), b"", b""
            length = rng.choice([[], [f"Content-Length: {rng.randrange(99)}"]]) if self.status == 304 else []
        if kind == "informed":
            self.early = b"HTTP/1.1 100 Continue\r\n\r\n" + rng.choice([b"", b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n"])
        if kind == "silent":
            self.end = "close"
        if kind == "large":
            self.body = data = self.body + bytes(10)
            length, self.most = [f"Content-Length: {len(data)}"], rng.randrange(1, len(data))
            if rng.random() < .5:
                length, self.end = [], "close"
            good = {f"the response is larger than {self.most} bytes, which maxBytes allows"}
        lines = [f"HTTP/1.1 {self.status} Some Words", *self.headers[:len(self.headers) // 2], *length, *self.headers[len(self.headers) // 2:]]
        self.lines = len(lines) - 1
        if self.method == "HEAD":
            data = b""
        self.data = self.early + "\r\n".join(lines).encode() + b"\r\n\r\n" + data
        if kind == "garbage":
            self.data, self.end = rng.choice([b"HTTP/2 200\r\n\r\n", b"hello\r\n\r\n", b"HTTP/1.1 20 x\r\n\r\n", b"\r\n\r\n\r\n"]), "close"
            good = {'expected a response such as "HTTP/1.1 200 OK", found '}
        if kind in ("cut", "torn"):
            # The connection ends or breaks at any place of the answer.
            self.data = self.data[:rng.choice([0, rng.randrange(len(self.data)), rng.randrange(min(len(self.data), 200))])]
            self.end = "close" if kind == "cut" else "reset"
            good = {WITHIN} if self.data else {BEFORE}
            if kind == "torn" or secure:
                good |= {"connection lost"} if self.data else set()
            if kind == "torn":
                good |= {BEFORE}
        if kind == "late":
            self.delay, self.millis = .4, rng.randrange(20, 100)
            good = {f"timed out after {self.millis} ms "}
        if kind == "stalled":
            good = {f"timed out after {self.millis} ms "}
        if kind == "greeting":
            self.greet, self.millis = .4, rng.randrange(20, 100)
            good = {f"timed out after {self.millis} ms "}
        if kind == "refused":
            port, good = 1, {"connection refused"}
        if kind == "stranger":
            self.host, good = "127.0.0.2", {'TLS: certificate is not for this host, only for "localhost", 127.0.0.1'}
        if self.method == "HEAD" and kind not in ("refused", "cut", "torn", "garbage", "late", "greeting", "stranger"):
            # No body comes, so the length may be larger than any limit.
            good, self.body, self.most = None, b"", rng.choice([self.most, 1])
        self.good = good
        cuts = sorted(rng.randrange(len(self.data) + 1) for _ in range(rng.choice([0, 0, 1, 2, 5])))
        self.pieces = [self.data[a:b] for a, b in zip([0, *cuts], [*cuts, len(self.data)])]
        self.pauses = [rng.choice([0, 0, rng.randrange(4)]) / 1000 for _ in self.pieces]
        self.url = f"http{'s' if secure else ''}://{self.host}:{port}/{self.number}"
        # Longest time that this request may need by itself.
        self.time = min(self.millis / 1000, self.delay + sum(self.pauses) + (.5 if self.slow or kind == "answered" else 0))

    def ask(self, roots):
        return {"method": self.method, "url": self.url, "roots": roots if self.secure else "", "size": self.size, "millis": self.millis, "most": self.most}

    def problem(self, got):
        """Why a result is wrong, or None."""
        if self.seen > (1 if self.method == "POST" else 2):
            return f"arrived {self.seen} times"
        place = ": " + self.url.split("/")[2]
        reason = got["problem"].removesuffix(place)
        if got["problem"] and not got["problem"].endswith(place):
            return f"expected {place!r} at the end of the reason"
        if reason == BEFORE and self.method == "POST" and self.seen == 0:
            # The server closed an idle connection at the same moment.
            kinds["lost to a closing server"] += 1
            return None
        if self.good is None:
            wanted = {"status": self.status, "headers": self.lines, "digest": digest(self.body), "problem": "", "trailers": 0}
            return None if got == wanted else f"expected {wanted}"
        return None if any(reason.startswith(good) for good in self.good) else f"expected one of {sorted(self.good)}"


busy, most_busy, lock = collections.Counter(), collections.Counter(), threading.Lock()


def serve(raw, context):
    """One connection."""
    raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    client = raw
    raw.settimeout(10)
    with contextlib.suppress(OSError, ValueError):
        try:
            if context:
                # The first request is not known yet, so the greeting tells it by its delay.
                first = raw.recv(1, socket.MSG_PEEK)
                if not first:
                    return
                if delays.get(raw.getsockname()[1]):
                    time.sleep(delays[raw.getsockname()[1]])
                client = context.wrap_socket(raw, server_side=True)
            stream = client.makefile("rb", buffering=65536)
            while line := stream.readline():
                plan, size = plans[int(line.split()[1][1:])], 0
                while (field := stream.readline()) not in (b"\r\n", b""):
                    if field.lower().startswith(b"content-length:"):
                        size = int(field.split(b":")[1])
                with lock:
                    plan.seen += 1
                    if plan.good is None:
                        busy[plan.client] += 1
                        most_busy[plan.client] = max(most_busy[plan.client], busy[plan.client])
                ending = answer(client, stream, plan, size)
                if ending == "reset":
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    return
                if ending == "close":
                    if context and plan.kind not in ("cut", "torn"):
                        client.settimeout(.5)
                        with contextlib.suppress(OSError):
                            client.unwrap()
                    return
                if ending == "drain":
                    client.settimeout(.3)
                    with contextlib.suppress(OSError):
                        while client.recv(65536):
                            pass
                    return
        finally:
            client.close()
            raw.close()


def answer(client, stream, plan, size):
    if plan.kind != "answered":
        read, seen = hashlib.sha256(), 0
        while seen < size:
            if plan.stall is not None and seen >= plan.stall:
                # The client has to give up by itself, also when the computer has much to do.
                time.sleep(plan.millis / 1000 + 3)
                return "reset"
            part = stream.read1(random.choice([3000, 65536])) if plan.slow else stream.read(min(65536, size - seen))
            if not part:
                return "close"
            seen += len(part)
            read.update(part)
            if plan.slow and random.random() < .1:
                time.sleep(.002)
        if plan.kind == "upload" and read.hexdigest().encode() != plan.body:
            client.sendall(b"HTTP/1.1 500 Damaged\r\nContent-Length: 0\r\n\r\n")
            return "close"
    time.sleep(plan.delay)
    for i, (piece, pause) in enumerate(zip(plan.pieces, plan.pauses)):
        if i == len(plan.pieces) - 1 and plan.good is None:
            # The client can go on as soon as it has this piece.
            with lock:
                busy[plan.client] -= 1
        if piece:
            client.sendall(piece)
        time.sleep(pause)
    return plan.end


delays = {}


def listen(context, small=False):
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if small:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    server.bind(("0.0.0.0", 0))
    server.listen(512)

    def accept():
        while True:
            client = server.accept()[0]
            threading.Thread(target=serve, args=(client, context), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    return server.getsockname()[1]


def certificate(folder):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "9", "-subj", "/CN=fuzz",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", folder / "key.pem", "-out", folder / "cert.pem"],
                   check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return context


def batches(number, seed, end, ports, program, roots, failures):
    rng = random.Random(f"{seed}/{number}")
    client = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    while time.time() < end and not failures:
        some = []
        for _ in range(rng.choice([1, 2, 3, 8, 20, 32, 33, 70])):
            secure = rng.random() < .35
            plan = Plan(rng, secure, 0, number)
            port = ports[secure, "slow" if plan.kind == "greeting" else "small" if plan.slow else "usual"]
            plan.url = plan.url.replace(":0/", f":{port}/")
            plans[plan.number] = plan
            some.append(plan)
        client.stdin.write(json.dumps([plan.ask(roots) for plan in some]) + "\n")
        client.stdin.flush()
        line = client.stdout.readline()
        if not line:
            failures.append(f"the program ended with {client.wait()}")
            return
        got = json.loads(line)
        for plan, result in zip(some, got["results"], strict=True):
            if problem := plan.problem(result):
                failures.append(f"seed {seed}/{number}: {plan.kind} {plan.method} {plan.url} got {result}, {problem}")
            kinds[plan.kind + (" over TLS" if plan.secure else "")] += 1
            plans.pop(plan.number)
        kinds["batches"] += 1
        # Up to 32 requests run side by side, so the longest one decides.
        if len(some) <= 32 and got["millis"] / 1000 > max(p.time for p in some) + 1.5:
            failures.append(f"seed {seed}/{number}: {len(some)} requests took {got['millis']} ms instead of {max(p.time for p in some):.3f} s")
    client.stdin.close()
    if client.wait(10):
        failures.append(f"the program ended with {client.returncode}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--clients", type=int, default=4)
    args = parser.parse_args()
    failures = []
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        program = folder / "client"
        subprocess.run([HERE.parent / "duoryn", "build", HERE / "client_fuzz.duo", "-o", program], check=True, stdout=subprocess.DEVNULL)
        context = certificate(folder)
        ports = {(secure, kind): listen(context if secure else None, kind == "small") for secure in (False, True) for kind in ("usual", "small", "slow")}
        delays[ports[True, "slow"]] = .4
        end = time.time() + args.seconds
        threads = [threading.Thread(target=batches, args=(i, args.seed, end, ports, program, str(folder / "cert.pem"), failures)) for i in range(args.clients)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    for failure in failures[:12]:
        print(failure)
    if max(most_busy.values()) > 32:
        failures.append("too many")
        print(f"{max(most_busy.values())} requests of one program at the same time")
    print(", ".join(f"{name} {count}" for name, count in sorted(kinds.items())))
    print(f"{sum(kinds.values()) - kinds['batches']} requests, at most {max(most_busy.values())} of one program at once, {len(failures)} failures")
    sys.exit(bool(failures))


main()
