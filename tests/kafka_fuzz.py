"""Let the Kafka client talk to a server that this script plays, a right one and a wrong one.

The server keeps random records in batches as Kafka does: packed in every way,
with gaps, with transactions that were taken back, and with batches that begin
in front of the record that was asked for or are cut off at the end. It answers
in small pieces, moves partitions, shares out the group anew and refuses calls
for a while. The program has to read every record once and in its order, tell
the group how far it has come, and send records so that this script reads the
same ones. In a third of the runs the answers are damaged. The program then has
to end with a reason in time, or to give out right records only.

    python3 -B tests/kafka_fuzz.py --seconds 60 --seed 1
"""
import argparse
import base64
import collections
import gzip
import hashlib
import hmac
import json
from pathlib import Path
import random
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

import unpack_fuzz

HERE = Path(__file__).resolve().parent
SOURCE = '''use kafka
use crypto

record Item { topic: Text, key: Option<Text>, value: Text, partition: Int, offset: Int, at: Int, deleted: Bool, headers: List<Text> }
record Command { servers: Text, user: Text, password: Text, login: Text, group: Text, topics: List<Text>, send: List<Item>, gzip: Bool, batch: Int, count: Int, atOnce: Int, fromStart: Bool, millis: Int, most: Int, pause: Int }
record Answer { step: Text, problem: Text, items: List<Item>, calls: Int }

fn plain(text: Text) -> Bytes { return fromBase64(text).getOr(bytes(0)) }

fn item(r: KafkaRecord) -> Item {
    var headers = emptyList<Text>()
    for h in r.headers { headers.push(h.name) headers.push(base64(h.value)) }
    return Item { topic: r.topic, key: r.key.map(k => base64(k)), value: base64(r.value), partition: r.partition, offset: r.offset, at: r.at, deleted: r.deleted, headers: headers }
}

fn run(c: Command) -> Answer uses connect, files, clock, random {
    let s = Kafka { servers: c.servers, user: c.user, password: c.password, login: c.login, gzip: c.gzip, batchBytes: c.batch, timeoutMillis: 1200, atOnce: c.atOnce, fromStart: c.fromStart, awayMillis: 3000, maxBytes: c.most, connections: 2 }
    var a = Answer { step: "send", problem: "", items: [], calls: 0 }
    if c.send.len > 0 {
        var list = emptyList<KafkaRecord>()
        for i in c.send {
            var headers = emptyList<KafkaHeader>()
            for h in 0..i.headers.len / 2 { headers.push(KafkaHeader { name: i.headers[2 * h], value: plain(i.headers[2 * h + 1]) }) }
            list.push(KafkaRecord { topic: i.topic, key: i.key.map(k => plain(k)), value: plain(i.value), partition: i.partition, at: i.at, deleted: i.deleted, headers: headers })
        }
        match kafkaSend(s, list) { Ok(sent) { a.items = sent.map(r => item(r)) } Err(reason) { a.problem = reason } }
        return a
    }
    a.step = "listen"
    var k = match kafkaListen(s, c.group, c.topics) { Ok(opened) { opened } Err(reason) { a.problem = reason return a } }
    a.step = "next"
    let end = monotonicNanos() + c.millis * 1000000
    while a.items.len < c.count && monotonicNanos() < end {
        match kafkaNext(k, 200) { Ok(next) { k = next } Err(reason) { a.problem = reason return a } }
        if k.records.len > c.atOnce { a.problem = "too many at once" return a }
        for r in k.records { a.items.push(item(r)) }
        // Its next heartbeat is due then.
        if c.pause > 0 { sleepMillis(c.pause) }
        a.calls += 1
    }
    a.step = "close"
    match kafkaClose(k) { Ok(_done) {} Err(reason) { a.problem = reason } }
    return a
}

fn main() uses console, input, connect, files, clock, random {
    while true {
        match readLine(1073741824)? {
            Some(line) { print(match fromJson<Command>(line) { Ok(c) { toJson(run(c)) } Err(reason) { "cannot read " + reason } }) }
            None { return }
        }
    }
}
'''
VERSIONS = {0: 7, 1: 10, 2: 2, 3: 4, 8: 7, 9: 5, 10: 1, 11: 5, 12: 3, 13: 2, 14: 3, 17: 1, 36: 0}


