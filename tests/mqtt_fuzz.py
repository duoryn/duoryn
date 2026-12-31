"""Let the MQTT client talk to servers that this script plays, right and wrong ones.

The server sends random messages and confirmations, cut into pieces at random
places, and in half of the runs with a few damaged bytes. A second reader in
this script goes through the same bytes by the rules of MQTT 3.1.1 and 5. The
program has to give out exactly the messages that this reader finds in front of
the first fault, to confirm each one that needs it, and to end with a reason in
time. What the program publishes has to arrive as it was sent. With mosquitto
installed, or named with --server, the program also sends random messages to
itself through this real server.

    python3 -B tests/mqtt_fuzz.py --seconds 60 --seed 1
"""
import argparse
import base64
import collections
import json
from pathlib import Path
import random
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
SOURCE = '''use mqtt
use crypto

record Sent { topic: Text, data: Text, quality: Int, retained: Bool, answerTo: Text, about: Text }
record Command { url: Text, version: Int, maxBytes: Int, inFlight: Int, listen: Bool, publish: List<Sent>, wait: Int }
record Seen { topic: Text, data: Text, quality: Int, retained: Bool, again: Bool, answerTo: Text, about: Text }
record Answer { step: Text, seen: List<Seen>, problem: Text }

fn run(c: Command) -> Answer uses connect, files, clock, random {
    var a = Answer { step: "open", seen: [], problem: "" }
    var m = match mqttOpen(MqttServer { url: c.url, name: "me", version: c.version, maxBytes: c.maxBytes, inFlight: c.inFlight, timeoutMillis: 700 }) { Ok(opened) { opened } Err(reason) { a.problem = reason; return a } }
    if c.listen {
        a.step = "listen"
        match mqttListen(m, ["a/#", "+/b"], 2) { Ok(next) { m = next } Err(reason) { a.problem = reason; return a } }
    }
    if c.publish.len > 0 {
        a.step = "publish"
        var list = emptyList<MqttMessage>()
        for s in c.publish { list.push(MqttMessage { topic: s.topic, data: fromBase64(s.data).getOr(bytes(0)), quality: s.quality, retained: s.retained, answerTo: s.answerTo, about: fromBase64(s.about).getOr(bytes(0)) }) }
        match mqttPublish(m, list) { Ok(next) { m = next } Err(reason) { a.problem = reason; return a } }
    }
    a.step = "next"
    while true {
        match mqttNext(m, c.wait) { Ok(next) { m = next } Err(reason) { a.problem = reason; return a } }
        match m.message {
            Some(s) { a.seen.push(Seen { topic: s.topic, data: base64(s.data), quality: s.quality, retained: s.retained, again: s.again, answerTo: s.answerTo, about: base64(s.about) }) }
            None { break }
        }
    }
    a.step = "close"
    match mqttClose(m) { Ok(_done) {} Err(reason) { a.problem = reason } }
    return a
}

fn main() uses console, input, connect, files, clock, random {
    while true {
        match readLine()? {
            Some(line) { print(match fromJson<Command>(line) { Ok(c) { toJson(run(c)) } Err(reason) { "cannot read " + reason } }) }
            None { return }
        }
    }
}
'''


class Wrong(Exception):
    pass


def number(value):
    out = b""
    while value > 127:
        out += bytes([128 + value % 128])
        value //= 128
    return out + bytes([value])


def packet(kind, body):
    return bytes([kind]) + number(len(body)) + body


def sized(data):
    return struct.pack(">H", len(data)) + data


def text(data):
    try:
        return data.decode()
    except UnicodeDecodeError:
        raise Wrong("text")


