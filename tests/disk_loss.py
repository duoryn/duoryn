"""Cut the power of a disk with ext4, XFS or Btrfs, and let disks fail.

The kernel notes every block that reaches a virtual disk (dm-log-writes), while a program
changes a store and files and says after each change that it is confirmed. From these notes
the test builds the disk as it can be when the power fails at any moment: all blocks up to
the last flush, and any part of those behind it. It mounts this disk, so that the file
system repairs itself, and Duoryn reads it: every confirmed change has to be there, the
last one completely or not at all. tests/power_loss.py asks the same of a disk that
promises less, without root.

Then the disk refuses writes for a while (dm-flakey). Each change has to say so, and what
was confirmed before has to be there afterwards. At last parts of the store cannot be read
(dm-error). Nobody may get a wrong value or lose one by that, and no program may end.

This needs root, mounts disks and loads modules of the kernel, so run it in a virtual
machine that may break.

    sudo python3 -B tests/disk_loss.py --seconds 60 --seed 1

With --forget the program believes that it has synced and has not. Then the test has to
find faults, which shows that it can. That needs strace.
"""
import argparse, os, random, struct, subprocess, sys, tempfile, time
from pathlib import Path

DUO = Path(__file__).resolve().parents[1] / "duoryn"
SIZE = 320 << 20
FORMATS = {"ext4": ["mkfs.ext4", "-q", "-F"], "xfs": ["mkfs.xfs", "-q", "-f"], "btrfs": ["mkfs.btrfs", "-q", "-f"]}
SOURCE = """fn long(n: Int, size: Int) -> Text { return bytes(size, 97 + n % 26).asText() + intText(n) }
fn say(result: Result<Bool>) uses console { match result { Ok(_done) { print("done") } Err(reason) { print("failed " + reason) } } }
fn main() uses args, input, console, database, files {
    if arg(0) == "check" {
        match dbKeys("s.db", "", "", 1000) {
            Ok(keys) { for key in keys { match dbGet("s.db", key) { Ok(found) { print("has " + key + " " + found.getOr("nothing")) } Err(reason) { print("broken " + reason) } } } }
            Err(reason) { print("broken " + reason) }
        }
        match dbPut("s.db", "after", "x") { Ok(_done) { print(dbGet("s.db", "after")?.getOr("lost")) } Err(reason) { print("broken " + reason) } }
        return
    }
    // Lines such as "put 17 k3 200" from the test, one after the other
    while true {
        match readLine()? {
            Some(line) {
                let words = line.split(" ")
                let n = parseInt(words[1])?
                let text = long(n, parseInt(words[3])?)
                match words[0] {
                    "put" { say(dbPut("s.db", words[2], text)) }
                    "delete" { say(dbDelete("s.db", words[2])) }
                    "batch" { say(dbBatch("s.db", ["k1", "k2", "k3"], [text, text, text])) }
                    "file" { say(writeFile("f", text)) }
                    else { say(appendFile("log", "line " + intText(n) + "\\n")) }
                }
            }
            None { return }
        }
    }
}
"""


def sh(*words, **more): return subprocess.run([str(w) for w in words], check=True, capture_output=True, text=True, **more).stdout.strip()


def leave(hill):
    """Take a disk away. The system can look at a new one for a moment."""
    for i in range(600):
        if not subprocess.run(["umount", hill], capture_output=True).returncode: return
        time.sleep(.05)
    sys.exit("cannot unmount " + hill)


class State:
    """What a program has confirmed, and what it was about to do."""
    def __init__(self): self.now, self.next = {"file": "", "log": ""}, None

    def want(self, what, n, key, size):
        text, new = chr(97 + n % 26) * size + str(n), dict(self.now)
        if what == "put": new["db " + key] = text
        elif what == "delete": new.pop("db " + key, None)
        elif what == "batch": new.update({"db k1": text, "db k2": text, "db k3": text})
        elif what == "file": new["file"] = text
        else: new["log"] += f"line {n}\n"
        self.next = new

    def done(self): self.now, self.next = self.next, None


def job(r, n):
    what = r.choice(["put"] * 6 + ["delete"] * 2 + ["batch", "file", "file", "line"])
    return what, n, f"k{r.randrange(12)}", r.randrange(20000) if r.random() < .25 else r.randrange(300)


