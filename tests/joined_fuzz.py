#!/usr/bin/env python3
"""Visitors that passOn joins with another server, against a model of the bytes.

Both sides send random amounts at random moments, read slowly or not at all for a while, and end in
several ways. Whatever arrives has to be the beginning of what the other side has sent, and all of it when
that side has ended in order. With --kill, workers die at random moments. A pair may be cut off then,
but nobody may wait for nothing. At the end the server has no more descriptors than before.

    python3 -B tests/joined_fuzz.py --seconds 40 --seed 1 --tls --kill
"""
import argparse, asyncio, contextlib, hashlib, os, pathlib, random, signal, ssl, subprocess, sys, tempfile, time

parser = argparse.ArgumentParser()
parser.add_argument("--seconds", type=float, default=40)
parser.add_argument("--seed", type=int, default=random.SystemRandom().randrange(10**6))
parser.add_argument("--tls", action="store_true")
parser.add_argument("--kill", action="store_true")
parser.add_argument("--compiler", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parent.parent / "duoryn")
parser.add_argument("--pauses", metavar="PLACES", help="the runtime of this compiler comes from server_pauses.py, and these places are slow")
args = parser.parse_args()
TLS, KILL, SEED, SECONDS, COMPILER = args.tls, args.kill, args.seed, args.seconds, args.compiler.resolve()
WORKERS, PAIRS = 3, 20 if args.pauses else 60
CODE = '''use http
use https
use proxy
fn handle(req: Request) -> Response uses net, connect, files, clock, random {
    return match passOn(req, PassTo { server: "unix:back.sock", timeoutMillis: 20000 }) { Ok(r) { r } Err(why) { Response { status: 502, body: why } } }
}
fn main() uses net, args, console, connect, files, clock, random {
    if arg(0) == "tls" { useCertificate("good.pem", "good.key")? }
    print(listen(0)?)
    serveHttp(handle, 3)
}'''
STREAM = hashlib.shake_128(b"what both sides send").digest(1 << 25)
MOST = 1 << 22
count = dict(pairs=0, bytes=0, cut=0, killed=0, ends=0)
problems = []

def children(pid):
    return [int(p) for p in pathlib.Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]

class Side:
    """One end of a pair: `sent` bytes from its own place in STREAM, and `got` from that of the other one."""
    def __init__(self, reader, writer, own, others):
        self.reader, self.writer, self.own, self.others = reader, writer, own, others
        self.sent = self.got = 0
        self.closed = self.broken = False

    async def receives(self, rng, slow, name):
        try:
            while True:
                data = await asyncio.wait_for(self.reader.read(rng.choice([1, 100, 4096, 65536, 1 << 20])), 75)
                if not data: break
                at = self.others + self.got
                if data != STREAM[at:at + len(data)]:
                    good = next(i for i in range(len(data) + 1) if data[i:i + 1] != STREAM[at + i:at + i + 1])
                    found = STREAM.find(data[good:good + 16]) if len(data) >= good + 16 else None
                    problems.append(f"{name}: wrong bytes behind {self.got + good}, there are those of {found} in place of {at + good} from {self.others}, sent {self.other.sent}")
                    break
                self.got += len(data)
                count["bytes"] += len(data)
                if slow and rng.random() < .1: await asyncio.sleep(rng.choice([.01, .2, 1.5]))
        except asyncio.TimeoutError:
            problems.append(f"{name}: waits for nothing behind {self.got}, the other side has sent more or has gone")
        except (OSError, ssl.SSLError): self.broken = True
        self.closed = True

    async def sends(self, rng, end, slow, stop):
        try:
            while time.monotonic() < end and not self.closed and not stop.is_set():
                n = min(rng.choice([1, 2, 125, 1000, 16384, 16385, 65535, 65536, 65537, 300000, 1500000]), MOST - self.sent)
                if n == 0: break
                self.writer.write(STREAM[self.own + self.sent:self.own + self.sent + n])
                self.sent += n
                if slow or n > 100000: await self.writer.drain()
                if rng.random() < .7: await asyncio.sleep(rng.choice([0, 0, .001, .02, .3]))
            await self.writer.drain()
        except (OSError, ssl.SSLError): self.broken = True