def properties(data, at):
    """The properties at a position as a list, and the position behind them."""
    if at == len(data):
        return [], at
    size = shift = 0
    for i in range(4):
        if at >= len(data):
            raise Wrong("size")
        byte = data[at]
        at += 1
        size |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            break
    else:
        raise Wrong("size")
    end = at + size
    if end > len(data):
        raise Wrong("size")
    found = []
    widths = {1: 1, 23: 1, 25: 1, 36: 1, 37: 1, 40: 1, 41: 1, 42: 1, 19: 2, 33: 2, 34: 2, 35: 2, 2: 4, 17: 4, 24: 4, 39: 4}
    while at < end:
        name = data[at]
        at += 1
        if name in widths:
            if at + widths[name] > end:
                raise Wrong("width")
            found.append((name, int.from_bytes(data[at:at + widths[name]], "big")))
            at += widths[name]
        elif name == 11:
            for i in range(4):
                if at >= end:
                    raise Wrong("width")
                at += 1
                if data[at - 1] < 128:
                    break
        elif name in (3, 8, 9, 18, 21, 22, 26, 28, 31, 38):
            for _ in range(2 if name == 38 else 1):
                if at + 2 > end:
                    raise Wrong("width")
                to = at + 2 + int.from_bytes(data[at:at + 2], "big")
                if to > end:
                    raise Wrong("width")
                found.append((name, data[at + 2:to]))
                at = to
        else:
            raise Wrong("name")
    return found, at


def packets(raw):
    """Whole packets as (first byte, body), then "part" or "size" for what follows."""
    at = 0
    while at < len(raw):
        size = shift = 0
        for i in range(1, 5):
            if at + i >= len(raw):
                yield "part", None
                return
            size |= (raw[at + i] & 127) << shift
            shift += 7
            if raw[at + i] < 128:
                break
        else:
            yield "size", None
            return
        start = at + i + 1
        if start + size > len(raw):
            yield "part", size
            return
        yield raw[at], raw[start:start + size]
        at = start + size


def reader(raw, version, most):
    """What a program sees in these bytes of a server: messages, confirmations that it owes, and whether they break a rule."""
    seen, owed, held = [], [], set()
    for first, body in packets(raw):
        if first == "part":
            return seen, owed, body is not None and body > most + 131072
        if first == "size" or len(body) > most + 131072:
            return seen, owed, True
        try:
            code = body[2] if version == 5 and len(body) > 2 else 0
            if first >> 4 == 3:
                quality = first >> 1 & 3
                if quality == 3 or len(body) < 2:
                    raise Wrong("quality")
                at = 2 + int.from_bytes(body[:2], "big")
                if at == 2 or at > len(body):
                    raise Wrong("topic")
                topic, mark = text(body[2:at]), 0
                if quality:
                    if at + 2 > len(body):
                        raise Wrong("mark")
                    mark = int.from_bytes(body[at:at + 2], "big")
                    at += 2
                    if mark == 0:
                        raise Wrong("mark")
                answer, about = "", b""
                if version == 5:
                    fields, at = properties(body, at)
                    for name, value in fields:
                        if name == 35:
                            raise Wrong("alias")
                        if name == 8:
                            answer = value
                        if name == 9:
                            about = value
                if len(body) - at > most:
                    raise Wrong("large")
                if quality == 2:
                    if mark in held:
                        continue
                    held.add(mark)
                seen.append((topic, body[at:], quality, bool(first & 1), first & 15 > 7, answer, about))
                if quality:
                    owed.append((quality, mark))
            elif first in (64, 80, 112):
                # Nothing of the program is on its way.
                if len(body) < 2 or body[:2] == b"\0\0":
                    raise Wrong("mark")
                if first == 80 and code < 128:
                    owed.append((3, int.from_bytes(body[:2], "big")))
            elif first == 98:
                if len(body) < 2 or body[:2] == b"\0\0":
                    raise Wrong("mark")
                held.discard(int.from_bytes(body[:2], "big"))
                owed.append((4, int.from_bytes(body[:2], "big")))
            elif first != 208:
                raise Wrong("kind")
        except Wrong:
            return seen, owed, True
    return seen, owed, False


