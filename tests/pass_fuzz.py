"""Requests that go on to another server, in every order of sending, reading, refusing and leaving.

    python3 -B tests/pass_fuzz.py --seconds 60 [--seed N] [--tls] [--kill]

The server behind sends an upload back while it still reads, refuses one without reading it,
answers in parts or with 100 and 103 first, and closes when it likes. Visitors send up to 40 MB,
read slowly, have small buffers and leave in the middle. Every answer has the number of its
request, so nobody may ever get a part of another one. With --kill workers die meanwhile, and
then an answer may be missing, but never wrong."""
import argparse
import collections
import contextlib
import hashlib
import os
from pathlib import Path
import random
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
CODE = '''use http
use https
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    if req.path == "/state" { return jsonResponse(200, toJson(serverState())) }
    return match passOn(req, PassTo { server: "unix:back.sock", timeoutMillis: 20000 }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
}
fn main() uses net, args, console, connect, files, clock, random {
    bodyLimit(50000000)
    bufferLimit(4000000000)
    if argCount() > 1 { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 4, 60)
}'''
BLOCK = random.Random(1).randbytes(1 << 20)


def body(number, size):
    """The bytes of a request, different for each number."""
    start = number * 7919 % (1 << 19)
    data = f"{number:020d}".encode() + BLOCK[start:]
    return (data * (size // len(data) + 1))[:size]


def small(client, rng):
    if rng.random() < .5:
        client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, rng.choice([2048, 8192, 65536]))
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rng.choice([2048, 8192, 65536]))


