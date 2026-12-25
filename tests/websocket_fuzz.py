#!/usr/bin/env python3
"""The WebSocket client of std/websocket.duo against good and bad servers.

A program in Duoryn does what this script tells it over a pipe, and the script
plays the server. Four parts take turns: sessions with the server of the Python
package `websockets`, scripted servers that speak bytes of their own choice,
right and wrong, whole and cut, a server in Duoryn, and one that floods the
client. Plain connections and TLS take turns as well. Needs the package
`websockets` and the openssl command.
Run: python3 tests/websocket_fuzz.py --seed 1 --seconds 60
"""
import argparse, base64, collections, hashlib, json, os, queue, random, socket, ssl, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

DUO = Path(__file__).resolve().parents[1] / "duoryn"

CLIENT = r'''use websocket
use crypto

record Command {
    op: Text
    url: Text = ""
    headers: List<Text> = []
    protocols: List<Text> = []
    timeout: Int = 10000
    most: Int = 1048576
    roots: Text = ""
    data: Text = ""
    millis: Int = 0
    code: Int = 1000
}

record Answer {
    problem: Text = ""
    event: Text = ""
    data: Text = ""
    code: Int = 0
    heard: Int = 0
    nanos: Int = 0
}

const NONE: ClientSocket = ClientSocket { id: 0, place: "nowhere", protocol: "", event: SocketEvent.Quiet, heardAt: 0, timeoutMillis: 1000, maxBytes: 1, turn: 1, raw: bytes(0), at: 0, kind: 0, whole: bytes(0), pong: bytes(0), closing: false }

fn done(result: Result<Bool>) -> Answer {
    match result {
        Ok(_yes) { return Answer { event: "Done" } }
        Err(reason) { return Answer { problem: reason } }
    }
}

fn shown(s: ClientSocket) -> Answer {
    var a = Answer { event: s.event.name, heard: s.heardAt }
    match s.event {
        Quiet {}
        Message(text) { a.data = text }
        Binary(data) { a.data = base64(data) }
        Closed(code, reason) {
            a.code = code
            a.data = reason
        }
    }
    return a
}

fn main() uses args, console, input, connect, files, clock, random {
    var socket = NONE
    var older = NONE
    while true {
        let line = match readLine()? { Some(text) { text } None { return } }
        let c = fromJson<Command>(line)?
        var a = Answer {}
        let started = monotonicNanos()
        match c.op {
            "open" {
                match connectSocket(SocketRequest { url: c.url, headers: c.headers, protocols: c.protocols, timeoutMillis: c.timeout, maxBytes: c.most, roots: c.roots }) {
                    Ok(opened) {
                        socket = opened
                        a = Answer { event: "Open", data: opened.protocol }
                    }
                    Err(reason) { a.problem = reason }
                }
            }
            "next" {
                match nextMessage(socket, c.millis) {
                    Ok(next) {
                        socket = next
                        a = shown(next)
                    }
                    Err(reason) { a.problem = reason }
                }
            }
            "remember" { older = socket }
            "older" { a = match nextMessage(older, 0) { Ok(next) { shown(next) } Err(reason) { Answer { problem: reason } } } }
            "text" { a = done(sendMessage(socket, c.data)) }
            "binary" { a = done(sendBinary(socket, fromBase64(c.data)?)) }
            "ping" { a = done(pingServer(socket)) }
            "end" { a = done(endSocket(socket, c.code, c.data)) }
            else { a.problem = "unknown command" }
        }
        a.nanos = monotonicNanos() - started
        print(toJson(a))
    }
}
'''

SERVER = r'''use http
use web

fn handle(req: Request) -> Response uses net {
    if openSocket(req, "all") { return Response { body: "welcome" } }
    return Response { status: 404, body: "no socket" }
}

fn hear(m: Message) uses net {
    if !m.text { sendSocket(m.socket, m.data) } else if m.data == "bye" { closeSocket(m.socket, 4001) } else { sendSocket(m.socket, m.data.asText()) }
}

fn main() uses net, console {
    print(listen(0)?)
    serveHttp(handle, 2, 30, hear)
}
'''

options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=30)
options = options.parse_args()
rng = random.Random(options.seed)
counts = collections.Counter()
masks = collections.Counter()
story = []


class Wrong(Exception):
    pass


def check(good, *what):
    if not good:
        raise Wrong(" ".join(w if isinstance(w, str) else repr(w)[:300] for w in what))