def look(app, folder):
    done = subprocess.run([app, "check"], cwd=folder, capture_output=True, text=True, timeout=30)
    lines, seen = done.stdout.splitlines(), {}
    if done.returncode or not lines or lines[-1] != "x" or any(line.startswith("broken") for line in lines): return None, (done.stdout + done.stderr)[-300:]
    for line in lines[:-1]:
        _, key, text = line.split(" ", 2)
        if key != "after": seen["db " + key] = text
    for name, path in (("file", "f"), ("log", "log")):
        path = Path(folder, path)
        seen[name] = path.read_bytes().decode(errors="replace") if path.exists() else None
    return seen, ""


def wrong(seen, why, able):
    if seen is None: return "the store cannot be read: " + why
    log = seen.pop("log")
    if log is None or not log.startswith(able[0]["log"]): return f"appendFile lost a line, {(log or '')[-60:]!r} instead of {able[0]['log'][-60:]!r}"
    if seen not in [{k: v for k, v in state.items() if k != "log"} for state in able]:
        return f"wrong values of {sorted(k for k in {*seen, *able[0]} - {'log'} if seen.get(k) != able[0].get(k))}"
    return ""


def entries(raw):
    """The notes of the kernel: the place, the data, whether earlier blocks were flushed before, whether it is safe at once, and marks."""
    magic, version, count, sector = struct.unpack("<QQQI", raw[:28])
    assert magic == 0x6a736677736872 and version == 1, (hex(magic), version)
    at = sector
    for _ in range(count):
        place, n, flags, size = struct.unpack("<QQQQ", raw[at:at + 32])
        if flags & 8:
            yield None, raw[at + 32:at + 32 + size], False, False
            at += sector
        elif flags & 4:
            yield place * sector, n * sector, bool(flags & 1), bool(flags & 2)
            at += sector
        else:
            yield place * sector, raw[at + sector:at + sector + n * sector], bool(flags & 1), bool(flags & 2)
            at += sector + n * sector


def put(disk, place, data):
    if isinstance(data, int): return  # A discard promises nothing about the old data.
    os.pwrite(disk, data, place)