def crc32c(data, table=[]):
    if not table:
        for i in range(256):
            for _ in range(8):
                i = i >> 1 ^ (0x82F63B78 if i & 1 else 0)
            table.append(i)
    c = 0xFFFFFFFF
    for byte in data:
        c = c >> 8 ^ table[(c ^ byte) & 255]
    return c ^ 0xFFFFFFFF


def small(value):
    value = value << 1 ^ value >> 63
    value &= (1 << 64) - 1
    out = b""
    while value > 127:
        out += bytes([128 | value & 127])
        value >>= 7
    return out + bytes([value])


def text(value):
    return struct.pack(">h", len(value)) + value if value is not None else b"\xff\xff"


def sized(value):
    return struct.pack(">i", len(value)) + value


def listed(items):
    return struct.pack(">i", len(items)) + b"".join(items)


class Reader:
    """Takes numbers and texts out of a message."""

    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        if n < 0 or self.at + n > len(self.data):
            raise ValueError("the message ends too early")
        self.at += n
        return self.data[self.at - n:self.at]

    def int(self, n):
        return int.from_bytes(self.take(n), "big", signed=True)

    def text(self):
        n = self.int(2)
        return None if n < 0 else self.take(n)

    def sized(self):
        n = self.int(4)
        return None if n < 0 else self.take(n)

    def list(self, one):
        return [one() for _ in range(self.int(4))]

    def small(self):
        value = shift = 0
        while True:
            byte = self.take(1)[0]
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value >> 1 ^ -(value & 1)

    def done(self):
        if self.at != len(self.data):
            raise ValueError("the message has %d bytes too many" % (len(self.data) - self.at))


def record(delta, time_delta, key, value, headers):
    one = b"\0" + small(time_delta) + small(delta)
    for part in (key, value):
        one += small(-1) if part is None else small(len(part)) + part
    one += small(len(headers)) + b"".join(small(len(n)) + n + (small(-1) if v is None else small(len(v)) + v) for n, v in headers)
    return small(len(one)) + one


def batch(r, base, items, producer=-1, flags=0, last=None, codec=None):
    """A batch as Kafka stores it, from items (delta, time, key, value, headers)."""
    first = items[0][1] if items else 0
    body = b"".join(record(d, t - first, k, v, h) for d, t, k, v, h in items)
    codec = r.choice([0, 0, 1, 2, 3, 4 if unpack_fuzz.zstd else 0]) if codec is None else codec
    body = {0: lambda: body, 1: lambda: gzip.compress(body), 2: lambda: unpack_fuzz.snappy(r, body), 3: lambda: unpack_fuzz.lz4(r, body), 4: lambda: unpack_fuzz.packed_zstd(r, body)}[codec]()
    last = items[-1][0] if last is None else last
    rest = struct.pack(">hiqqqhii", flags | codec, last, first, max([i[1] for i in items] or [0]), producer, 0 if producer >= 0 else -1, 0 if producer >= 0 else -1, len(items)) + body
    return struct.pack(">qiiBI", base, len(rest) + 9, 0, 2, crc32c(rest)) + rest


def unbatch(data):
    """The records of the one batch that a program sends."""
    m = Reader(data)
    base, size, _, magic, crc = m.int(8), m.int(4), m.int(4), m.int(1), m.int(4) & 0xFFFFFFFF
    if base != 0 or magic != 2 or size != len(data) - 12 or crc32c(data[21:]) != crc:
        raise ValueError("a wrong batch")
    flags, last, first, latest = m.int(2), m.int(4), m.int(8), m.int(8)
    if (m.int(8), m.int(2), m.int(4)) != (-1, -1, -1):
        raise ValueError("a wrong producer")
    count, body = m.int(4), data[m.at:]
    if flags not in (0, 1) or last != count - 1:
        raise ValueError("wrong flags or count")
    m, out = Reader(gzip.decompress(body) if flags else body), []
    for i in range(count):
        one = Reader(m.take(m.small()))
        if one.int(1) != 0:
            raise ValueError("wrong attributes")
        when, delta = first + one.small(), one.small()
        if delta != i or when > latest:
            raise ValueError("wrong place or time")
        key, value = [None if n < 0 else one.take(n) for n in [one.small()]][0], [None if n < 0 else one.take(n) for n in [one.small()]][0]
        headers = []
        for _ in range(one.small()):
            name = one.take(one.small())
            headers.append((name, one.take(one.small())))
        one.done()
        out.append((when, key, value, headers))
    m.done()
    return out


