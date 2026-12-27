#!/usr/bin/env python3
"""The MySQL client against a server that sometimes says something wrong, and against real ones.

1. A small server speaks the protocol with every way to log in, over TCP, a local socket and TLS. It checks
   all that the client sends and answers with random tables of all types. An answer without damage has to
   arrive exactly. With damage the program may get an error or other values, but it has to go on, within
   its time limit, and the next answer must be right again.
2. Servers that ask for more than they may get: the password itself, a file, a login without TLS.
3. Random transactions with errors, some of which end the transaction. What the program is told has to be
   what the server has done.
4. With --server, the same questions to a real server: random values of every type, logins, time limits,
   deadlocks, killed connections, large values and a restart.

    python3 -B tests/mysql_fuzz.py --seconds 60 --seed 1
    python3 -B tests/mysql_fuzz.py --seconds 60 --seed 1 --server /

Needs the openssl command. `/` is an installed MySQL or MariaDB server, and a folder with the unpacked
packages of another one can stand there as well.
"""
import argparse, base64, collections, contextlib, datetime, decimal, hashlib, json, math, os, random, signal, socket, ssl, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path

import mysql_server
from mysql_server import PASSWORD, QUOTED

HERE = Path(__file__).resolve().parent
SOURCE = '''use mysql

// A line of input has up to 16 MiB, so a large value is a short one many times.
record Statement { sql: Text, values: List<Option<Text>> = [], times: Int = 1 }

record Ask {
    url: Text
    kind: Text
    millis: Int = 5000
    connections: Int = 16
    maxRows: Int = 1000000
    maxBytes: Int = 268435456
    statements: List<Statement>
}

record Line {
    a: Option<Int>
    b: Option<Bool>
    c: Option<Float>
    d: Option<Text>
    e: Option<List<Int>>
}

record Got { millis: Int, results: List<Text> }

fn shown<T>(answer: Result<T>) -> Text { return match answer { Ok(value) { "+" + toJson(value) } Err(reason) { "-" + reason } } }

fn answers(ask: Ask) -> List<Text> uses connect, files, clock, random {
    var results = emptyList<Text>()
    var db = match mysqlAt(ask.url) { Ok(found) { found } Err(reason) { return ["-" + reason] } }
    db.timeoutMillis = ask.millis
    db.connections = ask.connections
    db.maxRows = ask.maxRows
    db.maxBytes = ask.maxBytes
    match ask.kind {
        "texts" {
            for s in ask.statements {
                let values = if s.times == 1 { s.values } else { [Some(s.values[0].getOr("").repeat(s.times)), s.values[1]] }
                results.push(shown(mysqlQuery(db, s.sql, values)))
            }
        }
        "records" { for s in ask.statements { results.push(shown(mysqlSelect<Line>(db, s.sql, s.values))) } }
        "speed" {
            let start = monotonicNanos()
            let s = ask.statements[0]
            for _ in 0..5000 { if mysqlQuery(db, s.sql, s.values).isErr() { return ["-failed"] } }
            results.push(intText(5000 * 1000000000 / (monotonicNanos() - start)))
        }
        else {
            // One connection for all, whatever goes wrong on the way.
            match mysqlBegin(db) {
                Ok(id) {
                    for s in ask.statements { results.push(shown(mysqlQueryOn(id, db, s.sql, s.values))) }
                    let _ = mysqlFinish(id, db)
                }
                Err(reason) { results.push("-" + reason) }
            }
        }
    }
    return results
}

fn main() uses console, input, connect, files, clock, random {
    while true {
        match readLine().getOr(None) {
            Some(text) {
                match fromJson<Ask>(text) {
                    Ok(ask) {
                        let start = monotonicNanos()
                        let results = answers(ask)
                        print(toJson(Got { millis: (monotonicNanos() - start) / 1000000, results: results }))
                    }
                    Err(reason) { eprint(reason) }
                }
            }
            None { return }
        }
    }
}
'''
counts, lock, failures = collections.Counter(), threading.Lock(), []
WORDS = ["", "a", "Ada", 'a "quoted" one', "größer", "🙂", "null", "\\", "line\nbreak", "7", "0", "x" * 250, "y" * 251, "z" * 70000]
INVALID = "invalid message from the server"
UNSEEN = "the password is wrong, or the server has to see it once after its start, which needs an encrypted connection. Add security=verify-ca&roots=ca.pem with the ca.pem from the data folder of the server, or use a local socket"


def count(name, n=1):
    with lock: counts[name] += n


def fail(text):
    with lock: failures.append(text[:1800])


class Program:
    """The program under test, one process that takes a line for each call."""
    def __init__(self, path): self.process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(self, url, kind, statements, times=1, **more):
        self.process.stdin.write(json.dumps({"url": url, "kind": kind, "statements": [{"sql": s, "values": v, "times": times} for s, v in statements], **more}) + "\n")
        self.process.stdin.flush()
        got = self.process.stdout.readline()
        if not got: raise EOFError(f"the program ended with {self.process.wait()}")
        count("calls")
        return json.loads(got)

    def end(self):
        self.process.stdin.close()
        if self.process.wait(20): fail(f"the program ended with {self.process.returncode}")


def number(n):
    if n < 251: return bytes([n])
    if n < 65536: return b"\xfc" + struct.pack("<H", n)
    if n < 1 << 24: return b"\xfd" + struct.pack("<I", n)[:3]
    return b"\xfe" + struct.pack("<Q", n)


def data(value): return number(len(value)) + value


def framed(payloads, turn=1):
    out = b""
    for payload in payloads:
        while True:
            part, payload = payload[:0xffffff], payload[0xffffff:]
            out += struct.pack("<I", len(part))[:3] + bytes([turn % 256]) + part
            turn += 1
            if len(part) < 0xffffff: break
    return out


def problem(code, state, text): return b"\xff" + struct.pack("<H", code) + b"#" + state.encode() + text.encode()


def agreed(status, affected=0, last=0): return b"\0" + number(affected) + number(last) + struct.pack("<HH", status, 0)