class Client:
    """The program in Duoryn."""
    def __init__(self, program):
        self.process = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.answers = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            self.answers.put(json.loads(line))
        self.answers.put(None)

    def start(self, op, **more):
        story.append(f"{op} {repr(more)[:200]}")
        self.process.stdin.write(json.dumps({"op": op, **more}).encode() + b"\n")
        self.process.stdin.flush()

    def answer(self, seconds=20):
        try:
            got = self.answers.get(timeout=seconds)
        except queue.Empty:
            raise Wrong("the client gives no answer") from None
        check(got is not None, "the client ended with", self.process.poll())
        story.append(f"  -> {repr(got)[:200]}")
        return got

    def do(self, op, **more):
        self.start(op, **more)
        return self.answer()

    def event(self, seconds=15, millis=None):
        """The next event that is not Quiet. Short time limits run out on the way."""
        end = time.time() + seconds
        while True:
            wait = rng.choice([0, 1, 5, 30, 1000]) if millis is None else millis
            got = self.do("next", millis=wait)
            if got["event"] != "Quiet":
                return got
            check(wait * 1000000 <= got["nanos"] < wait * 1000000 + 900000000, "a time limit of", wait, "ms took", got["nanos"], "ns")
            counts["times over"] += 1
            check(time.time() < end, "no event came")

    def memory(self):
        text = Path(f"/proc/{self.process.pid}/status").read_text()
        return int(text.split("VmHWM:")[1].split()[0]) // 1024

    def end(self):
        self.process.stdin.close()
        check(self.process.wait(10) == 0, "the client ended with", self.process.returncode)


def failed(got, *reasons):
    check(got["problem"] and any(r in got["problem"] for r in reasons), "expected an error with", reasons, "found", got)
    check(got["problem"].endswith(f": 127.0.0.1:{PORT[0]}"), "expected the place at the end of", got["problem"])
    counts["errors"] += 1


PORT = [0]
SIZES = [0, 1, 2, 3, 4, 5, 124, 125, 126, 127, 128, 2015, 2016, 2017, 4096, 65535, 65536, 65537]


def some_size():
    return rng.choice([*SIZES, rng.randrange(300), rng.randrange(300), rng.randrange(100000)]) if rng.random() > .02 else 1 << 20


