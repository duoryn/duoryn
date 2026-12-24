"""What a program does when the world around it is not as it expects: closed outputs,
ignored signals, full disks, protected files and other processes at the same time.

    python3 -B tests/surroundings.py
"""
import concurrent.futures
import contextlib
import http.client
import os
from pathlib import Path
import resource
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
DUO = ROOT / "duoryn"


class Surroundings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def build(self, code, name="app"):
        source = self.dir / (name + ".duo")
        source.write_text(code, encoding="utf-8")
        made = subprocess.run([DUO, "build", source, "-o", self.dir / name], capture_output=True, timeout=30)
        self.assertEqual(made.returncode, 0, made.stderr.decode())
        return self.dir / name

    def start(self, app, *args, **options):
        options = {"cwd": self.dir, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, **options}
        proc = subprocess.Popen([app, *map(str, args)], **options)
        def end():
            proc.kill()
            proc.wait()
            for stream in [proc.stdin, proc.stdout, proc.stderr]:
                if stream: stream.close()
        self.addCleanup(end)
        return proc

    def told(self, app, *args, status=0, **options):
        proc = self.start(app, *args, **options)
        out, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, status, (out[-400:], err[-400:]))
        return out.decode().split("\n")[:-1] if status == 0 else err.decode()

    def serve(self, code, *args, **options):
        """A server that prints its port first."""
        proc = self.start(self.build(code), *args, **options)
        return proc, int(proc.stdout.readline())

    def ask(self, port, path="/", method="GET", body=None, timeout=20):
        link = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        try:
            link.request(method, path, body)
            answer = link.getresponse()
            return answer.status, answer.read().decode()
        finally: link.close()

    # Files and the standard streams

    def test_started_without_its_output(self):
        """Whoever closes the output or the errors must not find them in the files of the program."""
        app = self.build("""fn main() uses files, console, args {
    match appendFile("data.txt", "data\\n".asBytes()) { Ok(done) {} Err(reason) { exitProgram(3) } }
    match lockFile("lock.txt", true) { Ok(done) {} Err(reason) { exitProgram(4) } }
    print("printed")
    eprint("told")
    assert(readFile("data.txt")?.asText() == "data\\n" && readFile("lock.txt")?.len == 0)
    if argCount() > 0 { let gone = [1][argCount() + 4] print(gone) }
}""")
        for closed in ["<&-", ">&-", "2>&-", "<&- >&-", ">&- 2>&-", "<&- >&- 2>&-"]:
            for more in ["", "x"]:
                done = subprocess.run(["bash", "-c", f"exec {app} {more} {closed}"], cwd=self.dir, capture_output=True, timeout=20)
                self.assertEqual(done.returncode, 1 if more else 0, (closed, done.stderr))
                self.assertEqual((self.dir / "data.txt").read_text(), "data\n", closed)
                self.assertEqual((self.dir / "lock.txt").read_text(), "", closed)
                if ">&-" not in closed.replace("2>&-", ""): self.assertEqual(done.stdout, b"printed\n")
                if "2>&-" not in closed: self.assertTrue(done.stderr.startswith(b"told\n"), closed)
                (self.dir / "data.txt").unlink()

    def test_server_without_a_log(self):
        """Clients get only their answers, and a log that nobody can write stops nothing."""
        code = """use http
fn answer(r: Request) -> Response uses console {
    print("line of " + r.path)
    eprint("error of " + r.path)
    return Response { body: "answer " + r.path }
}
fn main() uses net, files, console {
    match writeFile("port", intText(listen(0)?).asBytes()) { Ok(done) {} Err(reason) { exitProgram(3) } }
    serveHttp(answer, 2)
}"""
        app = self.build(code)
        for closing in [">&- 2>&-", "<&- >&- 2>&-", "> /dev/full 2> /dev/full"]:
            (self.dir / "port").unlink(missing_ok=True)
            proc = self.start("bash", "-c", f"exec {app} {closing}", stdout=None, stderr=None)
            while not (self.dir / "port").exists() or not (self.dir / "port").read_text(): time.sleep(.01)
            port = int((self.dir / "port").read_text())
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                for i, got in enumerate(pool.map(lambda i: self.ask(port, f"/{i}"), range(100))):
                    self.assertEqual(got, (200, f"answer /{i}"), closing)
            proc.terminate()
            self.assertEqual(proc.wait(timeout=20), 0, closing)

    def test_input_that_does_not_wait(self):
        app = self.build("""fn main() uses input, console {
    while true {
        match readLine() {
            Ok(line) { match line { Some(text) { print("line " + text) } None { break } } }
            Err(reason) { print("failed " + reason) break }
        }
    }
}""")
        read, write = os.pipe()
        os.set_blocking(read, False)
        proc = self.start(app, stdin=read)
        os.close(read)
        for text in [b"one\n", b"t", b"wo\nthree"]:
            time.sleep(.05)
            os.write(write, text)
        os.close(write)
        self.assertEqual(proc.communicate(timeout=20)[0], b"line one\nline two\nline three\n")
        exact = self.build("""fn main() uses input, console {
    match readExact(6) { Ok(data) { print(data.asText()) } Err(reason) { print(reason) } }
}""", "exact")
        read, write = os.pipe()
        os.set_blocking(read, False)
        proc = self.start(exact, stdin=read)
        os.close(read)
        for text in [b"ab", b"cd", b"ef"]:
            time.sleep(.05)
            os.write(write, text)
        os.close(write)
        self.assertEqual(proc.communicate(timeout=20)[0], b"abcdef\n")

    def test_files_that_are_shorter_than_they_say(self):
        app = self.build("""fn main() uses files, console, args {
    match readFile(arg(0)) { Ok(data) { print(data.asText().trim()) } Err(reason) { print("failed " + reason) } }
}""")
        path = Path("/sys/devices/system/cpu/online")
        self.assertEqual(self.told(app, path), [path.read_text().strip()])
        self.assertEqual(self.told(app, "/proc/sys/kernel/ostype"), ["Linux"])

    def test_reasons_of_the_system(self):
        """Every message says what is wrong and names the path."""
        app = self.build("""fn main() uses files, database, console, args {
    let what = arg(0)
    let path = arg(1)
    var text = "done"
    if what == "read" { match readFile(path) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "limit" { match readFile(path, 3) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "range" { match readRange(path, 0, 5) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "write" { match writeFile(path, "new".asBytes()) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "create" { match createFile(path, "new".asBytes()) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "append" { match appendFile(path, "new".asBytes()) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "delete" { match deleteFile(path) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "folder" { match deleteDir(path) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "list" { match listDir(path) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "lock" { match lockFile(path, true) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "rename" { match renameFile(path, arg(2)) { Ok(v) {} Err(reason) { text = reason } } }
    if what == "put" { match dbPut(path, "key", "value") { Ok(v) {} Err(reason) { text = reason } } }
    if what == "get" { match dbGet(path, "key") { Ok(v) { print(v.isSome()) } Err(reason) { text = reason } } }
    print(text)
}""")
        (self.dir / "here").write_text("contents")
        (self.dir / "folder").mkdir()
        (self.dir / "folder/inside").write_text("")
        (self.dir / "locked").mkdir()
        (self.dir / "locked/file").write_text("kept")
        (self.dir / "closed").write_text("kept")
        (self.dir / "closed").chmod(0o444)
        os.mkfifo(self.dir / "pipe")
        (self.dir / "link").symlink_to("here")
        (self.dir / "locked").chmod(0o555)
        self.addCleanup((self.dir / "locked").chmod, 0o755)
        long = "n" * 300
        rows = [("read", "no", "no such file or folder: no"), ("read", "folder", "expected a file, found a folder: folder"),
                ("read", "here/x", "a file stands where a folder should be: here/x"), ("read", long, "the name is too long: " + long),
                ("limit", "here", "longer than the limit of 3 bytes: here"), ("range", "no", "no such file or folder: no"),
                ("write", "no/x", "its folder does not exist: no/x"), ("write", "folder", "expected a file, found a folder: folder"),
                ("write", "pipe", "expected a file, found a device or pipe: pipe"), ("create", "here", "it exists already: here"),
                ("create", "no/x", "its folder does not exist: no/x"), ("append", "no/x", "its folder does not exist: no/x"),
                ("delete", "no", "no such file or folder: no"), ("delete", "folder", "expected a file, found a folder: folder"),
                ("folder", "folder", "the folder is not empty: folder"), ("folder", "here", "a file stands where a folder should be: here"),
                ("list", "no", "no such file or folder: no"), ("list", "here", "a file stands where a folder should be: here"),
                ("lock", "no/x", "its folder does not exist: no/x"), ("rename", "no", "no such file or folder: no"),
                ("put", "no/x.db", "its folder does not exist: no/x.db"), ("get", "here/x", "a file stands where a folder should be: here/x"),
                ("put", "here", "this file is no store: here"), ("get", "folder", "expected a file, found a folder: folder")]
        if os.geteuid() != 0:
            rows += [("write", "closed", "permission denied: closed"), ("write", "locked/file", "permission denied: locked/file"),
                     ("create", "locked/x", "permission denied: locked/x"), ("delete", "locked/file", "permission denied: locked/file"),
                     ("put", "locked/x.db", "permission denied: locked/x.db")]
        for what, path, want in rows:
            self.assertEqual(self.told(app, what, path, "other")[-1], want, (what, path))
        self.assertEqual(self.told(app, "rename", "here", "no/x"), ["its folder does not exist: here to no/x"])
        self.assertEqual(self.told(app, "rename", "folder", "folder/x"), ["folder cannot move into itself: folder/x"])
        self.assertEqual(self.told(app, "rename", "here", "folder"), ["expected a file, found a folder: here to folder"])
        self.assertEqual(self.told(app, "get", "no.db"), ["false", "done"])
        self.assertFalse((self.dir / "no.db").exists())
        self.assertEqual((self.dir / "here").read_text(), "contents")
        self.assertEqual((self.dir / "closed").read_text(), "kept")
        self.assertTrue(stat.S_ISFIFO((self.dir / "pipe").stat().st_mode))

    def test_replaced_files_keep_their_rights(self):
        app = self.build("""fn main() uses files, args, console {
    match writeFile(arg(0), arg(1).asBytes()) { Ok(done) { print("done") } Err(reason) { print(reason) } }
}""")
        path = self.dir / "file"
        for mode in [0o600, 0o644, 0o755, 0o4755, 0o2755, 0o1644]:
            path.write_text("old")
            path.chmod(mode)
            self.assertEqual(self.told(app, "file", "new"), ["done"])
            self.assertEqual(path.read_text(), "new")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode % 512, oct(mode))
        if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode: return
        path.write_text("old")
        subprocess.run(["sudo", "-n", app, "file", "root"], cwd=self.dir, check=True, stdout=subprocess.DEVNULL)
        self.assertEqual((path.stat().st_uid, path.stat().st_gid, path.read_text()), (os.getuid(), os.getgid(), "root"))
        # Nothing takes the place of a device.
        subprocess.run(["sudo", "-n", "mknod", "device", "c", "1", "3"], cwd=self.dir, check=True)
        subprocess.run(["sudo", "-n", app, "device", "root"], cwd=self.dir, stdout=subprocess.DEVNULL)
        self.assertTrue(stat.S_ISCHR((self.dir / "device").stat().st_mode))

    def test_lines_of_several_processes_stay_whole(self):
        app = self.build("""fn main() uses files, args, console {
    // Each line is a part of one buffer. It shares whole pages with it and has its own start and end.
    var all = bytes(600000, 97 + parseInt(arg(0))?)
    for i in 0..60 { all[10000 * i + 9999] = 10 }
    for i in 0..60 {
        match appendFile("lines", all.slice(10000 * i + 131 * i % 7000, 10000 * i + 10000)) { Ok(done) {} Err(reason) { print(reason) } }
    }
}""")
        for proc in [self.start(app, mark) for mark in range(8)]: self.assertEqual(proc.communicate(timeout=60)[0], b"")
        lines = (self.dir / "lines").read_bytes().split(b"\n")[:-1]
        self.assertEqual(len(lines), 480)
        self.assertEqual([line[:9] for line in lines if len(set(line)) != 1], [])

    # Locks

    def test_lock_of_a_file_that_is_replaced(self):
        """Read, change and write a file under its own lock, also when the write puts a new file in its place."""
        for how in ["write", "rename", "delete"]:
            app = self.build("""fn main() uses files, args, console {
    for i in 0..150 {
        match lockFile("count", true) { Ok(done) {} Err(reason) { print(reason) return } }
        let n = parseInt("0" + readFile("count")?.asText())?
        HOW
        unlockFile()
    }
}""".replace("HOW", {"write": 'match writeFile("count", intText(n + 1).asBytes()) { Ok(done) {} Err(reason) { print(reason) } }',
                     "rename": '''let own = "new" + arg(0)
        match writeFile(own, intText(n + 1).asBytes()) { Ok(done) {} Err(reason) { print(reason) } }
        match renameFile(own, "count") { Ok(done) {} Err(reason) { print(reason) } }''',
                     "delete": '''match writeFile("total", intText(1 + parseInt("0" + readFile("total").getOr(bytes(0)).asText())?).asBytes()) { Ok(done) {} Err(reason) { print(reason) } }
        match deleteFile("count") { Ok(done) {} Err(reason) { print(reason) } }
        assert(n == 0)'''}[how]), how)
            for proc in [self.start(app, i) for i in range(4)]:
                out, err = proc.communicate(timeout=120)
                self.assertEqual((out, err), (b"", b""), how)
            place = self.dir / ("total" if how == "delete" else "count")
            self.assertEqual(place.read_text(), "600", how)
            for left in ["count", "total"]: (self.dir / left).unlink(missing_ok=True)

    def test_nothing_of_a_request_stays(self):
        """A lock and a time limit of one request end with it, also after a failure."""
        code = """use http
fn work(path: Text) -> Result<Text> uses files, clock {
    lockFile("shared", true)?
    if path == "/slow" { timeLimit(700) }
    if path == "/missing" { let data = readFile("no such file")? return Ok(data.asText()) }
    if path == "/unlock" { unlockFile() }
    return Ok("worked")
}
fn answer(r: Request) -> Response uses files, clock {
    if r.path == "/wait" { sleepMillis(1500) return Response { body: "waited" } }
    match work(r.path) {
        Ok(text) { return Response { body: text } }
        Err(reason) { return Response { status: 404, body: reason } }
    }
}
fn job() uses files, console {
    match lockFile("job", true) { Ok(done) {} Err(reason) { eprint("job " + reason) } }
}
fn main() uses net, console, files, clock {
    let port = listen(0)?
    match lockFile("only one server", true) { Ok(done) {} Err(reason) { return } }
    runEvery(50, job)
    print(port)
    serveHttp(answer, 1, 20)
}"""
        proc, port = self.serve(code)
        for path, want in [("/", (200, "worked")), ("/missing", (404, "no such file or folder: no such file")), ("/missing", (404, "no such file or folder: no such file")),
                           ("/", (200, "worked")), ("/unlock", (200, "worked")), ("/slow", (200, "worked")), ("/wait", (200, "waited")), ("/", (200, "worked"))]:
            self.assertEqual(self.ask(port, path), want, path)
        # The lock that main holds is still there, and nobody else gets it.
        with open(self.dir / "only one server") as file:
            import fcntl
            with self.assertRaises(BlockingIOError): fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc.terminate()
        self.assertEqual(proc.communicate(timeout=20)[1], b"")

    # Signals

    def test_signals_that_somebody_ignored(self):
        """The end of children and timers count, also when whoever starts the program ignores or blocks these signals."""
        app = self.build("""use process
fn twice(n: Int) -> Int { return 2 * n }
fn main() uses process, console, clock, args {
    if arg(0) == "limit" { timeLimit(200) sleepMillis(5000) print("still here") return }
    match outputOf("echo", ["hello"]) { Ok(text) { print(text.trim()) } Err(reason) { print(reason) } }
    match parallelMap([1, 2, 3], twice) { Ok(numbers) { print(numbers.sum()) } Err(reason) { print(reason) } }
}""")
        def ignore():
            for number in [signal.SIGCHLD, signal.SIGALRM]: signal.signal(number, signal.SIG_IGN)
        def block(): signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGCHLD, signal.SIGALRM, signal.SIGTERM])
        for before in [None, ignore, block]:
            started = time.monotonic()
            self.assertEqual(self.told(app, "work", preexec_fn=before), ["hello", "12"])
            self.assertLess(time.monotonic() - started, 5)
            proc = self.start(app, "limit", preexec_fn=before)
            self.assertEqual((proc.wait(timeout=20), proc.stdout.read()), (-signal.SIGALRM, b""))
        code = """use http
fn answer(r: Request) -> Response { if r.path == "/end" { assert(r.path == "") } return Response { body: "fine" } }
fn main() uses net, console { print(listen(0)?) serveHttp(answer, 2) }"""
        for before in [ignore, block]:
            proc, port = self.serve(code, preexec_fn=before)
            for _ in range(5):
                self.assertEqual(self.ask(port, "/end")[0], 500)
                self.assertEqual(self.ask(port), (200, "fine"))
            proc.terminate()
            self.assertEqual(proc.wait(timeout=20), 0)

    # Values

    def running(self, pid):
        """Whether a process has not come to its end yet."""
        try: return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] not in "ZX"
        except (FileNotFoundError, ProcessLookupError): return False

    def test_signals_reach_what_a_program_has_started(self):
        """A signal that ends the program also ends the programs that its program has started."""
        app = self.build("""use process
fn main() uses process, console, clock, args {
    if arg(0) == "limit" { timeLimit(700) }
    let done = runCommand(Command { program: "sh", arguments: ["-c", "sleep 300 & echo $! > one; sleep 300 & echo $! > two; echo fine; " + arg(1)], timeoutMillis: 60000 })?
    print(tryText(done.output)?.trim())
}""")
        def pids():
            end = time.monotonic() + 20
            while time.monotonic() < end:
                with contextlib.suppress(FileNotFoundError, ValueError): return [int((self.dir / name).read_text()) for name in ["one", "two"]]
                time.sleep(.01)
        def gone(started):
            end = time.monotonic() + 10
            while time.monotonic() < end and any(map(self.running, started)): time.sleep(.01)
            return not any(map(self.running, started))
        numbers = [signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGALRM]
        # A shell that starts these tests in the background ignores two of them for all its children.
        def usual(): return [signal.signal(number, signal.SIG_DFL) for number in numbers]
        for number in numbers:
            for name in ["one", "two"]: (self.dir / name).unlink(missing_ok=True)
            proc = self.start(app, "limit" if number == signal.SIGALRM else "wait", "wait", preexec_fn=usual)
            started = pids()
            self.assertTrue(all(map(self.running, started)))
            if number != signal.SIGALRM: proc.send_signal(number)
            self.assertEqual((proc.wait(timeout=20), proc.stdout.read()), (-number, b""))
            self.assertTrue(gone(started), number)
        # A signal that this program ignores ends nothing, and a program that ends by itself may leave others behind.
        for name in ["one", "two"]: (self.dir / name).unlink()
        proc = self.start(app, "wait", "sleep 0.5", preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
        started = pids()
        proc.send_signal(signal.SIGINT)
        self.assertEqual((proc.wait(timeout=20), proc.stdout.read()), (0, b"fine\n"))
        self.assertTrue(all(map(self.running, started)))
        for pid in started: os.kill(pid, signal.SIGKILL)

    def test_parallel_work_that_somebody_ends(self):
        """A process that is killed is missed at once, and its item is named. Nothing keeps running afterwards."""
        app = self.build("""fn spin(n: Int) -> Int {
    var x = n
    while x >= 0 { x = (x * 7 + 1) % 1000003 }
    return x
}
fn main() uses console {
    match [1, 2].parallelMap(spin) { Ok(numbers) { print("impossible") } Err(reason) { print(reason) } }
    print("on")
    match [1, 2].parallelMap(spin, 100) { Ok(numbers) { print("impossible") } Err(reason) { print(reason) } }
}""")
        proc = self.start(app)
        children = []
        while len(children) < 2: children = Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text().split()
        started = time.monotonic()
        os.kill(int(children[0]), signal.SIGKILL)
        out = proc.communicate(timeout=20)[0].decode().split("\n")
        self.assertRegex(out[0], r"^(item [01] of parallelMap failed: its process|parallelMap failed: a process) was ended by signal 9$")
        self.assertEqual(out[1:], ["on", "parallelMap timed out after 100 ms", ""])
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(any(map(self.running, children)))

    def test_filled_lists_are_empty(self):
        """Memory that another list has used before must not show through."""
        app = self.build("""fn dirty(n: Int) -> Int {
    var numbers = emptyList<Int>()
    for i in 0..n { numbers.push(i + 7) }
    let data = bytes(8 * n, 255)
    return numbers.sum() + data.len
}
fn main() uses console {
    var checked = 0
    for size in [1, 200, 250, 2000, 32764, 32765, 32766, 40000, 70000, 131072, 300000] {
        for more in [1, 2, 3] {
            assert(dirty(more * size / 2 + 1) != 0)
            var numbers = filledList(size, 0)
            assert(numbers.all(n => n == 0) && numbers.len == size)
            numbers[size - 1] = 5
            assert(dirty(size) != 0)
            assert(filledList(size, 0.0).all(x => x.floatBits() == 0))
            assert(dirty(size + 9) != 0)
            assert(filledList(size, false).all(b => !b))
            assert(dirty(size) != 0)
            assert(bytes(8 * size).indexOf(255, 0) == 8 * size && filledList(size, 3).all(n => n == 3))
            assert(filledList(size, None<Int>()).all(o => o.isNone()))
            checked += 1
        }
    }
    print(checked)
}""")
        self.assertEqual(self.told(app), ["33"])

    # Stores

    def test_full_store(self):
        """A store at its limit says so, and can still be changed and emptied."""
        app = self.build("""fn main() uses database, console, args {
    let big = bytes(4000000, 97).asText()
    var stored = 0
    while true {
        match dbPut("s.db", "k" + intText(stored), big) { Ok(done) { stored += 1 } Err(reason) { print(reason) break } }
    }
    print(stored)
    for i in 0..10 { match dbPut("s.db", "k" + intText(i), bytes(4000000, 98 + i).asText()) { Ok(done) {} Err(reason) { print("change " + reason) } } }
    match dbChange("s.db", "small", None, ["small", "k0"], [Some("text"), None]) { Ok(done) { print(done) } Err(reason) { print("batch " + reason) } }
    for i in 1..stored { match dbDelete("s.db", "k" + intText(i)) { Ok(done) { assert(done) } Err(reason) { print("delete " + reason) } } }
    match dbPut("s.db", "k", big) { Ok(done) { print(done) } Err(reason) { print(reason) } }
    match dbKeys("s.db", "", "", 100) { Ok(keys) { print(keys.join(" ")) } Err(reason) { print(reason) } }
}""")
        self.assertEqual(self.told(app), ["the store is full, its current data may take 240 MiB: s.db", "62", "true", "true", "k small"])

    def test_store_that_somebody_overwrites(self):
        """A copy over the file of a store, which has other keys at its start and the same bytes where the known part ends."""
        app = self.build("""fn main() uses database, console, input, args {
    if arg(0) == "fill" {
        for i in 0..parseInt(arg(2))? {
            var text = "same " + intText(i)
            if i < 2 { text = arg(1) + " " + intText(i) }
            // The second store starts with key1 in front of key0.
            let at = if arg(1) == "bbbb" && i < 2 { 1 - i } else { i }
            match dbPut("s.db", "key" + intText(at), text) { Ok(done) {} Err(reason) { print(reason) } }
        }
        return
    }
    while true {
        match readLine() {
            Ok(line) {
                match line {
                    Some(key) { match dbGet("s.db", key) { Ok(found) { print(found.getOr("none")) } Err(reason) { print(reason) } } }
                    None { return }
                }
            }
            Err(reason) { return }
        }
    }
}""")
        self.told(app, "fill", "bbbb", 120)
        (self.dir / "s.db").rename(self.dir / "other.db")
        self.told(app, "fill", "aaaa", 100)
        proc = self.start(app, "read", stdin=subprocess.PIPE)
        def find(key):
            proc.stdin.write(key.encode() + b"\n")
            proc.stdin.flush()
            return proc.stdout.readline().decode().strip()
        self.assertEqual([find("key0"), find("key1"), find("key99"), find("key110")], ["aaaa 0", "aaaa 1", "same 99", "none"])
        shutil.copyfile(self.dir / "other.db", self.dir / "s.db")
        self.assertEqual([find("key0"), find("key1"), find("key99"), find("key110")], ["bbbb 1", "bbbb 0", "same 99", "same 110"])

    def test_keys_that_somebody_prepares_for_a_store(self):
        """Keys with one checksum are no slower than others, for every process finds them by its own hash."""
        app = self.build("""fn main() uses database, console, clock, files, args {
    let keys = readText(arg(0))?.lines()
    let from = monotonicNanos()
    for part in 0..keys.len / 100 {
        let some = keys.slice(100 * part, 100 * part + 100)
        match dbBatch(arg(0) + ".db", some, some) { Ok(done) {} Err(reason) { print(reason) return } }
    }
    for i in 0..100 { assert(dbGet(arg(0) + ".db", keys[i * 100])?.getOr("") == keys[i * 100]) }
    print((monotonicNanos() - from) / 1000000)
}""")
        # Both blocks have the same checksum, so every row of them has the same one as well.
        blocks = "o9gyoepf", "043l6g5g"
        (self.dir / "prepared").write_text("\n".join("".join(blocks[i >> bit & 1] for bit in range(14)) for i in range(16000)))
        (self.dir / "ordinary").write_text("\n".join(f"{i:0112d}" for i in range(16000)))
        ordinary, prepared = [int(self.told(app, name)[0]) for name in ("ordinary", "prepared")]
        self.assertLess(prepared, 10 * ordinary + 300)

    def test_first_looks_at_a_large_store(self):
        """New processes read all of a large store. Nobody else waits for them."""
        app = self.build("""fn main() uses database, console, args {
    if arg(0) == "fill" {
        for i in 0..150 {
            match dbPut("s.db", "k" + intText(i), bytes(1000000, 97 + i % 20).asText()) { Ok(done) {} Err(reason) { print(reason) } }
        }
        return
    }
    let times = if arg(0) == "once" { 1 } else { 20 }
    for i in 0..times { match dbPut("s.db", arg(0), intText(i)) { Ok(done) {} Err(reason) { print(reason) } } }
}""")
        self.told(app, "fill")
        # A new process has read the store before it asks for the lock.
        proc, looks, held = self.start(app, "once"), 0, 0
        while proc.poll() is None:
            looks += 1
            held += any(" FLOCK " in line and f" {proc.pid} " in line for line in Path("/proc/locks").read_text().split("\n"))
        self.assertEqual(proc.communicate(), (b"", b""))
        self.assertGreater(looks, 20)
        self.assertLess(held, looks / 2)
        for proc in [self.start(app, f"w{i}") for i in range(8)]: self.assertEqual(proc.communicate(timeout=100)[0], b"")

    # The compiler

    def test_build_without_room(self):
        """Nothing stays of a program that does not fit, and the next build works."""
        source = self.dir / "app.duo"
        source.write_text('fn main() uses console { print("one") }')
        def small():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))
        def build(**options): return subprocess.run([DUO, "build", source, "-o", self.dir / "app"], capture_output=True, text=True, timeout=30, **options)
        got = build(preexec_fn=small)
        self.assertEqual((got.returncode, got.stderr), (1, f"the file would be too large: {self.dir}/app\n"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["app.duo"])
        self.assertEqual(build().returncode, 0)
        old = (self.dir / "app").read_bytes()
        source.write_text('fn main() uses console { print("two") }')
        self.assertEqual(build(preexec_fn=small).returncode, 1)
        self.assertEqual(((self.dir / "app").read_bytes(), sorted(p.name for p in self.dir.iterdir())), (old, ["app", "app.duo"]))
        # What a killed build has left behind is in nobody's way.
        (self.dir / "app.duoryn-tmp").write_bytes(old[:5000])
        (self.dir / "app.duoryn-tmp.0").write_bytes(old[:5000])
        self.assertEqual(build().returncode, 0)
        self.assertEqual(subprocess.run([self.dir / "app"], capture_output=True).stdout, b"two\n")
        (self.dir / "notes").write_text("mine")
        got = subprocess.run([DUO, "build", source, "-o", self.dir / "notes"], capture_output=True, text=True)
        self.assertEqual((got.returncode, (self.dir / "notes").read_text()), (1, "mine"))


if __name__ == "__main__":
    unittest.main()