# What a column of each type can hold: the code, whether it has no sign, the decimals, the character set,
# and a function that gives the bytes of the binary form and the text that has to arrive.
def whole(code, size, unsigned):
    def make(rng):
        low, high = (0, 256 ** size - 1) if unsigned else (-(256 ** size) // 2, 256 ** size // 2 - 1)
        n = rng.choice([low, high, 0, 1, rng.randint(low, high), rng.randint(max(low, -9), 9)])
        return struct.pack("<q", n if n < 1 << 63 else n - (1 << 64))[:size], str(n)
    return code, unsigned, 0, 63, make


def medium(rng):
    n = rng.choice([-(1 << 23), (1 << 23) - 1, rng.randint(-9, 9)])
    return struct.pack("<i", n), str(n)


def single(rng):
    x = rng.choice([struct.unpack("<f", struct.pack("<I", rng.choice([0, 1 << 31]) + rng.randrange(0x7f800000)))[0], rng.choice([0.0, 1.5, .1, 16777216.0, 9.99, 1e-45, 3.4028234e38, 2.0 ** rng.randint(-149, 127)])])
    raw = struct.pack("<f", x)
    x = struct.unpack("<f", raw)[0]
    # Rounded up, the largest numbers no longer fit into 32 bits.
    return raw, next(t for t in (f"{x:.{n}g}" for n in range(1, 10)) if abs(float(t)) < 3.4028236e38 and struct.pack("<f", float(t)) == raw)


def double(rng):
    x = rng.choice([struct.unpack("<d", struct.pack("<Q", rng.choice([0, 1 << 63]) + rng.randrange(0x7ff0000000000000)))[0], 0.0, 1.5, .1, 1e22, 5e-324])
    return struct.pack("<d", x), repr(x)


def moment(code, decimals):
    def make(rng):
        if rng.random() < .15: return b"\0", "0000-00-00" + ("" if code == 10 else " 00:00:00" + ("." + "0" * decimals if decimals else ""))
        d = datetime.datetime(rng.choice([1, 1000, 1970, 2026, 9999]), rng.randint(1, 12), rng.randint(1, 28), *rng.choice([(0, 0, 0), (rng.randrange(24), rng.randrange(60), rng.randrange(60))]))
        micros = rng.choice([0, rng.randrange(10 ** decimals) * 10 ** (6 - decimals)])
        date, clock = struct.pack("<HBB", d.year, d.month, d.day), bytes([d.hour, d.minute, d.second])
        if code == 10: return b"\4" + date, f"{d.year:04}-{d:%m-%d}"
        raw = b"\x0b" + date + clock + struct.pack("<I", micros) if micros else b"\7" + date + clock if any(clock) else b"\4" + date
        return raw, f"{d.year:04}-{d:%m-%d %H:%M:%S}" + (f".{micros:06}"[:decimals + 1] if decimals else "")
    return code, False, decimals, 63, make


def span(decimals):
    def make(rng):
        if rng.random() < .15: return b"\0", "00:00:00" + ("." + "0" * decimals if decimals else "")
        sign, hours, minutes, seconds = rng.random() < .5, rng.choice([0, 5, 23, 24, 100, 838]), rng.randrange(60), rng.randrange(60)
        micros = rng.choice([0, rng.randrange(10 ** decimals) * 10 ** (6 - decimals)])
        raw = struct.pack("<BIBBB", sign, hours // 24, hours % 24, minutes, seconds)
        return (b"\x0c" + raw + struct.pack("<I", micros) if micros else b"\x08" + raw), f"{'-' * sign}{hours:02}:{minutes:02}:{seconds:02}" + (f".{micros:06}"[:decimals + 1] if decimals else "")
    return 11, False, decimals, 63, make


def words(code):
    def make(rng):
        text = rng.choice(WORDS)
        return data(text.encode()), text
    return code, False, 0, 45, make


def blob(code):
    def make(rng):
        raw = rng.randbytes(rng.choice([0, 1, 2, 3, 16, 250, 251, 300]))
        return data(raw), base64.b64encode(raw).decode()
    return code, False, 0, 63, make


def exact(rng):
    text = rng.choice(["0.00", "-12345678901234567890.123456789", "99.95", str(rng.randrange(10 ** 60))])
    return data(text.encode()), text


def bits(rng):
    size = rng.randint(1, 8)
    n = rng.randrange(256 ** size)
    return data(n.to_bytes(size, "big")), str(n)


def listed(rng):
    text = json.dumps([rng.randrange(1000) for _ in range(rng.randrange(4))])
    return data(text.encode()), text


INTEGERS = [whole(code, size, unsigned) for code, size in ((1, 1), (2, 2), (3, 4), (8, 8)) for unsigned in (False, True)] + [(9, False, 0, 63, medium)]
FLOATS = [(4, False, 31, 63, single), (5, False, 31, 63, double)]
TEXTS = [words(code) for code in (15, 247, 248, 249, 250, 251, 252, 253, 254)] + [blob(code) for code in (249, 250, 251, 252, 253, 254, 255)] + [
    moment(10, 0), moment(12, 0), moment(12, 3), moment(7, 6), moment(7, 1), span(0), span(2), span(6), (246, False, 9, 63, exact), (0, False, 2, 63, exact)]
OTHERS = [(16, True, 0, 63, bits), (245, False, 0, 63, listed), (13, True, 0, 63, lambda rng: (lambda n: (struct.pack("<H", n), str(n)))(rng.choice([0, 1901, 2026, 2155])))]


class Table:
    """What the server answers to one statement, and what the program has to make of it."""
    def __init__(self, rng, records):
        kinds = {name: rng.choice(pool) for name, pool in (("a", INTEGERS[:6]), ("b", INTEGERS), ("c", INTEGERS[:6] + FLOATS), ("d", TEXTS), ("e", OTHERS[1:2]))}
        self.records, self.marked = records, rng.random() < .5
        if records: self.columns = rng.sample(list(kinds.items()), 5)
        else: self.columns = [(rng.choice(["id", "name", "größe", 'a "b"', "a/b", "x~"]) + str(i), rng.choice(rng.choice([INTEGERS, FLOATS, TEXTS, OTHERS]))) for i in range(rng.choice([0, 1, 2, 6, 7, 40]))]
        self.rows = []
        for _ in range(rng.choice([0, 1, 2, 3, 30]) if self.columns else 0):
            self.rows.append([None if rng.random() < .2 else kind[4](rng) for _, kind in self.columns])
        self.wrong = ""
        for r, row in enumerate(self.rows):
            for i, (name, kind) in enumerate(self.columns):
                if records and name == "b" and row[i]:
                    n = int(row[i][1]) if rng.random() < .01 else rng.randrange(2)
                    row[i] = struct.pack("<q", n if n < 1 << 63 else n - (1 << 64))[:len(row[i][0])], str(n)
                    if n not in (0, 1) and not self.wrong: self.wrong = f"column b: expected 0 or 1 for a Bool, found {n} in row {r + 1}"
        self.affected, self.last = (len(self.rows), 0) if self.columns else (rng.choice([0, 1, 250, 251, 70000, 1 << 24]), rng.choice([0, 7, 1 << 40]))
        self.problem = (rng.choice([1062, 1064, 3024]), rng.choice(["23000", "42000", "HY000"]), rng.choice(WORDS[1:])) if rng.random() < .15 else None

    def head(self):
        return [data(b"def") + data(b"shop") * 3 + data(name.encode()) + data(b"x") + b"\x0c" + struct.pack("<HIBHBH", charset, 80, code, 32 * unsigned, decimals, 0)
                for name, (code, unsigned, decimals, charset, _) in self.columns]

    def payloads(self, status, binary):
        if self.problem: return [problem(*self.problem)]
        if not self.columns: return [agreed(status, self.affected, self.last) + b"hello" * self.marked]
        end, rows = b"\xfe\0\0" + struct.pack("<H", status), []
        for row in self.rows:
            if binary:
                nulls = sum(1 << i + 2 for i, cell in enumerate(row) if cell is None)
                rows.append(b"\0" + nulls.to_bytes((len(row) + 9) // 8, "little") + b"".join(cell[0] for cell in row if cell))
            else:
                texts = [None if cell is None else cell[0] if kind[0] == 16 or kind[3] == 63 and kind[0] > 248 else data(cell[1].encode()) for cell, (_, kind) in zip(row, self.columns)]
                rows.append(b"".join(b"\xfb" if t is None else t for t in texts))
        return [number(len(self.columns)), *self.head(), end, *rows, end]

    def fault(self, got):
        """What is wrong with the answer that the program has given, or an empty text."""
        if self.problem or self.wrong:
            text = "{} {} {}".format(*self.problem[:2], self.problem[2].replace("\n", " ")[:2000]) if self.problem else self.wrong
            return "" if got == "-" + text else f"expected {text}, got {got}"
        if self.records and not self.columns: return "" if got == "+[]" else got
        if not got.startswith("+"): return got
        found = json.loads(got[1:])
        if self.records:
            make = {"a": int, "b": lambda t: t == "1", "c": float, "d": str, "e": json.loads}
            wanted = [{name: None if cell is None else make[name](cell[1]) for (name, _), cell in zip(self.columns, row)} for row in self.rows]
            # Two texts can stand for the same 32 bits.
            if dict(self.columns)["c"][0] == 4:
                for line in found + wanted: line["c"] = line["c"] and struct.pack("<f", line["c"])
            return "" if found == wanted else f"expected {wanted}, got {found}"
        for key, value in {"columns": [name for name, _ in self.columns], "affected": self.affected, "lastId": self.last, "open": False}.items():
            if found[key] != value: return f"expected {key} {value}, got {found[key]}"
        if len(found["rows"]) != len(self.rows): return f"{len(found['rows'])} rows instead of {len(self.rows)}"
        for line, row in zip(found["rows"], self.rows):
            for text, cell, (name, kind) in zip(line, row, self.columns):
                want = cell and cell[1]
                same = text == want or kind[0] in (4, 5) and text and want and short(text, want, cell[0])
                if not same: return f"column {name} of the type {kind[:4]}: the server has sent {cell}, got {text}"
        return ""


def short(text, want, raw):
    """Whether a text is the number in these bytes with as many digits as the wanted one, such as 1e30 for 1e+30."""
    form = "<f" if len(raw) == 4 else "<d"
    digits, few = (len(decimal.Decimal(t).normalize().as_tuple().digits) for t in (text, want))
    if struct.pack(form, float(text)) != raw or digits < few: return False
    # A number in the middle between two others is right only for some readers, so one with more digits is fine there.
    beside = math.nextafter(float(want), math.copysign(math.inf, float(want) - struct.unpack(form, raw)[0]))
    return digits == few or struct.pack(form, beside) != raw


def damaged(rng, raw):
    """Change something in the bytes of an answer."""
    raw = bytearray(raw)
    starts, at = [], 0
    while at < len(raw):
        starts.append(at)
        at += 4 + int.from_bytes(raw[at:at + 3], "little")
    for _ in range(rng.choice([1, 1, 1, 2, 5])):
        if len(raw) < 6: break
        place, n = rng.randrange(len(raw)), rng.randrange(1, 9)
        start = min(rng.choice(starts), len(raw) - 5)
        stop = min([s for s in starts if s > start], default=len(raw))
        way = rng.randrange(10)
        if way == 0: raw[place] ^= 1 << rng.randrange(8)
        if way == 1: raw[place] = rng.choice([0, 1, 2, 5, 127, 128, 251, 252, 253, 254, 255])
        if way == 2: del raw[place:place + n]
        if way == 3: raw[place:place] = rng.randbytes(n)
        if way == 4: raw[start:start] = raw[start:stop] * rng.choice([1, 2, 30])
        if way == 5: del raw[start:stop]
        if way == 6: raw[start:start + 3] = struct.pack("<I", rng.choice([0, 1, 4, 5, 9, 0xfffffe, 0xffffff, rng.randrange(400)]))[:3]
        if way == 7: raw[start + 4] = rng.choice([0, 1, 251, 252, 253, 254, 255])
        # A length that is far too large, in 9 bytes.
        if way == 8: raw[place:place + 1] = b"\xfe" + struct.pack("<Q", rng.choice([1 << 63, (1 << 64) - 1, (1 << 63) - 1, 1 << 40, 3]))
        if way == 9:
            # Whole packets with right lengths and wrong contents, and right numbers.
            body = rng.choice([b"", b"\0", b"\xfe\0\0\2\0", b"\xff", b"\xff\1\4", b"\xfb/etc/passwd", number(5000), agreed(10), rng.randbytes(rng.randrange(20))])
            raw[start:start] = framed([body] * rng.choice([1, 1, 12]), raw[start + 3])
            if rng.random() < .8:
                at, turn = 0, 1
                while at + 4 <= len(raw):
                    raw[at + 3] = turn % 256
                    at, turn = at + 4 + int.from_bytes(raw[at:at + 3], "little"), turn + 1
    return bytes(raw)


FINE = ["native", "sha", "sha full", "native to sha", "native to sha full", "sha to native", "other to native", "other to sha", "refused"]
EVIL = {"clear": 'the server asks for the login method "mysql_clear_password", expected caching_sha2_password, mysql_native_password or client_ed25519',
        "sha256": 'the server asks for the login method "sha256_password", expected caching_sha2_password, mysql_native_password or client_ed25519',
        "old": 'the server asks for the login method "", expected caching_sha2_password, mysql_native_password or client_ed25519',
        "twice": INVALID, "short": INVALID, "long": INVALID, "again": INVALID, "unasked": INVALID, "number": INVALID,
        "strange": "expected the greeting of a MySQL server, found another one", "ancient": "the server is too old, expected MySQL 5.7, MariaDB 10.2 or a later one",
        "spy": UNSEEN,
        "bare": "the server does not offer TLS, which security=verify-full needs for this host", "early": "TLS: "}


class Server:
    """A port, a local socket and the plan for the call that the program makes at this moment."""
    def __init__(self, rng, folder, name):
        self.rng, self.plan, self.sessions, self.path = rng, None, 0, f"{folder}/{name}.sock"
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(f"{folder}/server.pem", f"{folder}/server.key")
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        local = socket.socket(socket.AF_UNIX)
        local.bind(self.path)
        local.listen(16)
        for one in (self.socket, local): threading.Thread(target=self.accept, args=(one,), daemon=True).start()

    def accept(self, listener):
        while True:
            client, _ = listener.accept()
            threading.Thread(target=self.serve, args=(client, listener is not self.socket), daemon=True).start()

    def send(self, client, raw):
        cuts = sorted(self.rng.randrange(len(raw) + 1) for _ in range(self.rng.choice([0, 0, 1, 3])))
        for a, b in zip([0, *cuts], [*cuts, len(raw)]):
            if a < b: client.sendall(raw[a:b])
            if self.rng.random() < .1: time.sleep(.001)

    def spoiled(self, client, raw):
        """Send a damaged answer, then end the connection or fall silent."""
        self.send(client, damaged(self.rng, raw))
        if self.plan["silent"]: time.sleep(.3)
        raise EOFError

    def wrong(self, text): self.plan["wrong"] = text

    def serve(self, client, local):
        plan = self.plan
        if not local: client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        client.settimeout(20)
        self.sessions += 1
        session, wire = self.sessions, [client]
        def take(n):
            got = b""
            while len(got) < n:
                part = wire[0].recv(min(n - len(got), 1 << 20))
                if not part: raise EOFError
                got += part
            return got
        def message(turn):
            whole = b""
            while True:
                head = take(4)
                size = int.from_bytes(head[:3], "little")
                if head[3] != turn % 256: self.wrong(f"the program has numbered a packet {head[3]} instead of {turn % 256}")
                part, turn = take(size), turn + 1
                whole += part
                if PASSWORD.encode() in whole and plan["login"] != "full": self.wrong("the program has sent the password itself")
                if size < 0xffffff: return whole, turn
        with contextlib.suppress(OSError, EOFError, ssl.SSLError), client:
            if self.login(wire, message, plan, session, local): self.work(wire, message, session)
            wire[0].close()

    def login(self, wire, message, plan, session, local):
        rng, way, secure = self.rng, plan["way"], plan["secure"]
        plan["login"] = ""
        salt = bytes(rng.randrange(1, 128) for _ in range(20))
        first = "mysql_native_password" if way.startswith("native") else "other" if way.startswith("other") else "caching_sha2_password"
        abilities = 0xffffffff & ~(0x800 if way == "bare" else 0) & ~(0x80000 if way == "ancient" else 0)
        hello = b"\x0a8.4.0\0" + struct.pack("<I", session) + salt[:8] + b"\0" + struct.pack("<HBHHB", abilities & 0xffff, 255, 2, abilities >> 16, 21) + bytes(10) + salt[8:] + b"\0" + first.encode() + b"\0"
        if way == "strange": hello = rng.choice([b"\x09" + hello[1:], hello[:40], b"\x0a" + b"x" * 80])
        raw = framed([hello], 5 if way == "number" else 0)
        if way == "early": raw += rng.choice([framed([agreed(2)], 2), rng.randbytes(40)])
        if plan["spoil"] == 1: self.spoiled(wire[0], raw)
        self.send(wire[0], raw)
        reply, turn = message(1)
        if secure:
            if len(reply) != 32 or not reply[1] & 8: return self.wrong(f"the program has sent {reply} instead of a wish for TLS")
            wire[0] = self.context.wrap_socket(wire[0], server_side=True)
            before = reply
            reply, turn = message(2)
            if reply[:32] != before: self.wrong("the program has other wishes behind the start of TLS")
        flags, size, charset = struct.unpack("<IIB", reply[:9])
        # No files, no several statements and no several results.
        if flags & 0x80 or flags & 0x30000 or bool(flags & 0x800) != secure or charset != 45: self.wrong(f"the program has the wishes {flags:x}")
        end = reply.index(b"\0", 32)
        user, rest = reply[32:end].decode(), reply[end + 1:]
        proof, rest = rest[1:1 + rest[0]], rest[1 + rest[0]:]
        if user != plan["user"] or rest.split(b"\0")[0] != b"shop": self.wrong(f"the program has given the names {user} and {rest}")
        method, turn = rest.split(b"\0")[1].decode(), turn
        if method != (first if first != "other" else "caching_sha2_password"): self.wrong(f"the program has chosen {method}")
        def say(*payloads, step=None):
            nonlocal turn
            raw = framed(payloads, turn)
            turn += len(payloads)
            if plan["spoil"] == step: self.spoiled(wire[0], raw)
            self.send(wire[0], raw)
        def switch(name, extra=b""):
            nonlocal salt, proof, turn, method
            salt, method = bytes(rng.randrange(1, 128) for _ in range(20)), name
            say(b"\xfe" + name.encode() + b"\0" + salt + b"\0" + extra, step=2)
            proof, turn = message(turn)
        if way == "clear": switch("mysql_clear_password")
        if way == "sha256": switch("sha256_password")
        if way == "old":
            say(b"\xfe")
            message(turn)
        if way == "short":
            say(b"\xfemysql_native_password\0" + rng.randbytes(rng.choice([0, 8, 18])) + b"\0")
            message(turn)
        if way == "long": switch("mysql_native_password", b"x" * rng.choice([1, 70000]))
        if way == "twice":
            switch("mysql_native_password")
            switch("mysql_native_password")
        if way in ("clear", "sha256", "old", "short", "long", "twice"): return self.wrong(f"the program has answered the login of kind {way}")
        if " to " in way: switch("caching_sha2_password" if "to sha" in way else "mysql_native_password")
        secret = PASSWORD.encode()
        if method == "mysql_native_password":
            kept = hashlib.sha1(hashlib.sha1(secret).digest()).digest()
            known = bytes(a ^ b for a, b in zip(proof, hashlib.sha1(salt + kept).digest()))
            right = len(proof) == 20 and hashlib.sha1(known).digest() == kept
        else:
            kept = hashlib.sha256(hashlib.sha256(secret).digest()).digest()
            known = bytes(a ^ b for a, b in zip(proof, hashlib.sha256(kept + salt).digest()))
            right = len(proof) == 32 and hashlib.sha256(known).digest() == kept
        if not right: self.wrong("the program has sent a wrong proof")
        if way == "refused": return say(problem(1045, "28000", f"Access denied for {PASSWORD}"), step=3)
        if way == "unasked": return say(rng.choice([b"\1\5", b"\1", b"\2", b"\1" + b"k" * 400]))
        if way in ("spy", "again") or "full" in way:
            plan["login"] = "full" if way != "spy" else ""
            say(b"\1\4", step=2)
            got, turn = message(turn)
            if got != secret + b"\0": self.wrong(f"the program has sent {got} instead of its password")
            if way == "again":
                say(b"\1\4")
                message(turn)
            say(agreed(2), step=3)
        elif method == "caching_sha2_password": say(b"\1\3", agreed(2), step=3)
        else: say(agreed(2), step=3)
        plan["login"] = ""
        return True

    def work(self, wire, message, session):
        rng, ready, opened, made, index, waiting, over = self.rng, {}, False, 0, 0, [], False
        first, _ = message(0)
        if first.startswith(b"\3kill "):
            self.plan["killed"].append(int(first.split()[1]))
            return self.send(wire[0], framed([agreed(2)]))
        if first != b"\3set names utf8mb4, time_zone = '+00:00', autocommit = 1": self.wrong(f"the program has begun with {first}")
        self.send(wire[0], framed([agreed(2)]))
        while True:
            sent, turn = message(0)
            plan, kind, sql = self.plan, sent[0], sent[1:].decode("utf-8", "replace")
            status, answer, table, binary = 2 + opened, None, None, False
            if kind == 1: return
            if over: self.wrong("a connection that differs from the others has come back from the pool")
            if kind == 25:
                if ready.pop(struct.unpack("<I", sent[1:])[0], None) is None: self.wrong("the program has forgotten a statement twice")
                continue
            if kind == 14:
                plan["pings"] += 1
                self.send(wire[0], framed([agreed(status)]))
                continue
            if kind == 23:
                number_, flags, times = struct.unpack("<IBI", sent[1:10])
                sql, params = ready.get(number_, ("", 0))
                if not sql or flags or times != 1: self.wrong(f"the program has run statement {number_} with {flags} and {times}")
                values, at = [], 10
                if params:
                    nulls = int.from_bytes(sent[10:10 + (params + 7) // 8], "little")
                    at += (params + 7) // 8
                    if sent[at:at + 1 + 2 * params] != b"\1" + b"\xfd\0" * params: self.wrong("the program has sent other types than texts")
                    at += 1 + 2 * params
                    for i in range(params):
                        if nulls >> i & 1: values.append(None)
                        else:
                            size, at = sent[at], at + 1
                            if size == 254: size, at = struct.unpack("<Q", sent[at:at + 8])[0], at + 8
                            values.append(sent[at:at + size].decode())
                            at += size
                if at != len(sent): self.wrong("the program has sent more than its values")
                binary = True
            word = sql.replace("-- b\n # c\n/**/", "").replace("/* a */", "").split()[0] if sql else ""
            if kind == 22:
                if len(ready) > 66: self.wrong(f"{len(ready)} statements stay prepared on one connection")
                if word == "check":
                    self.send(wire[0], framed([problem(1295, "HY000", "This command is not supported in the prepared statement protocol yet")]))
                    continue
                made += 1
                ready[made] = sql, sql.count("?")
                heads = plan["tables"][int(sql.split()[1])].head() if word == "select" else []
                payloads = [b"\0" + struct.pack("<IHHBH", made, len(heads), sql.count("?"), 0, 0)]
                for heads in ([data(b"def") + b"\0\0\0\1?\0\x0c" + bytes(12)] * sql.count("?"), heads):
                    if heads: payloads += [*heads, b"\xfe\0\0\2\0"]
                if plan["damage"] and word == "select" and int(sql.split()[1]) in plan["damage"] and rng.random() < .3: self.spoiled(wire[0], framed(payloads))
                self.send(wire[0], framed(payloads))
                continue
            if word == "set" or word == "rollback" and plan.get("evil") == "stuck":
                over = True
                self.send(wire[0], framed([agreed(2) if word == "set" else problem(1180, "HY000", "Got error 5 during ROLLBACK")]))
                continue
            if word in ("select", "check"):
                index = int(sql.split()[1])
                if opened: self.wrong("a connection with an open transaction has come back from the pool")
                if plan.get("evil") == "hang":
                    plan["hung"] = session
                    message(0)
                if plan.get("evil") == "file":
                    self.send(wire[0], framed([b"\xfb/etc/passwd"]))
                    message(turn)
                    return self.wrong("the program has answered the wish for a file")
                if plan.get("evil") == "several":
                    self.send(wire[0], framed([agreed(10), agreed(2)]))
                    return
                if plan.get("evil") == "numbers":
                    raw = framed(plan["tables"][index].payloads(status, binary), turn + 1)
                    self.send(wire[0], raw)
                    return
                if plan.get("evil") == "tail":
                    self.send(wire[0], framed([b"\1", Table.head(ONE)[0], b"\xfe\0\0\2\0", b"\0\0\1a" + b"\1b"[:rng.randint(1, 2)], b"\xfe\0\0\2\0"]))
                    return
                if plan.get("evil") == "more":
                    wire[0].sendall(framed([agreed(2)]) * 2)
                    return
                if plan.get("evil") == "flood":
                    row = b"\0\0" + data(b"x" * plan["size"])
                    self.send(wire[0], framed([b"\1", Table.head(ONE)[0], b"\xfe\0\0\2\0"]))
                    turn = 4
                    # Without a text these rows are small on the way, but each value takes memory of its own.
                    for _ in range(50 if plan["size"] == 0 else 1000000):
                        part = framed([row] * 1000, turn)
                        turn += 1000
                        wire[0].sendall(part)
                    self.send(wire[0], framed([b"\xfe\0\0\2\0"], turn))
                    return
                if binary and values != plan["values"]: self.wrong(f"the program has sent the values {values} instead of {plan['values']}"[:600])
                raw = framed(plan["tables"][index].payloads(status, binary), turn)
                if index in plan["damage"]: self.spoiled(wire[0], raw)
                self.send(wire[0], raw)
                continue
            # The other statements belong to transactions.
            if word == "begin": opened, waiting = True, []
            elif word == "commit":
                plan["done"] += waiting
                opened, waiting = False, []
            elif word == "rollback": opened, waiting = False, []
            elif word in ("insert", "keep", "fail", "dead"):
                key = int(values[0])
                if word == "insert" and opened: waiting.append(key)
                if word == "insert" and not opened: plan["done"].append(key)
                # Such as a statement that changes a table, which confirms all before it.
                if word == "keep":
                    plan["done"] += waiting + [key]
                    opened, waiting = False, []
                if word == "fail": answer = problem(1062, "23000", f"Duplicate entry {key}")
                if word == "dead": answer, opened, waiting = problem(1213, "40001", "Deadlock found"), False, []
            else: self.wrong(f"the program has sent {sent[:80]}")
            self.send(wire[0], framed([answer or agreed(2 + opened, int(word in ("insert", "keep")), int(values[0]) if word in ("insert", "keep") else 0)], turn))


ONE = type("One", (), {"columns": [("x", words(253))]})
ENDED = "-an earlier error has ended this transaction on the server, so nothing else runs in it. Send rollback, then begin again"


def session(rng):
    """Random statements of a transaction, with what the program has to be told and what has to stay."""
    state, waiting, done, statements, results = "idle", [], [], [], []
    for key in range(1, rng.randint(2, 14)):
        word = rng.choice(["begin", "begin", "commit", "commit", "rollback", "insert", "insert", "insert", "insert", "fail", "dead", "keep"])
        statements.append((rng.choice(["", "", " \n", "/* a */ ", "-- b\n # c\n/**/"]) + word, []) if word in ("begin", "commit", "rollback") else (word + " ?", [str(key)]))
        if state == "ended" and word != "rollback":
            results.append(ENDED)
            continue
        if word == "begin": state, waiting = "open", []
        if word in ("commit", "keep"): done, waiting = done + waiting + [key] * (word == "keep"), []
        if word in ("commit", "keep", "rollback"): state, waiting = "idle", []
        if word == "insert": (waiting if state == "open" else done).append(key)
        if word == "fail": results.append(f"-1062 23000 Duplicate entry {key}")
        elif word == "dead":
            results.append("-1213 40001 Deadlock found")
            if state == "open": state = "ended"
        else: results.append("+" + json.dumps({"columns": [], "rows": [], "affected": int(word in ("insert", "keep")), "lastId": key if word in ("insert", "keep") else 0, "open": state == "open"}, separators=(",", ":")))
    return statements, results, done


def calls(number, seed, end, path, folder):
    rng = random.Random(f"{seed}/{number}")
    server = Server(random.Random(f"{seed}/{number}/server"), folder, number)
    program, turn, spoiled, user, place = None, 0, True, "", ""
    while time.time() < end and len(failures) < 12:
        # The connections of earlier users stay open as long as the program runs.
        if turn % 300 == 0:
            if program: program.end()
            program = Program(path)
            spoiled = True
        turn += 1
        kind = rng.choice(["texts", "texts", "records", "session"])
        tables = [Table(rng, kind == "records") for _ in range(rng.choice([1, 1, 2, 5]))]
        damage = {i for i in range(len(tables)) if rng.random() < .5} if kind != "session" and rng.random() < .5 else set()
        # A new user means a new connection with a login of its own.
        fresh = spoiled or rng.random() < .3
        way, evil, spoil = "", "", 0
        if fresh:
            user, place = f"u{turn}", rng.choice(["tcp", "tcp", "socket", "tls"] if rng.random() < .3 else ["tcp", "socket"])
            way = rng.choice([w for w in FINE if place != "tcp" or "full" not in w])
            if rng.random() < .25: way = rng.choice([w for w in EVIL if (w != "spy" or place == "tcp") and (w != "again" or place != "tcp") and (w not in ("bare", "early") or place == "tls")])
            elif rng.random() < .2 and way != "refused": spoil = rng.choice([1, 2, 3])
        if not damage and not spoil and way not in EVIL and way != "refused" and kind == "texts" and rng.random() < .1:
            evil = rng.choice(["hang", "file", "several", "flood", "more", "numbers", "tail", "set", "stuck"])
            tables = tables[:1]
        values = rng.choice([[], [], ["one"], ["ä;'", None, ""], [rng.choice([None, *WORDS]) for _ in range(rng.choice([7, 8, 9, 300]))]])
        check = not values and not evil and rng.random() < .3
        statements = [(("check" if check else "select") + f" {i}" + " ?" * len(values), values) for i in range(len(tables))]
        # More statements than a connection keeps, and some of them once more.
        if not evil and not damage and kind == "texts" and rng.random() < .03:
            tables = tables[:1] * 200
            statements = [(f"select {i} /* {rng.randrange(150)} */", []) for i in range(200)]
            values = []
        if evil == "set": statements.insert(0, ("set x = 1", []))
        if evil == "stuck": kind, statements = "session", [("begin", []), ("insert ?", ["1"])]
        wanted, done = [], []
        if kind == "session" and not evil: statements, wanted, done = session(rng)
        silent = bool(damage or spoil) and way not in EVIL and way != "refused" and rng.random() < .05
        spoiled = bool(damage or spoil or evil not in ("", "set", "stuck") or way in EVIL or way == "refused")
        plan = server.plan = {"tables": tables, "damage": damage, "way": way, "spoil": spoil, "secure": place == "tls", "user": user, "evil": evil, "silent": silent, "values": values,
                              "wrong": "", "login": "", "killed": [], "done": [], "pings": 0, "size": rng.choice([0, 1, 3000]), "hung": 0}
        millis = 100 if silent or evil == "hang" else 4000
        rest = {"socket": f"?socket={server.path}", "tls": f"?security=verify-full&roots={folder}/ca.pem", "tcp": ""}[place]
        host = "" if place == "socket" else f"127.0.0.1:{server.port}"
        where = f"seed {seed}/{number}, call {turn}, {kind} at {place}, login {way}, damage {sorted(damage)}, spoil {spoil}, {evil}"
        try: got = program.ask(f"mysql://{user}:{QUOTED}@{host}/shop{rest}", kind, statements, millis=millis, **({"maxRows": 1000 if plan["size"] else 1000000, "maxBytes": 1000000} if evil == "flood" else {}))
        except EOFError as error: return fail(f"{where}: {error}")
        results, name = got["results"], server.path if place == "socket" else host
        count("damaged answers", bool(damage or spoil))
        count("errors", sum(r.startswith("-") for r in results))
        if plan["wrong"]: fail(f"{where}: {plan['wrong']}")
        # A time-out may take a second longer to stop the statement. Each of the statements is a call of its own.
        if got["millis"] > (millis + 1200) * (1 if kind == "session" else len(statements)): fail(f"{where}: took {got['millis']} ms with a limit of {millis} ms")
        if way in EVIL:
            count("hostile logins")
            if way == "early":
                if any(not r.startswith("-TLS: ") for r in results): fail(f"{where}: {results}"[:900])
            elif any(r != f"-{EVIL[way]}: {name}" for r in results): fail(f"{where}: {results}"[:900])
            continue
        if way == "refused":
            if any(r != "-1045 28000 Access denied for ***" for r in results): fail(f"{where}: {results}"[:900])
            continue
        if evil:
            count("hostile answers")
            if evil in ("set", "stuck"):
                if len(results) != 2 or any(not r.startswith("+") for r in results[:1 + (evil == "stuck")]): fail(f"{where}: {results}"[:900])
                continue
            right = {"hang": f"-timed out after 100 ms: {name}", "file": f"-the server asks for a file of this machine, which it never gets. LOAD DATA LOCAL is not supported: {name}",
                     "several": f"-the server sends several results for one statement, expected one: {name}", "more": f"-{INVALID}: {name}", "numbers": f"-{INVALID}: {name}", "tail": f"-{INVALID}: {name}",
                     "flood": f"-the result has more than 1000 rows, which maxRows allows. Ask for fewer with LIMIT: {name}"}[evil]
            if evil == "flood" and plan["size"] != 1: right = f"-the result is larger than 1000000 bytes, which maxBytes allows. Ask for fewer rows with LIMIT: {name}"
            if results != [right]: fail(f"{where}: {results}"[:900])
            # On a busy machine the time may be over before the statement has come here, and then nothing is to be
            # stopped. Whoever cannot reach the server gives up after a second, and no sooner.
            if evil == "hang" and plan["killed"] != [plan["hung"]] and (plan["killed"] or plan["hung"] and got["millis"] < millis + 950): fail(f"{where}: the statement of session {plan['hung']} was to be stopped, and {plan['killed']} were, after {got['millis']} ms with a limit of {millis} ms")
            continue
        if spoil or damage: continue
        if kind == "session":
            count("transactions")
            if results != wanted: fail(f"{where}: {statements} gave {results} instead of {wanted}")
            if plan["done"] != done: fail(f"{where}: {statements} left {plan['done']} instead of {done}")
            continue
        for i, (table, result) in enumerate(zip(tables, results)):
            if fault := table.fault(result): fail(f"{where}: statement {i}: {fault}")
    if program: program.end()


def large(path, folder):
    """Values around the size at which a packet is split."""
    program, server = Program(path), Server(random.Random(1), folder, "large")
    # Around the sizes at which the packet with the value, or the one with the row, is full.
    for size in (*range(0xffffff - 28, 0xffffff - 7), 0xffffff + 1, 2 * 0xffffff - 25, 40000000):
        table = Table(random.Random(3), False)
        text = "x" * size
        table.columns, table.problem, table.affected, table.last, table.rows = [("x", words(253))], None, 1, 0, [[(data(text.encode()), text)]]
        plan = server.plan = {"tables": [table], "damage": (), "way": "native", "spoil": 0, "secure": False, "user": "big", "silent": False, "values": [text, None], "wrong": "", "login": "", "killed": [], "done": [], "pings": 0}
        got = program.ask(f"mysql://big:{QUOTED}@127.0.0.1:{server.port}/shop", "texts", [("select 0 ? ?", ["x", None])], times=size, millis=20000)["results"][0]
        count("large values")
        if plan["wrong"] or table.fault(got): fail(f"a value of {size} bytes: {plan['wrong']} {got[:200]}")
    program.end()


# Columns of real servers: the type, a function for values as they go in, and one that turns a value into what comes out.
def real_types(maria):
    def ints(low, high): return lambda rng: str(rng.choice([low, high, 0, 1, rng.randint(low, high)]))
    def text(size): return lambda rng: "".join(rng.choice("aZ09 '\"\\%_\n\0äß€🙂") for _ in range(rng.randrange(size)))
    def stamp(year, last, digits):
        def make(rng):
            d = datetime.datetime(rng.randint(year, last), rng.randint(1, 12), rng.randint(1, 28), rng.randrange(24), rng.randrange(60), rng.randrange(60))
            return f"{d.year:04}-{d:%m-%d %H:%M:%S}" + (f".{rng.choice([0, rng.randrange(10 ** digits)]):0{digits}}" if digits else "")
        return make
    def spans(digits): return lambda rng: rng.choice(["", "-"]) + f"{rng.choice([0, 7, 23, 24, 99, 837]):02}:{rng.randrange(60):02}:{rng.randint(1, 59):02}" + (f".{rng.randrange(10 ** digits):0{digits}}" if digits else "")
    same = lambda v: v
    types = [("tinyint", ints(-128, 127), same), ("tinyint unsigned", ints(0, 255), same), ("smallint", ints(-32768, 32767), same), ("smallint unsigned", ints(0, 65535), same),
             ("mediumint", ints(-(1 << 23), (1 << 23) - 1), same), ("mediumint unsigned", ints(0, (1 << 24) - 1), same), ("int", ints(-(1 << 31), (1 << 31) - 1), same), ("int unsigned", ints(0, (1 << 32) - 1), same),
             ("bigint", ints(-(1 << 63), (1 << 63) - 1), same), ("bigint unsigned", ints(0, (1 << 64) - 1), same), ("bool", ints(0, 1), same),
             ("decimal(65,30)", lambda rng: f"{rng.choice(['', '-'])}{rng.randrange(1, 10 ** rng.randint(1, 35))}.{rng.randrange(10 ** 30):030}", same), ("decimal(5,0)", ints(-99999, 99999), same),
             ("float", lambda rng: repr(struct.unpack("<f", single(rng)[0])[0]), "float"), ("double", lambda rng: double(rng)[1], "double"),
             ("date", lambda rng: stamp(1000, 9999, 0)(rng)[:10], same), ("datetime", stamp(1000, 9999, 0), same), ("datetime(3)", stamp(1000, 9999, 3), same), ("datetime(6)", stamp(1000, 9999, 6), same),
             ("timestamp null", stamp(1971, 2037, 0), same), ("timestamp(6) null", stamp(1971, 2037, 6), same), ("time", spans(0), same), ("time(6)", spans(6), same),
             ("year", lambda rng: str(rng.randint(1901, 2155)), same), ("enum('a','bé','c')", lambda rng: rng.choice(["a", "bé", "c"]), same), ("set('a','bé','c')", lambda rng: rng.choice(["", "a", "a,bé", "bé,c"]), same),
             ("varchar(200)", text(200), same), ("char(50)", lambda rng: text(50)(rng).rstrip(" "), same), ("text", text(3000), same), ("longtext", text(90000), same), ("varchar(50) character set latin1", lambda rng: rng.choice(["ä", "ß", "abc"]), same),
             ("json", lambda rng: json.dumps({"a": [rng.randrange(9), None, "é\"\\"]}, ensure_ascii=False), "json")]
    binary = lambda size: lambda rng: base64.b64encode(rng.randbytes(rng.choice([0, 1, size]))).decode()
    types += [("varbinary(300)", binary(300), "bytes"), ("blob", binary(60000), "bytes"), ("longblob", binary(300), "bytes"), ("binary(16)", lambda rng: base64.b64encode(rng.randbytes(16)).decode(), "bytes")]
    types += [("bit(1)", ints(0, 1), "bits"), ("bit(64)", ints(0, (1 << 64) - 1), "bits")]
    if maria: types += [("uuid", lambda rng: str(__import__("uuid").UUID(bytes=rng.randbytes(16), version=4)), same), ("inet6", lambda rng: "2001:db8::" + str(rng.randint(1, 99)), same)]
    return types


def real_values(own, program, url, rng, end):
    """Values of every type go in through the module and come out through it and through the client of the server."""
    types = real_types(own.maria)
    own.sql("create table kinds (id int primary key, " + ", ".join(f"c{i} {name}" for i, (name, _, _) in enumerate(types)) + ") row_format=dynamic", "test")
    marks = {"bytes": "from_base64(?)", "bits": "cast(? as decimal(20))"}
    insert = "insert into kinds values (?, " + ", ".join(marks.get(form, "?") if isinstance(form, str) else "?" for _, _, form in types) + ")"
    id = 0
    while time.time() < end and not failures:
        rows = []
        for _ in range(20):
            id += 1
            rows.append([str(id)] + [None if rng.random() < .1 else make(rng) for _, make, _ in types])
        for got in program.ask(url, "texts", [(insert, row) for row in rows])["results"]:
            if not got.startswith("+") or json.loads(got[1:])["affected"] != 1: return fail(f"an insert gave {got[:600]}")
        # The same through the text protocol of another client, in hexadecimal digits.
        forms = {"bytes": "hex(c{0})", "bits": "hex(cast(c{0}+0 as char))", "float": "hex(cast(cast(c{0} as double) as char))"}
        lines = own.sql(f"select {', '.join(forms.get(form, 'hex(cast(c{0} as char))').format(i) if isinstance(form, str) else f'hex(cast(c{i} as char))' for i, (_, _, form) in enumerate(types))} from kinds where id > {id - 20} order by id".replace("select ", "set time_zone='+00:00'; select ", 1), "test")
        for values in ([str(id - 20)], []):
            got = program.ask(url, "texts", [("select * from kinds where id > " + ("?" if values else str(id - 20)) + " order by id", values)])["results"][0]
            if not got.startswith("+"): return fail(f"a select gave {got[:600]}")
            found = json.loads(got[1:])["rows"]
            if len(found) != 20: return fail(f"{len(found)} rows instead of 20")
            for row, line, plain in zip(rows, found, lines):
                for i, ((name, _, form), sent, came, other) in enumerate(zip(types, row[1:], line[1:], plain.split("\t"))):
                    count("real values")
                    other = None if other == "NULL" else bytes.fromhex(other)
                    if sent is None or came is None or other is None: right = sent is None and came is None and other is None
                    elif form == "float": right = struct.pack("<f", float(sent)) == struct.pack("<f", float(came)) == struct.pack("<f", float(other))
                    # The other client gets one digit less than such a number needs.
                    elif form == "double": right = float(sent) == float(came) and math.isclose(float(came), float(other), rel_tol=1e-14)
                    elif form == "json": right = json.loads(sent) == json.loads(came) and came == other.decode()
                    elif form == "bytes": right = sent == came and base64.b64decode(came) == other
                    else: right = sent == came == other.decode()
                    if not right: return fail(f"{name}: sent {sent!r}, the program got {came!r}, the other client {other!r}"[:900])


def real_logins(own, program):
    ca = f"roots={own.folder}/ca.pem"
    ways = {"plain": "", "off": "?security=disable", "full": f"?security=verify-full&{ca}", "ca": f"?security=verify-ca&{ca}", "socket": f"?socket={own.socket}"}
    def told(user, way, password=QUOTED, database="test"):
        host = "" if way == "socket" else f"127.0.0.1:{own.port}"
        # A new number of connections is no new pool, so a new program sees every login.
        one = Program(program)
        got = one.ask(f"mysql://{user}:{password}@{host}/{database}{ways[way]}", "texts", [("select current_user(), database(), @@character_set_client, @@time_zone", [])])["results"][0]
        one.end()
        count("real logins")
        return got
    # At first the server has to see the password of this user.
    if not own.maria:
        for way in ("plain", "off"):
            got = told("late", way)
            if not got.startswith("-" + UNSEEN): fail(f"the first login without TLS gave {got}")
        if not told("late", "socket").startswith("+") or not told("late", "plain").startswith("+"): fail("the login behind the one at the socket failed")
        own.sql("flush privileges")
    for user in own.users:
        for way in ("full", "ca", "socket", "plain", "off"):
            got = told(user, way)
            if not got.startswith("+") or json.loads(got[1:])["rows"] != [[f"{user}@%", "test", "utf8mb4", "+00:00"]]: fail(f"{user} at {way}: {got}")
            got = told(user, way, "wrong")
            if not got.startswith("-1045 28000 Access denied for user") and not (way in ("plain", "off") and got.startswith("-" + UNSEEN)): fail(f"{user} at {way} with a wrong password: {got}")
        if (got := told(user, "full", database="nowhere")) != "-1049 42000 Unknown database 'nowhere'": fail(f"an unknown database: {got}")
    if not (got := told("nobody", "plain", "")).startswith("+"): fail(f"a user without a password: {got}")
    if not told("nobody", "full", "x").startswith("-1045 28000"): fail("a password for a user without one was right")
    ways["full"] = "?security=verify-full"
    if not (got := told(own.users[0], "full")).startswith('-TLS: unknown certificate authority "test authority"'): fail(f"an unknown authority: {got}")


def real_limits(own, program, url):
    def ask(sql, values=(), **more): return program.ask(url, more.pop("kind", "texts"), [(sql, list(values))], **more)
    def expect(what, got, start):
        if not got["results"][0].startswith(start): fail(f"{what}: {got['results'][0][:400]}")
    for sql, values in (("select sleep(20)", []), ("select sleep(?)", ["20"]), ("select benchmark(100000000000, md5('a'))", [])):
        got = ask(sql, values, millis=300)
        expect(sql, got, "-timed out after 300 ms: ")
        if got["millis"] > 1500: fail(f"{sql} took {got['millis']} ms")
        for _ in range(50):
            left = own.sql("select count(*) from information_schema.processlist where user <> 'root' and (info like '%sleep(%' or info like '%benchmark(%')")
            if left == ["0"]: break
            time.sleep(.1)
        else: fail(f"{sql} goes on after its time limit")
    expect("two statements", ask("select 1; select 2"), "-1064 42000 ")
    expect("a file", ask(f"load data local infile '{own.folder}/names' into table kinds"), "-")
    if "1148" not in (got := ask(f"load data local infile '{own.folder}/names' into table kinds")["results"][0]) and "3948" not in got and "4166" not in got: fail(f"a file: {got}")
    expect("too few values", ask("select ?, ?", ["1"]), "-the statement has 2 question marks for values, found 1 values")
    expect("too many values", ask("select ?", ["1", "2"]), "-the statement has 1 question marks for values, found 2 values")
    expect("a limit", ask("select 1 union select 2 limit ?", ["1"]), '+{"columns":["1"],"rows":[["1"]]')
    expect("a large number", ask("select id from bigs where id = ?", ["9007199254740993"]), '+{"columns":["id"],"rows":[["9007199254740993"]]')
    expect("an open transaction", ask("begin"), "-a transaction needs mysqlBegin and mysqlQueryOn")
    expect("maxRows", ask("select a.id from bigs a, bigs b, bigs c, bigs d", maxRows=10), "-the result has more than 10 rows")
    expect("a changed database", ask("use mysql"), "+")
    expect("the database afterwards", ask("select database()"), '+{"columns":["database()"],"rows":[["test"]]')
    expect("an error of a procedure", ask("call broken()"), "-1062 23000 ")
    expect("the rest of its transaction", ask("select count(*) as n from log where name = 'broken'"), '+{"columns":["n"],"rows":[["0"]]')
    for size in (1000, 0xffffff - 40, 0xffffff, 20000000, 40000000):
        text = "x" * size
        got = program.ask(url, "texts", [("select ? as v, length(?) as n", ["x", "ab"])], times=size, millis=30000)["results"][0]
        if json.loads(got[1:] if got[0] == "+" else "{}").get("rows") != [[text, "2"]]: fail(f"a value of {size} bytes came back as {got[:200]}")
        count("large values")
    got = ask("select length(?), ?", ["x", None], times=70000000, millis=30000)["results"][0]
    if not got.startswith("-"): fail(f"a value above max_allowed_packet gave {got[:200]}")
    print(f"a value that is too large: {got}")
    expect("behind a value that was too large", ask("select 1"), "+")
    print(f"{own.program.name}: {ask('select ? + 1', ['5'], kind='speed')['results'][0]} statements per second on one connection")


def real_transfers(own, path, url, seed, end):
    """Several programs move money between few accounts, so that they wait for each other and run into deadlocks.
    Connections are killed on the way. Whoever is told that a transaction was committed must find all of it."""
    accounts, stop, sums, kept = 4, [False], collections.Counter(), {}
    def work(number):
        rng, program = random.Random(f"{seed}/transfer/{number}"), Program(path)
        turn = 0
        while not stop[0]:
            turn += 1
            name, (a, b, c), cents = f"{number}-{turn}", rng.sample(range(1, accounts + 1), 3), rng.randint(1, 50)
            steps = [("begin", []), ("insert into log (name) values (?)", [name])]
            steps += [("update accounts set cents = cents - ? where id = ?", [str(cents), str(a)]), ("update accounts set cents = cents + ? where id = ?", [str(cents), str(b)]), ("update accounts set cents = cents + 0 where id = ?", [str(c)])]
            # The errors do not matter to this program, which is wrong. The module must not say that all went well then.
            if rng.random() < .2: steps.insert(2, ("insert into log (name) values (?)", ["once"]))
            steps.append((rng.choice(["commit", "commit", "commit", "rollback", "select 1"]), []))
            got = program.ask(url, "session", steps, connections=3)["results"]
            count("real transactions")
            for r in got:
                if r.startswith("-"):
                    with lock: sums[" ".join(r[1:].split()[:3])] += 1
            if len(got) < len(steps): continue
            fine = got[-1].startswith("+") and steps[-1][0] == "commit"
            lost = [i for i, r in enumerate(got) if r.startswith("-") and steps[i][1] != ["once"]]
            if fine:
                count("real commits")
                # Statements that failed alone, such as one that waited too long, are known to the program.
                kept[name] = not lost
            else: kept[name] = None if steps[-1][0] == "commit" and got[-1].startswith("-") else False
            if fine and lost: fail(f"a commit went well after {[got[i] for i in lost]}")
        program.end()
    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    for thread in threads: thread.start()
    rng = random.Random(f"{seed}/killer")
    while time.time() < end:
        time.sleep(rng.random() * .4)
        with contextlib.suppress(RuntimeError):
            ids = own.sql("select id from information_schema.processlist where user <> 'root' and user <> 'system user' and user <> 'event_scheduler'")
            if ids:
                own.sql(f"kill {rng.choice(ids)}")
                count("killed connections")
    stop[0] = True
    for thread in threads: thread.join()
    there = set(own.sql("select name from log", "test"))
    for name, state in kept.items():
        if state and name not in there: fail(f"transaction {name} was confirmed and is not there")
        if state is False and name in there: fail(f"transaction {name} was not confirmed and is there")
    if own.sql("select sum(cents) from accounts", "test") != [str(accounts * 1000)]: fail(f"the accounts hold {own.sql('select * from accounts', 'test')}")
    print("errors on the way:", dict(sums.most_common(8)))


def real(root, path, seed, seconds):
    with mysql_server.server(root) as own:
        own.sql("""create table bigs (id bigint primary key); insert into bigs values (9007199254740992), (9007199254740993), (9007199254740994);
            create table accounts (id int primary key, cents bigint not null) engine=innodb; insert into accounts values (1, 1000), (2, 1000), (3, 1000), (4, 1000);
            create table log (name varchar(50) primary key) engine=innodb; insert into log values ('once');
            create procedure broken() begin start transaction; insert into log values ('broken'); insert into log values ('once'); end""".replace("create procedure", "delimiter //\ncreate procedure") + "//", "test")
        real_logins(own, path)
        program, url = Program(path), own.url()
        real_values(own, program, own.url(rest=f"?security=verify-full&roots={own.folder}/ca.pem"), random.Random(seed), time.time() + seconds / 2)
        real_limits(own, program, url)
        real_transfers(own, path, url, seed, time.time() + seconds / 2)
        # A server that stops and comes back.
        ask = lambda: program.ask(url, "texts", [("select ?", ["1"])], millis=1000)["results"][0]
        for way in (signal.SIGTERM, signal.SIGKILL):
            if not ask().startswith("+"): fail("no answer in front of the restart")
            own.stop(way)
            if not (got := ask()).startswith("-"): fail(f"a server that is gone gave {got}")
            print(f"a server that is gone: {got}")
            own.start()
            if not own.maria: program.ask(own.url(rest=f"?socket={own.socket}"), "texts", [("select 1", [])])
            if not (got := ask()).startswith("+"): fail(f"after the restart: {got}")
        program.end()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--server", action="append", default=[], help="/ for an installed server, or a folder with unpacked packages")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="my") as folder:
        path = Path(folder) / "client"
        (Path(folder) / "client.duo").write_text(SOURCE)
        subprocess.run([os.environ.get("DUORYN", HERE.parent / "duoryn"), "build", Path(folder) / "client.duo", "-o", path], check=True, stdout=subprocess.DEVNULL)
        for root in args.server: real(root, path, args.seed, args.seconds)
        if not args.server:
            mysql_server.certificates(folder)
            large(path, folder)
            end = time.time() + args.seconds
            threads = [threading.Thread(target=calls, args=(i, args.seed, end, path, folder)) for i in range(4)]
            for thread in threads: thread.start()
            for thread in threads: thread.join()
    for failure in failures[:12]: print(failure)
    print(", ".join(f"{n} {name}" for name, n in counts.items()) + f", {len(failures)} failures")
    sys.stdout.flush()
    os._exit(bool(failures))


main()
