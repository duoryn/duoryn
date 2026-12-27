#!/usr/bin/env python3
"""The Redis client against a real server and against one that says wrong things.

1. Random commands with binary values go through the module to one database, and
   through a small client in this file to another one. Both have to give the same
   answers: single commands, several at once, transactions, the easy functions.
   One program does it alone, and several workers of an HTTP server share a few
   connections. Waiting commands run into their time limit on the way.
2. A server in this file sends random answers of RESP2 and RESP3 in pieces. Many
   are damaged, cut, too large, too deep, late or followed by more than anybody
   has asked for. Then an error or another value is fine, but the program goes on
   within its time limit, the next answer is right again, and no command arrives
   twice.
3. Passwords, databases, local sockets, TLS and subscriptions.

Needs redis-server or valkey-server and the openssl command.

    python3 -B tests/redis_fuzz.py --seconds 60 --seed 1
"""
import argparse, base64, collections, contextlib, http.client, json, os, random, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PASSWORD = "a/b:c@d?e#f%g ü"
QUOTED = "a%2Fb%3Ac%40d%3Fe%23f%25g%20%C3%BC"
SOURCE = r'''
use crypto
use http
use redis

record Ask {
    url: Text
    kind: Text = "command"
    commands: List<List<Text>> = []
    timeoutMillis: Int = 5000
    maxBytes: Int = 67108864
    connections: Int = 16
    number: Int = 0
}

record Got { millis: Int, results: List<Text> }

fn shown(answer: RedisAnswer) -> Text {
    return match answer {
        Nothing { "_" }
        Number(n) { ":" + intText(n) }
        Data(data) { "$" + base64(data) }
        Items(items) { "[" + items.map(item => shown(item)).join(",") + "]" }
        Refused(reason) { "-" + reason }
    }
}

fn given(answer: Result<RedisAnswer>) -> Text { return match answer { Ok(value) { shown(value) } Err(reason) { "!" + reason } } }
fn bool(answer: Result<Bool>) -> Text { return match answer { Ok(value) { if value { "yes" } else { "no" } } Err(reason) { "!" + reason } } }
fn number(answer: Result<Int>) -> Text { return match answer { Ok(value) { ":" + intText(value) } Err(reason) { "!" + reason } } }

fn listened(db: Redis, words: List<Bytes>, wanted: Int) -> List<Text> uses connect, files, clock, random {
    var out = emptyList<Text>()
    match redisSubscribe(db, words) {
        Ok(id) {
            out.push("ready")
            // Only a server that has sent everything is silent.
            var silent = 0
            while out.len <= wanted && silent < 40 {
                match redisReceive(id, db, 50) {
                    Ok(found) { match found { Some(m) { out.push(base64(m.channel) + " " + base64(m.data)) silent = 0 } None { silent += 1 } } }
                    Err(reason) { out.push("!" + reason) silent = 40 }
                }
            }
            let _gone = closeConnection(id)
        }
        Err(reason) { out.push("!" + reason) }
    }
    return out
}

fn answers(ask: Ask) -> List<Text> uses connect, files, clock, random {
    var db = match redisAt(ask.url) { Ok(found) { found } Err(reason) { return ["!" + reason] } }
    db.timeoutMillis = ask.timeoutMillis
    db.maxBytes = ask.maxBytes
    db.connections = ask.connections
    let commands = ask.commands.map(list => list.map(word => fromBase64(word).getOr(bytes(0))))
    let words = if commands.len > 0 { commands[0] } else { [] }
    match ask.kind {
        "command" { return commands.map(list => given(redisCommand(db, list))) }
        "all" { return redisAll(db, commands).map(answer => given(answer)) }
        "transaction" { return match redisTransaction(db, commands) { Ok(items) { items.map(item => shown(item)) } Err(reason) { ["!" + reason] } } }
        "get" { return [match redisGet(db, words[0]) { Ok(found) { match found { Some(data) { "$" + base64(data) } None { "_" } } } Err(reason) { "!" + reason } }] }
        "set" { return [bool(redisSet(db, words[0], words[1], ask.number))] }
        "new" { return [bool(redisSetNew(db, words[0], words[1], ask.number))] }
        "copy" { return match redisGet(db, words[0]) { Ok(found) { [bool(redisSet(db, words[1], found.getOr(bytes(0)), 0))] } Err(reason) { ["!" + reason] } } }
        "delete" { return [bool(redisDelete(db, words[0]))] }
        "increment" { return [number(redisIncrement(db, words[0], ask.number))] }
        "expire" { return [bool(redisExpire(db, words[0], ask.number))] }
        "publish" { return [number(redisPublish(db, words[0], words[1]))] }
        "listen" { return listened(db, words, ask.number) }
        "speed" {
            let start = monotonicNanos()
            for _ in 0..ask.number { if redisGet(db, words[0]).isErr() { return ["!"] } }
            return [intText(ask.number * 1000000000 / (monotonicNanos() - start))]
        }
        "speed all" {
            let start = monotonicNanos()
            let many = filledList(1000, ["GET".asBytes(), words[0]])
            for _ in 0..ask.number { if redisAll(db, many)[999].isErr() { return ["!"] } }
            return [intText(ask.number * 1000 * 1000000000 / (monotonicNanos() - start))]
        }
        else { return ["!unknown"] }
    }
}

fn result(text: Text) -> Text uses connect, files, clock, random {
    match fromJson<Ask>(text) {
        Ok(ask) {
            let start = monotonicNanos()
            let results = answers(ask)
            return toJson(Got { millis: (monotonicNanos() - start) / 1000000, results: results })
        }
        Err(reason) { return reason }
    }
}

fn handle(req: Request) -> Response uses connect, files, clock, random { return jsonResponse(200, result(tryText(req.body).getOr(""))) }

fn main() uses args, net, console, input, connect, files, clock, random {
    if argCount() > 0 {
        bodyLimit(33554432)
        print(listen(0)?)
        serveHttp(handle, 6)
        return
    }
    while true {
        match readLine().getOr(None) { Some(text) { print(result(text)) } None { return } }
    }
}
'''
counts, lock, failures = collections.Counter(), threading.Lock(), []