async def pair(port, context, accepted, rng, stop, name):
    # Each side has a stretch of its own, so bytes of another pair show.
    own, others = ((name * 1000003 + i * 7000003) % (len(STREAM) - MOST) for i in (0, 1))
    early = rng.choice([0, 0, 1, 700, 20000])
    here = there = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, ssl=context, server_hostname="localhost" if context else None, limit=1 << 21), 30)
        here = Side(reader, writer, own, others)
        # What the client sends too early belongs to the stream already.
        writer.write(b"GET /%d HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n" % name + STREAM[own:own + early])
        here.sent = early
        accepted[name] = asyncio.get_running_loop().create_future()
        # Without the other server comes an answer of 500, when its worker has died before that.
        begins = asyncio.create_task(reader.readuntil(b"\r\n\r\n"))
        await asyncio.wait([accepted[name], begins], timeout=30, return_when=asyncio.FIRST_COMPLETED)
        if not accepted[name].done(): raise ConnectionError(begins.result()) if begins.done() else TimeoutError
        head, back, answer = accepted[name].result()
        there = Side(head, back, others, own)
        first = rng.choice([0, 1, 5000, 100000])
        back.write(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n" + STREAM[others:others + first])
        there.sent = first
        here.other, there.other = there, here
        line = await asyncio.wait_for(begins, 30)
        if not line.startswith(b"HTTP/1.1 101 "): raise ConnectionError(line)
        end = time.monotonic() + rng.choice([0, .1, 1, 3, 8])
        slow = rng.random() < .4, rng.random() < .4
        work = [asyncio.create_task(here.receives(rng, slow[0], f"pair {name} client")), asyncio.create_task(there.receives(rng, slow[1], f"pair {name} server"))]
        await asyncio.gather(here.sends(rng, end, slow[0], stop), there.sends(rng, end, slow[1], stop))
        # One side ends, in order or in the middle of everything.
        one, other = (here, there) if rng.random() < .5 else (there, here)
        abrupt = rng.random() < .2
        if abrupt: one.writer.transport.abort()
        else:
            # Everything is on its way to the other side, and nothing of it may be lost.
            until = time.monotonic() + 60
            while one.got < other.sent and not one.closed and time.monotonic() < until: await asyncio.sleep(.01)
            one.writer.close()
        # The side that has closed itself waits for nothing. Python does not always tell its reader.
        await asyncio.wait_for(work[one is here], 90)
        work[one is there].cancel()
        whole = other.got == one.sent
        if not abrupt and not whole:
            if KILL and count["killed"]: count["cut"] += 1
            else: problems.append(f"pair {name}: {other.got} of {one.sent} bytes have arrived before the end, client {one is here}, broken {one.broken} {other.broken}")
        count["ends"] += 1
    except (OSError, ssl.SSLError, asyncio.IncompleteReadError) as why:
        if KILL and count["killed"]: count["cut"] += 1
        else: problems.append(f"pair {name}: {why!r}")
    except asyncio.TimeoutError: problems.append(f"pair {name}: nobody answers")
    finally:
        accepted.pop(name, None)
        for one in filter(None, (here, there)):
            # Python forgets the loop of a transport that has closed itself.
            with contextlib.suppress(AttributeError): one.writer.transport.abort()

async def many(port, context, accepted, processes):
    """How many processes the server has while 200 pairs are open and quiet."""
    writers = []
    for name in range(1000001, 1000201):
        accepted[name] = asyncio.get_running_loop().create_future()
        reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=context, server_hostname="localhost" if context else None)
        writer.write(b"GET /%d HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n" % name)
        _, back, _ = await asyncio.wait_for(accepted[name], 30)
        back.write(b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
        await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        writers += writer, back
    until = time.monotonic() + 30
    while processes() > WORKERS and time.monotonic() < until: await asyncio.sleep(.5)
    for writer in writers: writer.transport.abort()
    return processes()

async def main(folder):
    context = None
    if TLS:
        make = lambda *words: subprocess.run(["openssl", *words], cwd=folder, check=True, capture_output=True)
        make("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", "good.key", "-out", "good.pem", "-days", "9", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost")
        context = ssl.create_default_context(cafile=folder / "good.pem")
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.minimum_version = ssl.TLSVersion.TLSv1_3
    (folder / "joined.duo").write_text(CODE)
    subprocess.run([COMPILER, "build", "joined.duo", "-o", "joined"], cwd=folder, check=True, capture_output=True)
    accepted = {}
    async def back(reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            waiting = accepted.get(int(head.split(b" ")[1][1:]))
            if waiting and not waiting.done(): waiting.set_result((reader, writer, head))
            else: writer.transport.abort()
        except (OSError, asyncio.IncompleteReadError): writer.transport.abort()
    server = await asyncio.start_unix_server(back, folder / "back.sock", limit=1 << 21, backlog=500)
    errors = open(folder / "errors.txt", "wb")
    proc = subprocess.Popen([folder / "joined", "tls" if TLS else "plain", *[args.pauses] * bool(args.pauses)], cwd=folder, stdout=subprocess.PIPE, stderr=errors)
    port = int(proc.stdout.readline())
    await asyncio.sleep(1)
    descriptors = lambda: len(os.listdir(f"/proc/{proc.pid}/fd"))
    before = descriptors()
    rng, stop, end = random.Random(SEED), asyncio.Event(), time.monotonic() + SECONDS
    async def runs():
        while time.monotonic() < end and len(problems) < 5:
            count["pairs"] += 1
            await pair(port, context, accepted, random.Random(rng.randrange(1 << 60)), stop, count["pairs"])
    async def kills():
        while time.monotonic() < end:
            await asyncio.sleep(rng.uniform(.02, .5))
            here = children(proc.pid)
            if here:
                count["killed"] += 1
                try: os.kill(rng.choice(here), signal.SIGKILL)
                except ProcessLookupError: pass
    work = [asyncio.create_task(runs()) for _ in range(PAIRS)]
    if KILL: work.append(asyncio.create_task(kills()))
    await asyncio.gather(*work)
    after, until = descriptors(), time.monotonic() + 40
    while after > before and time.monotonic() < until:
        await asyncio.sleep(.5)
        after = descriptors()
    if after > before: problems.append(f"{after - before} descriptors stay open: " + str([os.readlink(f"/proc/{proc.pid}/fd/{n}") for n in os.listdir(f"/proc/{proc.pid}/fd")]))
    # Those that stood in while the answers of the other server were awaited have left again.
    quiet = await many(port, context, accepted, lambda: len(children(proc.pid)))
    if quiet > WORKERS: problems.append(f"{quiet} processes beside idle pairs that need none")
    if proc.poll() is not None: problems.append(f"the server has ended with {proc.returncode}")
    proc.terminate()
    if proc.wait(timeout=15) != 0: problems.append(f"the server ends with {proc.returncode}")
    said = [line for line in (folder / "errors.txt").read_text(errors="replace").splitlines() if "was ended from outside" not in line]
    if said: problems.append(f"the server says: {said[:4]}")
    server.close()
    print(f"seed {SEED}{' with TLS' * TLS}{' and killed workers' * KILL}: {count}, {quiet} processes with 200 idle pairs, {len(problems)} problems")
    for line in problems[:20]: print(" ", line)

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=os.environ.get("DUORYN_TEST_DIR")) as folder: asyncio.run(main(pathlib.Path(folder)))
    sys.exit(1 if problems else 0)
