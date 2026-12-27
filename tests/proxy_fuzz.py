"""Random heads through passOn, in both directions, against a model of its rules.

A visitor sends headers in all spellings, also those that belong to one
connection or that only a proxy may write. The server behind answers with heads
that are whole, in pieces down to single bytes, broken, with two lengths, or as
large as the limit. What arrives must be exactly what the rules say, and each
answer must belong to its own request.

    python3 -B tests/proxy_fuzz.py --seconds 60 --seed 1
"""
import argparse
import collections
import contextlib
import itertools
from pathlib import Path
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
MOST = 32768
SERVER = '''use http
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    let to = PassTo { server: "unix:back.sock", headers: ["X-Secret_One: gate"], forwarded: !req.path.startsWith("/plain") }
    return match passOn(req, to) { Ok(answer) { answer } Err(why) { Response { status: 502, contentType: "text/error", body: why } } }
}
fn main() uses net, console, connect, files, clock, random {
    print(listen(0)?)
    serveHttp(handle, 4)
}'''
HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "content-length", "expect"}
TOLD = {"x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-forwarded-port", "x-real-ip", "forwarded"}
OWN = {"date", "content-type", "content-length", "connection", "transfer-encoding"}
TOKEN = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
numbers = itertools.count(1)
plans, seen, kinds = {}, {}, collections.Counter()


def spelled(rng, name):
    """The same name for a server, or one that some servers take for it."""
    name = "".join(c.upper() if rng.random() < .3 else c for c in name)
    return name.replace("-", "_") if rng.random() < .15 else name


def value(rng):
    return rng.choice([b"", b"1", b"a b\tc", b"caf\xe9", b"\xff\x80", b"a:b: c", b"v" * rng.randrange(200), bytes(rng.choices(range(33, 127), k=20))])


def blank(rng):
    return rng.choice([b" ", b"", b"\t", b"  \t"])


def request(rng, number):
    """What the visitor sends, and what may reach the server behind."""
    way = rng.choice(["/plain", "/told"])
    method, body = rng.choice([("GET", b""), ("GET", b""), ("DELETE", b""), ("POST", b""), ("POST", b"x" * rng.randrange(1, 5000)), ("HEAD", b"")])
    target = f"{way}/{number}?q=%20{rng.randrange(9)}"
    fields = [("host", b"shop.example")]
    for _ in range(rng.choice([0, 2, 8, 60])):
        name = rng.choice(["cookie", "accept", "x-one", "x-two", "x-secret-one", *TOLD, "te", "trailer", "upgrade", "keep-alive", "proxy-connection", "proxy-authorization"])
        fields.append((spelled(rng, name), value(rng)))
    if rng.random() < .4: fields.append((rng.choice(["Connection", "connection"]), rng.choice([b"x-one", b"keep-alive, X-Two", b"x_two", b"Host , cookie", b"x-forwarded-for", b"keep-alive"])))
    if body or method == "POST": fields.append(("Content-Length", b"%d" % len(body)))
    rng.shuffle(fields)
    head = f"{method} {target} HTTP/1.1\r\n".encode() + b"".join(n.encode() + b":" + blank(rng) + v + blank(rng) + b"\r\n" for n, v in fields) + b"\r\n"
    named = {w.strip().lower().replace("_", "-") for n, v in fields if n.lower() == "connection" for w in v.decode().split(",")} - {"host"}
    arrives = [f"{method} {target} HTTP/1.1".encode()]
    for name, text in fields:
        like = name.lower().replace("_", "-")
        if like not in HOP | {"x-secret-one"} | named and not (way == "/told" and like in TOLD): arrives.append(name.lower().encode() + b": " + text.strip(b" \t"))
    arrives.append(b"X-Secret_One: gate")
    if way == "/told": arrives += [b"x-forwarded-for: 127.0.0.1", b"x-forwarded-host: shop.example", b"x-forwarded-proto: http"]
    if body or method == "POST": arrives.append(b"content-length: %d" % len(body))
    return method, head + body, arrives, body


