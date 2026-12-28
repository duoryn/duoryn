#!/usr/bin/env python3
"""Counts what typical work costs, in instructions of the processor, and compares it with tests/costs.json.

python3 -B tests/costs.py                       compares, exit 1 when something costs over 3 % more or less
python3 -B tests/costs.py --record "REASON"     writes the new numbers, with the reason beside each one that changed
python3 -B tests/costs.py --profile CASE        shows the functions in which a case spends its instructions

A time depends on what else the machine does. The number of instructions hardly does, so it shows a change of one
percent on a busy machine too. It says nothing about waiting. Needs Linux, perf and a processor whose counters may be
read, if necessary through sudo without a password.
"""
import argparse, json, os, shutil, signal, socket, statistics, subprocess, sys, tempfile, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEPT = ROOT / "tests/costs.json"
LIMIT = .03

SERVER = '''use http
fn handle(_req: Request) -> Response uses net { return %s }
fn main() uses net, console { print(listen(0)?) serveHttp(handle, 4) }'''
PASSES = '''use http
use proxy
fn handle(req: Request) -> Response uses files, net, random, clock, connect {
    return passOn(req, PassTo { server: "unix:behind.sock" }).getOr(Response { status: 502, body: "" })
}
fn main() uses files, net, random, clock, connect, console { print(listen(0)?) serveHttp(handle, 64) }'''
# Two connections to another server for each request. This process kept the second one last, so it has to look for the first.
BORROWS = '''use http
fn borrow() -> Int uses connect, net, clock {
    let id = keptConnection("behind", 8, 1000).getOr(-1)
    return if id == 0 { openConnection("\\u0001\\u0000behind.sock\\u0000".asBytes(), false, "behind", 1000).getOr(-1) } else { id }
}
fn handle(_req: Request) -> Response uses connect, net, clock {
    let a = borrow()
    let b = borrow()
    let both = keepConnection(a) && keepConnection(b)
    return Response { status: if both { 200 } else { 500 }, body: "" }
}
fn main() uses files, net, clock, connect, console { waitLimit(0) print(listen(0)?) serveHttp(handle, 1) }'''
# What a browser sends with a click, and what a server in front of a program answers to it.
BROWSER = b"""Connection: keep-alive
sec-ch-ua: "Chromium";v="143", "Not A(Brand";v="24"
sec-ch-ua-mobile: ?0
sec-ch-ua-platform: "Linux"
Upgrade-Insecure-Requests: 1
User-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8
Sec-Fetch-Site: same-origin
Sec-Fetch-Mode: navigate
Sec-Fetch-Dest: document
Referer: https://www.example.com/orders
Accept-Encoding: gzip, deflate, br, zstd
Accept-Language: en-US,en;q=0.9
Cookie: session=5f2b8c1d9e7a4b60; theme=dark
""".replace(b"\n", b"\r\n")
PAGE = b"""Content-Type: text/html; charset=utf-8
Cache-Control: private, max-age=0
ETag: W/"11-5f2b8c1d"
Vary: Accept-Encoding
X-Content-Type-Options: nosniff
X-Frame-Options: SAMEORIGIN
Set-Cookie: session=5f2b8c1d9e7a4b60; Path=/; HttpOnly; Secure; SameSite=Lax
Date: Sun, 27 Dec 2026 12:00:00 GMT
Connection: keep-alive
""".replace(b"\n", b"\r\n")
# Each program does its work once. The start of a program costs next to nothing.
PROGRAMS = {
    "calls": "fn fib(n: Int) -> Int { return if n < 2 { n } else { fib(n - 1) + fib(n - 2) } }\nfn main() uses console { print(fib(30)) }",
    "numbers in a list": "fn main() uses console { var a = [0] for i in 1..400000 { a.push(i * 7919 % 100003) } var s = 0 for i in 0..a.len { s += a[i] } print(s) }",
    "sorting": "fn main() uses console { var a = [0] for i in 1..200000 { a.push(i * 7919 % 1000003) } print(sorted(a)[1000]) }",
    "a map of texts": 'fn main() uses console { var m = emptyMap<Text, Int>() for i in 0..100000 { m.getOr("key" + intText(i % 5000), 0) += i } print(m.len) }',
    "joining texts": 'fn main() uses console { var t = "" for i in 0..200000 { t += "ab" + intText(i) } print(t.len) }',
    "JSON of records": '''record Item { id: Int, name: Text, price: Float }
fn main() uses console {
    var list: List<Item> = []
    for i in 0..20000 { list.push(Item { id: i, name: "item " + intText(i), price: 1.5 }) }
    let text = toJson(list)
    let back = fromJson<List<Item>>(text)?
    print(back.len + text.len)
}''',
}


def perf():
    for way in (["perf"], ["sudo", "-n", "perf"]):
        if shutil.which("perf") and subprocess.run([*way, "stat", "-e", "instructions:u,instructions:k", "true"], capture_output=True).returncode == 0:
            return way
    sys.exit("the counters of the processor cannot be read here, so nothing was compared")