class Server:
    """One connection of the program. It answers by the rules and sends `raw` once the program listens."""

    def __init__(self, connection, plan):
        self.connection, self.plan, self.buffer = connection, plan, b""
        self.got, self.confirmed, self.fault, self.ended = [], [], "", False
        connection.settimeout(5)
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def packet(self):
        while True:
            for first, body in packets(self.buffer):
                if first == "size":
                    raise Wrong("the program sent a wrong size")
                if first == "part":
                    break
                self.buffer = self.buffer[len(packet(first, body)):]
                return first, body
            data = self.connection.recv(1 << 20)
            if not data:
                return None, None
            self.buffer += data

    def send(self, data):
        r = self.plan["random"]
        while data:
            size = r.choice([1, 2, 3, 7, 50, 1000, len(data)]) if len(data) < 3000 else r.randrange(1000, len(data) + 1)
            self.connection.sendall(data[:size])
            data = data[size:]
            if r.random() < 0.1:
                time.sleep(0.002)

    def run(self):
        try:
            self.talk()
        except (OSError, Wrong) as error:
            self.fault = self.fault or (str(error) if isinstance(error, Wrong) else "")
        finally:
            self.connection.close()

    def talk(self):
        plan = self.plan
        version = plan["version"]
        first, body = self.packet()
        flags = 2
        if first != 16 or body[:8] != b"\0\4MQTT" + bytes([version, flags]):
            raise Wrong("greeting " + repr((first, body)))
        greeting = b"\0\0"
        if version == 5:
            limit = b"\x21" + struct.pack(">H", plan["room"])
            greeting += number(len(limit)) + limit
        first_part = packet(32, greeting)
        if plan["greeting"] is not None:
            self.connection.sendall(plan["greeting"])
            self.connection.shutdown(socket.SHUT_WR)
            while self.connection.recv(65536):
                pass
            return
        if plan["listen"]:
            self.connection.sendall(first_part)
            first, body = self.packet()
            want = body[:2] + (b"\0" if version == 5 else b"") + sized(b"a/#") + b"\2" + sized(b"+/b") + b"\2"
            if first != 130 or body != want:
                raise Wrong("subscribe " + repr((first, body)))
            first_part = packet(144, body[:2] + (b"\0" if version == 5 else b"") + b"\1\2")
        # The messages may come in one piece with the answer.
        self.send(first_part + plan["raw"])
        if plan["ends"]:
            self.connection.shutdown(socket.SHUT_WR)
        flight, open_marks = 0, {}
        while True:
            first, body = self.packet()
            if first is None:
                return
            if first == 224:
                self.ended = True
            elif first >> 4 == 3:
                quality, at = first >> 1 & 3, 2 + int.from_bytes(body[:2], "big")
                topic, mark = body[2:at].decode(), None
                if quality:
                    mark, at = body[at:at + 2], at + 2
                    if mark in open_marks or mark == b"\0\0":
                        raise Wrong("the program used a number twice")
                    open_marks[mark] = quality
                    if len(open_marks) > plan["room"]:
                        raise Wrong("too many on their way: %d of %d" % (len(open_marks), plan["room"]))
                fields = []
                if version == 5:
                    fields, at = properties(body, at)
                fields = dict(fields)
                self.got.append((topic, body[at:], quality, bool(first & 1), fields.get(8, b"").decode(), fields.get(9, b"")))
                if quality == 1:
                    plan["late"].append((64, mark))
                if quality == 2:
                    plan["late"].append((80, mark))
            elif first == 98:
                if open_marks.get(body[:2]) == 2:
                    plan["late"].append((112, body[:2]))
                elif plan["raw"]:
                    # The answer to a PUBREC for a message of an earlier connection
                    self.confirmed.append((3, int.from_bytes(body[:2], "big")))
                else:
                    raise Wrong("PUBREL without a message")
            elif first in (64, 80, 112):
                self.confirmed.append(({64: 1, 80: 2, 112: 4}[first], int.from_bytes(body[:2], "big")))
            elif first != 192:
                raise Wrong("packet " + repr((first, body)))
            # Confirm several at once, in another order
            late = plan["late"]
            if late and (len(late) >= plan["bunch"] or not self.buffer):
                plan["random"].shuffle(late)
                out = b""
                for kind, mark in late:
                    code = plan["random"].choice([b"", b"\0", b"\x10", b"\x10\0"]) if version == 5 else b""
                    if version == 5 and kind != 112 and plan["random"].random() < plan["refuses"]:
                        code, plan["refused"] = plan["random"].choice([b"\x87", b"\x97\0", b"\x80\x06\x1f\0\3why"]), True
                    if kind != 80 or code[:1] > b"\x7f":
                        del open_marks[mark]
                    out += packet(kind, mark + code)
                late.clear()
                self.send(out)


