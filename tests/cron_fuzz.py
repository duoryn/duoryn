#!/usr/bin/env python3
"""Compare the module cron with a model in Python for random expressions, zones and moments.

The model collects the local times of all days that fit and lets Python's
zoneinfo say when they occur. Many moments lie close to a change of the clocks.
The last time before a moment, which the queues of jobs look for, is checked too.

    python3 tests/cron_fuzz.py --seed 1 --seconds 30
"""
import argparse
import collections
import datetime
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time
import zoneinfo

SOURCE = '''use cron
use time
use jobrules

record Question { cron: Text, zone: Text, after: List<Int>, until: List<Int> }
record Answer { next: List<Option<Int>>, last: List<Option<Int>> }

fn answer(q: Question) -> Result<Text> uses files {
    let rule = parseCron(q.cron)?
    let zone = timeZone(q.zone)?
    var last = emptyList<Option<Int>>()
    for i in 0..q.after.len { last.push(lastSlot(q.cron, q.zone, q.after[i], q.until[i]).getOr(Some(-1))) }
    return Ok(toJson(Answer { next: q.after.map(moment => nextRun(rule, zone, moment)), last: last }))
}

fn main() uses files, input, console {
    while true {
        match fromJson<Question>(readLine().getOr(None).getOr("")) {
            Ok(q) { match answer(q) { Ok(runs) { print(runs) } Err(reason) { print(toJson(reason)) } } }
            Err(_end) { return }
        }
    }
}
'''
UTC, EPOCH = datetime.timezone.utc, datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
MINUTE, DAY = datetime.timedelta(minutes=1), datetime.timedelta(days=1)
MONTHS = dict(zip("jan feb mar apr may jun jul aug sep oct nov dec".split(), range(1, 13)))
DAYS = dict(zip("sun mon tue wed thu fri sat".split(), range(7)))
FORMS = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
FIELDS = (("minute", 0, 59, {}), ("hour", 0, 23, {}), ("day of the month", 1, 31, {}), ("month", 1, 12, MONTHS), ("day of the week", 0, 7, DAYS))


class Wrong(Exception): pass


class Cron:
    def __init__(self, text):
        fields = FORMS.get(text.strip().lower(), text).split()
        if len(fields) != 5: raise Wrong("a cron expression has five fields")
        self.sets = [self.values(field, *about) for field, about in zip(fields, FIELDS)]
        self.sets[4] = {value % 7 for value in self.sets[4]}
        stars = [field[0] == "*" for field in fields]
        self.fixed, self.either = not (stars[0] or stars[1]), not (stars[2] or stars[4])

    @staticmethod
    def values(field, name, low, high, names):
        def number(text):
            value = names.get(text.lower(), int(text) if re.fullmatch("[0-9]{1,4}", text) else None)
            if value is None or not low <= value <= high: raise Wrong(name + ": ")
            return value
        out = set()
        for item in field.split(","):
            m = re.fullmatch(r"(\*|(\w+)(?:-(\w+))?)(?:/([0-9]{1,4}))?", item)
            if not m or m[4] and int(m[4]) == 0: raise Wrong(name + ": ")
            first, last = (low, high) if m[1] == "*" else (number(m[2]), number(m[3] or m[2]))
            if m[1] != "*" and not m[3] and m[4]: last = high
            if last < first: raise Wrong(name + ": ")
            out |= set(range(first, last + 1, int(m[4] or 1)))
        return out

    def fits(self, date):
        if date.month not in self.sets[3]: return False
        both = date.day in self.sets[2], date.isoweekday() % 7 in self.sets[4]
        return any(both) if self.either else all(both)

    def runs(self, date, zone):
        """All moments at which the local times of a day come up."""
        if not self.fits(date): return
        for hour in sorted(self.sets[1]):
            for minute in sorted(self.sets[0]):
                local = datetime.datetime(date.year, date.month, date.day, hour, minute, tzinfo=zone)
                times = [local.replace(fold=fold).astimezone(UTC) for fold in (0, 1)]
                real = [t for t in times if t.astimezone(zone).replace(tzinfo=None) == local.replace(tzinfo=None)]
                if real:
                    yield min(real)
                    if not self.fixed: yield max(real)
                elif self.fixed:
                    # Left out: find the first moment with the later offset.
                    low, high = min(times), max(times)
                    after = high.astimezone(zone).utcoffset()
                    while high - low > MINUTE:
                        middle = low + (high - low) // MINUTE // 2 * MINUTE
                        if middle.astimezone(zone).utcoffset() == after: high = middle
                        else: low = middle
                    yield high

    def next(self, after, zone):
        """The first run after a moment, looking at every day for a while."""
        moment = EPOCH + datetime.timedelta(milliseconds=after)
        date, found, more = moment.astimezone(zone).date() - DAY, None, 3
        for _ in range(3000):
            for run in self.runs(date, zone):
                if run > moment and (found is None or run < found): found = run
            if found is not None:
                more -= 1
                if not more: break
            date += DAY
        return None if found is None else (found - EPOCH) // datetime.timedelta(milliseconds=1)

    def last(self, after, until, zone):
        """The last run after one moment and until another."""
        low, high = (EPOCH + datetime.timedelta(milliseconds=moment) for moment in (after, until))
        date, runs = high.astimezone(zone).date() + DAY, []
        while date >= low.astimezone(zone).date() - DAY:
            runs += [run for run in self.runs(date, zone) if low < run <= high]
            # One more day, because a day can begin twice.
            if runs and date < max(runs).astimezone(zone).date() - DAY: break
            date -= DAY
        return (max(runs) - EPOCH) // datetime.timedelta(milliseconds=1) if runs else None