def some_text(size):
    letters = rng.choice(["abc \"\\\n\0", "aäß€𝄞", "€", "𝄞z"])
    text = "".join(rng.choices(letters, k=min(size, 200)))
    data = (text * (size // max(1, len(text.encode())) + 1)).encode()[:size]
    data = data.decode(errors="ignore")
    return data + "x" * (size - len(data.encode()))


def split(data, most=6):
    cuts = sorted(rng.randrange(len(data) + 1) for _ in range(rng.randrange(most)))
    return [data[a:b] for a, b in zip([0, *cuts], [*cuts, len(data)])]


def same(got, wanted):
    """Compare a message with what was sent."""
    if isinstance(wanted, str):
        check(got["event"] == "Message" and got["data"] == wanted, "expected the text", wanted, "found", got)
    else:
        check(got["event"] == "Binary" and base64.b64decode(got["data"]) == wanted, "expected the bytes", wanted, "found", got)
    counts["messages received"] += 1


def send(client, data):
    got = client.do("text", data=data) if isinstance(data, str) else client.do("binary", data=base64.b64encode(data).decode())
    check(got["event"] == "Done", "a message did not leave:", got)
    counts["messages sent"] += 1


def some_message():
    size = some_size()
    return some_text(size) if rng.random() < .5 else rng.randbytes(size)


def reason_text():
    return some_text(rng.choice([0, 3, 20, 123]))


# The first part: the server of the package websockets.

arrived = queue.Queue()


def package_handler(ws):
    left = threading.Event()
    arrived.put((ws, left))
    left.wait(60)


def package_session(client, port, secure):
    PORT[0] = port
    offered = rng.choice([[], ["chat"], ["other", "chat"]])
    got = client.do("open", url=f"{'wss' if secure else 'ws'}://127.0.0.1:{port}/a?b=ü".replace("ü", "%C3"), protocols=offered, headers=["X-Test: 7"], roots=ROOTS if secure else "")
    check(got["event"] == "Open" and got["data"] == ("chat" if offered else ""), "expected an open socket, found", got)
    ws, left = arrived.get(timeout=5)
    check(ws.request.headers["X-Test"] == "7" and ws.request.path == "/a?b=%C3", "wrong request", ws.request)
    try:
        for _ in range(rng.randrange(1, 12)):
            step = rng.choice(["echo", "echo", "in", "in", "out", "ping", "pinged"])
            if step == "echo":
                message = some_message()
                send(client, message)
                check(ws.recv(timeout=10) == message, "another message arrived than", message)
                ws.send(message)
                same(client.event(), message)
            if step == "out":
                messages = [some_message() for _ in range(rng.randrange(5))]
                threading.Thread(target=lambda: [send(client, m) for m in messages], daemon=True).start()
                for m in messages:
                    check(ws.recv(timeout=10) == m, "another message arrived than", m)
                time.sleep(.001)
                while client.answers.qsize() or story[-1][:2] != "  ":
                    time.sleep(.001)
            if step == "in":
                messages = [some_message() for _ in range(rng.randrange(5))]

                def push():
                    for m in messages:
                        parts = split(m)
                        ws.send(m if rng.random() < .4 else iter(parts))
                pusher = threading.Thread(target=push, daemon=True)
                pusher.start()
                for m in messages:
                    same(client.event(), m)
                pusher.join()
            if step == "ping":
                pong = ws.ping(rng.randbytes(rng.choice([4, 125])))
                quiet = client.do("next", millis=20)
                check(quiet["event"] == "Quiet", "expected nothing, found", quiet)
                check(pong.wait(5), "a ping had no answer")
                counts["pings"] += 1
            if step == "pinged":
                before = client.do("next", millis=0)
                check(client.do("ping")["event"] == "Done", "a ping did not leave")
                after = client.do("next", millis=100)
                check(before["event"] == after["event"] == "Quiet", "expected nothing, found", before, after)
                check(after["heard"] > before["heard"], "the answer to a ping was not heard")
                counts["pings"] += 1
        code, reason = rng.choice([1000, 1001, 1008, 1011, 3000, 4999]), reason_text()
        if rng.random() < .5:
            closer = threading.Thread(target=ws.close, args=(code, reason), daemon=True)
            closer.start()
            got = client.event()
            check((got["event"], got["code"], got["data"]) == ("Closed", code, reason), "expected a close with", code, reason, "found", got)
            closer.join(5)
            check(ws.protocol.close_rcvd is not None and ws.protocol.close_rcvd.code == code, "the server got no answer to its close")
        else:
            threading.Thread(target=drain, args=(ws,), daemon=True).start()
            got = client.do("end", code=code, data=reason)
            check(got["event"] == "Done", "expected an answer to the close, found", got)
            check((ws.protocol.close_rcvd.code, ws.protocol.close_rcvd.reason) == (code, reason), "the server saw another close:", ws.protocol.close_rcvd)
        gone = client.do("next", millis=0)
        failed(gone, "the socket is closed")
    finally:
        left.set()
    counts["sessions with websockets" + (" over TLS" if secure else "")] += 1


def drain(ws):
    try:
        while True:
            ws.recv(timeout=5)
    except (ConnectionClosed, TimeoutError):
        pass


# The second part: a server that writes every byte itself.

def frame(kind, data=b"", last=True, first=None, size=None, masked=False):
    n = len(data)
    head = bytes([(128 if last else 0) + kind if first is None else first])
    if size is None:
        size = 0 if n < 126 else 2 if n < 65536 else 8
    mask = 128 if masked else 0
    head += bytes([mask + n]) if size == 0 else bytes([mask + 126]) + struct.pack(">H", n) if size == 2 else bytes([mask + 127]) + struct.pack(">Q", n)
    return head + (b"\0\0\0\0" if masked else b"") + data


class Peer:
    """One accepted connection."""
    def __init__(self, secure):
        self.link, _ = LISTENER.accept()
        self.link.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.link.settimeout(10)
        if secure:
            self.link = SECURE.wrap_socket(self.link, server_side=True)
        self.rest, self.found = b"", []

    def request(self):
        while b"\r\n\r\n" not in self.rest:
            part = self.link.recv(65536)
            check(part, "the client closed before its request was complete")
            self.rest += part
        head, self.rest = self.rest.split(b"\r\n\r\n", 1)
        lines = head.decode().split("\r\n")
        fields = {}
        for line in lines[1:]:
            name, value = line.split(": ", 1)
            check(name.lower() not in fields, "twice the header", name)
            fields[name.lower()] = value
        check(fields["connection"] == "Upgrade" and fields["upgrade"] == "websocket" and fields["sec-websocket-version"] == "13", "wrong headers", fields)
        check(len(base64.b64decode(fields["sec-websocket-key"], validate=True)) == 16, "wrong key", fields)
        check(self.rest == b"", "the client sent something before the answer")
        return lines[0], fields

    def take(self, data):
        """Read the frames that are complete. The client sends only small ones here."""
        data, at = self.rest + data, 0
        while at + 6 <= len(data) and at + 6 + data[at + 1] - 128 <= len(data):
            first, n, mask = data[at], data[at + 1] - 128, data[at + 2:at + 6]
            check(first in (0x88, 0x89, 0x8a) and 0 <= n < 126, "wrong frame from the client:", data[at:at + 20])
            masks[mask] += 1
            self.found.append((first - 128, bytes(b ^ mask[i % 4] for i, b in enumerate(data[at + 6:at + 6 + n]))))
            at += 6 + n
        self.rest = data[at:]

    def frames(self):
        """All frames of the client up to the end of the connection."""
        broken = False
        try:
            while part := self.link.recv(65536):
                self.take(part)
        except (ConnectionError, ssl.SSLError):
            broken = True
        except TimeoutError:
            raise Wrong("the client left the connection open") from None
        check(self.rest == b"", "the client left within a frame:", self.rest)
        return self.found, broken

    def close(self, hard=False):
        if hard:
            self.link.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.link.close()


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()


def good_answer(fields, more=()):
    lines = ["HTTP/1.1 101 " + rng.choice(["Switching Protocols", "", "Ja"]), *rng.sample([
        rng.choice(["Upgrade: websocket", "upgrade:WebSocket "]), rng.choice(["Connection: Upgrade", "CONNECTION: keep-alive, upgrade"]),
        "Sec-WebSocket-Accept: " + accept_key(fields["sec-websocket-key"]), "X-Other: ü", *more], 4 + len(more))]
    return "\r\n".join(lines).encode() + b"\r\n\r\n"


def opened(client, secure, answer=None, early=b"", **more):
    """Let the client connect and give the connection and its result."""
    PORT[0] = LISTENER.getsockname()[1]
    client.start("open", url=f"{'wss' if secure else 'ws'}://127.0.0.1:{PORT[0]}", roots=ROOTS if secure else "", **more)
    peer = Peer(secure)
    line, fields = peer.request()
    check(line == "GET / HTTP/1.1", "wrong request", line)
    data = (answer(fields) if answer else good_answer(fields)) + early
    return peer, data


def deliver(peer, data, how):
    """Send bytes whole, in pieces or one by one, with pauses or without."""
    story.append(f"  server sends {how}: {data[:120]!r} {len(data)}")

    def run():
        try:
            if how == "whole":
                peer.link.sendall(data)
            elif how == "single" and len(data) < 3000:
                for b in data:
                    peer.link.sendall(bytes([b]))
            else:
                for part in split(data, 12):
                    peer.link.sendall(part)
                    if how == "slow":
                        time.sleep(rng.choice([0, .002, .01, .02]))
        except OSError:
            pass
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def some_frames(most):
    """Valid frames of several messages, the messages and the pings."""
    data, messages, pings = b"", [], []

    def control():
        out = b""
        while rng.random() < .3:
            body = rng.randbytes(rng.choice([0, 1, 125]))
            if rng.random() < .7:
                pings.append(body)
                out += frame(9, body)
            else:
                out += frame(10, body)
        return out
    for _ in range(rng.randrange(5)):
        size = min(most, some_size()) if rng.random() < .3 else rng.randrange(min(most, 40) + 1)
        message = some_text(size) if rng.random() < .5 else rng.randbytes(size)
        parts = split(message.encode() if isinstance(message, str) else message) if rng.random() < .6 else [message.encode() if isinstance(message, str) else message]
        for i, part in enumerate(parts):
            kind = 0 if i else 1 if isinstance(message, str) else 2
            data += control() + frame(kind, part, i == len(parts) - 1)
        messages.append(message)
    return data + control(), messages, pings


BAD_TEXT = [b"\xff", b"a\xc3", b"\xe2\x82", b"\xc0\x80", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"ok \x80"]


def bad_frames(most):
    """All kinds of bytes that break a rule: the code that the server hears and the reason."""
    body = rng.randbytes(rng.randrange(20))
    open_text = frame(1, b"ab"[:most], False)
    return [
        ("mask", frame(rng.choice([1, 2, 9, 8]), masked=True), 1002, "without a mask"),
        ("mask", frame(rng.choice([1, 2, 9, 8]), body, masked=True), 1002, "without a mask"),
        ("bits", frame(1, body, first=rng.choice([0xc1, 0xa1, 0x91, 0xf1, 0xc9, 0x41])), 1002, "reserved bits"),
        ("kind", frame(rng.choice([3, 4, 5, 6, 7, 11, 12, 15]), body), 1002, "expected a frame of the kind"),
        ("cut ping", frame(rng.choice([8, 9, 10]), body, False), 1002, "in one frame"),
        ("long ping", frame(rng.choice([8, 9, 10]), bytes(rng.choice([126, 70000]))), 1002, "up to 125 bytes"),
        ("lost part", frame(0, body, rng.random() < .5), 1002, "the continuation of one"),
        ("two starts", open_text + frame(rng.choice([1, 2]), b"x"), 1002, "the start of another one"),
        ("long form", frame(2, body, size=rng.choice([2, 8])), 1002, "shortest form"),
        ("long form", frame(2, bytes(126), size=8), 1002, "shortest form"),
        ("huge", bytes([0x82, 127]) + struct.pack(">Q", rng.choice([1 << 63, (1 << 64) - 1])), 1002, "63 bits"),
        ("large", bytes([0x82, 127]) + struct.pack(">Q", rng.choice([(1 << 63) - 1, 1 << 40, max(65536, most + 1)])), 1009, f"larger than {most} bytes"),
        ("large", bytes([0x82, 127]) + struct.pack(">Q", max(65536, most + 1)) + bytes(5000), 1009, f"larger than {most} bytes"),
        ("large parts", frame(2, bytes(most), False) + frame(0, b"x", False), 1009, f"larger than {most} bytes"),
        ("text", frame(1, rng.choice(BAD_TEXT)), 1007, "UTF-8 in a text"),
        ("text parts", frame(1, "é".encode()[:1], False) + frame(9) + frame(0, b"z"), 1007, "UTF-8 in a text"),
        ("close size", frame(8, b"\3"), 1002, "found 1 byte"),
        ("close code", frame(8, struct.pack(">H", rng.choice([0, 999, 1004, 1005, 1006, 1015, 1016, 2999, 5000, 65535]))), 1002, "a code that may close"),
        ("close text", frame(8, struct.pack(">H", 1000) + rng.choice(BAD_TEXT)), 1007, "UTF-8 in the reason"),
    ]


def raw_session(client, secure, rule=None):
    """One session with a scripted server, which breaks the rule of this number."""
    most = rng.choice([5, 10, 100, 1000, 70000, 1 << 20, 1 << 20])
    data, messages, pings = some_frames(most)
    ending = rng.choice(["close", "empty close", "bad", "bad", "bad", "cut", "reset", "end", "end cut", "end silent"]) if rule is None else "bad"
    code, reason, wanted = rng.choice([1000, 1001, 1003, 1007, 1014, 3000, 4999]), reason_text(), None
    if ending == "close":
        rubbish = rng.choice([b"", b"rubbish"])
        data += frame(8, struct.pack(">H", code) + reason.encode()) + rubbish
    if ending == "empty close":
        data, code, reason = data + frame(8), 1005, ""
    if ending == "bad":
        rules = bad_frames(most)
        name, bad, code, wanted = rng.choice(rules) if rule is None else rules[rule]
        if name == "text parts":
            pings.append(b"")
        data += bad + rng.choice([b"", bytes(3), rng.randbytes(100000)])
    if ending in ("cut", "reset") and rng.random() < .7:
        # Some of a frame that never comes to its end.
        message = rng.randbytes(rng.randrange(1, min(most, 300) + 1))
        whole = frame(2, message)
        data += whole[:rng.randrange(1, len(whole))]
    early = data if rng.random() < .2 else b""
    ends = ending.startswith("end")
    peer, head = opened(client, secure, early=early, most=most, timeout=700 if ending == "end silent" else 10000)
    how = rng.choice(["whole", "whole", "pieces", "slow", "single"])
    try:
        sender = deliver(peer, head, how)
        got = client.answer()
        check(got["event"] == "Open", "expected an open socket, found", got)
        sender.join()
        if not early:
            sender = deliver(peer, data, how)
        if ending in ("cut", "reset"):
            sender.join()
            if ending == "cut" and not secure:
                peer.link.shutdown(socket.SHUT_WR)
        if not ends or rng.random() < .5:
            for m in messages if ending != "reset" else []:
                if rng.random() < .1:
                    client.do("remember")
                    same(client.event(), m)
                    failed(client.do("older"), "found an older copy")
                    counts["older copies"] += 1
                else:
                    same(client.event(), m)
        if ending in ("close", "empty close"):
            got = client.event()
            check((got["event"], got["code"], got["data"]) == ("Closed", code, reason), "expected a close with", code, reason, "found", got)
        if ending == "bad":
            client.start("next", millis=5000)
        if ending == "cut":
            if secure:
                peer.link.settimeout(5)
                goodbye = threading.Thread(target=unwrap, args=(peer.link,), daemon=True)
                goodbye.start()
            failed(client.event(), "connection closed without a close message", *["connection lost"] * secure)
            if secure:
                # It reads from the descriptor, which the next connection may get.
                goodbye.join()
            counts["cut sessions"] += 1
            return
        if ending == "reset":
            peer.close(True)
            got = client.event()
            for m in messages:
                if got["problem"]:
                    break
                same(got, m)
                got = client.event()
            failed(got, "connection lost", "connection closed without a close message")
            counts["cut sessions"] += 1
            return
        if ends:
            code, reason = rng.choice([1000, 1001, 3000, 4999]), reason_text()
            client.start("end", code=code, data=reason)
            sender.join()
            if ending == "end silent":
                got = client.answer()
                failed(got, "ms without an answer to the close")
                check(got["nanos"] < 1500000000, "it took too long:", got)
            else:
                # Read up to the close, then answer it or go away.
                deadline = time.time() + 10
                while struct.pack(">H", code) != last_close(peer):
                    check(time.time() < deadline, "no close came")
                if ending == "end":
                    peer.link.sendall(frame(2, b"late"[:most]) + frame(8, struct.pack(">H", code)))
                    got = client.answer()
                    check(got["event"] == "Done", "expected an answer to the close, found", got)
                else:
                    peer.close()
                    failed(client.answer(), "connection closed without a close message", "connection lost")
                    counts["client closes"] += 1
                    return
            counts["client closes"] += 1
        # What the client has sent. It closes the connection at the end.
        peer.link.settimeout(5)
        if ending == "bad":
            if secure:
                # One TLS connection of Python cannot send and receive at once.
                sender.join()
            sent, broken = until_close(peer), False
            peer.close()
            failed(client.answer(), wanted)
            counts["broken rules"] += 1
            counts["rule: " + name] += 1
        else:
            sent, broken = peer.frames()
        check(not broken or ending == "close" and rubbish, "the client broke the connection off after", sent)
        kinds = [k for k, _ in sent]
        check(kinds.count(8) == 1 and kinds[-1] == 8 and set(kinds) <= {8, 10}, "expected pongs and one close, found", sent)
        close = sent[-1][1]
        check(close == (b"" if ending == "empty close" else struct.pack(">H", code) + (reason.encode() if ends else b"")), "expected a close with", code, "found", close)
        pongs, left = [b for k, b in sent if k == 10], iter(pings)
        check(all(any(p == q for q in left) for p in pongs), "expected answers to", pings, "found", pongs)
        counts["pongs"] += len(pongs)
    finally:
        peer.close()
        counts["scripted sessions" + (" over TLS" if secure else "")] += 1
        counts["delivered " + how] += 1


def unwrap(link):
    try:
        link.unwrap()
    except (OSError, ValueError):
        pass


def last_close(peer):
    """Read more and give the body of a close, if one has come."""
    part = peer.link.recv(65536)
    check(part, "the client left without a close")
    peer.take(part)
    return peer.found[-1][1][:2] if peer.found and peer.found[-1][0] == 8 else b""


def until_close(peer):
    """Read up to a close, which a server answers by closing the connection."""
    while not peer.found or peer.found[-1][0] != 8:
        part = peer.link.recv(65536)
        check(part, "the client left without a close, it sent", peer.found)
        peer.take(part)
    return peer.found


HANDSHAKES = [
    (lambda f: b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n", 'expected the status 101 for a WebSocket, found "HTTP/1.1 200 OK"'),
    (lambda f: b"HTTP/1.1 403 Forbidden\r\n\r\n", "found \"HTTP/1.1 403 Forbidden\""),
    (lambda f: b"HTTP/1.1 1010 X\r\n\r\n", "expected the status 101"),
    (lambda f: b"HTTP/1.1  101 X\r\n\r\n", "expected the status 101"),
    (lambda f: b"HTTP/1.0 101 X\r\n\r\n", "expected an answer such as"),
    (lambda f: b"SSH-2.0-OpenSSH\r\n", "expected an answer such as"),
    (lambda f: b"\r\n\r\n", "expected an answer such as"),
    (lambda f: good_answer(f).replace(accept_key(f["sec-websocket-key"]).encode(), accept_key("x").encode()), "in the header Sec-WebSocket-Accept"),
    (lambda f: good_answer(f, ["Sec-WebSocket-Accept: " + accept_key("x")]), "in the header Sec-WebSocket-Accept"),
    (lambda f: b"HTTP/1.1 101 X\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n", "in the header Sec-WebSocket-Accept"),
    (lambda f: b"HTTP/1.1 101 X\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept_key(f["sec-websocket-key"]).encode() + b"\r\n\r\n", "in the header Upgrade"),
    (lambda f: b"HTTP/1.1 101 X\r\nUpgrade: h2c\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept_key(f["sec-websocket-key"]).encode() + b"\r\n\r\n", 'found "h2c"'),
    (lambda f: b"HTTP/1.1 101 X\r\nUpgrade: websocket\r\nConnection: close\r\nSec-WebSocket-Accept: " + accept_key(f["sec-websocket-key"]).encode() + b"\r\n\r\n", "in the header Connection"),
    (lambda f: good_answer(f, ["Sec-WebSocket-Extensions: permessage-deflate"]), 'expected no extensions, since none were offered, found "permessage-deflate"'),
    (lambda f: good_answer(f, ["Sec-WebSocket-Protocol: other"]), 'expected one of the offered protocols, found "other"'),
    (lambda f: good_answer(f, ["broken"]), "a line without a colon"),
    (lambda f: good_answer(f, ["bro ken: x"]), 'the name "bro ken"'),
    (lambda f: good_answer(f, ["X-Bad: \x01"]), "control character"),
    (lambda f: good_answer(f, ["X-Bad: Z"]).replace(b"Z", b"\xff"), "UTF-8 in its headers"),
    (lambda f: good_answer(f, ["X-Long: " + "v" * 70000]), "larger than 64 KiB"),
    (lambda f: b"HTTP/1.1 101 " + b"v" * 70000, "larger than 64 KiB"),
]
WRONG_CALLS = [
    ({"url": "http://x"}, "expected a URL that starts with ws:// or wss://, found \"http:\""), ({"url": "ws://"}, "names no host"), ({"url": "ws:///x"}, "names no host"),
    ({"url": "ws://a b"}, "position 6"), ({"url": "ws://a@b"}, "no user"), ({"url": "ws://h/#x"}, "behind a #"), ({"url": "ws://h:0"}, "port from 1"),
    ({"url": "ws://127.0.0.1:1"}, "connection refused: 127.0.0.1:1"), ({"url": "ws://h", "timeout": 0}, "timeoutMillis from 1"), ({"url": "ws://h", "most": 0}, "maxBytes from 1"),
    ({"url": "ws://h", "headers": ["x"]}, "without a colon"), ({"url": "ws://h", "headers": ["A: b\r\nC: d"]}, "line break"), ({"url": "ws://h", "headers": ["Upgrade: x"]}, "takes care of the header Upgrade"),
    ({"url": "ws://h", "headers": ["Sec-WebSocket-Protocol: x"]}, "in the field protocols"), ({"url": "ws://h", "protocols": ["a,b"]}, "name of a protocol"), ({"url": "ws://h", "protocols": [""]}, "name of a protocol"),
    ({"url": "ws://h", "headers": ["Host: a", "Host: b"]}, "only one header Host"),
]


def every_handshake(client):
    for more, wanted in WRONG_CALLS:
        got = client.do("open", **more)
        check(wanted in got["problem"], "expected", wanted, "found", got)
        counts["wrong calls"] += 1
    for secure in (False, True):
        for answer, wanted in HANDSHAKES:
            for how in ("whole", "pieces"):
                peer, data = opened(client, secure, answer)
                deliver(peer, data, how)
                failed(client.answer(), wanted)
                peer.close()
                counts["wrong handshakes"] += 1
        # A server that says nothing, or stops within its answer.
        for keep in (0, 5, 30):
            peer, data = opened(client, secure, timeout=200)
            peer.link.sendall(data[:keep]) if keep else None
            got = client.answer()
            failed(got, "timed out after 200 ms without an answer")
            check(got["nanos"] < 900000000, "it took too long:", got)
            peer.close()
            counts["wrong handshakes"] += 1
    client.start("open", url=f"wss://127.0.0.1:{LISTENER.getsockname()[1]}")
    try:
        Peer(True)
    except (OSError, ssl.SSLError):
        pass
    failed(client.answer(), "TLS: certificate has signed itself", "TLS: unknown certificate authority")
    client.start("open", url=f"wss://127.0.0.1:{LISTENER.getsockname()[1]}", timeout=200, roots=ROOTS)
    silent = LISTENER.accept()
    failed(client.answer(), "timed out after 200 ms in the TLS handshake")
    silent[0].close()
    counts["wrong handshakes"] += 2


def every_rule(client):
    for rule in range(len(bad_frames(100))):
        for secure in (False, True):
            raw_session(client, secure, rule)
    # The client reads on for a moment, so a server that still sends gets the reason.
    peer, head = opened(client, False)
    peer.link.sendall(head)
    check(client.answer()["event"] == "Open", "no socket")
    client.start("next", millis=1000)
    peer.link.sendall(frame(1, b"\xff"))
    for _ in range(4):
        time.sleep(.05)
        peer.link.sendall(frame(1, b"more"))
    check(until_close(peer) == [(8, struct.pack(">H", 1007))], "expected a close with 1007, found", peer.found)
    peer.close()
    failed(client.answer(), "UTF-8 in a text")


def every_cut(client):
    """End the connection behind every single byte of a short session."""
    data = frame(1, b"one") + frame(9, b"p") + frame(2, b"tw", False) + frame(0, b"o") + frame(2, bytes(130)) + frame(8, b"\3\xe8ok")
    ends = [(5, "one"), (8 + 4 + 3, b"two"), (15 + 134, bytes(130)), (len(data), None)]
    head_size = None
    at = 0
    while head_size is None or at <= head_size + len(data):
        for hard in (False, True):
            peer, head = opened(client, False, lambda f: good_answer(f, ["X-Same: 1"]).split(b"\r\n", 1)[0][:13] + b"\r\n" + b"\r\n".join(sorted([b"Upgrade: websocket", b"Connection: upgrade", b"Sec-WebSocket-Accept: " + accept_key(f["sec-websocket-key"]).encode()])) + b"\r\n\r\n")
            head_size = len(head)
            peer.link.sendall((head + data)[:at])
            if not hard:
                peer.close()
                got = client.answer()
            else:
                got = client.answer() if at >= head_size else None
                peer.close(True)
                got = got or client.answer()
            if at < head_size:
                failed(got, "connection closed before the answer" if at == 0 else "connection closed within the answer", "connection lost")
            elif got["event"] == "Open":
                for end, message in ends:
                    got = client.event()
                    if got["problem"]:
                        # Nothing that came before a regular end gets lost.
                        check(hard or at - head_size < end, "lost a message", message)
                        failed(got, "connection closed without a close message", "connection lost")
                        break
                    check(at - head_size >= end, "a message came too early:", got)
                    if message is None:
                        check((got["event"], got["code"], got["data"]) == ("Closed", 1000, "ok"), "expected a close, found", got)
                    else:
                        same(got, message)
            else:
                # The answer to the ping in the first bytes may meet a closed connection.
                failed(got, "connection lost")
            counts["cut places"] += 1
        at += 1


def flood(program):
    """A server that never reads and sends without an end must not fill the memory."""
    for name, piece, wanted in [("pings", frame(9, bytes(100)) * 600, None), ("empty parts", frame(0, b"", False) * 30000, None),
                                ("small parts", frame(0, b"abc", False) * 13000, "larger than 1048576 bytes"), ("small messages", frame(2, b"abc") * 13000, "Binary")]:
        client = Client(program)
        peer, head = opened(client, False)
        peer.link.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        peer.link.sendall(head + (frame(1, b"", False) if "parts" in name else b""))
        check(client.answer()["event"] == "Open", "no socket")
        over = threading.Event()

        def push():
            try:
                while not over.is_set():
                    peer.link.sendall(piece)
            except OSError:
                pass
        thread = threading.Thread(target=push, daemon=True)
        thread.start()
        end = time.time() + 1.5
        got = client.do("next", millis=100)
        while time.time() < end and not got["problem"]:
            check(got["event"] in ("Quiet", wanted), "expected no such event:", got)
            check(got["nanos"] < 900000000, "a time limit of 100 ms took", got["nanos"], "ns")
            got = client.do("next", millis=100)
        check(not got["problem"] or wanted and wanted in got["problem"], "flood of", name, "gave", got)
        check(name != "small parts" or got["problem"], "small parts never ended")
        check(client.memory() < 60, "a flood of", name, "took", client.memory(), "MiB")
        over.set()
        peer.close(True)
        client.process.kill()
        counts["floods"] += 1
    # A client that sends to a server that does not read.
    client = Client(program)
    peer, head = opened(client, False, timeout=300)
    peer.link.sendall(head)
    check(client.answer()["event"] == "Open", "no socket")
    for _ in range(100):
        got = client.do("binary", data=base64.b64encode(bytes(1 << 20)).decode())
        if got["problem"]:
            break
    failed(got, "timed out after 300 ms while sending a message")
    failed(client.do("text", data="x"), "the socket is closed")
    peer.close(True)
    client.end()
    counts["floods"] += 1


# The third part: a server in Duoryn.

def own_session(client, port):
    PORT[0] = port
    got = client.do("open", url=f"ws://127.0.0.1:{port}/room")
    check(got["event"] == "Open", "expected an open socket, found", got)
    same(client.event(), "welcome")
    for _ in range(rng.randrange(6)):
        messages = [some_message() for _ in range(rng.randrange(1, 4))]
        messages = [m for m in messages if m != "bye"]
        for m in messages:
            send(client, m)
        for m in messages:
            same(client.event(), m)
    if rng.random() < .5:
        send(client, "bye")
        got = client.event()
        check(got["event"] == "Closed" and got["code"] == 4001, "expected a close with 4001, found", got)
    else:
        code = rng.choice([1000, 1001, 4000])
        got = client.do("end", code=code, data=reason_text())
        check(got["event"] == "Done", "expected an answer to the close, found", got)
    counts["sessions with a Duoryn server"] += 1


def main():
    global ROOTS, SECURE, LISTENER
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        ROOTS = str(folder / "cert.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "9", "-subj", "/CN=fuzz",
                        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", folder / "key.pem", "-out", ROOTS], check=True, capture_output=True)
        SECURE = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        SECURE.load_cert_chain(ROOTS, folder / "key.pem")
        for name, source in (("client", CLIENT), ("server", SERVER)):
            (folder / f"{name}.duo").write_text(source)
            subprocess.run([DUO, "build", folder / f"{name}.duo", "-o", folder / name], check=True, stdout=subprocess.DEVNULL)
        LISTENER = socket.create_server(("127.0.0.1", 0), backlog=16)
        LISTENER.settimeout(10)
        servers = [serve(package_handler, "127.0.0.1", 0, ssl=context, subprotocols=["chat"], max_size=None, select_subprotocol=lambda ws, offered: "chat" if "chat" in offered else None) for context in (None, SECURE)]
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        own = subprocess.Popen([folder / "server"], stdout=subprocess.PIPE, text=True)
        own_port = int(own.stdout.readline())
        client = Client(folder / "client")
        end = time.time() + options.seconds
        fault = None
        try:
            every_handshake(client)
            every_rule(client)
            every_cut(client)
            flood(folder / "client")
            while time.time() < end:
                story.clear()
                part = rng.random()
                secure = rng.random() < .4
                if part < .2:
                    package_session(client, servers[secure].socket.getsockname()[1], secure)
                elif part < .3:
                    own_session(client, own_port)
                else:
                    raw_session(client, secure)
            client.end()
            check(len(masks) > .99 * sum(masks.values()), "masks repeat:", masks.most_common(3))
        except (Wrong, OSError, TimeoutError, queue.Empty) as problem:
            fault = problem
        own.terminate()
        own.wait(10)
        for line in story[-12:] if fault else []:
            print(line)
    print(", ".join(f"{name} {n}" for name, n in sorted(counts.items())))
    print(f"seed {options.seed}: {sum(n for name, n in counts.items() if 'sessions' in name and 'cut' not in name)} sessions, "
          + (f"FAILED: {type(fault).__name__} {fault}" if fault else "no deviation"))
    sys.stdout.flush()
    os._exit(1 if fault else 0)


main()