class Partition:
    def __init__(self, r, start):
        self.batches, self.right, self.end, self.start, self.taken = [], [], start, start, []
        self.leader, self.stored = r.choice([1, 2]), []

    def fill(self, r, name, index, count):
        """Random batches, and the list of the records that a reader has to get."""
        now, open_ones = 1700000000000, {}
        while count > 0:
            n = min(count, r.choice([1, 2, 10, 100]))
            count -= n
            deltas, d = [], 0
            for _ in range(n):
                deltas.append(d)
                d += 1 if r.random() < 0.95 else r.randrange(1, 5)
            items = []
            for d in deltas:
                now += r.randrange(-3, 50)
                items.append((d, now, None if r.random() < 0.3 else r.randbytes(r.randrange(8)), None if r.random() < 0.05 else r.randbytes(r.choice([0, 1, 20, 100, 3000 if r.random() < 0.1 else 5])), [(b"n\xc3\xbc%d" % i, r.choice([b"", b"x", None])) for i in range(r.choice([0, 0, 1, 3]))]))
            last = deltas[-1] + r.choice([0, 0, 0, 3])
            producer, flags = -1, 0
            if r.random() < 0.3:
                producer, flags = r.choice([7, 8, 9]), 16
                open_ones.setdefault(producer, (self.end, []))
            log_time = r.random() < 0.1
            base = self.end
            self.batches.append((base, base + last, batch(r, base, items, producer, flags | (8 if log_time else 0), last)))
            out = [(name, index, base + d, max(i[1] for i in items) if log_time else t, k, v or b"", v is None, h) for d, t, k, v, h in items]
            self.end = base + last + 1
            if producer >= 0:
                open_ones[producer][1].extend(out)
            self.right += out
            if r.random() < 0.3:
                self.finish(r, open_ones)
        while open_ones:
            self.finish(r, open_ones)
        self.right.sort(key=lambda x: x[2])

    def finish(self, r, open_ones):
        if not open_ones:
            return
        producer = r.choice(sorted(open_ones))
        first, out = open_ones.pop(producer)
        good = r.random() < 0.5
        self.batches.append((self.end, self.end, batch(r, self.end, [(0, 0, struct.pack(">hh", 0, 1 if good else 0), b"\0" * 6, [])], producer, 48, 0, 0)))
        if not good:
            self.taken.append((producer, first, self.end))
            gone = {x[2] for x in out}
            self.right = [x for x in self.right if x[2] not in gone]
        self.end += 1


