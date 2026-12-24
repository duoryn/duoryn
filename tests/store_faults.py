"""Interrupt the write that cleans up a store, and writeFile, at every single system call.

A store rewrites itself once old versions take more than half of it. This test
repeats that write, and each time one system call fails or the process dies in
front of it. Afterwards the store must hold the old or the new value, every
other value, its access mode, and accept the next write. A file that writeFile
replaces must hold all of the old or of the new text. It needs strace.

    python3 -B tests/store_faults.py
"""
import collections, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DUO = Path(__file__).resolve().parents[1] / "duoryn"
SOURCE = """fn value(k: Int, round: Int) -> Text { return bytes(700, 97 + (k + round) % 26).asText() + intText(round) }
fn main() uses args, console, database, files {
    let what = arg(0)
    if what == "fill" {
        // Stop at the last write before the store cleans itself.
        var size = 0
        var n = 0
        while size < 1048576 {
            dbPut("s.db", intText(n % 40), value(n % 40, n / 40))?
            size = fileInfo("s.db")?[0]
            n += 1
        }
        print(n)
    }
    if what == "check" {
        let n = parseInt(arg(1))?
        for i in n - 40..n {
            match dbGet("s.db", intText(i % 40)) {
                Ok(found) { if found != Some(value(i % 40, i / 40)) { print("wrong " + intText(i % 40)) } }
                Err(reason) { print(reason) }
            }
        }
        print("checked")
    }
    if what == "get" { match dbGet("s.db", "name") { Ok(found) { print(found.getOr("none")) } Err(reason) { print(reason) } } }
    if what == "put" { match dbPut("s.db", "name", arg(1)) { Ok(done) { } Err(reason) { print(reason) } } }
    if what == "write" { match writeFile("f", arg(1).repeat(100000)) { Ok(done) { } Err(reason) { print(reason) } } }
}
"""


def main():
    if not shutil.which("strace"): sys.exit("Install strace with support for fault injection")
    with tempfile.TemporaryDirectory(prefix="duoryn-faults-") as work:
        app = work + "/app"
        Path(work + "/app.duo").write_text(SOURCE)
        subprocess.run([DUO, "build", work + "/app.duo", "-o", app], check=True, capture_output=True)

        def run(folder, *words, before=()):
            return subprocess.run([*before, app, *words], cwd=folder, capture_output=True, text=True, timeout=30)

        seed = work + "/seed"
        os.makedirs(seed)
        run(seed, "put", "old")
        last = run(seed, "fill").stdout.strip()
        os.chmod(seed + "/s.db", 0o640)
        size = os.path.getsize(seed + "/s.db")
        shutil.copytree(seed, work + "/plain")
        run(work + "/plain", "put", "new", before=("strace", "-qq", "-o", work + "/trace"))
        assert os.path.getsize(work + "/plain/s.db") < size / 10, "the store did not clean itself"
        calls = [m.group(1) for m in map(re.compile(r"(\w+)\(").match, open(work + "/trace")) if m]
        os.makedirs(work + "/file")
        run(work + "/file", "write", "old", before=("strace", "-qq", "-o", work + "/trace2"))
        os.chmod(work + "/file/f", 0o640)
        run(work + "/file", "write", "old", before=("strace", "-qq", "-o", work + "/trace2"))
        assert os.stat(work + "/file/f").st_mode & 0o777 == 0o640 and os.listdir(work + "/file") == ["f"]
        errors = {"write": ["ENOSPC", "EIO"], "open": ["ENOSPC", "EACCES", "EMFILE"], "rename": ["EBUSY", "EXDEV"], "mmap": []}

        def ways(calls):
            seen, cases = collections.Counter(), []
            for call in calls:
                seen[call] += 1
                if call not in ("execve", "exit"):
                    cases += [(call, seen[call], how) for how in ["signal=KILL"] + ["error=" + e for e in errors.get(call, ["EIO", "EPERM"])]]
            return cases

        cases = ways(calls)
        writes = ways([m.group(1) for m in map(re.compile(r"(\w+)\(").match, open(work + "/trace2")) if m])

        def replace(k):
            call, turn, how = writes[k]
            folder = f"{work}/f{k}"
            shutil.copytree(work + "/file", folder)
            r = run(folder, "write", "new", before=("strace", "-qq", "-e", "trace=" + call, "-e", f"inject={call}:{how}:when={turn}"))
            now, bad = Path(folder + "/f").read_text(), []
            if now not in ("old" * 100000, "new" * 100000) or not r.returncode and not r.stdout and now[:3] != "new": bad.append((r.stdout, now[:3]))
            if os.stat(folder + "/f").st_mode & 0o777 != 0o640: bad.append("mode")
            if "KILL" not in how and call != "unlink" and os.listdir(folder) != ["f"]: bad.append(os.listdir(folder))
            if run(folder, "write", "next").stdout or Path(folder + "/f").read_text()[:4] != "next": bad.append("next write")
            shutil.rmtree(folder)
            return bad

        def attempt(k):
            call, turn, how = cases[k]
            folder = f"{work}/{k}"
            shutil.copytree(seed, folder)
            r = run(folder, "put", "new", before=("strace", "-qq", "-e", "trace=" + call, "-e", f"inject={call}:{how}:when={turn}"))
            said, value, bad = r.stdout.strip(), run(folder, "get").stdout.strip(), []
            if value not in ("old", "new") or not r.returncode and not said and value != "new": bad.append((said, value))
            if run(folder, "check", last).stdout.strip() != "checked": bad.append("another value changed")
            if subprocess.run([DUO, "db", "verify", folder + "/s.db"], capture_output=True).returncode: bad.append("damaged")
            if set(os.listdir(folder)) - {"s.db", ".duoryn-tidy-s.db"} or os.stat(folder + "/s.db").st_mode & 0o777 != 0o640: bad.append("files or mode")
            follow = run(folder, "put", "next").stdout.strip()
            if follow or run(folder, "get").stdout.strip() != "next" or run(folder, "check", last).stdout.strip() != "checked": bad.append("next write")
            if os.listdir(folder) != ["s.db"] or os.path.getsize(folder + "/s.db") > size / 10: bad.append("not clean afterwards")
            shutil.rmtree(folder)
            return bad

        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            results = list(pool.map(attempt, range(len(cases))))
            replaced = list(pool.map(replace, range(len(writes))))
        wrong = [(cases[k], bad) for k, bad in enumerate(results) if bad] + [(writes[k], bad) for k, bad in enumerate(replaced) if bad]
        print(f"{len(cases)} interrupted writes over {len(calls)} system calls and {len(writes)} replaced files, {len(wrong)} wrong",
              *wrong[:10], sep="\n  " if wrong else "")
        return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