def field(r, name, low, high, names):
    kind = r.random()
    value = lambda: r.choice(list(names)).title() if names and r.random() < .3 else str(r.randint(low, high))
    if kind < .35: return "*"
    if kind < .5: return f"*/{r.choice([1, 2, 3, 5, 7, 10, 15, 30, 45])}"
    if kind < .75: return value()
    if kind < .77: return r.choice(["", "x", "-1", "1-", "5-1", str(high + 1), "*/0", "1/2/3", "1-2-3", "*-5", "1,,2", "99999", "+1", "1/x", "**"])
    items = []
    for _ in range(r.randint(1, 3)):
        a, b = sorted((r.randint(low, high), r.randint(low, high)))
        items.append(r.choice([value(), f"{a}-{b}", f"{a}-{b}/{r.randint(1, 9)}", f"{a}/{r.randint(1, 30)}"]))
    return ",".join(items)


def expression(r):
    kind = r.random()
    if kind < .05: return r.choice([*FORMS, "@reboot", "@DAILY", "", "* * * *", "* * * * * *"])
    # Times that the clocks leave out or repeat, on every day.
    if kind < .4: return f"{r.choice(['0', '30', '*/20', '0-59/7', '59', '*'])} {r.choice(['0', '1', '2', '3', '23', '1,2', '0-3', '*', '*/2'])} * * *"
    parts = [field(r, *about) for about in FIELDS]
    # Mostly some freedom, so that there is a next time soon.
    for i in (2, 3, 4):
        if r.random() < .5: parts[i] = "*"
    return r.choice([" ", " ", "  ", " \t"]).join(parts)


