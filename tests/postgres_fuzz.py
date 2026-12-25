"""The PostgreSQL client against a server that sometimes says something wrong.

A small server speaks the protocol, also the login with a password. It sends
random tables, errors and notices in random pieces. Many answers are damaged:
bytes change, disappear or come twice, messages change places, numbers become
too large. An answer without damage has to arrive exactly. With damage the
program may get an error or other values, but it has to go on, within its time
limit, and the next answer must be right again.

    python3 -B tests/postgres_fuzz.py --seconds 60 --seed 1
"""
import argparse
import base64
import collections
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import random
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
PASSWORD = "secret word"
WORDS = ["", "a", "Ada", 'a "quoted" one', "größer", "🙂", "null", "\\", "line\nbreak", "7", "x" * 300]
NAMES = {16: "d", 20: "a", 25: "b", 701: "c"}


def packet(kind, body):
    return kind + struct.pack(">I", len(body) + 4) + body


class Table:
    """What the server answers to one statement, and what the program has to make of it."""
    def __init__(self, rng, typed):
        if typed:
            self.columns = [(NAMES[type], type) for type in rng.sample(list(NAMES), 4)]
        else:
            self.columns = [(rng.choice(["id", "name", "größe", 'a "b"', "a/b", "x~"]) + str(i), rng.choice([16, 20, 25, 701, 1043, 1700, 9999])) for i in range(rng.choice([0, 1, 2, 5, 40]))]
        self.rows = [[self.value(rng, type) for _, type in self.columns] for _ in range(rng.choice([0, 1, 2, 3, 30]))]
        self.typed = typed
        self.tag = rng.choice(["SELECT", "INSERT 0", "UPDATE"]) + f" {len(self.rows)}"
        self.problem = None
        if rng.random() < .15:
            self.problem = {"C": rng.choice(["23505", "42601", "XX000"]), "M": rng.choice(WORDS[1:])}
            if rng.random() < .5: self.problem |= {"P": "7", "H": "Perhaps something else"}

    @staticmethod
    def value(rng, type):
        if rng.random() < .2: return None
        if type == 16: return rng.choice("tf")
        if type == 20: return str(rng.choice([0, 1, -5, 2 ** 63 - 1, -2 ** 63, rng.randrange(10 ** 6)]))
        if type == 701: return rng.choice(["0", "1.5", "-2.25", "1e+30", "100000"])
        return rng.choice(WORDS)

    def messages(self):
        """The answers to Describe and Execute."""
        if self.problem:
            return [], [packet(b"E", b"".join(k.encode() + v.encode() + b"\0" for k, v in self.problem.items()) + b"\0")]
        first = [packet(b"T", struct.pack(">H", len(self.columns)) + b"".join(
            name.encode() + b"\0" + struct.pack(">IHIhih", 0, 0, type, -1, -1, 0) for name, type in self.columns))]
        rows = [packet(b"D", struct.pack(">H", len(row)) + b"".join(
            b"\xff\xff\xff\xff" if v is None else struct.pack(">I", len(v.encode())) + v.encode() for v in row)) for row in self.rows]
        return first, [*rows, packet(b"C", self.tag.encode() + b"\0")]

    def right(self, got, records):
        if self.problem:
            p = self.problem
            return got == "-" + p["C"] + " " + p["M"].replace("\n", " ") + (" at character " + p["P"] if "P" in p else "") + (". " + p["H"] if "H" in p else "")
        if not got.startswith("+"): return False
        found = json.loads(got[1:])
        if records:
            make = {16: lambda v: v == "t", 20: int, 25: str, 701: float}
            return found == [{name: None if v is None else make[type](v) for (name, type), v in zip(self.columns, row)} for row in self.rows]
        return found == {"columns": [name for name, _ in self.columns], "rows": self.rows, "affected": len(self.rows), "open": False, "types": [type for _, type in self.columns]}