def losses(work, app, form, r, until, forget):
    """One program on a noted disk, then as many losses of power as the time allows."""
    image, notes, hill = f"{work}/image", f"{work}/notes", f"{work}/mount"
    for name, size in ((image, SIZE), (notes, 1 << 30)):
        with open(name, "wb") as f: f.truncate(size)
    os.makedirs(hill, exist_ok=True)
    sh(*FORMATS[form], image)
    base = f"{work}/base"
    sh("cp", "--sparse=always", image, base)
    a, b = sh("losetup", "-f", "--show", image), sh("losetup", "-f", "--show", notes)
    device = "duoryn-notes-" + str(os.getpid())
    try:
        sh("dmsetup", "create", device, "--table", f"0 {SIZE // 512} log-writes {a} {b}")
        sh("mount", "/dev/mapper/" + device, hill)
        state, said = State(), []
        for name in ("f", "log"): Path(hill, name).write_bytes(b"")
        sh("sync", "-f", hill)
        before = ["strace", "-qq", "-o", "/dev/null", "-e", "inject=fsync,fdatasync:retval=0"] if forget else []
        program = subprocess.Popen([*before, app, "work"], cwd=hill, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        sh("dmsetup", "message", device, "0", "mark", "start")
        for n in range(60):
            step = job(r, n) if n or r.random() < .5 else ("batch", 0, "k1", 180000)
            said.append(step)
            print(*step, file=program.stdin, flush=True)
            line = program.stdout.readline()
            if line != "done\n": return 0, f"{step} answered {line!r}"
            sh("dmsetup", "message", device, "0", "mark", f"done{n}")
        program.stdin.close()
        program.wait(20)
        leave(hill)
    finally:
        if os.path.ismount(hill): leave(hill)
        subprocess.run(["dmsetup", "remove", "--retry", device], capture_output=True)
        for loop in (a, b): sh("losetup", "-d", loop)
    noted = list(entries(Path(notes).read_bytes()))
    os.unlink(notes)
    first = next(i for i, e in enumerate(noted) if e[0] is None)
    cuts = sorted(r.sample(range(first, len(noted) + 1), min(len(noted) - first, 160)))
    safe = os.open(base, os.O_RDWR)
    open_, tried = [], 0
    for at, (place, data, flushed, sure) in enumerate([*noted, (None, b"", False, False)]):
        if cuts and cuts[0] == at and time.monotonic() < until:
            cuts.pop(0)
            how = r.random()
            some = open_ if how < .25 else [] if how < .4 else [e for e in open_ if r.random() < .5]
            if some and r.random() < .3:
                # The last block arrives only in part.
                where, block = some[-1]
                if not isinstance(block, int): some = [*some[:-1], (where, block[:512 * r.randint(0, len(block) // 512)])]
            trial = f"{work}/trial"
            sh("cp", "--sparse=always", base, trial)
            disk = os.open(trial, os.O_RDWR)
            for where, block in some: put(disk, where, block)
            os.close(disk)
            able = State()
            for step in said[:sum(1 for e in noted[:at] if e[0] is None and e[1].startswith(b"done"))]:
                able.want(*step)
                able.done()
            count = sum(1 for e in noted[:at] if e[0] is None and e[1].startswith(b"done"))
            if count < len(said): able.want(*said[count])
            try: sh("mount", "-o", "loop", trial, hill)
            except subprocess.CalledProcessError as e: return tried, f"{form} cannot be mounted at {at}: {e.stderr}"
            try: seen, why = look(app, hill)
            finally: leave(hill)
            problem = wrong(seen, why, [able.now] + ([able.next] if able.next else []))
            if problem: return tried, f"{form}, block {at} of {len(noted)}, {count} confirmed: {problem}"
            tried += 1
        if place is None: continue
        if flushed:
            for where, block in open_: put(safe, where, block)
            open_ = []
        if sure: put(safe, place, data)
        else: open_.append((place, data))
    os.close(safe)
    return tried, ""


def failures(work, app, form, r):
    """A disk that refuses writes for a while."""
    image, hill = f"{work}/image", f"{work}/mount"
    os.makedirs(hill, exist_ok=True)
    with open(image, "wb") as f: f.truncate(SIZE)
    sh(*FORMATS[form], image)
    loop, device = sh("losetup", "-f", "--show", image), "duoryn-flaky-" + str(os.getpid())
    table = lambda *more: " ".join(map(str, (0, SIZE // 512, "flakey", loop, 0, *more)))
    def switch(*more):
        sh("dmsetup", "suspend", "--nolockfs", device)
        sh("dmsetup", "load", device, "--table", table(*more))
        sh("dmsetup", "resume", device)
    refused = 0
    try:
        sh("dmsetup", "create", device, "--table", table(1000, 0))
        sh("mount", "/dev/mapper/" + device, hill)
        for name in ("f", "log"): Path(hill, name).write_bytes(b"")
        sh("sync", "-f", hill)
        state = State()
        program = subprocess.Popen([app, "work"], cwd=hill, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        def do(n):
            step = job(r, n)
            state.want(*step)
            print(*step, file=program.stdin, flush=True)
            line = program.stdout.readline()
            if line == "done\n": state.done()
            return line
        for n in range(r.randrange(1, 40)):
            if do(n) != "done\n": return 0, "a good disk refused a change"
        switch(0, 1000, 1, "error_writes")
        able = [state.now]
        for n in range(100, 112):
            line = do(n)
            if line == "done\n": 
                # Deleting what is not there writes nothing.
                if state.now != able[0]: return refused, f"{form}: a change on a failing disk counts as confirmed"
            elif not line.startswith("failed "): return refused, f"{form}: the program ended on a failing disk: {line!r}"
            else:
                refused += 1
                able.append(state.next)
        program.stdin.close()
        program.wait(20)
        switch(1000, 0)
        leave(hill)
        sh("mount", "/dev/mapper/" + device, hill)
        seen, why = look(app, hill)
        if seen is None: return refused, f"{form}: after a failing disk the store cannot be read: {why}"
        # Each part holds the confirmed state or one of the refused changes.
        for key in {*seen, *able[0]}:
            if key == "log":
                if not (seen[key] or "").startswith(able[0][key]): return refused, f"{form}: a failing disk lost a line"
            elif seen.get(key) not in [state.get(key) for state in able]: return refused, f"{form}: after a failing disk {key} is {str(seen.get(key))[-40:]!r}"
        return refused, ""
    finally:
        if os.path.ismount(hill): leave(hill)
        subprocess.run(["dmsetup", "remove", "--retry", device], capture_output=True)
        sh("losetup", "-d", loop)


def unreadable(work, app, form, r):
    """A disk that cannot read some parts of the store for a while."""
    image, hill = f"{work}/image", f"{work}/mount"
    with open(image, "wb") as f: f.truncate(SIZE)
    sh(*FORMATS[form], image)
    loop, device = sh("losetup", "-f", "--show", image), "duoryn-holes-" + str(os.getpid())
    def table(holes):
        """All of the disk but these pages"""
        lines, at = [], 0
        for page in [*sorted(holes), SIZE // 4096]:
            if page * 8 > at: lines.append(f"{at} {page * 8 - at} linear {loop} {at}")
            if page * 4096 < SIZE: lines.append(f"{page * 8} 8 error")
            at = page * 8 + 8
        return "\n".join(lines) + "\n"
    def switch(holes):
        sh("dmsetup", "suspend", "--nolockfs", device)
        sh("dmsetup", "load", device, input=table(holes))
        sh("dmsetup", "resume", device)
        Path("/proc/sys/vm/drop_caches").write_text("3")
    told = 0
    try:
        sh("dmsetup", "create", device, input=table([]))
        sh("mount", "/dev/mapper/" + device, hill)
        for name in ("f", "log"): Path(hill, name).write_bytes(b"")
        state = State()
        program = subprocess.Popen([app, "work"], cwd=hill, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        def do(*step):
            state.want(*step)
            print(*step, file=program.stdin, flush=True)
            return program.stdout.readline()
        # With so many old versions the store wants to clean itself.
        steps = [("batch", 0, "k1", 170000), ("batch", 1, "k1", 170000)] if r.random() < .7 else []
        for step in steps + [job(r, n) for n in range(2, r.randrange(4, 30))]:
            if do(*step) != "done\n": return 0, "a good disk refused a change"
            state.done()
        sh("sync", "-f", hill)
        pages = []
        for line in sh("filefrag", "-e", "-b4096", hill + "/s.db").splitlines():
            part = line.replace(":", " ").replace("..", " ").split()
            if part and part[0].isdigit(): pages += range(int(part[3]), int(part[4]) + 1)
        switch(r.sample(pages, min(len(pages), r.choice((1, 1, 3, 30, 10 ** 6)))))
        for n in range(100, 110):
            line = do(*job(r, n))
            if line == "done\n": state.done()
            elif not line.startswith("failed "): return told, f"{form}: the program ended at a place that cannot be read: {line!r}"
            else: told += 1
        done = subprocess.run([app, "check"], cwd=hill, capture_output=True, text=True, timeout=30)
        if done.returncode: return told, f"{form}: a program ended with {done.returncode} at a place that cannot be read: {done.stderr[-300:]}"
        for line in done.stdout.splitlines():
            if line.startswith("has ") and not line.startswith("has after"):
                _, key, text = line.split(" ", 2)
                if state.now.get("db " + key) != text: return told, f"{form}: a wrong value of {key} at a place that cannot be read"
        switch([])
        program.stdin.close()
        program.wait(20)
        seen, why = look(app, hill)
        problem = wrong(seen, why, [state.now])
        return told, problem and f"{form}: after places that could not be read: {problem}"
    finally:
        if os.path.ismount(hill): leave(hill)
        subprocess.run(["dmsetup", "remove", "--retry", device], capture_output=True)
        sh("losetup", "-d", loop)


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seconds", type=float, default=60)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--form", choices=[*FORMATS], action="append")
    options.add_argument("--in", dest="place", default="/dev/shm", help="a folder with 1 GiB of room")
    options.add_argument("--forget", action="store_true")
    options = options.parse_args()
    if os.geteuid(): sys.exit("this test needs root, in a virtual machine that may break")
    for module in ("dm-log-writes", "dm-flakey"): sh("modprobe", module)
    r, until, bad = random.Random(options.seed), time.monotonic() + options.seconds, 0
    counts = {}
    with tempfile.TemporaryDirectory(prefix="duoryn-disk-", dir=options.place) as work:
        Path(work, "app.duo").write_text(SOURCE)
        built = subprocess.run([DUO, "build", work + "/app.duo", "-o", work + "/app"], capture_output=True, text=True)
        if built.returncode: sys.exit(built.stdout + built.stderr)
        rounds = 0
        while (time.monotonic() < until or rounds < len(options.form or FORMATS)) and not bad:
            form = (options.form or [*FORMATS])[rounds % len(options.form or FORMATS)]
            for what, (count, problem) in (("losses of power", losses(work, work + "/app", form, r, until, options.forget)), ("refused changes", failures(work, work + "/app", form, r)),
                                          *([("unread places", unreadable(work, work + "/app", form, r))] if form != "btrfs" else [])):
                counts[form, what] = counts.get((form, what), 0) + count
                if problem:
                    print(f"seed {options.seed}, round {rounds}: {problem}")
                    bad += 1
            rounds += 1
    print(", ".join(f"{form}: {count} {what}" for (form, what), count in counts.items()) + f", {bad} wrong")
    sys.exit(1 if bad else 0)


if __name__ == "__main__": main()
