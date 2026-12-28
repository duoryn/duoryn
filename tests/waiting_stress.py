"""Many requests that wait at the same time, beside short ones, files, handlers that die, a thousand
streams of events and 64 calculations that never end by themselves.

usage: waiting_stress.py DUORYN REQUESTS SECONDS

Each waiting request takes a process and about 135 KiB. With more than the system allows, the
server has to answer all of them in turn."""
import json
import os
from pathlib import Path
import re
import resource
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

duoryn, n, rest = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
folder = Path(tempfile.mkdtemp())
(folder / "a.duo").write_text('''use http
fn handle(req: Request) -> Response uses net, clock, files {
    if req.path == "/state" { return Response { body: toJson(poolState()) } }
    if req.path.startsWith("/file/") {
        let ok = writeFile("f" + req.path.slice(6), req.path.slice(6).asBytes()).isOk()
        sleepMillis(300)
        return Response { body: if ok { "ok" } else { "no" } }
    }
    if req.path == "/events" {
        startStream(200, "text/event-stream")
        for i in 0..20 {
            sendPart(("data: " + intText(i) + "\\n\\n").asBytes())
            sleepMillis(250)
        }
        return Response { body: "" }
    }
    if req.path == "/endless" {
        timeLimit(6000)
        var x = 1
        while x != 0 { x = (x * 31 + 7) %% 1000003 + 1 }
        return Response { body: intText(x) }
    }
    if req.path == "/die" { sleepMillis(500) let list = [1] return Response { body: intText(list[parseInt("5").getOr(0)]) } }
    sleepMillis(%d)
    return Response { body: "slept" }
}
fn main() uses net, console, clock, files { waitLimit(%d) connectionLimit(60000) slowLimit(120) print(listenOn("unix:s", 0)?) serveHttp(handle, 4, 300) }''' % (rest * 1000, n + 1300))
subprocess.run([duoryn, "build", "a.duo", "-o", "a"], cwd=folder, check=True)
hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
log = open(folder / "log", "wb")
p = subprocess.Popen([folder / "a"], cwd=folder, stdout=subprocess.PIPE, stderr=log)
p.stdout.readline()
def ask(path):
    s = socket.socket(socket.AF_UNIX); s.settimeout(120)
    s.connect(str(folder / "s")); s.sendall(b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % path.encode()); return s
def read(s):
    d = b""
    while x := s.recv(65536): d += x
    s.close(); return d
free = lambda: int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read())[1])
t0, m0 = time.monotonic(), free()
many = [ask("/sleep") for _ in range(n)]
while True:
    began = time.monotonic(); state = json.loads(read(ask("/state")).split(b"\r\n\r\n")[1]); took = time.monotonic() - began
    if state[15] >= n or time.monotonic() - t0 > rest - 10: break
    time.sleep(.5)
print(f"{state[15]} wait after {time.monotonic() - t0:.1f} s, {(m0 - free()) / max(state[15], 1):.0f} KiB each, processes {state[0]}")
times = []
for _ in range(100):
    b = time.monotonic(); read(ask("/state")); times.append(time.monotonic() - b)
print(f"short request beside them: middle {sorted(times)[50] * 1000:.1f} ms, slowest {max(times) * 1000:.1f} ms")
def shorts(what):
    """A hundred short requests beside something. The slowest may take two seconds, for a computer that has much to do."""
    times = []
    for _ in range(100):
        b = time.monotonic(); read(ask("/state")); times.append(time.monotonic() - b)
        time.sleep(.01)
    print(f"short request beside {what}: middle {sorted(times)[50] * 1000:.1f} ms, slowest {max(times) * 1000:.1f} ms")
    return max(times) < 2
streams = [ask("/events") for _ in range(1000)]
time.sleep(.5)
quick = shorts("1,000 streams")
endless = [ask("/endless") for _ in range(64)]
time.sleep(.5)
quick = shorts("64 endless calculations") and quick
events = b"".join(b"data: %d\n\n" % i for i in range(20))
def parts(data):
    """The content of an answer in parts, or None without its end."""
    data, whole = data.partition(b"\r\n\r\n")[2], b""
    while data:
        size, _, data = data.partition(b"\r\n")
        if int(size, 16) == 0: return whole
        whole, data = whole + data[:int(size, 16)], data[int(size, 16) + 2:]
whole = sum(parts(read(s)) == events for s in streams)
ended = sum(b" 504 " in read(s)[:20] for s in endless)
print(f"streams whole {whole} of 1000, calculations ended by their limit {ended} of 64")
files = [ask(f"/file/{i}") for i in range(100)]
dead = [ask("/die") for _ in range(50)]
saved = sum(read(s).endswith(b"ok") for s in files)
died = sum(b" 500 " in read(s)[:20] for s in dead)
same = all((folder / f"f{i}").read_text() == str(i) for i in range(100))
good = sum(read(s).endswith(b"slept") for s in many)
print(f"files {saved} of 100, died {died} of 50, contents right {same}, answers {good} of {n}")
time.sleep(1)
state = json.loads(read(ask("/state")).split(b"\r\n\r\n")[1])
began = time.monotonic()
p.send_signal(signal.SIGTERM)
code = p.wait(60)
print(f"state at the end {state}, stopped with {code} after {time.monotonic() - began:.1f} s")
shutil.rmtree(folder)
sys.exit(0 if quick and (whole, ended) == (1000, 64) and (saved, died, same, good, code) == (100, 50, True, n, 0) and state[2:4] == [1, 114] else 1)