def word(r):
    return "".join(r.choice("abcxyz/ä€😀 ") for _ in range(r.randrange(1, 12)))


def made(r, version, most):
    """The bytes of some packets."""
    raw, marks = b"", 0
    for _ in range(r.choice([0, 1, 2, 5, 20, 60])):
        what = r.random()
        if what < 0.8:
            quality = r.choice([0, 0, 1, 2])
            body = sized(word(r).encode())
            if quality:
                marks += 1
                body += struct.pack(">H", marks if r.random() < 0.95 else r.randrange(1, 5))
            if version == 5:
                fields = b""
                if r.random() < 0.3:
                    fields += b"\x08" + sized(word(r).encode())
                if r.random() < 0.3:
                    fields += b"\x09" + sized(r.randbytes(r.randrange(0, 200)))
                if r.random() < 0.3:
                    fields += r.choice([b"\x01\x01", b"\x02\0\0\0\x09", b"\x0b\x05", b"\x0b\x80\x01", b"\x26" + sized(b"a") + sized("ü".encode()), b"\x03" + sized(b"text/plain")])
                body += number(len(fields)) + fields
            body += r.randbytes(r.choice([0, 1, 5, 100, 126, 128, 5000, most, most if r.random() < 0.9 else most + 1]))
            raw += packet(48 + 2 * quality + r.choice([0, 0, 1]) + (8 if quality and r.random() < 0.2 else 0), body)
        elif what < 0.9:
            raw += packet(98, struct.pack(">H", r.randrange(1, 40)) + (r.choice([b"", b"\0", b"\0\0"]) if version == 5 else b""))
        elif what < 0.95:
            raw += packet(208, b"")
        else:
            raw += packet(r.choice([64, 80, 112]), struct.pack(">H", r.randrange(1, 40)) + (r.choice([b"", b"\0", b"\x92", b"\x92\0"]) if version == 5 else b""))
    return raw


def damaged(r, raw):
    raw = bytearray(raw)
    for _ in range(r.choice([1, 1, 2, 5])):
        if not raw:
            break
        at = r.randrange(len(raw)) if r.random() < 0.5 else r.randrange(min(len(raw), 40))
        what = r.randrange(5)
        if what == 0:
            raw[at] = r.randrange(256)
        elif what == 1:
            raw[at] ^= 1 << r.randrange(8)
        elif what == 2:
            del raw[at:at + r.randrange(1, 5)]
        elif what == 3:
            raw[at:at] = r.randbytes(r.randrange(1, 5))
        else:
            del raw[at:]
    return bytes(raw)