def answer(rng, method):
    """What the server behind says, whether it is right, and what the visitor may get of it."""
    status = rng.choice([200, 200, 200, 201, 304, 404, 500, 204])
    body = b"" if method == "HEAD" or status in (204, 304) else rng.randbytes(rng.choice([0, 1, 700]))
    lines, good, kind = [], True, rng.choice(["usual", "usual", "usual", "many", "limit", "over", "broken", "lengths"])
    def add(name, text):
        lines.append(name.encode() + b":" + blank(rng) + text + blank(rng))
    for _ in range(rng.choice([300, 3000]) if kind == "many" else rng.choice([0, 3, 12])):
        add(spelled(rng, rng.choice(["set-cookie", "x-one", "etag", "vary", "server", "keep-alive", "upgrade", "trailer", "date", "proxy-connection"])), b"1" if kind == "many" else value(rng))
    # What the server names in Connection is for this connection alone. The word keep-alive there names no header.
    named = rng.choice([(), (), (), ("x-one",), ("x-one", "vary"), ("server", "keep-alive"), ("etag", "close")])
    if named: add(rng.choice(["Connection", "connection"]), ", ".join(rng.choice([w, w.upper(), w.replace("-", "_") if w == "x-one" else w]) for w in named).encode())
    def passed():
        fields = [line.partition(b":") for line in lines]
        return [n + b": " + v.strip(b" \t") for n, _, v in fields if (name := n.lower().decode("latin-1")) not in OWN | {"keep-alive", "proxy-connection", "trailer", "upgrade"} and (name == "keep_alive" or name.replace("_", "-") not in named)]
    if kind in ("limit", "over"):
        # Fill up with cookies of a usual size, to the last byte or to one more.
        while (room := MOST - sum(len(l) + 2 for l in passed())) > 4200: add("Set-Cookie", b"c" * rng.randrange(1000, 4000))
        lines.append(b"x: " + b"y" * (room - 5 + (kind == "over")))
    if kind == "broken":
        wrong = rng.choice([b"no colon", b": no name", b"a b: 1", b"a\xff: 1", b"a: b\x00c", b"a: b\x7fc", b"a: \x1b[2J", b"a: b\nc: d", b"a: b\rc", b"a : 1", b" folded: 1", b"Content-Type: \xe9", b"Content-Length: +5", b"Content-Length:", b"Transfer-Encoding: gzip"])
        lines.insert(rng.randrange(len(lines) + 1), wrong)
        good = False
    whole = passed() if good else []
    end = ""
    if status in (204, 304) or method == "HEAD": framing = rng.choice(["none", "counted"])
    else: framing = rng.choice(["counted", "counted", "chunked", "closing"])
    if kind == "lengths":
        framing = "counted"
        lines.insert(rng.randrange(len(lines) + 1), b"content-length: %d" % (len(body) + rng.choice([0, 1])))
        good = lines[[l.startswith(b"content-length") for l in lines].index(True)].endswith(b" %d" % len(body))
        if not good: whole = []
    sent = body
    if framing == "counted": lines.insert(rng.randrange(len(lines) + 1), b"Content-Length: %d" % len(body))
    if framing == "chunked":
        lines.insert(rng.randrange(len(lines) + 1), b"Transfer-Encoding: Chunked")
        sent = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in (body[:300], body[300:]) if p) + b"0\r\n\r\n"
    if framing == "closing": end = "close"
    if kind == "over": good = False
    type_ = rng.choice([None, b"text/plain", b"a/b; c=d"])
    if type_ and kind != "broken": lines.insert(rng.randrange(len(lines) + 1), b"Content-Type: " + type_)
    head = b"HTTP/1.1 %d Fine\r\n" % status + b"\r\n".join(lines + [b"", b""])
    if kind == "many" and sum(len(l) + 2 for l in whole) > MOST: good = False
    kinds[kind] += 1
    raw = head + sent
    size = rng.choice([len(raw), len(raw), 1 if len(raw) < 3000 else 997, rng.randrange(1, len(raw) + 1)])
    return [raw[i:i + size] for i in range(0, len(raw), size)], end, (status, whole, body, type_) if good else None