class Costs:
    def __init__(self, compiler, folder):
        self.compiler, self.folder, self.perf = str(compiler), Path(folder), perf()
        (self.folder / "record").mkdir()

    def build(self, name, source):
        """Build a program. The number in its name keeps those of other runs apart, which serve() must not stop."""
        name += str(os.getpid())
        (self.folder / "case.duo").write_text(source)
        done = subprocess.run([self.compiler, "build", "case.duo", "--symbols", "-o", name], cwd=self.folder, capture_output=True, text=True)
        if done.returncode: sys.exit(f"{name}: {done.stderr}")
        return "./" + name

    def under(self, command, work=None):
        """The instructions of the program and of the kernel, with those of all processes that it starts."""
        out = self.folder / "counted"
        process = subprocess.Popen([*self.perf, "stat", "-x,", "-e", "instructions:u,instructions:k", "-o", str(out), *command],
                                   cwd=self.folder, stdout=subprocess.PIPE, text=True)
        if work: self.serve(process, command, work)
        process.communicate()
        if process.returncode not in (0, -signal.SIGTERM): sys.exit(f"{command[0]} ended with {process.returncode}")
        return [int(line.split(",")[0]) for line in out.read_text().splitlines() if ",instructions" in line]

    def serve(self, process, command, work):
        port = int(process.stdout.readline())
        try: work(port)
        finally: subprocess.run([*self.perf[:-1], "pkill", "-TERM", "-x", Path(command[0]).name])

    def ask(self, port, headers=b"", clients=4, each=4000):
        wrong = []
        def one():
            with socket.create_connection(("127.0.0.1", port), timeout=20) as client:
                for _ in range(each):
                    client.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n" + headers + b"\r\n")
                    if not client.recv(65536).startswith(b"HTTP/1.1 200"): wrong.append(1)
        threads = [threading.Thread(target=one) for _ in range(clients)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        if wrong: sys.exit(f"{len(wrong)} answers were wrong")
        return clients * each

    def behind(self):
        """Another server on a local socket, whose own work does not count."""
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.folder / "behind.sock"))
        server.listen(200)
        def answer(client):
            with client:
                while asked := client.recv(65536):
                    client.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: 17\r\n" + (PAGE if b"user-agent" in asked else b"") + b"\r\n{\"hello\":\"world\"}")
        def accept():
            while True: threading.Thread(target=answer, args=(server.accept()[0],), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()

    def cases(self):
        """Name, command, and for a server what is asked."""
        for name, source in PROGRAMS.items():
            yield name, [self.build("program", source)], None
        yield "building the compiler", [self.compiler, "build", str(ROOT / "src/compiler.duo"), "-o", "built"], None
        yield "a request", [self.build("server", SERVER % 'Response { body: "hello" }')], self.ask
        self.behind()
        passes = self.build("passes", PASSES)
        yield "a request that is passed on", [passes], self.ask
        yield "a click that is passed on", [passes], lambda port: self.ask(port, BROWSER)
        def crowd(port):
            idle = [socket.create_connection(("127.0.0.1", port)) for _ in range(800)]
            self.ask(port)
            for client in idle: client.close()
        yield "borrowing beside 800 visitors", [self.build("borrows", BORROWS)], crowd

    def measure(self, only=None):
        found = {}
        for name, command, work in self.cases():
            if only and name != only: continue
            rows = [self.under(command, work) for _ in range(3)]
            parts = 16000 if work else 1
            found[name] = {"program": round(statistics.median(r[0] for r in rows) / parts), "kernel": round(statistics.median(r[1] for r in rows) / parts)}
            print(f"{name:30} program {found[name]['program']:>13,}  kernel {found[name]['kernel']:>12,}", flush=True)
        return found

    def profile(self, case):
        for name, command, work in self.cases():
            if name != case: continue
            data = str(self.folder / "record/data")
            process = subprocess.Popen([*self.perf, "record", "-q", "-e", "instructions", "-c", "200003", "-o", data, *command], cwd=self.folder, stdout=subprocess.PIPE, text=True)
            if work: self.serve(process, command, work)
            process.communicate()
            shown = subprocess.run([*self.perf, "report", "-i", data, "--stdio", "--percent-limit", "1", "--sort", "dso,symbol"], capture_output=True, text=True)
            print("\n".join(line for line in shown.stdout.splitlines() if line.strip() and not line.startswith("#")))
            return
        sys.exit("no case " + case)


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--compiler", default=ROOT / "duoryn", type=lambda p: Path(p).resolve())
    options.add_argument("--record", metavar="REASON")
    options.add_argument("--profile", metavar="CASE")
    options = options.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        costs = Costs(options.compiler, folder)
        if options.profile: return costs.profile(options.profile)
        found = costs.measure()
    kept = json.loads(KEPT.read_text()) if KEPT.exists() else {}
    changed = []
    for name, now in found.items():
        before = kept.get(name, [{}])[-1]
        # What the kernel does depends on its version and on the machine, so only the program itself is compared.
        if not before or abs(now["program"] / before["program"] - 1) > LIMIT:
            changed.append(name)
            print(f"{name}: {before.get('program', 'nothing')} -> {now['program']}")
            if options.record: kept.setdefault(name, []).append({**now, "why": options.record})
    if options.record:
        KEPT.write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n")
        print(f"{len(changed)} numbers written")
    elif changed: sys.exit("The costs have changed. Find out why with --profile CASE. When the change is right, write it down with --record \"REASON\".")
    else: print("all costs are as recorded")


if __name__ == "__main__":
    main()