class Cluster:
    def __init__(self, r, listeners):
        self.r, self.listeners, self.lock = r, listeners, threading.RLock()
        self.plan = None

    def start(self, plan):
        with self.lock:
            self.plan = plan
            plan.update(fault="", member=0, generation=0, joins=0, committed={}, beats=0, left=False, refused=0, damaged=0)

    def serve(self, node):
        while True:
            try:
                connection, _ = self.listeners[node].accept()
            except OSError:
                return
            threading.Thread(target=self.talk, args=(node, connection), daemon=True).start()

    def talk(self, node, connection):
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        plan, proved, step = self.plan, False, {}
        with connection, connection.makefile("rb") as stream:
            try:
                while True:
                    head = stream.read(4)
                    if len(head) < 4:
                        return
                    m = Reader(stream.read(int.from_bytes(head, "big")))
                    if self.plan is not plan:
                        # A connection that is kept from the run before, or its last question
                        before, plan = plan, self.plan
                        if any(before[k] != plan[k] for k in ("user", "password", "login")):
                            return
                    kind, version, number = m.int(2), m.int(2), m.int(4)
                    if m.text() != b"duoryn" or version != VERSIONS.get(kind):
                        raise ValueError("a wrong head: %d %d" % (kind, version))
                    if plan["user"] and not proved and kind not in (17, 36):
                        raise ValueError("a question without a login")
                    if kind in (17, 36):
                        answer, proved = self.login(plan, kind, m, step)
                    else:
                        with self.lock:
                            answer = getattr(self, "on%d" % kind)(plan, node, m)
                    m.done()
                    answer = sized(struct.pack(">i", number) + answer)
                    r = self.r
                    if plan["damage"] and r.random() < plan["damage"]:
                        plan["damaged"] += 1
                        answer = unpack_fuzz.damaged(r, answer)
                    if plan["cuts"] and r.random() < plan["cuts"]:
                        connection.sendall(answer[:r.randrange(len(answer) + 1)])
                        return
                    if len(answer) < 300 and r.random() < 0.3:
                        for i in range(0, len(answer), 7):
                            connection.sendall(answer[i:i + 7])
                    else:
                        half = r.randrange(len(answer) + 1)
                        connection.sendall(answer[:half])
                        connection.sendall(answer[half:])
            except OSError:
                pass
            except ValueError as error:
                plan["fault"] = plan["fault"] or str(error)

    def later(self, plan, codes):
        """A code for a trouble that passes, some times in a run"""
        if plan["refused"] < plan["refuses"] and self.r.random() < 0.3:
            plan["refused"] += 1
            return self.r.choice(codes)
        return 0

    def login(self, plan, kind, m, step):
        if kind == 17:
            name = m.text()
            return struct.pack(">h", 0 if name.decode() == plan["login"] else 33) + listed([text(b"PLAIN"), text(b"SCRAM-SHA-256"), text(b"SCRAM-SHA-512")]), False
        said = m.sized()
        good = lambda data, done: (struct.pack(">h", 0) + text(None) + sized(data), done)
        refuse = (struct.pack(">h", 58) + text(b"no") + sized(b""), False)
        if plan["login"] == "PLAIN":
            return good(b"", True) if said == b"\0" + plan["user"].encode() + b"\0" + plan["password"].encode() else refuse
        digest = "sha256" if plan["login"].endswith("256") else "sha512"
        mac = lambda key, data: hmac.new(key, data, digest).digest()
        if "first" not in step:
            step["first"] = said[3:]
            user, nonce = said[3:].split(b",r=")
            if said[:3] != b"n,," or user != b"n=" + plan["user"].replace("=", "=3D").replace(",", "=2C").encode():
                raise ValueError("a wrong first message " + repr(said))
            step["nonce"] = nonce + b"server"
            step["server"] = b"r=" + step["nonce"] + b",s=" + base64.b64encode(b"some salt") + b",i=50"
            return good(step["server"], False)
        bare, proof = said.rsplit(b",p=", 1)
        if bare != b"c=biws,r=" + step["nonce"]:
            raise ValueError("a wrong last message " + repr(said))
        salted = hashlib.pbkdf2_hmac(digest, plan["password"].encode(), b"some salt", 50)
        key = mac(salted, b"Client Key")
        everything = step["first"] + b"," + step["server"] + b"," + bare
        mine = bytes(a ^ b for a, b in zip(key, mac(hashlib.new(digest, key).digest(), everything)))
        if base64.b64decode(proof) != mine:
            return refuse
        return good(b"v=" + base64.b64encode(mac(mac(salted, b"Server Key"), everything)), True)

    def on3(self, plan, node, m):
        names, makes = m.list(m.text), m.int(1)
        if makes != (1 if plan["send"] else 0):
            raise ValueError("a wrong wish for new topics")
        topics = []
        for name in names:
            parts = plan["topics"].get(name.decode())
            code = self.later(plan, [3, 5]) if parts else 3
            rows = [struct.pack(">hiii", 0 if p.leader else 5, i, p.leader or -1, 0)[:10] + listed([struct.pack(">i", 1)]) + listed([]) for i, p in enumerate(parts or [])]
            self.r.shuffle(rows)
            topics.append(struct.pack(">h", code) + text(name) + b"\0" + listed(rows if not code else []))
        brokers = [struct.pack(">i", n) + text(b"127.0.0.1") + struct.pack(">i", self.listeners[n].getsockname()[1]) + text(None) for n in (1, 2)]
        return bytes(4) + listed(brokers) + text(b"x") + struct.pack(">i", 1) + listed(topics)

    def on0(self, plan, node, m):
        if m.text() is not None or m.int(2) != -1 or m.int(4) != 1200:
            raise ValueError("wrong wishes for sending")
        out = []
        for name, parts in m.list(lambda: (m.text(), m.list(lambda: (m.int(4), m.sized())))):
            rows = []
            for index, data in parts:
                p = plan["topics"][name.decode()][index]
                found = unbatch(data)
                code = 6 if p.leader != node else self.later(plan, [3, 5, 6, 19])
                if code == 6 and p.leader == node:
                    p.leader = 3 - node
                base = -1 if code else p.end
                if not code:
                    p.stored += [(p.end + i,) + x for i, x in enumerate(found)]
                    p.end += len(found)
                rows.append(struct.pack(">ihqqq", index, code, base, -1, 0))
            out.append(text(name) + listed(rows))
        return listed(out) + bytes(4)

    def on2(self, plan, node, m):
        if m.int(4) != -1 or m.int(1) != 1:
            raise ValueError("wrong wishes for places")
        out = []
        for name, parts in m.list(lambda: (m.text(), m.list(lambda: (m.int(4), m.int(8))))):
            rows = []
            for index, when in parts:
                p = plan["topics"][name.decode()][index]
                if when != (-2 if plan["from start"] else -1):
                    raise ValueError("a wrong time for a place")
                code = 6 if p.leader != node else self.later(plan, [6, 5])
                rows.append(struct.pack(">ihqq", index, code, -1, -1 if code else p.start if when == -2 else p.end))
            out.append(text(name) + listed(rows))
        return bytes(4) + listed(out)

    def on10(self, plan, node, m):
        if m.text() != b"g" or m.int(1) != 0:
            raise ValueError("a wrong group")
        code = self.later(plan, [15, 14])
        return bytes(4) + struct.pack(">h", code) + text(None) + struct.pack(">i", plan["home"]) + text(b"127.0.0.1") + struct.pack(">i", self.listeners[plan["home"]].getsockname()[1])

    def on11(self, plan, node, m):
        group, away, rebalance, member, instance, kind = m.text(), m.int(4), m.int(4), m.text(), m.text(), m.text()
        ways = m.list(lambda: (m.text(), m.sized()))
        if (group, away, rebalance, instance, kind) != (b"g", 3000, 3000, None, b"consumer") or [w[0] for w in ways] != [b"range"]:
            raise ValueError("a wrong wish to join")
        refused = lambda code, name: bytes(4) + struct.pack(">hi", code, -1) + text(b"") + text(b"") + text(name) + listed([])
        code = self.later(plan, [16, 15, 14, 27])
        if code:
            return refused(code, member)
        if member == b"":
            plan["member"] += 1
            return refused(79, b"m%d" % plan["member"])
        if member != b"m%d" % plan["member"]:
            return refused(25, b"")
        plan["generation"] += 1
        plan["joins"] += 1
        # Every second time another reader leads the group and there are two of them.
        leads = plan["leads"] or plan["joins"] % 2 == 1
        members = [text(member) + text(None) + sized(ways[0][1]), text(b"other") + text(None) + sized(struct.pack(">h", 0) + listed([text(n.encode()) for n in plan["topics"]]) + sized(b""))] if leads else []
        return bytes(4) + struct.pack(">hi", 0, plan["generation"]) + text(b"range") + text(member if leads else b"other") + text(member) + listed(members[:plan["readers"]])

    def on14(self, plan, node, m):
        group, generation, member, instance = m.text(), m.int(4), m.text(), m.text()
        shares = dict(m.list(lambda: (m.text(), m.sized())))
        code = 22 if generation != plan["generation"] else 25 if member != b"m%d" % plan["member"] else self.later(plan, [27, 16])
        if code:
            return bytes(4) + struct.pack(">h", code) + sized(b"")
        everything = {(n, i) for n, parts in plan["topics"].items() for i in range(len(parts))}
        if shares:
            given = []
            for data in shares.values():
                d = Reader(data)
                if d.int(2) != 0:
                    raise ValueError("a wrong version of a share")
                given += [(n.decode(), i) for n, some in d.list(lambda: (d.text(), d.list(lambda: d.int(4)))) for i in some]
                d.sized()
                d.done()
            if sorted(given) != sorted(everything):
                raise ValueError("the shares are not all partitions once: %r" % given)
        # In the end this reader gets everything, so that it can finish.
        mine = sorted(everything)
        plan["owned"] = set(mine)
        data = struct.pack(">h", 0) + listed([text(n.encode()) + listed([struct.pack(">i", i) for a, i in mine if a == n]) for n in sorted({a for a, _ in mine})]) + sized(b"")
        return bytes(4) + struct.pack(">h", 0) + sized(data)

    def on9(self, plan, node, m):
        if m.text() != b"g":
            raise ValueError("a wrong group")
        out, code = [], self.later(plan, [14, 16])
        for name, parts in m.list(lambda: (m.text(), m.list(lambda: m.int(4)))):
            out.append(text(name) + listed([struct.pack(">iqi", i, plan["committed"].get((name.decode(), i), -1), -1) + text(b"") + struct.pack(">h", 0) for i in parts]))
        return bytes(4) + listed(out) + struct.pack(">h", code)

    def on12(self, plan, node, m):
        group, generation, member, instance = m.text(), m.int(4), m.text(), m.text()
        plan["beats"] += 1
        # A slow reader still has records at hand when its group moves to another server.
        code = 22 if generation != plan["generation"] else 16 if plan["slow"] and plan["beats"] % 2 else self.later(plan, [27, 16, 25, 22])
        if code == 25:
            plan["member"] += 1
        return bytes(4) + struct.pack(">h", code)

    def on13(self, plan, node, m):
        plan["left"] = (m.text(), m.text()) == (b"g", b"m%d" % plan["member"])
        return bytes(4) + struct.pack(">h", 0)

    def on8(self, plan, node, m):
        group, generation, member, instance = m.text(), m.int(4), m.text(), m.text()
        code = 22 if generation != plan["generation"] else self.later(plan, [16, 14, 27 if plan["repeats"] else 16])
        out = []
        for name, parts in m.list(lambda: (m.text(), m.list(lambda: (m.int(4), m.int(8), m.int(4), m.text())))):
            for index, offset, epoch, words in parts:
                if not code:
                    if offset < plan["committed"].get((name.decode(), index), 0):
                        raise ValueError("the group went back")
                    plan["committed"][name.decode(), index] = offset
            out.append(text(name) + listed([struct.pack(">ih", p[0], code) for p in parts]))
        return bytes(4) + listed(out)

    def on1(self, plan, node, m):
        replica, wait, least, most, isolation, session, epoch = m.int(4), m.int(4), m.int(4), m.int(4), m.int(1), m.int(4), m.int(4)
        if (replica, isolation, session, epoch, most) != (-1, 1, 0, -1, plan["most"]):
            raise ValueError("wrong wishes for reading")
        asked = m.list(lambda: (m.text(), m.list(lambda: (m.int(4), m.int(4), m.int(8), m.int(8), m.int(4)))))
        if m.int(4) != 0:
            raise ValueError("wrong wishes for reading")
        out, some, room = [], False, self.r.choice([1, 500, 5000, 100000])
        for name, parts in asked:
            rows = []
            for index, _, offset, _, _ in parts:
                p = plan["topics"][name.decode()][index]
                code = 6 if p.leader != node else self.later(plan, [6, 5, 3, 74])
                if code == 6 and p.leader == node:
                    p.leader = 3 - node
                if not code and not p.start <= offset <= p.end:
                    code = 1
                data = b""
                if not code:
                    for first, last, raw in p.batches:
                        if last < offset:
                            continue
                        if len(data) + len(raw) > room and data:
                            # Kafka cuts off where the room ends.
                            data += raw[:self.r.randrange(len(raw))]
                            break
                        data += raw
                some |= data != b"" or code != 0
                taken = [struct.pack(">qq", a, b) for a, b, end in p.taken if end >= offset]
                rows.append(struct.pack(">ihqqq", index, code, p.end, p.end, p.start) + (listed(taken) if taken or self.r.random() < 0.5 else b"\xff\xff\xff\xff") + sized(data))
            out.append(text(name) + listed(rows))
        if not some:
            self.lock.release()
            time.sleep(0.05)
            self.lock.acquire()
        return bytes(4) + struct.pack(">hi", 0, 0) + listed(out)


