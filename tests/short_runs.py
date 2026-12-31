#!/usr/bin/env python3
"""Start thousands of programs that each fetch something small and end.

Other tests ask much of a few programs that run for long. Here everything happens once in each process: the start, the
first connection, the first wait and the end. A program that has not ended after 20 seconds is shown with the place where
it stands, and the test fails.
Run: python3 -B tests/short_runs.py --seconds 60 --seed 1
"""
import argparse
import collections
import concurrent.futures
import http.server
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
DUO = os.environ.get("DUORYN", str(ROOT / "duoryn"))
PROGRAM = """use client
fn main() uses args, console, connect, files, clock, random {
    match fetch(FetchRequest { url: arg(0), timeoutMillis: 60000 }) { Ok(a) { print(a.status, a.body.len) } Err(reason) { print(reason) } }
}
"""


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        status, name, value = {"/away": (302, "Location", "ftp://127.0.0.1/x"), "/round": (302, "Location", "/round")}.get(self.path, (404, "X-Nothing", "here"))
        self.send_response(status)
        self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args): pass


def shown(process):
    """Where a program stands: its system call, its files and connections, and its functions."""
    place = Path(f"/proc/{process.pid}")
    for name in ("status", "syscall", "wchan"):
        try:
            text = (place / name).read_text()
            print(name + ":", " ".join(line for line in text.splitlines() if name != "status" or line.startswith(("State", "Sig", "Threads", "voluntary"))))
        except OSError as error:
            print(name + ":", error)
    for fd in sorted(os.listdir(place / "fd"), key=int):
        print("fd", fd, os.readlink(place / "fd" / fd))
    if shutil.which("ss"):
        print(subprocess.run(["ss", "-tnpoi"], capture_output=True, text=True).stdout[:6000])
    if shutil.which("gdb"):
        ptrace = [] if os.geteuid() == 0 else ["sudo", "-n"]
        print(subprocess.run([*ptrace, "gdb", "-p", str(process.pid), "-batch", "-ex", "bt", "-ex", "info registers", "-ex", "x/8i $pc-16"], capture_output=True, text=True, timeout=60).stdout[-5000:])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    web = f"http://127.0.0.1:{server.server_address[1]}"
    tally, problems, lock, end = collections.Counter(), [], threading.Lock(), time.time() + options.seconds
    with tempfile.TemporaryDirectory(prefix="duoryn-short-") as folder:
        (Path(folder) / "app.duo").write_text(PROGRAM)
        subprocess.run([DUO, "build", "app.duo", "-o", "app", "--debug"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
        wanted = {("app", "/none"): "404 0\n", ("app", "/away"): "302 0\n", ("add", "/none"): f"the server answers with the status 404: {web}/none\n",
                  ("add", "/away"): "a package comes over https, found ftp://127.0.0.1/x\n", ("add", "/round"): f"the server leads from one address to the next: {web}/round\n"}

        def work(number):
            rng, own = random.Random(options.seed * 1000 + number), Path(folder) / str(number)
            own.mkdir()
            (own / "duoryn.toml").write_text("[dependencies]\n")
            while time.time() < end and not problems:
                kind, path = rng.choice(list(wanted))
                command = [Path(folder) / "app", web + path] if kind == "app" else [DUO, "add", "deep", web + path]
                process = subprocess.Popen(command, cwd=own, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                try:
                    told = process.communicate(timeout=20)[0]
                except subprocess.TimeoutExpired:
                    with lock:
                        problems.append(f"{kind} {path} has not ended")
                        print("STANDS", kind, path, flush=True)
                        shown(process)
                    process.kill()
                    process.communicate()
                    continue
                if told != wanted[kind, path]:
                    problems.append(f"{kind} {path} says {told!r} with the status {process.returncode}")
                tally[kind + path] += 1

        width = 2 * len(os.sched_getaffinity(0))
        with concurrent.futures.ThreadPoolExecutor(width) as pool:
            list(pool.map(work, range(width)))
    print(f"seed {options.seed}: {sum(tally.values())} programs, {len(problems)} wrong", *problems, sep="\n")
    raise SystemExit(bool(problems))


if __name__ == "__main__":
    main()