def count(name, n=1):
    with lock: counts[name] += n


def fail(text):
    with lock: failures.append(text[:1800])


def b64(data): return base64.b64encode(data.encode() if isinstance(data, str) else data).decode()


def packed(words): return b"*%d\r\n" % len(words) + b"".join(b"$%d\r\n%s\r\n" % (len(w), w) for w in words)


class Program:
    """The program under test, one process that takes a line for each call."""
    def __init__(self, path): self.process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(self, url, kind, commands=(), **more):
        line = json.dumps({"url": url, "kind": kind, "commands": [[b64(w) for w in words] for words in commands], **more})
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        got = self.process.stdout.readline()
        if not got: raise EOFError(f"the program ended with {self.process.wait()}")
        return json.loads(got)

    def end(self):
        self.process.stdin.close()
        if self.process.wait(20): fail(f"the program ended with {self.process.returncode}")


class Web:
    """The same through the HTTP server, whose workers share the connections."""
    def __init__(self, port): self.client = http.client.HTTPConnection("127.0.0.1", port, timeout=30)

    def ask(self, url, kind, commands=(), **more):
        self.client.request("POST", "/", json.dumps({"url": url, "kind": kind, "commands": [[b64(w) for w in words] for words in commands], **more}))
        return json.loads(self.client.getresponse().read())

    def end(self): self.client.close()


class Plain:
    """A client with only what the comparison needs. Answers look like those of the program."""
    def __init__(self, port, database=0):
        self.socket = socket.create_connection(("127.0.0.1", port))
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.stream = self.socket.makefile("rb")
        if database: self.run([b"SELECT", b"%d" % database])

    def run(self, words):
        self.socket.sendall(packed(words))
        return self.read()

    def read(self):
        line = self.stream.readline()[:-2]
        kind, rest = line[:1], line[1:]
        if kind == b"+": return "$" + b64(rest)
        if kind == b"-":
            with contextlib.suppress(UnicodeDecodeError): return "-" + rest.decode()
            return "-" + bytes(63 if c > 126 else c for c in rest).decode()
        if kind == b":": return ":" + rest.decode()
        n = int(rest)
        if n < 0: return "_"
        if kind == b"$": return "$" + b64(self.stream.read(n + 2)[:-2])
        return "[" + ",".join(self.read() for _ in range(n)) + "]"


def value(rng):
    way = rng.randrange(12)
    if way == 0: return b""
    if way == 1: return b"\r\n$5\r\n*3\r\n"
    if way == 2: return b"%d" % rng.randrange(-10 ** 6, 10 ** 6)
    if way == 3: return rng.randbytes(rng.choice([4094, 4096, 4097, 65536, 70000, 300000]))
    if way == 4: return "größer 🙂".encode()
    return rng.randbytes(rng.randrange(1, 40))


def command(rng, keys):
    k, v, n = rng.choice(keys), value(rng), b"%d" % rng.randrange(-5, 9)
    field = rng.choice([b"a", b"b", b"\0\xff", b"long" * 20])
    return rng.choice([
        lambda: [b"SET", k, v], lambda: [b"set", k, v, b"NX"], lambda: [b"GET", k], lambda: [b"GET", k], lambda: [b"APPEND", k, v], lambda: [b"STRLEN", k],
        lambda: [b"GETRANGE", k, b"0", n], lambda: [b"GETDEL", k], lambda: [b"DEL", *rng.choices(keys, k=3)], lambda: [b"INCRBY", k, n], lambda: [b"INCRBYFLOAT", k, b"0.5"],
        lambda: [b"LPUSH", k, v, b"x", v], lambda: [b"RPUSH", k, *[value(rng) for _ in range(rng.randrange(1, 30))]], lambda: [b"LRANGE", k, b"0", b"-1"], lambda: [b"LPOP", k, b"2"], lambda: [b"LPOP", k],
        lambda: [b"HSET", k, field, v], lambda: [b"HGET", k, field], lambda: [b"HGETALL", k], lambda: [b"HMGET", k, b"a", b"b", b"none"], lambda: [b"HDEL", k, field],
        lambda: [b"SADD", k, v, b"y"], lambda: [b"SISMEMBER", k, b"y"], lambda: [b"SCARD", k], lambda: [b"ZADD", k, b"1.5", b"m", n, v], lambda: [b"ZSCORE", k, b"m"], lambda: [b"ZRANGE", k, b"0", b"-1"],
        lambda: [b"MGET", *keys], lambda: [b"MSET", k, v, rng.choice(keys), b"2"], lambda: [b"EXISTS", *keys], lambda: [b"TYPE", k], lambda: [b"DEL", k], lambda: [b"DEL", k], lambda: [b"ECHO", v], lambda: [b"PERSIST", k],
        lambda: [b"NONSENSE", b"1"], lambda: [b"GET"], lambda: [b"EVALSHA", b"0" * 40, b"0"], lambda: [b"\xff\0", v],
        lambda: [b"EVAL", b"return {1, {ARGV[1], {}, {false, {KEYS[1]}}}, redis.error_reply('ODD one'), redis.status_reply('fine')}", b"1", k, v],
        lambda: [b"EVAL", b"local t = {} for i = 1, tonumber(ARGV[1]) do t = {t, i} end return t", b"0", b"%d" % rng.randrange(1, 28)],
    ])()