def once(r, program, cluster, counts):
    kind = r.choice(["send", "group", "group", "alone", "damage send", "damage group", "damage alone"])
    damage = kind.startswith("damage")
    topics = {"t%d" % i: [Partition(r, r.choice([0, 0, 100, 1 << 40])) for _ in range(r.choice([1, 2, 5]))] for i in range(r.choice([1, 1, 3]))}
    plan = {"topics": topics, "send": "send" in kind, "damage": r.choice([0.05, 0.3]) if damage else 0, "cuts": 0.03 if damage else 0, "from start": r.random() < 0.8, "refuses": r.choice([0, 0, 2, 4]), "home": r.choice([1, 2]), "leads": r.random() < 0.5, "readers": r.choice([1, 2]), "repeats": r.random() < 0.3,
            "login": r.choice(["PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"]), "user": r.choice(["", "", "ann", "a,b=c"]), "password": "p%d" % r.randrange(5), "most": 1 << 20}
    send, right = [], []
    if plan["send"]:
        for _ in range(r.choice([1, 3, 50, 1000])):
            name = r.choice(sorted(topics))
            key = None if r.random() < 0.3 else r.randbytes(r.randrange(10))
            gone = r.random() < 0.1
            send.append({"topic": name, "key": key, "value": b"" if gone else r.randbytes(r.choice([0, 5, 300])), "partition": r.randrange(len(topics[name])) if r.random() < 0.2 else -1, "offset": -1, "at": r.choice([0, 1700000000000 + r.randrange(1000)]), "deleted": gone, "headers": [("h%d" % i, b"v" * i) for i in range(r.choice([0, 0, 2]))]})
    else:
        for name, parts in topics.items():
            for index, p in enumerate(parts):
                p.fill(r, name, index, r.choice([0, 1, 5, 30, 300]))
                right += p.right if plan["from start"] else []
        r.random()
    slow = kind == "group" and 1 < len(right) <= 15
    plan["slow"] = slow
    code = lambda data: base64.b64encode(data).decode()
    cluster.start(plan)
    places = ["127.0.0.1:%d" % l.getsockname()[1] for l in cluster.listeners.values()]
    command = {"servers": r.choice([",".join(places), places[0], "127.0.0.1:1, " + places[1]]), "user": plan["user"], "password": plan["password"], "login": plan["login"], "group": "" if "alone" in kind else "g", "topics": sorted(topics), "gzip": r.random() < 0.3, "batch": r.choice([1, 500, 900000]), "count": max(1, len(right)), "pause": 220 * slow, "atOnce": 1 if slow else r.choice([1, 7, 500]) if len(right) < 100 else 500, "fromStart": plan["from start"], "millis": 6000 if right and not damage else 500, "most": plan["most"],
               "send": [dict(s, key=s["key"] and code(s["key"]) if s["key"] else "" if s["key"] == b"" else None, value=code(s["value"]), headers=[x for n, v in s["headers"] for x in (n, code(v))]) for s in send]}
    for s in command["send"]:
        if s["key"] is None:
            del s["key"]
    start = time.time()
    program.stdin.write(json.dumps(command) + "\n")
    program.stdin.flush()
    line = program.stdout.readline()
    took = time.time() - start

    def check(good, what):
        if not good:
            short = {k: v for k, v in command.items() if k != "send"}
            raise SystemExit("FAILED: %s\n%s" % (what, json.dumps({"kind": kind, "command": short, "sent": len(send), "right": len(right), "line": line[:300] + " ... " + line[-500:], "fault": plan["fault"], "plan": {k: str(plan[k])[:200] for k in ("refuses", "refused", "joins", "leads", "readers", "user", "login", "damaged", "committed")}}, indent=1)))
    check(line.startswith("{"), "no answer, the program ended with %s" % program.poll())
    answer = json.loads(line)
    counts[kind + (" ended" if answer["problem"] else " well")] += 1
    check(took < 20, "it took %.1f seconds" % took)
    if not damage:
        check(plan["fault"] == "", "the program broke a rule")
        check(answer["problem"] == "", "it ended with a reason")
    items = [(i["topic"], i["partition"], i["offset"], i["at"], None if i.get("key") is None else base64.b64decode(i["key"]), base64.b64decode(i["value"]), i["deleted"], [(i["headers"][k].encode(), base64.b64decode(i["headers"][k + 1])) for k in range(0, len(i["headers"]), 2)]) for i in answer["items"]]
    if plan["send"]:
        if answer["problem"]:
            return
        check(len(items) == len(send), "%d records came back" % len(items))
        stored = {(name, index, x[0]): x for name, parts in topics.items() for index, p in enumerate(parts) for x in p.stored}
        if not damage:
            check(len(stored) == len(send), "%d records are stored, expected %d" % (len(stored), len(send)))
        before = {}
        for s, i in zip(send, items):
            x = stored.get(i[:3])
            if damage and x is None:
                # The damage was in the number of the place itself.
                counts["wrong places"] += 1
                continue
            check(x is not None, "no record at %r" % (i[:3],))
            same = (x[2], x[3] or b"", x[3] is None, x[4]) == (s["key"], s["value"], s["deleted"], [(n.encode(), v) for n, v in s["headers"]]) and (s["at"] == 0 or x[1] == s["at"]) and s["partition"] in (-1, i[1])
            check(same or damage, "another record at %r" % (i[:3],))
            check(before.get(i[:2], -1) < i[2] or damage, "another order")
            before[i[:2]] = i[2]
        counts["records sent"] += len(send)
        return
    want = [x[:7] + ([(n, v or b"") for n, v in x[7]],) for x in right]
    if damage:
        # A checksum guards what stands in the batches.
        known = {x[:3]: x for x in want}
        for i in items:
            check(i[:3] in known and known[i[:3]] == i or not plan["from start"], "a wrong record %r" % (i,))
        return
    for name, parts in topics.items():
        for index in range(len(parts)):
            mine, theirs = [i for i in items if i[:2] == (name, index)], [x for x in want if x[:2] == (name, index)]
            if plan["repeats"]:
                # A record may come twice when the group was shared out anew in between.
                mine = [i for n, i in enumerate(mine) if i not in mine[:n]] if len(mine) > len(theirs) else mine
                check(mine == theirs[:len(mine)], "wrong records in %s/%d" % (name, index))
                continue
            check(mine == theirs, "expected %d records in %s/%d, found %d" % (len(theirs), name, index, len(mine)))
            if kind == "group" and plan["from start"] and theirs:
                check(theirs[-1][2] < plan["committed"].get((name, index), -1) <= parts[index].end, "the group does not know the last place of %s/%d" % (name, index))
    if kind == "group":
        check(plan["left"], "the program did not leave the group")
    counts["records read"] += len(items)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--compiler", default=str(HERE.parent / "duoryn"))
    options = p.parse_args()
    counts = collections.Counter()
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "client.duo"
        source.write_text(SOURCE)
        built = subprocess.run([options.compiler, "build", str(source), "-o", str(Path(folder) / "client")], capture_output=True, text=True)
        if built.returncode:
            sys.exit(built.stdout + built.stderr)
        cluster = Cluster(random.Random(options.seed), {n: socket.create_server(("127.0.0.1", 0)) for n in (1, 2)})
        for node in (1, 2):
            threading.Thread(target=cluster.serve, args=(node,), daemon=True).start()
        end, n, program = time.time() + options.seconds, 0, None
        while time.time() < end:
            seed = options.seed * 1000000 + n
            if n % 50 == 0:
                if program:
                    program.stdin.close()
                    program.wait(10)
                program = subprocess.Popen([str(Path(folder) / "client")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            cluster.r = random.Random(seed)
            try:
                once(random.Random(seed), program, cluster, counts)
            except SystemExit as error:
                program.kill()
                sys.exit("run %d of seed %d: %s" % (n, options.seed, error))
            n += 1
        program.stdin.close()
        program.wait(10)
    print("%d runs, 0 failed: %s" % (n, ", ".join("%s %d" % item for item in sorted(counts.items()))))


if __name__ == "__main__":
    main()