class Back:
    """The server behind. The target names what it does, the number and the size of the answer."""
    def __init__(self, folder, seed):
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(folder / "back.sock"))
        self.listener.listen(1000)
        self.wrong = []
        self.seed = seed
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            client = self.listener.accept()[0]
            self.seed += 1
            threading.Thread(target=self.serve, args=(client, random.Random(self.seed)), daemon=True).start()

    def serve(self, client, rng):
        client.settimeout(60)
        small(client, rng)
        with client, client.makefile("rb") as stream, contextlib.suppress(OSError, ValueError):
            while line := stream.readline():
                if not line.startswith((b"GET ", b"POST ", b"HEAD ")):
                    self.wrong.append(f"the server behind got {line[:100]} in place of a request")
                    return
                method, target, _ = line.decode().split(" ")
                _, kind, number, size = target.split("/")
                number, size = int(number), int(size)
                head = {}
                while (line := stream.readline()) not in (b"\r\n", b""): head[line.split(b":")[0].lower()] = line.split(b":", 1)[1].strip()
                length = int(head.get(b"content-length", 0))
                if head.get(b"x-number") != str(number).encode(): self.wrong.append(f"request {number} has the header of {head.get(b'x-number')}")
                name = b"X-Answer: %d\r\n" % number
                if kind == "refuse":
                    # It reads nothing of the body, so the connection has to end.
                    client.sendall(b"HTTP/1.1 413 Payload Too Large\r\n" + name + b"Connection: close\r\nContent-Length: 4\r\n\r\nmuch")
                    time.sleep(rng.choice([0, 0, .02, .2]))
                    return
                if kind == "echo":
                    if rng.random() < .3: client.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
                    client.sendall(b"HTTP/1.1 200 OK\r\n" + name + b"Content-Length: %d\r\n\r\n" % length)
                    while length > 0:
                        data = stream.read1(min(length, rng.choice([1000, 65536, 1 << 20])))
                        if not data: return
                        length -= len(data)
                        client.sendall(data)
                    continue
                got = stream.read(length)
                if len(got) < length: return
                if got != body(number, length): self.wrong.append(f"the body of request {number} arrived changed")
                answer = body(number, size)
                if kind == "early": client.sendall(b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n")
                if kind == "parts":
                    client.sendall(b"HTTP/1.1 200 OK\r\n" + name + b"Transfer-Encoding: chunked\r\n\r\n")
                    if method == "HEAD": continue
                    at = 0
                    while at < size:
                        n = min(size - at, rng.choice([1, 100, 5000, 70000, 1 << 20]) if size < 200000 else 1 << 20)
                        client.sendall(b"%x\r\n" % n + answer[at:at + n] + b"\r\n")
                        at += n
                    client.sendall(b"0\r\n\r\n")
                    continue
                client.sendall(b"HTTP/1.1 200 OK\r\n" + name + b"Content-Length: %d\r\n\r\n" % size + (b"" if method == "HEAD" else answer))
                # Ends an idle connection now and then, just when it may be used again.
                if rng.random() < .05: return


class Visitors:
    def __init__(self, options, folder, port, back):
        self.options, self.folder, self.port, self.back = options, folder, port, back
        self.count, self.problems, self.number = collections.Counter(), [], 0
        self.lock = threading.Lock()
        self.end = time.monotonic() + options.seconds
        self.context = ssl.create_default_context(cafile=folder / "good.pem") if options.tls else None

    def one(self, rng):
        with self.lock:
            self.number += 1
            number = self.number
        kind = rng.choice(["echo", "refuse", "early", "parts", "plain", "plain"])
        most = rng.choice([0, 1000, 20000, 300000, 300000, 3000000, 40000000 if rng.random() < .2 else 100000])
        sent = rng.randrange(most + 1) if kind in ("echo", "refuse") or rng.random() < .3 else 0
        size = rng.randrange(rng.choice([1, 1000, 100000, 3000000, 6000000]) + 1)
        method = "POST" if sent else rng.choice(["GET", "GET", "HEAD"])
        if kind in ("echo", "refuse"): method = "POST"
        data = body(number, sent)
        waits, leaves = rng.random() < .3, rng.random() < .1
        what = f"request {number}, {method} {kind}, {sent} bytes out, {size} back"
        with socket.socket() as client:
            small(client, rng)
            client.settimeout(50)
            client.connect(("127.0.0.1", self.port))
            if self.context: client = self.context.wrap_socket(client, server_hostname="localhost")
            with client:
                expect = "Expect: 100-continue\r\n" * (waits and sent > 0)
                client.sendall(f"{method} /{kind}/{number}/{size} HTTP/1.1\r\nHost: a\r\nX-Number: {number}\r\nContent-Length: {sent}\r\n{expect}Connection: close\r\n\r\n".encode())
                first = b""
                if expect:
                    while not first.endswith(b"\r\n\r\n") and (more := client.recv(1)): first += more
                    if first.startswith(b"HTTP/1.1 100 "): first = b""
                stop = rng.randrange(sent + 1) if leaves else sent
                def send():
                    with contextlib.suppress(OSError):
                        for at in range(0, stop, 1 << 18):
                            client.sendall(data[at:min(at + (1 << 18), stop)])
                            if rng.random() < .1: time.sleep(rng.random() / 50)
                sender = threading.Thread(target=send, daemon=True)
                # Two threads must not use one TLS connection at once.
                if self.context: send()
                else: sender.start()
                if leaves:
                    time.sleep(rng.random() / 10)
                    self.count["left"] += 1
                    return
                got, ended = bytearray(first), "closed"
                began = time.monotonic()
                try:
                    while more := client.recv(rng.choice([1000, 65536, 1 << 20])):
                        got += more
                        if rng.random() < .02: time.sleep(rng.random() / 50)
                except OSError as reason: ended = str(reason)
                if not self.context: sender.join(20)
        self.check(f"{what}, {ended} after {time.monotonic() - began:.1f} s", kind, method, number, data, size, bytes(got))

    def check(self, what, kind, method, number, data, size, got):
        head, _, rest = got.partition(b"\r\n\r\n")
        while head.startswith(b"HTTP/1.1 1"): head, _, rest = rest.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        status = int(lines[0][9:12] or 0)
        names = dict(line.lower().split(b": ", 1) for line in lines[1:] if b": " in line)
        whole = rest
        if names.get(b"transfer-encoding") == b"chunked" and method != "HEAD":
            whole, at = b"", 0
            while True:
                stop = rest.find(b"\r\n", at)
                if stop < 0: whole = None; break
                n = int(rest[at:stop], 16)
                if n == 0: break
                whole += rest[stop + 2:stop + 2 + n]
                at = stop + 4 + n
        want = b"" if method == "HEAD" else data if kind == "echo" else b"much" if kind == "refuse" else body(number, size)
        good = status == (413 if kind == "refuse" else 200) and whole == want and names.get(b"x-answer") == str(number).encode()
        if good and method == "HEAD" and kind != "parts" and int(names.get(b"content-length", -1)) != size: good = False
        if good:
            self.count[kind] += 1
            return
        # Whoever has the wrong number got the answer of somebody else, which never may be.
        stranger = names.get(b"x-answer") not in (None, str(number).encode())
        part = whole is not None and names.get(b"content-length") == str(len(rest)).encode() and status == 200 and whole != want
        if self.options.kill and not stranger and not part:
            self.count["lost"] += 1
            return
        # The server behind may end an idle connection just when a POST uses it, which nobody may repeat.
        if status == 502 and method == "POST" and b"closed" in rest:
            self.count["closed"] += 1
            return
        differs = "no last chunk" if whole is None else f"{len(whole)} bytes of the content, the first other one at {next((i for i in range(min(len(whole), len(want))) if whole[i] != want[i]), 'the end')}"
        self.problems.append(f"{what}: status {status}, {names}, {differs}, {len(rest)} bytes {rest[:40]!r} to {rest[-60:]!r}")

    def run(self, seed):
        rng = random.Random(seed)
        while time.monotonic() < self.end and not self.problems and not self.back.wrong:
            try: self.one(rng)
            except OSError as reason:
                if not self.options.kill: self.problems.append(f"seed {seed}: {type(reason).__name__} {reason}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--visitors", type=int, default=24)
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--kill", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        (folder / "a.duo").write_text(CODE)
        subprocess.run([ROOT / "duoryn", "build", "a.duo", "-o", "a"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
        if options.tls:
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=DNS:localhost", "-keyout", "good.key", "-out", "good.pem"], cwd=folder, check=True, stderr=subprocess.DEVNULL)
        back = Back(folder, options.seed * 1000)
        with open(folder / "log", "wb") as log:
            server = subprocess.Popen([folder / "a", "0", *["tls"] * options.tls], cwd=folder, stdout=subprocess.PIPE, stderr=log)
        port = int(server.stdout.readline())
        visitors = Visitors(options, folder, port, back)
        threads = [threading.Thread(target=visitors.run, args=(options.seed * 1000 + i,)) for i in range(options.visitors)]
        for thread in threads: thread.start()
        rng = random.Random(options.seed)
        while any(thread.is_alive() for thread in threads):
            time.sleep(.2)
            if options.kill and time.monotonic() < visitors.end:
                with contextlib.suppress(OSError, IndexError):
                    os.kill(int(rng.choice(Path(f"/proc/{server.pid}/task/{server.pid}/children").read_text().split())), signal.SIGKILL)
                    visitors.count["killed"] += 1
        problems = visitors.problems + back.wrong
        server.terminate()
        try: code = server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()
            code = "never"
        if code != 0: problems.append(f"the server ended with {code}")
        said = [line for line in (folder / "log").read_text(errors="replace").splitlines() if "ended from outside" not in line]
    print(dict(visitors.count))
    for line in problems[:5] + (said[:5] if problems or not options.kill else []): print(line[:600])
    print(f"seed {options.seed}: {len(problems)} problems")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