def ordered(words, answer):
    """The fields of a hash come in any order."""
    if words[0] != b"HGETALL" or not answer.startswith("["): return answer
    parts = answer[1:-1].split(",")
    return sorted(zip(parts[::2], parts[1::2]))


def compared(name, seed, end, client, port, more):
    """Commands with keys that nobody else has, in the databases 1 and 2."""
    rng = random.Random(f"{seed}/{name}")
    plain = Plain(port, 2)
    keys = [f"{name}/{k}".encode() + b"\xfe" for k in range(5)]
    turn = 0
    while time.time() < end and len(failures) < 12:
        turn += 1
        url = f"redis://127.0.0.1:{port}/1" + rng.choice(["", "?protocol=3"])
        kind = rng.choice(["command", "all", "all", "transaction", "easy", "easy", "late" if rng.random() < .2 else "command"])
        commands = [command(rng, keys) for _ in range(1 if kind == "command" else rng.choice([1, 2, 5, 30]))]
        where = f"seed {seed}/{name}, turn {turn}, {kind}"
        try:
            if kind == "late":
                # The answer comes after the limit and must not reach anybody else. A client that got no processor
                # until it was there may still take it.
                got = client.ask(url, "command", [[b"BLPOP", keys[0] + b"none", b"0.08"]], timeoutMillis=30, **more)
                if got["results"] != [f"!timed out after 30 ms without the whole answer: 127.0.0.1:{port}"] and "no free connection" not in got["results"][0] and not (got["results"] == ["_"] and got["millis"] >= 80) or got["millis"] > 3000: fail(f"{where}: {got}")
                count("late")
                continue
            if kind == "easy":
                kind, k, v, n = rng.choice(["get", "set", "new", "delete", "increment", "expire"]), rng.choice(keys), value(rng), rng.choice([0, 0, 3600000])
                if kind == "increment": n = rng.choice([1, -7, 2 ** 40])
                if kind == "expire": n = 3600000
                time_to = [b"PX", b"%d" % n] if n and kind in ("set", "new") else []
                words = {"get": [b"GET", k], "set": [b"SET", k, v, *time_to], "new": [b"SET", k, v, b"NX", *time_to], "delete": [b"DEL", k], "increment": [b"INCRBY", k, b"%d" % n], "expire": [b"PEXPIRE", k, b"%d" % n]}[kind]
                want = plain.run(words)
                if want.startswith("-"): want = f"!{want[1:]}: 127.0.0.1:{port}"
                elif kind not in ("get", "increment"): want = "yes" if want in (":1", "$T0s=") else "no"
                got = client.ask(url, kind, [[k, v]], number=n, **more)["results"]
                if got != [want]: fail(f"{where}: {kind} gave {got}, expected {want}")
                mine, other = client.ask(url, "command", [[b"PTTL", k]], **more)["results"][0], plain.run([b"PTTL", k])
                if abs(int(mine[1:]) - int(other[1:])) > 5000: fail(f"{where}: after {kind} the key stays {mine} ms, expected {other}")
                count("easy")
                continue
            got = client.ask(url, kind, commands, **more)["results"]
            if kind == "transaction":
                plain.run([b"MULTI"])
                refused = [a for a in map(plain.run, commands) if a.startswith("-")]
                want = plain.run([b"EXEC"])
                if refused:
                    if got != [f"!{refused[0][1:]}: 127.0.0.1:{port}"]: fail(f"{where}: {got}, expected {refused}")
                elif any(w[0] == b"HGETALL" for w in commands): pass
                elif "[" + ",".join(got) + "]" != want: fail(f"{where}: {commands} gave {got}, expected {want}")
            else:
                want = [plain.run(words) for words in commands]
                if len(got) != len(want): fail(f"{where}: {len(got)} answers for {len(want)} commands")
                for words, mine, other in zip(commands, got, want):
                    if ordered(words, mine) != ordered(words, other): fail(f"{where}: {words} gave {mine}, expected {other}")
            count(kind, len(commands))
            if "1" in more.get("mark", "") or rng.random() < .1: client.ask(url, "increment", [[b"shared"]], number=1, connections=3) and count("shared")
        except (EOFError, OSError, ValueError, KeyError, http.client.HTTPException) as reason:
            fail(f"{where}: {type(reason).__name__} {reason}")
            return


