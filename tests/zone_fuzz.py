#!/usr/bin/env python3
"""Compare the time zones of std/time.duo with Python's zoneinfo.

All zones of the system at random moments, many of them close to a change of
the clocks: the local time, the way back, days and months in local time and the
next change. With zic installed the same for files of both kinds, with the
changes up to 2037 and with the last rule only. Then zones with random rules, where
glibc is a second judge, and damaged files.
Run: python3 tests/zone_fuzz.py --seed 1 --seconds 60
"""
import argparse, datetime, os, random, re, shutil, struct, subprocess, sys, tempfile, time, zoneinfo
from pathlib import Path

options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=30)
options = options.parse_args()
DUO = os.environ.get("DUORYN", Path(__file__).resolve().parents[1] / "duoryn")
SYSTEM = Path("/usr/share/zoneinfo")
SOURCE = r'''use time

fn number(parts: List<Text>, i: Int) -> Int { return parseInt(parts[i]).getOr(0) }

fn answer(zone: Zone, p: List<Text>) -> Text {
    match p[0] {
        "o" { return intText(zoneOffset(zone, number(p, 1))) + " " + localTime(zone, number(p, 1)) }
        "l" {
            let m = localMillis(zone, Moment { year: number(p, 1), month: number(p, 2), day: number(p, 3), hour: number(p, 4), minute: number(p, 5), second: number(p, 6), milli: number(p, 7) })
            match m { Ok(millis) { return intText(millis) } Err(reason) { return reason } }
        }
        "d" { return intText(addLocalDays(zone, number(p, 1), number(p, 2))) }
        "m" { return intText(addLocalMonths(zone, number(p, 1), number(p, 2))) }
        "c" { match zoneChange(zone, number(p, 1)) { Some(at) { return intText(at) } None { return "none" } } }
        else { return "?" }
    }
}

fn load(name: Text, path: Text) -> Result<Zone> uses files {
    if path == "" { return timeZone(name) }
    let data = readFile(path)?
    return readZone(name, data)
}

fn main() uses console, input, files {
    var zone = Zone { name: "" }
    while true {
        match readLine() {
            Ok(line) {
                if line == None { return }
                let parts = line.getOr("").split("|")
                if parts[0] == "zone" {
                    match load(parts[1], parts[2]) {
                        Ok(found) { zone = found print("ok") }
                        Err(reason) { print(reason) }
                    }
                } else { print(answer(zone, parts)) }
            }
            Err(reason) { print(reason) return }
        }
    }
}
'''
DAMAGE = r'''use time
use math

// Damaged files give an error or some zone, and never end the process.
fn main() uses console, files, args, random, clock {
    var good = 0
    var bad = 0
    let end = monotonicNanos() + parseInt(arg(1))? * 1000000000
    let names = readFile(arg(0)).getOr(bytes(0)).asText().split("\n")
    while monotonicNanos() < end {
        var data = readFile(names[randomInt(0, names.len - 1)]).getOr(bytes(0))
        for _i in 0..randomInt(1, 4) {
            let from = if randomInt(0, 1) == 0 { max(0, data.len - 40) } else { 0 }
            let at = randomInt(from, data.len - 1)
            match randomInt(0, 4) {
                0 { data[at] = randomInt(0, 255) }
                1 { data[at] = "0123456789,.MJ/-+<>:".asBytes()[randomInt(0, 19)] }
                2 { data = data.slice(0, at + 1) }
                3 { data = data.slice(0, at) + data.slice(min(data.len, at + randomInt(1, 9)), data.len) }
                else { data = data.slice(0, at) + data.slice(max(0, at - randomInt(1, 9)), data.len) }
            }
            if data.len == 0 { data = "TZif2".asBytes() }
        }
        match readZone("x", data) {
            Ok(zone) {
                good += 1
                for _i in 0..5 {
                    let t = randomInt(-2208988800000, 4133980800000)
                    let there = addLocalMonths(zone, addLocalDays(zone, t, randomInt(-400, 400)), randomInt(-40, 40))
                    let next = zoneChange(zone, there).getOr(0)
                    if localTime(zone, there).len < 29 || localMillis(zone, localMoment(zone, next)) == Ok(1) { print("odd") }
                }
            }
            Err(_reason) { bad += 1 }
        }
    }
    print(intText(good) + " " + intText(bad))
}
'''
r = random.Random(options.seed)
UTC = datetime.timezone.utc
EPOCH = datetime.datetime(1970, 1, 1, tzinfo=UTC)
FROM, TO = -2208988800000, 4133980800000  # 1900 through 2100
MS = datetime.timedelta(milliseconds=1)