def damaged(rng, data):
    """Change something in the bytes of an answer."""
    data = bytearray(data)
    starts, at = [], 0
    while at < len(data):
        starts.append(at)
        at += 1 + struct.unpack(">I", data[at + 1:at + 5])[0]
    for _ in range(rng.choice([1, 1, 1, 2, 5])):
        if len(data) < 6: break
        place, n = rng.randrange(len(data)), rng.randrange(1, 9)
        start = min(rng.choice(starts), len(data) - 5)
        stop = min([s for s in starts if s > start], default=len(data))
        way = rng.randrange(10)
        if way == 0: data[place] ^= 1 << rng.randrange(8)
        if way == 1: data[place] = rng.choice([0, 1, 48, 57, 127, 128, 255])
        if way == 2: del data[place:place + n]
        if way == 3: data[place:place] = rng.randbytes(n)
        if way == 4: data[start:start] = data[start:stop] * rng.choice([1, 2, 30])
        if way == 5: del data[start:stop]
        if way == 6: data[start + 1:start + 5] = struct.pack(">I", rng.choice([0, 3, 4, 5, 6, 2 ** 31, 2 ** 32 - 1, rng.randrange(400)]))
        if way == 7: data[start] = rng.choice(b"TDCEZ123nIGHWSNAR")
        if way == 8 and stop - start > 7: data[start + 5:start + 7] = struct.pack(">H", rng.choice([0, 1, 2, 3, 5, 41, 65535]))
        if way == 9:
            # A message with a right length and wrong contents.
            kind = rng.choice([b"T", b"D", b"C", b"E", b"Z", b"1", b"2"])
            body = rng.choice([b"", b"\0", b"SELECT 999999999999999999\0", b"\0\1\0\0\0\0", b"\0\1\0\0\0\1", b"\0\4" + b"\0\0\0\0" * 4, rng.randbytes(rng.randrange(20))])
            data[start:start] = packet(kind, body) * rng.choice([1, 1, 12])
    return bytes(data)


class Server:
    """One port and the plan for the call that the program makes at this moment."""
    def __init__(self, rng):
        self.rng, self.plan = rng, None
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            client, _ = self.socket.accept()
            threading.Thread(target=self.serve, args=(client,), daemon=True).start()

    def send(self, client, data):
        cuts = sorted(self.rng.randrange(len(data) + 1) for _ in range(self.rng.choice([0, 0, 1, 3])))
        for a, b in zip([0, *cuts], [*cuts, len(data)]):
            if a < b: client.sendall(data[a:b])
            if self.rng.random() < .1: time.sleep(.001)

    def spoiled(self, client, data):
        """Send a damaged answer, then end the connection or fall silent."""
        self.send(client, damaged(self.rng, data))
        if self.plan["silent"]: time.sleep(.3)
        raise EOFError

    def serve(self, client):
        client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        client.settimeout(20)
        stream = client.makefile("rb")

        def take(n):
            data = stream.read(n)
            if len(data) < n: raise EOFError
            return data

        def message():
            kind, size = struct.unpack(">cI", take(5))
            return kind, take(size - 4)

        with contextlib.suppress(OSError, EOFError), client, stream:
            size, code = struct.unpack(">II", take(8))
            take(size - 8)
            if code == 80877102: return
            self.login(client, message)
            names, bound, out = {}, None, b""
            index = 0
            failed = False
            while True:
                kind, body = message()
                plan = self.plan
                if kind == b"X": return
                if kind == b"S":
                    out += packet(b"Z", b"I")
                    failed = False
                    if index in plan["damage"]: self.spoiled(client, out)
                    self.send(client, out)
                    out, index = b"", index + 1
                    continue
                if failed: continue
                if self.rng.random() < .03: out += self.rng.choice([packet(b"N", b"SNOTICE\0Mhello\0\0"), packet(b"S", b"TimeZone\0UTC\0"), packet(b"A", b"\0\0\0\1x\0y\0")])
                if kind == b"P":
                    name, sql = body.split(b"\0")[:2]
                    names[name] = int(sql.split()[1])
                    out += packet(b"1", b"")
                if kind == b"C":
                    names.pop(body[1:-1], None)
                    out += packet(b"3", b"")
                if kind == b"B":
                    index = names[body.split(b"\0")[1]]
                    bound = plan["tables"][index]
                    out += packet(b"2", b"")
                if kind == b"D":
                    out += b"".join(bound.messages()[0])
                if kind == b"E":
                    out += b"".join(bound.messages()[1])
                    failed = bound.problem is not None

    def login(self, client, message):
        plan, rng = self.plan, self.rng
        done = b"".join([packet(b"R", bytes(4)), packet(b"S", b"server_version\x0018\0"), packet(b"K", struct.pack(">II", rng.randrange(2 ** 32), rng.randrange(2 ** 32))), packet(b"Z", b"I")])
        step = plan["login"]
        if plan["trust"]:
            if step: self.spoiled(client, done)
            return self.send(client, done)
        ask = packet(b"R", struct.pack(">I", 10) + b"SCRAM-SHA-256-PLUS\0SCRAM-SHA-256\0\0")
        if step == 1: self.spoiled(client, ask)
        self.send(client, ask)
        kind, body = message()
        first = body[body.index(b"\0") + 5:].decode()[3:]
        salt, rounds = rng.randbytes(rng.choice([1, 16, 60])), rng.choice([1, 2, 4096])
        nonce = first.split("r=")[1] + base64.b64encode(rng.randbytes(9)).decode()
        challenge = f"r={nonce},s={base64.b64encode(salt).decode()},i={rounds}"
        ask = packet(b"R", struct.pack(">I", 11) + challenge.encode())
        if step == 2: self.spoiled(client, ask)
        self.send(client, ask)
        kind, body = message()
        final, proof = body.decode().rsplit(",p=", 1)
        text = f"{first},{challenge},{final}".encode()
        salted = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), salt, rounds)
        key = hmac.digest(salted, b"Client Key", "sha256")
        sign = hmac.digest(hashlib.sha256(key).digest(), text, "sha256")
        if bytes(a ^ b for a, b in zip(key, sign)) != base64.b64decode(proof): plan["wrong"] = "the program has sent a wrong proof"
        proof = hmac.digest(hmac.digest(salted, b"Server Key", "sha256"), text, "sha256")
        if plan["liar"]: proof = rng.choice([rng.randbytes(32), bytes(32), proof[:31], b""])
        answer = packet(b"R", struct.pack(">I", 12) + b"v=" + base64.b64encode(proof)) + done
        if plan["liar"] == 2: answer = done
        if step == 3: self.spoiled(client, answer)
        self.send(client, answer)