def random_answer(rng, depth=0):
    """The bytes of an answer and how the program shows it."""
    way = rng.choice("$$$::+-_*~%=!,(#|>N" if depth < 6 else "$:")
    if way == "N": return rng.choice([b"$-1\r\n", b"*-1\r\n"]), "_"
    if way == "_": return b"_\r\n", "_"
    if way == "$":
        data = value(rng)
        return b"$%d\r\n%s\r\n" % (len(data), data), "$" + b64(data)
    if way == ":":
        n = rng.choice([0, 1, -1, 2 ** 63 - 1, -2 ** 63, rng.randrange(-10 ** 9, 10 ** 12)])
        return b":%d\r\n" % n, f":{n}"
    if way in "+,(":
        data = {"+": rng.choice([b"OK", b"", b"QUEUED", b"\xff\0"]), ",": rng.choice([b"1.5", b"inf", b"-0"]), "(": b"9" * 50}[way]
        return way.encode() + data + b"\r\n", "$" + b64(data)
    if way == "-":
        text = rng.choice(["ERR no", "MOVED 1 127.0.0.1:7", "NOSCRIPT größer", "READONLY no", ""])
        return b"-" + text.encode() + b"\r\n", "-" + text
    if way == "!": return b"!7\r\nERR\r\nx\r\n"[:4] + b"ERR\r\nxy\r\n", "-ERR\r\nxy"
    if way == "=": return b"=7\r\ntxt:a\r\n\r\n", "$" + b64(b"a\r\n")
    if way == "#": return rng.choice([(b"#t\r\n", ":1"), (b"#f\r\n", ":0")])
    if way in "|>":
        # A remark or an announcement that belongs to nobody.
        if way == ">" and depth: way = "|"
        rest, show = random_answer(rng, depth + 1)
        return {"|": b"|1\r\n+ttl\r\n:%d\r\n", ">": b">2\r\n+invalidate\r\n*1\r\n:%d\r\n"}[way] % rng.randrange(99) + rest, show
    parts = [random_answer(rng, depth + 1) for _ in range(rng.choice([0, 1, 2, 4, 9]))]
    if way == "%" and len(parts) % 2: parts.pop()
    return way.encode() + b"%d\r\n" % (len(parts) // (2 if way == "%" else 1)) + b"".join(p for p, _ in parts), "[" + ",".join(s for _, s in parts) + "]"


def damaged(rng, data):
    data = bytearray(data)
    way = rng.randrange(9)
    if way == 0: return rng.choice([b"*1\r\n", b"%1\r\n+k\r\n", b"|1\r\n+k\r\n", b">1\r\n", b"*2\r\n:1\r\n"]) * rng.choice([32, 33, 5000, 200000])
    if way == 1: return rng.choice([b"$", b"*", b"%", b"~", b"!", b"=", b">", b"|"]) + rng.choice([b"99999999999999999999", b"999999999", b"4294967296", b"9223372036854775807", b"-2", b"", b"-", b"+3", b"0x3", b"1000000", b"?"]) + b"\r\n" + data
    if way == 2: return b"+" + b"a" * rng.choice([65000, 70000, 500000])
    if way == 3: return rng.choice([b"HTTP/1.1 400 Bad Request\r\n\r\n", b"\r\n\r\n\r\n", b"\0" * 50, b":\r\n", b":99999999999999999999\r\n", b":1x\r\n", b"#x\r\n", b"_x\r\n", b"#\r\n", b"=2\r\nab\r\n", b"$3\r\nabcde\r\n", b"+a\rb\r\n", rng.randbytes(100)])
    for _ in range(rng.choice([1, 1, 2, 5])):
        place, n = rng.randrange(len(data) or 1), rng.randrange(1, 9)
        if way == 4 and data: data[place % len(data)] = rng.choice(b"\0\r\n0129$*:+-_%~|>\xff")
        if way == 5: del data[place:place + n]
        if way == 6: data[place:place] = rng.randbytes(n)
        if way == 7: del data[place:]
        if way == 8: data += rng.choice([b"\r", b"+OK\r\n", b"$5\r\n", bytes(data)])
    return bytes(data)


class Fake:
    """A server with a plan for the call that the program makes at this moment."""
    def __init__(self, rng):
        self.rng, self.plan, self.plans, self.seen, self.running, self.connections = rng, None, {}, collections.Counter(), 0, 0
        self.idle = threading.Condition()
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            client, _ = self.socket.accept()
            self.connections += 1
            threading.Thread(target=self.serve, args=(client,), daemon=True).start()

    def wait(self):
        """Until everything planned for the last call is sent."""
        with self.idle: return self.idle.wait_for(lambda: self.running == 0, 5)

    def send(self, client, data):
        if len(data) < 400 and self.rng.random() < .1: cuts = range(1, len(data))
        else: cuts = sorted(self.rng.randrange(len(data) + 1) for _ in range(self.rng.choice([0, 0, 1, 3])))
        for a, b in zip([0, *cuts], [*cuts, len(data)]):
            if a < b: client.sendall(data[a:b])
            if self.rng.random() < .05: time.sleep(.001)

    def serve(self, client):
        client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        client.settimeout(30)
        stream = client.makefile("rb")

        def take(n):
            data = stream.read(n)
            if len(data) < n: raise EOFError
            return data

        def words():
            line = stream.readline()
            if not line: raise EOFError
            out = []
            for _ in range(int(line[1:])):
                size = int(stream.readline()[1:])
                out.append(take(size + 2)[:-2])
            return out

        with contextlib.suppress(OSError, EOFError), client, stream:
            while True:
                first = words()
                # On a busy machine a call that has given up is read only when the next one is on its way.
                plan = self.plans.get(first[0].split(b".")[0], self.plan)
                with self.idle: self.running += 1
                try:
                    got = [first] + [words() for _ in range(len(plan["commands"]) - 1)]
                    self.seen[plan["turn"]] += 1
                    if got != plan["commands"]: plan["wrong"] = f"the server got {got}"
                    if plan["way"] == "late": time.sleep(plan["pause"])
                    if plan["way"] == "gone": return
                    self.send(client, plan["send"])
                    if plan["way"] == "extra": self.send(client, b"+later\r\n")
                    if plan["way"] == "closed" or plan["way"] == "damaged" and not plan["silent"]: return
                finally:
                    if plan["way"] in ("closed", "gone", "damaged"):
                        if not plan["silent"]:
                            with contextlib.suppress(OSError): client.shutdown(socket.SHUT_WR)
                    with self.idle:
                        self.running -= 1
                        self.idle.notify_all()


def against_fake(name, seed, end, path):
    rng = random.Random(f"{seed}/fake {name}")
    server = Fake(random.Random(f"{seed}/fake {name}/server"))
    program = None
    turn = 0
    url = f"redis://127.0.0.1:{server.port}"
    place = f": 127.0.0.1:{server.port}"
    while time.time() < end and len(failures) < 12:
        if turn % 400 == 0:
            if program: program.end()
            program = Program(path)
        turn += 1
        way = rng.choice(["fine", "fine", "fine", "damaged", "damaged", "late", "closed", "extra", "gone", "listen"])
        silent = way == "damaged" and rng.random() < .1
        limit = 60 if way == "late" or silent else 4000
        where = f"seed {seed}/fake {name}, turn {turn}, {way}"
        try:
            if way == "listen":
                messages = [(value(rng), value(rng)) for _ in range(rng.randrange(6))]
                sent = b"*3\r\n$9\r\nsubscribe\r\n$1\r\na\r\n:1\r\n*3\r\n$9\r\nsubscribe\r\n$1\r\nb\r\n:2\r\n"
                for channel, data in messages:
                    if rng.random() < .2: sent += b"*2\r\n$4\r\npong\r\n$0\r\n\r\n"
                    sent += b"*3\r\n$7\r\nmessage\r\n$%d\r\n%s\r\n$%d\r\n%s\r\n" % (len(channel), channel, len(data), data)
                bad = rng.random() < .4
                if bad: sent = damaged(rng, sent)
                server.plan = {"turn": turn, "commands": [[b"SUBSCRIBE", b"a", b"b"]], "send": sent, "way": "damaged" if bad else "closed", "silent": False, "wrong": ""}
                got = program.ask(url, "listen", [[b"a", b"b"]], number=len(messages) + bad, timeoutMillis=limit)
                want = ["ready"] + [b64(c) + " " + b64(d) for c, d in messages]
                if not bad and got["results"] != want: fail(f"{where}: {got}, expected {want}")
                if server.plan["wrong"]: fail(f"{where}: {server.plan['wrong']}")
                server.wait()
                count("fake subscriptions")
                continue
            kind = rng.choice(["command", "all", "all"])
            commands = [[b"C%d.%d" % (turn, i), value(rng)] for i in range(1 if kind == "command" else rng.choice([1, 2, 5, 40]))]
            answers = [random_answer(rng) for _ in commands]
            data, want = b"".join(a for a, _ in answers), [s for _, s in answers]
            plan = server.plan = {"turn": turn, "commands": commands, "send": damaged(rng, data) if way == "damaged" else data, "way": way, "pause": .09, "silent": silent, "wrong": ""}
            server.plans[b"C%d" % turn] = plan
            server.plans.pop(b"C%d" % (turn - 50), None)
            small = way == "fine" and rng.random() < .05
            got = program.ask(url, kind, commands, timeoutMillis=limit, **({"maxBytes": max(1, len(data) // 2)} if small else {}))
            results = got["results"]
            if plan["wrong"]: fail(f"{where}: {plan['wrong']}")
            if got["millis"] > limit + 250: fail(f"{where}: took {got['millis']} ms with a limit of {limit} ms")
            if len(results) != len(commands): fail(f"{where}: {len(results)} answers for {len(commands)} commands")
            if server.seen[turn] > 1: fail(f"{where}: the server saw the commands {server.seen[turn]} times")
            if any(r.startswith("!") and not r.endswith(place) for r in results): fail(f"{where}: an error without its place {results}")
            if way in ("fine", "closed", "extra") and not small and results != want: fail(f"{where}: {results}, expected {want} from {data}")
            if small and not any("larger than" in r for r in results): fail(f"{where}: more than maxBytes {results}")
            # When the machine stops the program until the answer has come after 90 ms, it may take it.
            if way == "late" and results != [f"!timed out after 60 ms without the whole answer{place}"] * len(commands) and (got["millis"] < 88 or results != want): fail(f"{where}: {results} after {got['millis']} ms, expected {want}")
            if way == "gone" and results != ["!connection closed by the server" + place] * len(commands): fail(f"{where}: {results}")
            count("fake " + way)
            count("errors", sum(r.startswith("!") for r in results))
            if way != "late" or rng.random() < .5: server.wait()
            if rng.random() < .2: time.sleep(.002)
        except (EOFError, ValueError) as reason:
            fail(f"{where}: {type(reason).__name__} {reason}")
            return
    if program: program.end()


def exact(path):
    """Answers at the edge of what is allowed, each with the one right result."""
    program, server = Program(path), Fake(random.Random(1))
    place = f": 127.0.0.1:{server.port}"
    odd = lambda text: "!expected an answer of a Redis server, found " + json.dumps(text) + place
    large, invalid = f"!the answer is larger than 1000 bytes, which maxBytes allows{place}", "!invalid answer of the server" + place
    cases = [
        (b"*1\r\n" * 32 + b":5\r\n", "[" * 32 + ":5" + "]" * 32), (b"*1\r\n" * 33 + b":5\r\n", "!the answer has more than 32 lists in each other" + place),
        (b"$1000\r\n" + b"x" * 1000 + b"\r\n", large), (b"$995\r\n" + b"x" * 995 + b"\r\n", large), (b"$980\r\n" + b"x" * 980 + b"\r\n", "$" + b64(b"x" * 980)), (b"$1001\r\n", large), (b"*29\r\n", large), (b"%15\r\n", large),
        (b"*20\r\n" + b"$20\r\n" + b"x" * 20 + b"\r\n" + b"*0\r\n" * 19, "[$" + b64(b"x" * 20) + ",[]" * 19 + "]"), (b"|0\r\n" * 251, large), (b"|0\r\n" * 20 + b"+a\r\n", "$" + b64("a")),
        (b"HTTP/1.1 400 Bad Request\r\n\r\n", odd("HTTP/1.1 400 Bad Request")), (b"*-2\r\n", odd("*-2")), (b"$-2\r\n", odd("$-2")), (b"%-1\r\n", odd("%-1")), (b"$+3\r\nabc\r\n", odd("$+3")), (b":\r\n", odd(":")), (b":9223372036854775808\r\n", odd(":9223372036854775808")),
        (b"#x\r\n", odd("#x")), (b"_x\r\n", odd("_x")), (b"+a\rb\r\n", odd("+a")), (b"$3\r\nabcde\r\n", invalid), (b"=3\r\nabc\r\n", invalid), (b"+" + b"a" * 70000, invalid), (b"", "!connection closed by the server" + place), (b"$5\r\nab", "!connection closed by the server" + place),
    ]
    for turn, (data, want) in enumerate(cases):
        server.plan = {"turn": turn, "commands": [[b"X"]], "send": data, "way": "closed", "pause": 0, "silent": False, "wrong": ""}
        expect(program, f"exact {data[:50]}", f"redis://127.0.0.1:{server.port}", "command", [[b"X"]], [want], maxBytes=2000 if data[:2] == b"*1" else 1000)
        server.wait()
    # After some answers the connection must not go to the next command.
    url = f"redis://127.0.0.1:{server.port}"
    for kind, data, want, closes in [("command", b"+a\r\n", "$" + b64("a"), 0), ("command", b"-ERR no\r\n", "-ERR no", 0), ("command", b"-READONLY no\r\n", "-READONLY no", 1), ("command", b"+a\r\n+b\r\n", "$" + b64("a"), 1),
                                     ("transaction", b"+OK\r\n+QUEUED\r\n*1\r\n:1\r\n", ":1", 0), ("transaction", b"+OK\r\n+QUEUED\r\n-ERR no\r\n", "!ERR no" + place, 1),
                                     ("transaction", b"-NOPERM no\r\n:1\r\n-ERR EXEC without MULTI\r\n", "!the server refused MULTI, so the commands may have run one by one, NOPERM no" + place, 1),
                                     ("transaction", b"+OK\r\n+QUEUED\r\n*0\r\n", "!expected 1 answers to EXEC, found something else" + place, 0)]:
        words = [[b"MULTI"], [b"X"], [b"EXEC"]] if kind == "transaction" else [[b"X"]]
        server.plan = {"turn": -1, "commands": words, "send": data, "way": "fine", "pause": 0, "silent": False, "wrong": ""}
        expect(program, "before", url, kind, [[b"X"]], [want])
        server.wait()
        before = server.connections
        expect(program, "after", url, kind, [[b"X"]], [want])
        server.wait()
        if server.connections - before != closes: fail(f"{data} left {'a' if closes else 'no'} connection for the next command")
    program.end()


def expect(program, what, url, kind, commands, want, **more):
    got = program.ask(url, kind, commands, **more)["results"]
    if want(got) if callable(want) else got == want: count("checks")
    else: fail(f"{what}: {kind} {commands} gave {got}, expected {'another result' if callable(want) else want}")


def surroundings(path, folder, port, own):
    """Passwords, databases, sockets, TLS, subscriptions and wrong addresses."""
    program, plain = Program(path), Plain(port)
    ok, local = ["$T0s="], f"127.0.0.1:{port}"
    plain.run([b"ACL", b"SETUSER", b"ada", b"on", b">" + PASSWORD.encode(), b"~*", b"&*", b"+@all"])
    plain.run([b"ACL", b"SETUSER", b"nomulti", b"on", b">pw", b"~*", b"&*", b"+@all", b"-exec"])
    plain.run([b"ACL", b"SETUSER", b"deaf", b"on", b">pw", b"~*", b"resetchannels", b"+@all"])
    sock = folder / "redis.sock"
    tls, cert = own["tls"], folder / "cert.pem"
    for proto in ("", "protocol=3"):
        for what, url in {"user": f"redis://ada:{QUOTED}@{local}/3?{proto}", "socket": f"unix://ada:{QUOTED}@{sock}?db=3&{proto}", "TLS": f"rediss://ada:{QUOTED}@localhost:{tls}/3?roots={cert}&{proto}"}.items():
            url = url.rstrip("?&")
            expect(program, what, url, "command", [[b"SET", b"who", what.encode()], [b"ACL", b"WHOAMI"], [b"GET", b"who"]], ok + ["$" + b64("ada"), "$" + b64(what)])
            expect(program, what, url, "command", [[b"CLIENT", b"INFO"]], lambda got: b" db=3 " in base64.b64decode(got[0][1:]))
            # Version 3 of the protocol puts each member and its score into a list of their own.
            expect(program, what, url, "command", [[b"ZADD", b"scores", b"7", b"ada"], [b"ZRANGE", b"scores", b"0", b"-1", b"WITHSCORES"], [b"DEL", b"scores"]],
                   [":1", ("[[$%s,$%s]]" if proto else "[$%s,$%s]") % (b64("ada"), b64("7")), ":1"])
            expect(program, what, url, "all", [[b"ECHO", b"x" * 100000]] * 30, ["$" + b64(b"x" * 100000)] * 30)
        wrong = lambda got: len(got) == 1 and got[0].startswith("!WRONGPASS ") and got[0].endswith(": " + local) and "secret" not in got[0]
        expect(program, "wrong password", f"redis://ada:secret@{local}?{proto}".rstrip("?"), "command", [[b"PING"]], wrong)
        expect(program, "wrong user", f"redis://bob:secret@{local}?{proto}".rstrip("?"), "command", [[b"PING"]], wrong)
    expect(program, "server password", f"redis://:{QUOTED}@127.0.0.1:{own['closed']}", "command", [[b"PING"]], ["$" + b64("PONG")])
    expect(program, "no password", f"redis://127.0.0.1:{own['closed']}", "command", [[b"PING"]], ["-NOAUTH Authentication required."])
    # A server that does not know the words of the login repeats them, cut after 128 bytes.
    for proto in ("", "?protocol=3"):
        for word in (QUOTED, QUOTED * 12):
            expect(program, "a strange login", f"redis://ada:{word}@127.0.0.1:{own['strange']}{proto}", "command", [[b"PING"]], lambda got: got[0].startswith("!ERR unknown command ") and not any(PASSWORD[i:i + 8] in got[0] for i in range(len(PASSWORD) - 7)))
    expect(program, "database", f"redis://{local}/99", "command", [[b"PING"]], [f"!ERR DB index is out of range: {local}"])
    expect(program, "TLS without the authority", f"rediss://localhost:{tls}", "command", [[b"PING"]], lambda got: got[0].startswith("!TLS: ") and got[0].endswith(f": localhost:{tls}"))
    expect(program, "TLS for another name", f"rediss://127.0.0.2:{tls}?roots={cert}", "command", [[b"PING"]], lambda got: "not for this host" in got[0])
    expect(program, "nobody there", "redis://127.0.0.1:1", "command", [[b"PING"]], ["!connection refused: 127.0.0.1:1"])
    expect(program, "no socket", f"unix://{folder}/none.sock", "command", [[b"PING"]], lambda got: got[0].startswith("!") and got[0].endswith(f": {folder}/none.sock"))
    for url in ["http://x", "redis://", "redis://:secret", "redis://u:secret", "redis://u:sec/ret@h", "redis://u:sec?ret@h", "redis://secret@h", "redis://:%zzsecret@h", "redis://u:@h", "redis://h/secret", "redis://h/-1", "redis://h:0", "redis://h:70000", "redis://h?db", "redis://h?secret=1&db=x",
                "redis://h?protocol=4", "redis://h?roots=x", "unix://", "unix://run/x.sock", "unix:///", "redis://:%ff@h", "redis://u:%4;secret@h"]:
        expect(program, url, url, "command", [[b"PING"]], lambda got: got[0].startswith("!") and ("secret" not in got[0] or "?secret=" in url))
    url = f"redis://{local}/1"
    for words in ["SELECT 2", "multi", "Subscribe x", "CLIENT reply off", "RESET", "auth x", "script Debug sync"]:
        expect(program, words, url, "command", [words.encode().split()], lambda got: got[0].startswith("!") and (" changes a connection" in got[0] or " leaves commands" in got[0]))
    expect(program, "other scripts", url, "command", [[b"SCRIPT", b"EXISTS", b"x"]], ["[:0]"])
    expect(program, "no words", url, "command", [[]], lambda got: "found an empty list" in got[0])
    expect(program, "no commands", url, "all", [], [])
    expect(program, "no commands", url, "transaction", [], [])
    expect(program, "a set name", url, "command", [[b"CLIENT", b"SETNAME", b"x"], [b"CLIENT", b"GETNAME"]], ok + ["_"])
    # A user who may not end a transaction must not leave one open.
    poor = f"redis://nomulti:pw@{local}/1"
    expect(program, "EXEC refused", poor, "transaction", [[b"SET", b"poor", b"1"]], lambda got: "NOPERM" in got[0])
    expect(program, "after it", poor, "command", [[b"GET", b"poor"]], ["_"])
    expect(program, "deaf", f"redis://deaf:pw@{local}", "listen", [[b"a", b"b"]], lambda got: got[0].startswith("!NOPERM"), timeoutMillis=3000)
    # Expiry in real time.
    expect(program, "short life", url, "set", [[b"short", b"1"]], ["yes"], number=150)
    expect(program, "short life", url, "new", [[b"short", b"2"]], ["no"], number=150)
    expect(program, "short life", url, "get", [[b"short"]], ["$" + b64("1")])
    time.sleep(.2)
    expect(program, "short life", url, "get", [[b"short"]], ["_"])
    expect(program, "no life", url, "expire", [[b"short"]], lambda got: got[0].startswith("!expected at least 1"), number=0)
    expect(program, "negative life", url, "set", [[b"short", b"1"]], lambda got: got[0].startswith("!expected expireMillis"), number=-1)
    # Large values and lists.
    part = random.Random(1).randbytes(100003)
    expect(program, "large", url, "command", [[b"EVAL", b"return redis.call('SET', KEYS[1], string.rep(ARGV[1], 200))", b"1", b"big", part]], ok)
    expect(program, "large", url, "copy", [[b"big", b"big2"]], ["yes"])
    expect(program, "large", url, "command", [[b"GET", b"big2"]], ["$" + b64(part * 200)])
    expect(program, "too large", url, "command", [[b"GET", b"big"], [b"PING"]], lambda got: "larger than 1000000 bytes" in got[0] and got[1] == "$" + b64("PONG"), maxBytes=1000000)
    script = b"local t = {} for i = 1, 300000 do t[i] = i end return t"
    expect(program, "long list", url, "command", [[b"EVAL", script, b"0"]], ["[" + ",".join(f":{i}" for i in range(1, 300001)) + "]"])
    plain.run([b"SELECT", b"1"])
    plain.run([b"DEL", b"big", b"big2"])
    # Each database, user and protocol has connections of its own.
    for n in (5, 6, 5): expect(program, "another database", f"redis://{local}/{n}", "command", [[b"GET", b"where"], [b"SET", b"where", b"%d" % n]], lambda got: got[0] in ("_", "$" + b64(b"%d" % n)) and got[1:] == ok)
    # Every kept connection dies between two calls, and the next one must not notice.
    for _ in range(20):
        plain.run([b"CLIENT", b"KILL", b"TYPE", b"normal", b"SKIPME", b"yes"])
        expect(program, "after a kill", url, "command", [[b"PING"]], ["$" + b64("PONG")])
    # Subscriptions, also over TLS and with a silent time that needs signs of life.
    for what, address in {"plain": url, "TLS": f"rediss://localhost:{tls}?roots={cert}"}.items():
        listener, got = Program(path), []
        news, rng = [b"news", b"\xff\r\n"], random.Random(what)
        thread = threading.Thread(target=lambda: got.append(listener.ask(address, "listen", [news], number=500, timeoutMillis=300)))
        thread.start()
        while plain.run([b"PUBSUB", b"NUMSUB", news[1]]) != f"[${b64(news[1])},:1]": time.sleep(.005)
        sent = []
        for i in range(500):
            sent.append((rng.choice(news), value(rng)))
            if i in (100, 200): time.sleep(.8)
            if i % 50 == 0: expect(program, "publish", url, "publish", [sent[-1]], [":1"])
            else: plain.run([b"PUBLISH", *sent[-1]])
        thread.join()
        want = ["ready"] + [b64(c) + " " + b64(d) for c, d in sent]
        if got[0]["results"] != want: fail(f"subscription {what}: {len(got[0]['results'])} messages, the last one {got[0]['results'][-1][:300]}")
        else: count("messages", 500)
        listener.end()
    # A server that has died without a word.
    silent = socket.create_server(("127.0.0.1", 0))

    def confirm():
        client, _ = silent.accept()
        client.recv(1000)
        client.sendall(b"*3\r\n$9\r\nsubscribe\r\n$1\r\na\r\n:1\r\n")
        time.sleep(3)

    threading.Thread(target=confirm, daemon=True).start()
    expect(program, "a dead server", f"redis://127.0.0.1:{silent.getsockname()[1]}", "listen", [[b"a"]], lambda got: "no sign of life" in got[-1], number=1, timeoutMillis=200)
    # An own server, since the speed counts only without the others.
    program.end()


def started(name, folder, *more, config=None):
    """A server without files on a free port, and that port."""
    with socket.create_server(("127.0.0.1", 0)) as free: port = free.getsockname()[1]
    process = subprocess.Popen([shutil.which("redis-server") or shutil.which("valkey-server"), *([config] if config else []), "--port", str(port), "--save", "", "--appendonly", "no", "--dir", folder, "--databases", "16", *map(str, more)], stdout=subprocess.DEVNULL)
    for _ in range(200):
        with contextlib.suppress(OSError):
            socket.create_connection(("127.0.0.1", port)).close()
            return process, port
        time.sleep(.05)
    process.kill()
    raise SystemExit(f"the {name} server does not start")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--speed", action="store_true", help="only measure how fast it is")
    options = parser.parse_args()
    running = []
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        try:
            (folder / "app.duo").write_text(SOURCE)
            subprocess.run([os.environ.get("DUORYN", HERE.parent / "duoryn"), "build", folder / "app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "9", "-subj", "/CN=fuzz", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
                            "-keyout", folder / "key.pem", "-out", folder / "cert.pem"], check=True, capture_output=True)
            with socket.create_server(("127.0.0.1", 0)) as free: tls = free.getsockname()[1]
            process, port = started("first", folder, "--unixsocket", folder / "redis.sock", "--tls-port", tls, "--tls-cert-file", folder / "cert.pem", "--tls-key-file", folder / "key.pem", "--tls-auth-clients", "no")
            running.append(process)
            if options.speed: return speed(folder, port, tls)
            process, closed = started("second", folder, "--requirepass", PASSWORD)
            running.append(process)
            (folder / "strange.conf").write_text('rename-command AUTH ""\nrename-command HELLO ""\n')
            process, strange = started("third", folder, config=folder / "strange.conf")
            running.append(process)
            exact(folder / "app")
            surroundings(folder / "app", folder, port, {"tls": tls, "closed": closed, "strange": strange})
            server = subprocess.Popen([folder / "app", "serve"], stdout=subprocess.PIPE, text=True)
            running.append(server)
            web = int(server.stdout.readline())
            end = time.time() + options.seconds
            threads = [threading.Thread(target=compared, args=("alone", options.seed, end, Program(folder / "app"), port, {}))]
            threads += [threading.Thread(target=compared, args=(f"web{i}", options.seed, end, Web(web), port, {"connections": 3})) for i in range(6)]
            threads += [threading.Thread(target=against_fake, args=(i, options.seed, end, folder / "app")) for i in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join()
            plain = Plain(port, 1)
            shared = plain.run([b"GET", b"shared"])
            if counts["shared"] and shared != "$" + b64(str(counts["shared"])): fail(f"the shared number is {shared} after {counts['shared']} increments")
            if server.poll() is not None: fail(f"the HTTP server ended with {server.returncode}")
        finally:
            for process in reversed(running): process.terminate()
            for process in running: process.wait()
    for failure in failures[:12]: print(failure)
    print(f"redis seed {options.seed}: {len(failures)} failures, " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    sys.stdout.flush()
    os._exit(bool(failures))


def speed(folder, port, tls):
    program = Program(folder / "app")
    for what, url in {"TCP": f"redis://127.0.0.1:{port}", "socket": f"unix://{folder}/redis.sock", "TLS": f"rediss://localhost:{tls}?roots={folder}/cert.pem"}.items():
        program.ask(url, "set", [[b"key", b"x" * 100]])
        one, many = [int(program.ask(url, kind, [[b"key"]], number=n)["results"][0]) for kind, n in (("speed", 20000), ("speed all", 200))]
        print(f"{what}: {one} GETs in a second one by one, {many} in pipelines of 1000")
    program.end()


main()
