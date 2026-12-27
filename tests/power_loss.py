"""Cut the power at any moment and look at what the disk then holds.

A program changes stores and files and prints a line for each confirmed change. strace
notes every call that reaches the disk. From that the test works out what can stand on
the disk after a loss of power in front of any call: everything that was synced before,
and of the rest any part, in any order. A write can arrive in part, in pieces of 512
bytes, the size of a file without its data, and a new name only once the folder was
synced. That is less than ext4 and XFS promise. For many such states the test makes the
files and lets Duoryn read them. Every confirmed change has to be there, the last
unconfirmed one completely or not at all, and the store has to accept the next one.

    python3 -B tests/power_loss.py --seconds 60 --seed 1

With --forget files or --forget folders the test acts as if the program had not synced
those. Then it has to find faults, which shows that it can.
"""
import argparse, os, random, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

DUO = Path(__file__).resolve().parents[1] / "duoryn"
SOURCE = """use math
fn long(n: Int, size: Int) -> Text { return bytes(size, 97 + n % 26).asText() + intText(n) }
fn main() uses args, console, database, files, random {
    if arg(0) == "check" {
        // Everything that the store holds, then a change of its own.
        match dbKeys("s.db", "", "", 1000) {
            Ok(keys) { for key in keys { match dbGet("s.db", key) { Ok(found) { print("has " + key + " " + found.getOr("nothing")) } Err(reason) { print("broken " + reason) } } } }
            Err(reason) { print("broken " + reason) }
        }
        match dbPut("s.db", "after", "x") { Ok(_done) { print(dbGet("s.db", "after")?.getOr("lost")) } Err(reason) { print("broken " + reason) } }
        return
    }
    let count = parseInt(arg(1))?
    for n in 0..count {
        let key = "k" + intText(randomInt(0, 12))
        let what = randomInt(0, 12)
        let size = if randomInt(0, 4) == 0 { randomInt(0, 20000) } else { randomInt(0, 300) }
        if what < 6 {
            print("want put " + key + " " + long(n, size))
            dbPut("s.db", key, long(n, size))?
        } else if what < 8 {
            print("want delete " + key)
            dbDelete("s.db", key)?
        } else if what < 9 {
            print("want batch " + long(n, size))
            dbBatch("s.db", ["k1", "k2", "k3"], [long(n, size), long(n, size), long(n, size)])?
        } else if what < 11 {
            print("want file " + long(n, size))
            writeFile("f", long(n, size))?
        } else {
            print("want line " + intText(n))
            appendFile("log", "line " + intText(n) + "\\n")?
        }
        print("done")
    }
}
"""
CALLS = "open,openat,write,pwrite64,writev,ftruncate,fallocate,fsync,fdatasync,sync_file_range,rename,renameat,renameat2,link,linkat,unlink,unlinkat,mkdir,rmdir,close,dup,dup2,dup3,fcntl,copy_file_range,sendfile,lseek"
IGNORED = {"fcntl", "dup", "dup2", "dup3"}