def behind(client):
    """The server behind: it notes what has arrived and answers as planned."""
    with client, client.makefile("rb") as source, contextlib.suppress(OSError, KeyError):
        while first := source.readline():
            lines = [first.rstrip(b"\r\n")] + [l[:-2] for l in iter(source.readline, b"\r\n")]
            size = sum(int(l[16:]) for l in lines if l.startswith(b"content-length: "))
            number = int(re.search(rb"/(\d+)\?", first)[1])
            seen[number] = lines, source.read(size)
            pieces, end = plans[number]
            for piece in pieces: client.sendall(piece)
            if end: return


def ask(client, source, method, data, pieces):
    for i in range(0, len(data), pieces): client.sendall(data[i:i + pieces])
    status = int(source.readline()[9:12])
    lines = [l[:-2] for l in iter(source.readline, b"\r\n")]
    fields = {n.lower(): v for n, _, v in (l.partition(b": ") for l in lines) if n.lower().decode("latin-1") in OWN}
    body = b""
    if method != "HEAD" and status not in (204, 304):
        if b"transfer-encoding" in fields:
            while n := int(source.readline(), 16): body += source.read(n + 2)[:-2]
            source.readline()
        else: body = source.read(int(fields[b"content-length"]))
    return status, [l for l in lines if l.split(b":")[0].lower().decode("latin-1") not in OWN], body, fields.get(b"content-type") or None


def visitor(seed, end, port, failures):
    rng, client, source, count = random.Random(seed), None, None, 0
    while time.time() < end and len(failures) < 12:
        count += 1
        number = next(numbers)
        method, data, arrives, body = request(rng, number)
        pieces, after, right = answer(rng, method)
        plans[number] = pieces, after
        try:
            if client is None:
                client = socket.create_connection(("127.0.0.1", port), timeout=20)
                client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                source = client.makefile("rb")
            got = ask(client, source, method, data, rng.choice([len(data), len(data), rng.randrange(1, 50)]))
        except (OSError, ValueError, KeyError) as problem:
            failures.append(f"seed {seed}/{count}: {method} {problem!r}, planned {right and right[0]}, {b''.join(pieces)[:300]}")
            client = None
            continue
        told = seen.pop(number, None)
        plans.pop(number)
        if told != (arrives, body): failures.append(f"seed {seed}/{count}: the server got {told and told[0]} instead of {arrives}")
        if right is None:
            if got[0] != 502 or got[1] or got[3] != b"text/error": failures.append(f"seed {seed}/{count}: a wrong answer went through: {got[0]} {str(got[1:])[:300]}, {b''.join(pieces)[:300]}")
            try: got[2].decode()
            except UnicodeDecodeError: failures.append(f"seed {seed}/{count}: the error is no text: {got[2]}")
        elif got != right: failures.append(f"seed {seed}/{count}: {method} got {str(got)[:400]} instead of {str(right)[:400]}")
    if client: client.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--clients", type=int, default=4)
    args = parser.parse_args()
    failures = []
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        back = socket.socket(socket.AF_UNIX)
        back.bind(str(folder / "back.sock"))
        back.listen(64)
        def accept():
            with contextlib.suppress(OSError):
                while True: threading.Thread(target=behind, args=(back.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        (folder / "app.duo").write_text(SERVER)
        subprocess.run([HERE.parent / "duoryn", "build", folder / "app.duo", "-o", folder / "server"], check=True, stdout=subprocess.DEVNULL)
        server = subprocess.Popen([folder / "server"], cwd=folder, stdout=subprocess.PIPE, text=True)
        port, end = int(server.stdout.readline()), time.time() + args.seconds
        threads = [threading.Thread(target=visitor, args=(1000 * args.seed + i, end, port, failures)) for i in range(args.clients)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        server.terminate()
        if server.wait(10): failures.append(f"the server ended with {server.returncode}")
    for failure in failures[:12]: print(failure)
    print(", ".join(f"{name} {count}" for name, count in sorted(kinds.items())))
    print(f"{sum(kinds.values())} requests, {len(failures)} failures")
    sys.exit(bool(failures))


main()