def once(r, program, listener, counts):
    version = r.choice([4, 5])
    most = r.choice([100, 1000, 30000, 300000])
    plan = {"version": version, "random": random.Random(r.random()), "listen": r.random() < 0.7, "raw": b"", "ends": False, "greeting": None, "late": [], "bunch": r.choice([1, 3, 50]), "room": 20, "refuses": r.choice([0, 0, 0.02, 0.5]), "refused": False}
    asked = r.choice([0, 0, 1, 7, 20])
    if version == 5:
        plan["room"] = r.choice([1, 2, 5, 100, 65535])
    publish = []
    kind = r.choice(["right", "right", "damaged", "damaged", "publish", "publish", "greeting"])
    if kind in ("right", "damaged"):
        plan["raw"] = made(r, version, most)
        plan["ends"] = r.random() < 0.5
        if kind == "damaged":
            plan["raw"], plan["ends"] = damaged(r, plan["raw"]), True
    elif kind == "publish":
        for _ in range(r.choice([1, 2, 10, 100])):
            publish.append({"topic": word(r), "data": r.randbytes(r.choice([0, 1, 100, 127, 128, 20000, 300000 if r.random() < 0.1 else 3])), "quality": r.randrange(3), "retained": r.random() < 0.2, "answerTo": word(r) if version == 5 and r.random() < 0.3 else "", "about": r.randbytes(r.randrange(0, 50)) if version == 5 and r.random() < 0.3 else b""})
    else:
        limit = b"\x21\0\5"
        whole = packet(32, b"\0" + r.choice([b"\0", b"\0", b"\x87", b"\5"]) + (number(len(limit)) + limit if version == 5 else b""))
        plan["greeting"] = damaged(r, whole)
        plan["listen"] = False
    code = lambda data: base64.b64encode(data).decode()
    command = {"url": "mqtt://127.0.0.1:%d" % listener.getsockname()[1], "version": version, "maxBytes": most, "inFlight": asked if version == 5 else asked and min(asked, 20), "listen": plan["listen"], "publish": [dict(m, data=code(m["data"]), about=code(m["about"])) for m in publish], "wait": 60 if kind == "right" else 300}
    if asked and version == 5:
        plan["room"] = min(plan["room"], asked)
    start = time.time()
    program.stdin.write(json.dumps(command) + "\n")
    program.stdin.flush()
    connection, _ = listener.accept()
    server = Server(connection, plan)
    thread = threading.Thread(target=server.run)
    thread.start()
    line = program.stdout.readline()
    took = time.time() - start
    thread.join(10)
    detail = {"kind": kind, "command": {k: v for k, v in command.items() if k != "publish"}, "raw": plan["raw"].hex()[:600], "greeting": plan["greeting"] and plan["greeting"].hex(), "line": line[-700:], "fault": server.fault}

    def check(right, what):
        if not right:
            raise SystemExit("FAILED: %s\n%s" % (what, json.dumps(detail, indent=1)))
    check(line.startswith("{"), "no answer, the program ended with %s" % program.poll())
    answer = json.loads(line)
    seen = [(m["topic"], base64.b64decode(m["data"]), m["quality"], m["retained"], m["again"], m["answerTo"], base64.b64decode(m["about"])) for m in answer["seen"]]
    check(took < 4, "it took %.1f seconds" % took)
    check(server.fault == "", "the program broke a rule")
    counts[kind + (" ended" if answer["problem"] else " well")] += 1
    if kind == "greeting":
        return
    if kind == "publish":
        if plan["refused"]:
            check(answer["step"] == "publish" and "refused a message" in answer["problem"], "a refused message counts as published")
            counts["refused"] += 1
            return
        check(answer["problem"] == "", "publishing failed")
        check(server.ended, "no end")
        want = [(m["topic"], m["data"], m["quality"], m["retained"], m["answerTo"], m["about"]) for m in publish]
        check(server.got == want, "other messages arrived")
        counts["messages out"] += len(want)
        return
    want, owed, fault = reader(plan["raw"], version, most)
    want = [m[:5] + (m[5].decode(errors="replace") if m[5] else "", m[6]) for m in want]
    if kind == "right":
        check(fault == any(len(m[1]) > most for m in want) or fault, "the two readers of this script disagree")
    counts["messages in"] += len(want)
    # Python and the program may write U+FFFD a different number of times for the same broken text.
    same = lambda m: m[:5] + (m[5].replace("\ufffd", "") if "\ufffd" in m[5] else m[5], m[6])
    check([same(m) for m in seen] == [same(m) for m in want], "expected %d messages, found %d" % (len(want), len(seen)))
    if fault or plan["ends"]:
        check(answer["problem"] != "" and answer["step"] in ("next", "listen", "close"), "a fault without a reason")
    else:
        check(answer["problem"] == "" and server.ended, "it ended with a reason")
        confirmed = [c for c in server.confirmed if c[0] in (1, 2)]
        check(confirmed == [c for c in owed if c[0] in (1, 2)], "expected the confirmations %r, found %r" % (owed, server.confirmed))
        check([c for c in server.confirmed if c[0] > 2] == [c for c in owed if c[0] > 2], "expected the confirmations %r, found %r" % (owed, server.confirmed))