def moments(r, zone):
    """Random moments, half of them within two days around a change of the clocks."""
    out = []
    for _ in range(4):
        moment = EPOCH + datetime.timedelta(seconds=r.randrange(94694400, 3786912000))
        if r.random() < .6:
            offset = moment.astimezone(zone).utcoffset()
            for _ in range(40):
                moment += datetime.timedelta(days=10)
                if moment.astimezone(zone).utcoffset() != offset: break
            low, high = moment - datetime.timedelta(days=10), moment
            while high - low > datetime.timedelta(seconds=1):
                middle = low + (high - low) / 2
                if middle.astimezone(zone).utcoffset() == offset: low = middle
                else: high = middle
            moment = high + r.choice([-1, 1]) * datetime.timedelta(seconds=r.choice([0, 1, 60, 1800, 3599, 3600, 5400, 7200, r.randrange(172800)]))
        out.append((moment - EPOCH) // datetime.timedelta(milliseconds=1) + r.choice([0, 0, -1, 1, 500]))
    return out


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--seconds", type=float, default=30)
    options = options.parse_args()
    duo = os.environ.get("DUORYN", Path(__file__).resolve().parents[1] / "duoryn")
    r, wrong, count = random.Random(options.seed), 0, collections.Counter()
    names = sorted(name for name in zoneinfo.available_timezones() if name != "localtime")
    zones = {}
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "app.duo").write_text(SOURCE)
        subprocess.run([duo, "build", Path(folder) / "app.duo", "-o", Path(folder) / "app"], check=True, stdout=subprocess.DEVNULL)
        proc = subprocess.Popen([Path(folder) / "app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        end = time.monotonic() + options.seconds
        while time.monotonic() < end and wrong < 5:
            text, name = expression(r), r.choice(["UTC", "Europe/Berlin", "America/New_York", "America/St_Johns", "Australia/Lord_Howe", "Asia/Kathmandu", "Africa/Casablanca", "America/Santiago", *[r.choice(names)] * 8])
            zone = zones.setdefault(name, zoneinfo.ZoneInfo(name))
            after = moments(r, zone)
            cron, reason, wants = None, None, []
            try:
                cron = Cron(text)
                wants = [cron.next(moment, zone) for moment in after]
            except Wrong as refused: reason = str(refused)
            until = [moment + r.choice([0, 59999, 60000, r.randrange(7200000), r.randrange(3 * 86400000), r.randrange(100 * 86400000)]) for moment in after]
            # Often exactly the next time, or just before it.
            until = [max(moment, want - r.choice([0, 0, 1])) if want and want < moment + 100 * 86400000 and r.random() < .3 else end for moment, want, end in zip(after, wants or after, until)]
            proc.stdin.write(json.dumps({"cron": text, "zone": name, "after": after, "until": until}) + "\n")
            proc.stdin.flush()
            got = json.loads(proc.stdout.readline())
            if not cron:
                count["refused"] += 1
                if not isinstance(got, str) or not got.startswith(reason):
                    wrong += 1
                    print(f"WRONG {text!r}: {got}, the model says {reason}")
                continue
            show = lambda t: t and str((EPOCH + datetime.timedelta(milliseconds=t)).astimezone(zone))
            if isinstance(got, str):
                wrong += 1
                print(f"WRONG {text!r} in {name}: {got}")
                continue
            got, last = got["next"], got["last"]
            for i, moment in enumerate(after):
                want = cron.last(moment, until[i], zone)
                count["last"] += 1
                if last[i] != (want if got[i] else -1):
                    wrong += 1
                    print(f"WRONG {text!r} in {name}, the last after {moment} ({show(moment)}) until {until[i]} ({show(until[i])}): {last[i]} ({show(last[i])}), the model says {want} ({show(want)})")
            for i, (moment, want) in enumerate(zip(after, wants)):
                count["fixed" if cron.fixed else "with a star"] += 1
                if want is None:
                    # The model has not looked further than eight years.
                    count["never or late"] += 1
                    if got[i] is None or got[i] > moment + 2990 * 86400000: continue
                if got[i] != want:
                    wrong += 1
                    print(f"WRONG {text!r} in {name} after {moment} ({show(moment)}): {show(got[i])}, the model says {show(want)}")
        proc.stdin.close()
    print(f"cron seed {options.seed}: {sum(count.values())} compared, {wrong} wrong, " + ", ".join(f"{k} {v}" for k, v in count.most_common()))
    return wrong > 0


if __name__ == "__main__": sys.exit(main())
