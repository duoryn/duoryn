#!/usr/bin/env python3
"""Attack a server with HTTP/2: clients that keep to the rules check every answer, while others send random and
cut frames, leave in the middle, and processes of the server are killed.

    python3 tests/http2_fuzz.py --seed 1 --seconds 30 [--kill]
"""
import argparse
import collections
import contextlib
from pathlib import Path
import os
import random
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time

import http2_client as c

HERE = Path(__file__).parent
FIELDS = [(b":method", b"GET"), (b":method", b"POST"), (b":scheme", b"http"), (b":path", b"/echo"), (b":path", b"/large/100000"), (b":path", b"/both"), (b":authority", b"a"), (b"x", b"y\r\nz"), (b"host", b"b"),
          (b"content-length", b"5"), (b"transfer-encoding", b"chunked"), (b"cookie", b"a"), (b"", b""), (b"te", b"trailers"), (b"X", b"a"), (b":status", b"200"), (b"expect", b"100-continue")]


def good(r, port, stop, counts, kill):
    """Requests of all kinds, many at once. With --kill a request may fail, but no answer may be wrong."""
    while not stop.is_set():
        try:
            window = r.choice([65535, 65535, 1000, 1000000])
            with c.Client(port, settings=c.setting(4, window), first=window) as one:
                for _ in range(r.randrange(1, 8)):
                    if stop.is_set(): break
                    asked = {}
                    for _ in range(r.choice([1, 3, 20, 60])):
                        kind = r.random()
                        if kind < 0.5:
                            body = r.randbytes(r.choice([0, 1, 100, 5000, 16384, 50000, 150000]))
                            asked[one.ask(r, "/echo", "POST", body=body, pieces=True, more=[(b"content-length", b"%d" % len(body))] if r.random() < 0.5 else ())] = body
                        elif kind < 0.6:
                            size = r.choice([16, 1600, 160000])
                            asked[one.ask(r, f"/large/{size}")] = b"0123456789abcdef" * (size // 16)
                        elif kind < 0.7: asked[one.ask(r, "/parts/50")] = b"".join(b"%d," % i for i in range(50))
                        elif kind < 0.8: asked[one.ask(r, "/none")] = b""
                        else:
                            name = f"/p{r.randrange(10 ** 9)}"
                            asked[one.ask(r, name, pieces=True)] = f"GET {name} 0 127.0.0.1 plain".encode()
                    for number in sorted(asked, key=lambda _: r.random()):
                        if r.random() < 0.05 and not one.answers[number].done:
                            one.send(c.frame(c.RESET, 0, number, struct.pack(">I", 8)))
                            one.answers[number].reset = 8
                            counts["left"] += 1
                            continue
                        try: answer = one.answer(number, 20)
                        except c.Reset as e:
                            if not kill: raise AssertionError(f"request {number} was ended with {e.args[0]}")
                            counts["lost"] += 1
                            continue
                        if kill and answer.status in ("500", "502", "503"): counts["lost"] += 1
                        else:
                            assert answer.status == ("204" if asked[number] == b"" and answer.get("content-length") is None else "200"), answer.heads
                            assert answer.body == asked[number], (number, answer.body[:100], asked[number][:100])
                            counts["right"] += 1
        except (c.Gone, OSError) as e:
            if not kill:
                counts["wrong"] += 1
                print("a good client was sent away:", repr(e))
                stop.set()
        except AssertionError as e:
            counts["wrong"] += 1
            print("wrong:", repr(e)[:500])
            stop.set()


def wild(r, port, stop, counts):
    """Anything at all, as long as it looks a little like HTTP/2."""
    while not stop.is_set():
        try:
            with c.Client(port, start=c.START if r.random() < 0.95 else r.randbytes(24)) as one:
                sent = b""
                for _ in range(r.randrange(1, 60)):
                    kind, number = r.choice([0, 0, 1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 8, 9, 200]), r.choice([0, 1, 1, 2, 3, 5, 7, 2 ** 31 - 1, one.next, one.next])
                    data = r.randbytes(r.choice([0, 1, 4, 4, 5, 6, 8, 12, 100, 16384]))
                    if kind == 1 or kind == 9 and r.random() < 0.8:
                        data = one.block_of(r, [r.choice(FIELDS) for _ in range(r.randrange(8))] if r.random() < 0.5 else one.fields("/echo", "POST"))
                        if r.random() < 0.1: data = data[:r.randrange(len(data) + 1)]
                        if number == one.next: one.next += 2
                    if kind == 4 and r.random() < 0.8: data = b"".join(c.setting(r.randrange(8), r.choice([0, 1, 100, 16384, 65535, 2 ** 31 - 1, 2 ** 32 - 1])) for _ in range(r.randrange(4)))
                    if kind == 8 and r.random() < 0.8: data = struct.pack(">I", r.choice([0, 1, 1000, 65535, 2 ** 31 - 1]))
                    sent += c.frame(kind, r.choice([0, 1, 4, 5, 5, 5, 8, 13, 32, 37, 255]), number, data)
                if r.random() < 0.2:
                    broken = bytearray(sent)
                    for _ in range(3): broken[r.randrange(len(broken))] = r.randrange(256)
                    sent = bytes(broken)
                at = 0
                while at < len(sent):
                    size = r.choice([1, 9, 100, 5000, 100000])
                    one.send(sent[at:at + size])
                    at += size
                    if r.random() < 0.02: break
                if r.random() < 0.5:
                    one.wire.settimeout(r.choice([0.01, 0.2]))
                    while one.wire.recv(65536): pass
        except (OSError, c.Gone): pass
        counts["wild"] += 1


def children(pid):
    return [int(line) for line in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]


@contextlib.contextmanager
def ended(server):
    """A test that fails does not wait for its server."""
    try: yield
    except BaseException:
        server.kill()
        raise


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--seconds", type=float, default=30)
    options.add_argument("--kill", action="store_true")
    options = options.parse_args()
    r, stop, counts = random.Random(options.seed), threading.Event(), collections.Counter()
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([HERE.parent / "duoryn", "build", HERE / "http2.duo", "-o", Path(folder) / "server"], check=True, stdout=subprocess.DEVNULL)
        with open(Path(folder) / "log", "w+") as log, subprocess.Popen([Path(folder) / "server"], stdout=subprocess.PIPE, stderr=log) as server, ended(server):
            port = int(server.stdout.readline())
            def sockets():
                """The sockets of the server. It can close one while they are counted."""
                count = 0
                for entry in Path(f"/proc/{server.pid}/fd").iterdir():
                    with contextlib.suppress(FileNotFoundError): count += os.readlink(entry).startswith("socket:")
                return count
            time.sleep(1)
            usual = sockets()
            threads = [threading.Thread(target=good, args=(random.Random(r.random()), port, stop, counts, options.kill)) for _ in range(4)]
            threads += [threading.Thread(target=wild, args=(random.Random(r.random()), port, stop, counts)) for _ in range(4)]
            for thread in threads: thread.start()
            end = time.monotonic() + options.seconds
            while time.monotonic() < end and not stop.wait(0.05):
                if options.kill and r.random() < 0.2:
                    try: os.kill(r.choice(children(server.pid)), signal.SIGKILL)
                    except OSError: continue
                    counts["killed"] += 1
                assert server.poll() is None, "the server has ended"
            stop.set()
            for thread in threads: thread.join(60)
            # All connections have gone, so every descriptor comes back.
            left, last = time.monotonic() + 30, 0
            while time.monotonic() < left:
                last = sockets()
                if last <= usual: break
                time.sleep(0.2)
            else: raise AssertionError(f"{last} sockets stay open, and {usual} are usual. " + subprocess.run(["ss", "-tanp", f"( sport = :{port} or dport = :{port} )"], capture_output=True, text=True).stdout[:3000])
            with c.Client(port) as one: assert one.answer(one.ask(r, "/end-check")).body == b"GET /end-check 0 127.0.0.1 plain"
            server.send_signal(signal.SIGTERM)
            assert server.wait(12) == 0
            log.seek(0)
            faults = [line for line in log if "http2" in line or "hpack" in line]
            assert not faults, faults[:10]
    print(dict(counts))
    if counts["wrong"] or not counts["right"]: sys.exit(1)


if __name__ == "__main__": main()