def local(zone, millis): return (EPOCH + millis * MS).astimezone(zone)


def millis(moment): return (moment.astimezone(UTC) - EPOCH) // MS


def offset(zone, at): return local(zone, at).utcoffset() // MS


def months(moment, n):
    count = moment.year * 12 + moment.month - 1 + n
    year, month = count // 12, count % 12 + 1
    last = ((datetime.date(year + month // 12, month % 12 + 1, 1)) - datetime.timedelta(days=1)).day
    return moment.replace(year=year, month=month, day=min(moment.day, last), fold=0)


# Rules with one offset. The last two mean summer time all year round, see RFC 8536, 3.3.1. Python and glibc go by the
# year in UTC and give the other offset in some hours around the new year.
FIXED = {"<-03>3": -3, "CET-1": 1, "EST5EDT,0/0,J365/25": -4, "XXX3EDT4,0/0,J365/23": -4}


def own_zone(folder, name):
    """A file with nothing but a rule. All forms of days and hours, but no change around the new year, where Python counts another way."""
    def hour(low, high):
        text = str(r.randrange(low, high))
        return text + (f":{r.randrange(60):02}" if r.random() < .3 else "")

    def day():
        kind, late = r.randrange(3), "" if r.random() < .3 else "/" + hour(-100, 168)
        month = r.randrange(2, 12)
        if kind == 0: return month, f"M{month}.{r.randrange(1, 6)}.{r.randrange(7)}{late}"
        number = month * 30 - r.randrange(28)
        return month, ("J" if kind == 1 else "") + str(number) + late

    while True:
        one, two = day(), day()
        if abs(one[0] - two[0]) > 1: break
    usual = r.randrange(-13, 12)
    names = r.choice([("AAA", "BBB"), ("<+03>", "<-0330>"), ("Std", "<ab+1>")])
    rule = f"{names[0]}{usual}{r.choice(['', ':30', ':45', ':20:28'])}{names[1]}"
    if r.random() < .5: rule += str(usual + r.choice([-2, -1, 1])) + r.choice(["", ":15"])
    rule += f",{one[1]},{two[1]}"
    if r.random() < .1: rule = r.choice(list(FIXED))
    head = lambda *counts: b"TZif3" + bytes(15) + struct.pack(">6l", *counts)
    data = head(0, 0, 0, 0, 1, 4) + struct.pack(">lBB", 0, 0, 0) + b"UTC\0"
    data += head(0, 0, 0, 0, 1, 4) + struct.pack(">lBB", 0, 0, 0) + b"UTC\0" + b"\n" + rule.encode() + b"\n"
    (folder / name).write_bytes(data)
    # Python's zoneinfo (seen in 3.14) is a day off for two forms. A day without J counts from 0 in POSIX, so day 107 of
    # 2025 is 18 April and not the 17th. J59 is 28 February in every year, and not the 29th in some. glibc agrees with
    # POSIX. For Python the same day gets another number.
    def translated(found):
        number = int(found[2])
        if not found[1]: return f",{number + 1}"
        return found[0] if number > 59 else f",{number}"

    (folder / f"{name}.python").write_bytes(data.replace(rule.encode(), re.sub(r",(J?)(\d+)", translated, rule).encode()))
    return rule


def glibc(rule, moments):
    """The offsets of a rule in milliseconds at some moments, as the C library sees them. It has no rules up to 1970."""
    os.environ["TZ"] = rule
    time.tzset()
    found = [time.localtime(at // 1000).tm_gmtoff * 1000 for at in moments]
    del os.environ["TZ"]
    time.tzset()
    return found


def contradicts(path):
    """Whether the last change of a file differs from the rule behind it, which RFC 9636, 3.3 forbids. The zic of glibc
    2.39 leaves a change out of its short file for America/Ojinaga. Python and glibc then disagree with each other."""
    data = path.read_bytes()
    block = data.index(b"TZif", 4)
    after = block + 44 + 8 * struct.unpack(">l", data[block + 32:block + 36])[0]
    if after == block + 44: return False
    last = struct.unpack(">q", data[after - 8:after])[0] * 1000
    with open(path, "rb") as file: zone = zoneinfo.ZoneInfo.from_file(file, key="last")
    return FROM < last < TO and offset(zone, last) != offset(zone, last + 1000)


class Program:
    def __init__(self, path): self.proc = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(self, lines):
        out = []
        for i in range(0, len(lines), 200):
            part = lines[i:i + 200]
            self.proc.stdin.write("\n".join(part) + "\n")
            self.proc.stdin.flush()
            out += [self.proc.stdout.readline().rstrip("\n") for _ in part]
        return out


def questions(zone, near):
    """Operations with the answers of Python."""
    out = []
    for _ in range(14):
        at = r.randrange(FROM, TO)
        if near and r.random() < .7: at = r.choice(near) + r.choice([r.randrange(-4 * 3600000, 4 * 3600000), r.randrange(-1500, 1500), 0, -1])
        kind = r.choice("oolldm")
        here = local(zone, at)
        if kind == "o":
            seconds = here.isoformat(timespec="milliseconds")
            out.append((f"o|{at}", f"{here.utcoffset() // MS} {seconds}"))
        elif kind == "l":
            # Any time of the day around, also one that does not exist.
            plain = here.replace(tzinfo=None, fold=0) + datetime.timedelta(seconds=r.randrange(-7200, 7200))
            fields = [plain.year, plain.month, plain.day, plain.hour, plain.minute, plain.second, plain.microsecond // 1000]
            out.append(("l|" + "|".join(map(str, fields)), str(millis(plain.replace(tzinfo=zone)))))
        elif kind == "d":
            n = r.choice([1, -1, 7, r.randrange(-400, 400)])
            goal = at if n == 0 else millis((here.replace(tzinfo=None, fold=0) + datetime.timedelta(days=n)).replace(tzinfo=zone))
            out.append((f"d|{at}|{n}", str(goal)))
        else:
            n = r.choice([1, -1, 12, r.randrange(-60, 60)])
            goal = at if n == 0 else millis(months(here.replace(tzinfo=None, fold=0), n).replace(tzinfo=zone))
            out.append((f"m|{at}|{n}", str(goal)))
    return out


def main():
    names = sorted(name for name in zoneinfo.available_timezones() if (SYSTEM / name).is_file())
    wrong, faulty, compared, zones, rounds = [], [], 0, 0, 0
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        for name, source in (("app", SOURCE), ("damage", DAMAGE)):
            (folder / f"{name}.duo").write_text(source)
            subprocess.run([DUO, "build", folder / f"{name}.duo", "-o", folder / name], check=True, stdout=subprocess.DEVNULL)
        places = [None]
        zic = shutil.which("zic") or shutil.which("zic", path="/usr/sbin:/sbin")
        if zic and (SYSTEM / "tzdata.zi").is_file():
            for kind in ("slim", "fat"):
                subprocess.run([zic, "-b", kind, "-d", folder / kind, SYSTEM / "tzdata.zi"], check=True, stderr=subprocess.DEVNULL)
                places.append(folder / kind)
                faulty += [f"{kind}/{name}" for name in names if (folder / kind / name).is_file() and contradicts(folder / kind / name)]
            for one in faulty: (folder / one).unlink()
            if len(faulty) > 3: wrong.append(f"zic wrote {len(faulty)} files that contradict themselves: {faulty[:9]}")
        program, end = Program(folder / "app"), time.monotonic() + options.seconds * .85
        changes, rules = {}, {}
        while time.monotonic() < end and len(wrong) < 5:
            rounds += 1
            place = places[(options.seed + rounds) % len(places)]
            rules = {}
            if rounds % 4 == 0:
                place = folder / "own"
                place.mkdir(exist_ok=True)
                rules = {f"own{i}": own_zone(place, f"own{i}") for i in range(300)}
                changes = {name: times for name, times in changes.items() if name not in rules}
            for name in rules or names:
                if time.monotonic() > end or len(wrong) > 4: break
                path = "" if place is None else place / name
                if path and not path.is_file(): continue
                if program.ask([f"zone|{name}|{path}"]) != ["ok"]: wrong.append(f"{name} {path} does not load"); continue
                zones += 1
                if path:
                    if rules.get(name) in FIXED: zone = datetime.timezone(datetime.timedelta(hours=FIXED[rules[name]]))
                    else:
                        with open(f"{path}.python" if name in rules else path, "rb") as file: zone = zoneinfo.ZoneInfo.from_file(file, key=name)
                else: zone = zoneinfo.ZoneInfo(name)
                # The next changes from random moments on: right before it another offset, none in between.
                starts = [r.randrange(FROM, TO) for _ in range(4)]
                if name in rules and rules[name] not in FIXED:
                    near = [at for at in changes.get(name, ()) if at > 5 * 10**10]
                    moments = [r.randrange(4 * 10**10, TO) for _ in range(10)] + [at + r.choice([-1000, 0, 1000, r.randrange(-90000000, 90000000)]) for at in near[:10]]
                    for at, text, want in zip(moments, program.ask([f"o|{at}" for at in moments]), glibc(rules[name], moments)):
                        compared += 1
                        if text.split(" ")[0] != str(want): wrong.append(f"{name} {path}: offset {text} at {at}, glibc {want}")
                for start, text in zip(starts, program.ask([f"c|{at}" for at in starts])):
                    compared += 1
                    until = TO + 10**12 if text == "none" else int(text)
                    first = offset(zone, start)
                    points = [until - 1, *(r.randrange(start, until) for _ in range(12))]
                    if text != "none":
                        changes.setdefault(name, set()).add(until)
                        if offset(zone, until) == first: wrong.append(f"{name} {path}: no change at {until} after {start}")
                    for at in points:
                        if offset(zone, at) != first: wrong.append(f"{name} {path}: a change before {at}, after {start} it says {text}"); break
                asked = questions(zone, sorted(changes.get(name, ())))
                for (line, want), got in zip(asked, program.ask([line for line, _ in asked])):
                    compared += 1
                    if got != want: wrong.append(f"{name} {path}: {line} gives {got}, Python {want}")
        program.proc.stdin.close()
        files = [str((places[-1] if len(places) > 1 else SYSTEM) / name) for name in r.sample(names, 60)] + [str(SYSTEM / name) for name in ("Europe/Berlin", "Asia/Gaza", "America/Nuuk")]
        (folder / "names").write_text("\n".join(p for p in files if Path(p).is_file()))
        done = subprocess.run([folder / "damage", folder / "names", str(max(1, int(options.seconds * .15)))], capture_output=True, text=True)
        if wrong and rules: print("  rules " + " ".join(rules[w.split(" ")[0]] for w in wrong if w.split(" ")[0] in rules))
        if done.returncode or len(done.stdout.split()) != 2: wrong.append(f"damaged files: {done.returncode} {done.stdout[:200]} {done.stderr[:300]}")
    print(f"zones seed {options.seed}: {rounds} rounds, {zones} zones loaded, {compared} answers compared, damaged files read and refused {done.stdout.strip()}, {len(wrong)} wrong")
    if faulty: print("  left out, because zic wrote a last change that differs from the rule: " + ", ".join(faulty))
    for one in wrong[:5]: print("  " + one)
    return len(wrong) > 0


sys.exit(main())