class File:
    """What is safe on the disk, and the changes since the last sync."""
    def __init__(self, data=b""):
        self.safe, self.now, self.open = data, bytearray(data), []

    def write(self, at, data):
        if len(self.now) < at: self.now.extend(bytes(at - len(self.now)))
        self.now[at:at + len(data)] = data
        self.open.append((at, bytes(data)))

    def cut(self, size):
        if size < len(self.now): del self.now[size:]
        else: self.now.extend(bytes(size - len(self.now)))
        self.open.append((size, None))

    def sync(self): self.safe, self.open = bytes(self.now), []

    def after(self, r):
        """The file after a loss of power."""
        data = bytearray(self.safe)
        how = r.random()
        for at, new in self.open:
            if how < .15 or how < .8 and r.random() < .5: continue
            if new is None:
                if at < len(data): del data[at:]
                else: data.extend(bytes(at - len(data)))
                continue
            whole = how >= .8 or r.random() < .4
            end = at + len(new)
            # The size can arrive without the data, which then is 0 or left from earlier.
            if len(data) < end: data.extend(bytes(end - len(data)) if r.random() < .7 else r.randbytes(end - len(data)))
            if whole: data[at:end] = new
            else:
                place = at
                while place < end:
                    to = min(end, place // 512 * 512 + 512)
                    if r.random() < .5: data[place:to] = new[place - at:to - at]
                    place = to
        return bytes(data)


def unescape(text): return bytes.fromhex(text.replace("\\x", ""))


def calls(trace):
    """Every finished call: its name, its parts and its result."""
    for line in trace.splitlines():
        found = re.match(r"(?:\d+ +)?(\w+)\((.*)\) += (-?\d+)", line)
        if found: yield found[1], found[2], int(found[3])
        elif not re.match(r"(?:\d+ +)?(\+\+\+|---)", line): sys.exit("cannot read this line of strace: " + line[:200])


def run(folder, app, count):
    trace = folder + ".trace"
    done = subprocess.run(["strace", "-qq", "-xx", "-s", "3000000", "-e", "trace=" + CALLS, "-o", trace, app, "work", str(count)], cwd=folder, capture_output=True, text=True, timeout=60)
    if done.returncode: sys.exit("the program ended with " + done.stderr)
    text = Path(trace).read_text()
    os.remove(trace)
    return text


def states(start, trace, r, wanted, forget):
    """Yield folders after a loss of power, and what has to stand in them."""
    names = {name: File(data) for name, data in start.items()}  # as the program sees them
    safe = dict(names)                                          # what the folder on the disk names
    moves = []                                                  # changes of the folder since its last sync
    numbers, places = {}, {}
    said = b""
    total = sum(1 for _ in calls(trace))
    chance = wanted / max(1, total)
    for name, rest, result in [*calls(trace), ("end", "", 0)]:
        if r.random() < chance or name == "end":
            disk = dict(safe)
            keep = len(moves) if r.random() < .3 else r.randint(0, len(moves))
            for move in moves[:keep]: move(disk)
            yield {n: f.after(r) for n, f in disk.items()}, said.decode()
        if result < 0 or name in IGNORED or name == "end": continue
        texts = [unescape(t) for t in re.findall(r'"((?:\\x[0-9a-f]{2})*)"', rest)]
        fd = int(rest.split(",")[0]) if re.match(r"\d+(,|$)", rest) else -1
        file = numbers.get(fd)
        if name in ("open", "openat"):
            path = os.path.normpath(texts[0].decode())
            if path.startswith("/") or path == ".":
                numbers[result] = "folder" if path == "." else None
                continue
            if path not in names:
                assert "O_CREAT" in rest, rest
                new = names[path] = File()
                moves.append(lambda disk, path=path, new=new: disk.__setitem__(path, new))
            elif "O_TRUNC" in rest: names[path].cut(0)
            numbers[result], places[result] = names[path], len(names[path].now) if "O_APPEND" in rest else 0
        elif name == "close": numbers.pop(fd, None)
        elif name == "lseek": places[fd] = result
        elif name == "write" and fd in (1, 2): said += texts[0][:result]
        elif name == "write":
            file.write(places[fd], texts[0][:result])
            places[fd] += result
        elif name == "pwrite64": file.write(int(rest.split(",")[-1]), texts[0][:result])
        elif name == "ftruncate": file.cut(int(rest.split(",")[1]))
        elif name in ("fsync", "fdatasync"):
            if forget == ("folders" if file == "folder" else "files"): continue
            if file == "folder":
                for move in moves: move(safe)
                moves.clear()
            elif file: file.sync()
        elif name.startswith(("rename", "link")):
            a, b = (os.path.normpath(t.decode()) for t in texts)
            taken = names.pop(a) if name.startswith("rename") else names[a]
            names[b] = taken
            def move(disk, a=a, b=b, taken=taken, gone=name.startswith("rename")):
                if gone: disk.pop(a, None)
                disk[b] = taken
            moves.append(move)
        elif name.startswith("unlink"):
            a = os.path.normpath(texts[0].decode())
            names.pop(a)
            moves.append(lambda disk, a=a: disk.pop(a, None))
        else: sys.exit(f"this test does not know {name}({rest[:100]})")


def expected(said, start):
    """The store, the file and the log after all confirmed changes, and with the last one that was not confirmed."""
    now = dict(start)
    last = None
    for line in said.splitlines():
        if line == "done":
            now, last = last, None
            continue
        what, _, text = line.removeprefix("want ").partition(" ")
        last = dict(now)
        if what == "put": last["db " + text.split(" ")[0]] = text.split(" ", 1)[1]
        elif what == "delete": last.pop("db " + text, None)
        elif what == "batch":
            for key in ("k1", "k2", "k3"): last["db " + key] = text
        elif what == "file": last["file"] = text
        else: last["log"] = last["log"] + f"line {text}\n"
    return [now] if last is None else [now, last]


def look(folder, app):
    """What stands in a folder, as Duoryn reads it."""
    done = subprocess.run([app, "check"], cwd=folder, capture_output=True, text=True, timeout=20)
    seen = {}
    lines = done.stdout.splitlines()
    if done.returncode or not lines or lines[-1] != "x" or any(line.startswith("broken") for line in lines): return None, (done.stdout + done.stderr)[-300:]
    for line in lines[:-1]:
        _, key, text = line.split(" ", 2)
        if key != "after": seen["db " + key] = text
    return seen, ""


def shard(job):
    app, seconds, seed, forget = job
    r = random.Random(seed)
    until = time.monotonic() + seconds
    count = programs = tidied = 0
    with tempfile.TemporaryDirectory(prefix="duoryn-power-") as work:
        while time.monotonic() < until or not programs:
            folder = f"{work}/p{programs}"
            os.makedirs(folder)
            start = {"file": "", "log": ""}
            for name in ("f", "log"): Path(folder, name).write_bytes(b"")
            if programs % 3 == 1:
                # A store that is about to clean itself
                filler = "y" * 30000
                part = "fn main() uses database { var i = 0 while i < 35 { dbPut(\"s.db\", \"k0\", \"y\".repeat(30000))? i += 1 } }"
                Path(work, "fill.duo").write_text(part)
                if not Path(work, "fill").exists(): subprocess.run([DUO, "build", work + "/fill.duo", "-o", work + "/fill"], check=True, capture_output=True)
                subprocess.run([work + "/fill"], cwd=folder, check=True)
                start["db k0"] = filler
            files = {p.name: p.read_bytes() for p in Path(folder).iterdir()}
            trace = run(folder, app, 25)
            tidied += "tidy".encode().hex("x").replace("x", "\\x") in trace
            for disk, said in states(files, trace, r, 150, forget):
                place = f"{work}/s"
                shutil.rmtree(place, ignore_errors=True)
                os.makedirs(place)
                for name, data in disk.items(): Path(place, name).write_bytes(data)
                able = expected(said, start)
                problem = ""
                text, log = disk.get("f", b"").decode(errors="replace"), disk.get("log", b"").decode(errors="replace")
                if text not in [state["file"] for state in able]: problem = f"writeFile left {text[:80]!r}"
                if not log.startswith(able[0]["log"]): problem = f"appendFile lost a line: {log[-80:]!r}"
                seen, why = look(place, app)
                stores = [{k: v for k, v in state.items() if k.startswith("db ")} for state in able]
                if seen is None and not problem: problem = "the store cannot be read: " + why
                elif seen not in stores and not problem:
                    wrong = sorted(k for k in {*seen, *stores[0]} if seen.get(k) != stores[0].get(k))
                    problem = f"wrong values of {wrong}"
                if problem:
                    kept = tempfile.mkdtemp(prefix="duoryn-power-wrong-")
                    shutil.copytree(place, kept + "/disk")
                    Path(kept, "said").write_text(said)
                    return count, programs, tidied, f"seed {seed}: {problem}, see {kept}"
                count += 1
            shutil.rmtree(folder)
            programs += 1
    return count, programs, tidied, ""


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seconds", type=float, default=60)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--jobs", type=int, default=4)
    options.add_argument("--forget", choices=("files", "folders"))
    options = options.parse_args()
    if not shutil.which("strace"): sys.exit("Install strace")
    with tempfile.TemporaryDirectory(prefix="duoryn-power-app-") as work:
        Path(work, "app.duo").write_text(SOURCE)
        built = subprocess.run([DUO, "build", work + "/app.duo", "-o", work + "/app"], capture_output=True, text=True)
        if built.returncode: sys.exit(built.stdout + built.stderr)
        with ProcessPoolExecutor(options.jobs) as pool:
            results = list(pool.map(shard, [(work + "/app", options.seconds, 1000 * options.seed + i, options.forget) for i in range(options.jobs)]))
    wrong = [r[3] for r in results if r[3]]
    print(f"{sum(r[0] for r in results)} losses of power in {sum(r[1] for r in results)} programs, {sum(r[2] for r in results)} of them cleaned their store, {len(wrong)} wrong")
    for line in wrong: print(line)
    sys.exit(1 if wrong else 0)


if __name__ == "__main__": main()