counts, lock = collections.Counter(), threading.Lock()


def ended(client, failures):
    if client:
        client.stdin.close()
        if client.wait(10): failures.append(f"the program ended with {client.returncode}")


def calls(number, seed, end, program, failures):
    rng = random.Random(f"{seed}/{number}")
    server = Server(random.Random(f"{seed}/{number}/server"))
    client, turn, spoiled, user = None, 0, True, ""
    while time.time() < end and len(failures) < 12:
        # The connections of earlier users stay open as long as the program runs.
        if turn % 300 == 0:
            ended(client, failures)
            client = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        turn += 1
        kind = rng.choice(["texts", "records", "all", "all records"])
        records = "records" in kind
        tables = [Table(rng, records) for _ in range(rng.choice([1, 1, 2, 5]))]
        damage = {i for i in range(len(tables)) if rng.random() < .5} if rng.random() < .6 else set()
        # A new user means a new connection with a login of its own. The server
        # ends a connection after a damaged answer, perhaps only when the next call has begun.
        fresh, trust = spoiled or rng.random() < .3, rng.random() < .3
        if fresh: user = f"u{turn}"
        liar = rng.choice([1, 2]) if fresh and not trust and rng.random() < .2 else 0
        login = rng.choice([1, 2, 3]) if fresh and not liar and rng.random() < .4 else 0
        spoiled, silent = bool(damage or login or liar), rng.random() < .05
        plan = server.plan = {"tables": tables, "damage": damage, "login": login, "trust": trust, "liar": liar, "silent": silent, "wrong": ""}
        millis = 100 if silent else 3000
        ask = {"url": f"postgres://{user}:{PASSWORD.replace(' ', '%20')}@127.0.0.1:{server.port}/db", "kind": kind, "millis": millis,
               "statements": [f"select {i}" for i in range(len(tables))], "value": rng.choice([None, "one", "x" * 5000])}
        client.stdin.write(json.dumps(ask) + "\n")
        client.stdin.flush()
        line = client.stdout.readline()
        where = f"seed {seed}/{number}, call {turn}, {kind}, damage {sorted(damage)}, login {login}, liar {liar}"
        if not line:
            failures.append(f"{where}: the program ended with {client.wait()}")
            return
        got = json.loads(line)
        with lock:
            counts["calls"] += 1
            counts["damaged"] += bool(damage or login)
            counts["errors"] += sum(r.startswith("-") for r in got["results"])
        if len(got["results"]) != len(tables): failures.append(f"{where}: {len(got['results'])} results for {len(tables)} statements")
        if plan["wrong"]: failures.append(f"{where}: {plan['wrong']}")
        # Each statement of "texts" and "records" is a call of its own.
        if got["millis"] > (millis + 200) * (1 if kind.startswith("all") else len(tables)): failures.append(f"{where}: took {got['millis']} ms with a limit of {millis} ms")
        if liar and any(not r.startswith("-") for r in got["results"]): failures.append(f"{where}: trusted a server without the password")
        if damage or login or liar: continue
        for i, (table, result) in enumerate(zip(tables, got["results"])):
            if not table.right(result, records): failures.append(f"{where}: statement {i} gave {result[:600]}, the server has sent {table.columns} {table.rows} {table.problem}"[:1500])
    ended(client, failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    failures = []
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / "client"
        compiler = os.environ.get("DUORYN", HERE.parent / "duoryn")
        subprocess.run([compiler, "build", HERE / "postgres_fuzz.duo", "-o", program], check=True, stdout=subprocess.DEVNULL)
        end = time.time() + args.seconds
        threads = [threading.Thread(target=calls, args=(i, args.seed, end, program, failures)) for i in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
    for failure in failures[:12]: print(failure)
    print(f"{counts['calls']} calls, {counts['damaged']} with a damaged answer, {counts['errors']} errors, {len(failures)} failures")
    sys.stdout.flush()
    os._exit(bool(failures))


main()
