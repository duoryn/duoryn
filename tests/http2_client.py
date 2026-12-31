"""A client for HTTP/2 that shows every frame and can break every rule, for the tests of the module http2."""
import collections
import select
import socket
import ssl
import struct
import time

import hpack_fuzz

DATA, HEADERS, PRIORITY, RESET, SETTINGS, PUSH, PING, GOAWAY, WINDOW, MORE = range(10)
END, ACK, WHOLE, PADDED, WEIGHT = 1, 1, 4, 8, 32
START = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"


class Reset(Exception):
    """The server has ended this request, with its code."""


class Gone(Exception):
    """The server has ended the connection, with its code or None without a message."""


def frame(kind, flags, number, data=b""): return struct.pack(">I", len(data))[1:] + bytes([kind, flags]) + struct.pack(">I", number) + data


def setting(name, value): return struct.pack(">HI", name, value)


class Answer:
    def __init__(self): self.heads, self.body, self.trailers, self.done, self.reset, self.window = [], b"", None, False, None, 65535

    @property
    def status(self): return dict(self.heads[-1])[b":status"].decode()

    def get(self, name): return dict(self.heads[-1]).get(name.encode())


class Client:
    def __init__(self, port, context=None, settings=b"", first=65535, start=START):
        raw = socket.create_connection(("127.0.0.1", port), 10)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.wire = context.wrap_socket(raw, server_hostname="localhost") if context else raw
        self.data, self.next, self.sender, self.answers = b"", 1, hpack_fuzz.Sender(), collections.defaultdict(Answer)
        self.window, self.first, self.sizes, self.pings, self.block, self.first_block, self.goaway = 65535, first, {}, [], None, True, None
        # What the server takes, for all requests and at first for each, and the own requests that still have some
        self.room, self.start_room, self.rooms = 65535, 65535, {}
        self.confirms = bool(start)
        self.wire.sendall(start + (frame(SETTINGS, 0, 0, settings) if start else b""))

    def __enter__(self): return self

    def __exit__(self, *_): self.wire.close()

    def send(self, data): self.wire.sendall(data)

    def fields(self, path, method="GET", more=()):
        return [(b":method", method.encode()), (b":scheme", b"http"), (b":path", path.encode()), (b":authority", b"localhost"), *more]

    def block_of(self, r, fields): return b"".join(self.sender.field(r, name, value) for name, value in fields)

    def ask(self, r, path, method="GET", more=(), body=None, end=True, pieces=False):
        """Send the headers of a request, and its body when it fits, and return its number."""
        number, self.next = self.next, self.next + 2
        self.answers[number].window = self.first
        self.rooms[number] = self.start_room
        block, flags = self.block_of(r, self.fields(path, method, more)), END if body is None and end else 0
        if pieces:
            front, back, pad = b"", b"", r.randrange(20)
            if r.random() < 0.5: flags, front, back = flags | PADDED, bytes([pad]), bytes(pad)
            if r.random() < 0.5: flags, front = flags | WEIGHT, front + bytes(4) + b"\x10"
            cuts = sorted(r.randrange(len(block) + 1) for _ in range(r.randrange(3)))
            parts = [block[a:b] for a, b in zip([0, *cuts], [*cuts, len(block)])]
            out = frame(HEADERS, flags | (0 if cuts else WHOLE), number, front + parts[0] + back)
            for i, part in enumerate(parts[1:], 1): out += frame(MORE, WHOLE if i == len(cuts) else 0, number, part)
            self.send(out)
        else:
            parts = [block[at:at + 16384] for at in range(0, len(block), 16384)]
            self.send(b"".join(frame(MORE if i else HEADERS, (0 if i else flags) | (WHOLE if i == len(parts) - 1 else 0), number, part) for i, part in enumerate(parts)))
        if body is not None: self.body(number, body, end, r if pieces else None)
        return number

    def body(self, number, body, end=True, r=None):
        """Send a body within the room that the server gives."""
        at = 0
        while at < len(body) or end and at == 0 and not body:
            pad = r.randrange(1, 30) if r and r.random() < 0.3 else 0
            size = min(16384 - pad, len(body) - at, *([r.randrange(1, 20000)] if r else []))
            if not self.can(number, size + pad): return
            self.room -= size + pad
            self.rooms[number] -= size + pad
            last = end and at + size == len(body)
            self.send(frame(DATA, (END if last else 0) | (PADDED if pad else 0), number, (bytes([pad - 1]) if pad else b"") + body[at:at + size] + bytes(max(0, pad - 1))))
            at += size
            if not body: break

    def can(self, number, size):
        while self.room < size or self.rooms[number] < size:
            if self.answers[number].done or self.answers[number].reset is not None: return False
            self.read()
        return True

    def read(self, wait=10):
        """Read one frame and note what it means."""
        while len(self.data) < 9 or len(self.data) < 9 + int.from_bytes(self.data[:3], "big"):
            self.wire.settimeout(wait)
            try: more = self.wire.recv(262144)
            except (ConnectionError, ssl.SSLError) as e:
                if isinstance(e, TimeoutError): raise
                more = b""
            if not more: raise Gone(self.goaway)
            self.data += more
        size = int.from_bytes(self.data[:3], "big")
        kind, flags, number, data = self.data[3], self.data[4], int.from_bytes(self.data[5:9], "big"), self.data[9:9 + size]
        self.data = self.data[9 + size:]
        assert size <= 16384, size
        assert self.block is None or kind == MORE and number == self.block[0], (kind, number)
        answer = self.answers[number] if number else None
        if kind == DATA:
            assert answer.heads and not answer.done, number
            answer.body += data
            self.window -= size
            answer.window -= size
            assert self.window >= 0 and answer.window >= 0, "more than it may send"
            answer.done = flags & END > 0
        elif kind in (HEADERS, MORE):
            assert not answer.done, number
            if kind == HEADERS: self.block = (number, flags, b"")
            self.block = (number, self.block[1], self.block[2] + data)
            if flags & WHOLE:
                _, first, block = self.block
                self.block = None
                if self.first_block:
                    assert block[0] == 32
                    block, self.first_block = block[1:], False
                fields = hpack_fuzz.reads(block)
                assert all(name == name.lower() for name, _ in fields), fields
                if answer.heads and not answer.status.startswith("1"): answer.trailers = fields
                else: answer.heads.append(fields)
                answer.done = first & END > 0
        elif kind == RESET: answer.reset = int.from_bytes(data, "big")
        elif kind == SETTINGS and not flags & ACK:
            for i in range(0, size, 6):
                name, value = struct.unpack(">HI", data[i:i + 6])
                self.sizes[name] = value
                if name == 4:
                    for other in self.rooms: self.rooms[other] += value - self.start_room
                    self.start_room = value
            if self.confirms: self.send(frame(SETTINGS, ACK, 0))
        elif kind == PING:
            assert flags & ACK
            self.pings.append(data)
        elif kind == GOAWAY: self.goaway = int.from_bytes(data[4:8], "big")
        elif kind == WINDOW:
            value = int.from_bytes(data, "big")
            assert value > 0
            if number: self.rooms[number] = self.rooms.get(number, 0) + value
            else: self.room += value
        return kind, flags, number, data

    def more(self, number, size):
        """Allow the server to send so much more, for all requests and for this one."""
        self.window += size
        self.answers[number].window += size
        self.send(frame(WINDOW, 0, 0, struct.pack(">I", size)) + (b"" if self.answers[number].done else frame(WINDOW, 0, number, struct.pack(">I", size))))

    def answer(self, number, wait=10):
        """Read until this request has its whole answer."""
        answer, end = self.answers[number], time.monotonic() + wait
        while not answer.done:
            if answer.reset is not None: raise Reset(answer.reset)
            if min(self.window, answer.window) < 20000: self.more(number, 200000)
            self.read(max(0.01, end - time.monotonic()))
        return answer

    def code(self, wait=10):
        """Read until the server ends the connection and return the reason."""
        try:
            while self.goaway is None: self.read(wait)
        except Gone as e: return e.args[0]
        return self.goaway