def real(r, program, port, counts):
    """The program listens and publishes on one connection of a real server, which sends everything back."""
    version = r.choice([4, 5])
    publish = [{"topic": "a/-" + word(r), "data": r.randbytes(r.choice([0, 1, 100, 127, 128, 20000])), "quality": r.randrange(3), "retained": False, "answerTo": word(r) if version == 5 and r.random() < 0.3 else "", "about": r.randbytes(r.randrange(0, 50)) if version == 5 and r.random() < 0.3 else b""} for _ in range(r.choice([1, 5, 100, 1000]))]
    code = lambda data: base64.b64encode(data).decode()
    command = {"url": "mqtt://127.0.0.1:%d" % port, "version": version, "maxBytes": 30000, "inFlight": r.choice([0, 1, 7]), "listen": True, "publish": [dict(m, data=code(m["data"]), about=code(m["about"])) for m in publish], "wait": 400}
    program.stdin.write(json.dumps(command) + "\n")
    program.stdin.flush()
    line = program.stdout.readline()
    answer = json.loads(line) if line.startswith("{") else {"problem": "no answer", "seen": []}
    if answer["problem"]:
        raise SystemExit("FAILED with the real server: %s" % answer["problem"])
    # The server keeps the order among messages of the same quality.
    for quality in range(3):
        want = [(m["topic"], m["data"], m["answerTo"], m["about"]) for m in publish if m["quality"] == quality]
        seen = [(m["topic"], base64.b64decode(m["data"]), m["answerTo"], base64.b64decode(m["about"])) for m in answer["seen"] if m["quality"] == quality]
        if want != seen:
            raise SystemExit("FAILED with the real server: version %d, quality %d, %d messages sent, %d came back" % (version, quality, len(want), len(seen)))
    counts["real"] += 1
    counts["real messages"] += len(publish)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--compiler", default=str(HERE.parent / "duoryn"))
    p.add_argument("--server", default=shutil.which("mosquitto") or shutil.which("mosquitto", path="/usr/sbin"))
    options = p.parse_args()
    counts = collections.Counter()
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "client.duo"
        source.write_text(SOURCE)
        built = subprocess.run([options.compiler, "build", str(source), "-o", str(Path(folder) / "client")], capture_output=True, text=True)
        if built.returncode:
            sys.exit(built.stdout + built.stderr)
        listener = socket.create_server(("127.0.0.1", 0))
        listener.settimeout(10)
        program = subprocess.Popen([str(Path(folder) / "client")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        broker = None
        if options.server:
            with socket.create_server(("127.0.0.1", 0)) as free:
                port = free.getsockname()[1]
            settings = Path(folder) / "server.conf"
            settings.write_text("listener %d 127.0.0.1\nallow_anonymous true\nmax_queued_messages 100000\n" % port)
            broker = subprocess.Popen([options.server, "-c", str(settings)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(100):
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.05)
        end, n = time.time() + options.seconds, 0
        while time.time() < end:
            seed = options.seed * 1000000 + n
            try:
                if broker and n % 20 == 0:
                    real(random.Random(seed), program, port, counts)
                else:
                    once(random.Random(seed), program, listener, counts)
            except SystemExit as error:
                program.kill()
                if broker:
                    broker.kill()
                sys.exit("run %d of seed %d: %s" % (n, options.seed, error))
            n += 1
        program.stdin.close()
        program.wait(10)
        if broker:
            broker.terminate()
            broker.wait(10)
    print("%d runs, 0 failed: %s" % (n, ", ".join("%s %d" % item for item in sorted(counts.items()))))


if __name__ == "__main__":
    main()
