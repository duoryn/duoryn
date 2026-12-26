#!/usr/bin/env python3
"""Check every step of a queue of jobs against its rules.

Several processes work on the same queue in turn. After each random operation
the script reads all entries and compares them with what the operation had to
do with the entries before. Leases and pauses run out on command. The queue
lies in a store file, or in a table of a PostgreSQL server: the one at a URL,
or "own" for a new one.
Run: python3 tests/jobs_fuzz.py --seed 1 --seconds 60 [--postgres own]
"""
import argparse, json, os, random, subprocess, sys, tempfile, time
from pathlib import Path
import postgres_server

options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=30)
options.add_argument("--postgres", help="such as postgres://user:password@host/database, for std/pgjobs.duo")
options = options.parse_args()
DUO = Path(__file__).resolve().parents[1] / "duoryn"

SOURCE = '''record Command {
    op: Text
    name: Text = ""
    id: Text = ""
    reason: Text = ""
    limit: Int = 100
    at: Int = 0
    job: Job = Job { payload: "" }
    more: List<Job> = []
    cron: Text = ""
}

fn say<T>(result: Result<T>) uses console { match result { Ok(value) { print("{\\\\"ok\\\\":" + toJson(value) + "}") } Err(reason) { print("{\\\\"err\\\\":" + toJson(reason) + "}") } } }

fn main() uses args, console, input, files, EFFECTS, clock, random {
    start()
    while true {
        match readLine() {
            Ok(line) {
                let c = fromJson<Command>(line.getOr("{\\\\"op\\\\":\\\\"end\\\\"}")).getOr(Command { op: "bad" })
                let q = queue(c.name)
                if c.op == "end" { end() return }
                if c.op == "bad" { print("bad command") }
                if c.op == "add" { say(addJob(q, c.job)) }
                if c.op == "many" { say(addJobs(q, c.more)) }
                if c.op == "take" { say(takeJob(q)) }
                if c.op == "done" { say(finishJob(q, c.job, Ok(1))) }
                if c.op == "fail" { say(finishJob(q, c.job, Err<Int>(c.reason))) }
                if c.op == "retry" { say(retryJob(q, c.job, c.reason, c.at)) }
                if c.op == "drop" { say(dropJob(q, c.job, c.reason)) }
                if c.op == "release" { say(releaseJob(q, c.job)) }
                if c.op == "keep" { say(keepJob(q, c.job)) }
                if c.op == "failed" { say(failedJobs(q, c.limit)) }
                if c.op == "restart" { say(restartJob(q, c.id)) }
                if c.op == "remove" { say(removeJob(q, c.id)) }
                if c.op == "count" { say(countJobs(q)) }
                if c.op == "age" { say(age(c.id)) }
                if c.op == "schedule" { say(scheduleJob(q, c.cron, "UTC", c.job)) }
                if c.op == "past" { say(past(c.id, c.at)) }
                say(dump())
            }
            Err(reason) { print(reason) return }
        }
    }
}
'''
STORE = '''use jobs

record Entry { key: Text, text: Text }

fn start() {}
fn end() {}
fn queue(name: Text) -> JobQueue uses args { return JobQueue { store: arg(0), name: name, delay: 100000000, maxDelay: 300000000, timeout: 80000000 } }

fn dump() -> Result<List<Entry>> uses args, database {
    let keys = dbKeys(arg(0), "jobs/", "", 100000)?
    var all = emptyList<Entry>()
    for key in keys {
        let text = dbGet(arg(0), key)?.getOr("")
        all.push(Entry { key: key, text: text })
    }
    return Ok(all)
}

// Set back the last time of a schedule.
fn past(id: Text, at: Int) -> Result<Bool> uses args, database { return dbPut(arg(0), "jobs/slot/" + id, intText(at)) }

// Let the time of an entry pass by.
fn age(id: Text) -> Result<Bool> uses args, database, clock {
    let keys = dbKeys(arg(0), "jobs/due/", "", 100000)?
    for key in keys {
        if key.contains("/" + id) {
            let text = dbGet(arg(0), key)?.getOr("")
            var job = fromJson<Job>(text)?
            let past = unixMillis() - 5
            if job.heldUntil > 0 {
                job.heldUntil = past
                job.heldTicks = 1
            } else { job.runAt = past }
            let from = key.indexOf("/" + id, 0) - 13
            return dbChange(arg(0), key, Some(text), [key, key.slice(0, from) + intText(past) + key.slice(from + 13, key.len)], [None, Some(toJson(job))])
        }
    }
    return Ok(false)
}
'''
TABLE = '''use pgjobs
use postgres

const DB: Postgres uses args = postgresAt(arg(1)).getOr(Postgres { host: "", user: "", database: "" })
record Row { id: Text, name: Text, payload: Option<Text>, state: Text, attempts: Int, run_at: Int, held_until: Int, job_key: Option<Text>, request_id: Option<Text>, error: Option<Text>, created_at: Int, failed_at: Option<Int> }

fn queue(name: Text) -> JobQueue uses args { return JobQueue { db: DB, table: arg(0), name: name, delay: 100000000, maxDelay: 300000000, timeout: 80000000 } }
fn start() uses args, EFFECTS, clock, random { assert(isOk(createJobs(queue("x")))) }
fn end() uses args, EFFECTS, clock, random { let _gone = pgQuery(DB, "drop table if exists " + arg(0), []) }
fn dump() -> Result<List<Row>> uses args, EFFECTS, clock, random { return pgSelect<Row>(DB, "select * from " + arg(0), []) }

// Set back the last time of a schedule.
fn past(id: Text, at: Int) -> Result<Int> uses args, EFFECTS, clock, random {
    let rows = pgQuery(DB, "update " + arg(0) + " set run_at = $2::int8 where id = $1 and state = 'slot'", [Some(id), Some(intText(at))])?
    return Ok(rows.affected)
}

// Let the time of a job pass by.
fn age(id: Text) -> Result<Int> uses args, EFFECTS, clock, random {
    let past = "(extract(epoch from now()) * 1000)::int8 - 5"
    let rows = pgQuery(DB, "update " + arg(0) + " set held_until = case when held_until > 0 then " + past + " else 0 end, run_at = case when held_until > 0 then run_at else " + past + " end where id = $1 and state = 'queued'", [Some(id)])?
    return Ok(rows.affected)
}
'''
r = random.Random(options.seed)
NAMES = ["mail", "mail2", 'a/"b"/c', "ü", '"/', "x" * 150]
KEYS = ["", "", "", "one", "two", 'q"/1', "one/2"]
# Schedules in UTC and the milliseconds between two of their times.
PERIODS = {"* * * * *": 60000, "*/5 * * * *": 300000, "0 * * * *": 3600000, "0 0,12 * * *": 43200000, "@daily": 86400000}
ATTEMPTS, DELAY, TOP, TIMEOUT, MARGIN = 3, 100000000, 300000000, 80000000, 5000


class Wrong(Exception): pass


def need(condition, what):
    if not condition: raise Wrong(what)


def now(): return int(time.time() * 1000)


def slot(text, name, cron, zone, key, seen):
    """A schedule as one more entry beside the jobs."""
    need(zone == "UTC" and cron in PERIODS and key, f"schedule {text}")
    return {"state": "slot", "name": "", "id": text, "of": name, "cron": cron, "key": key, "time": seen}


def rows(entries):
    """The jobs by id from the rows of a table."""
    jobs = {}
    for row in entries:
        if row["state"] == "slot":
            need(row["id"].startswith("slot ") and not (row["payload"] or row["job_key"] or row["held_until"] or row["attempts"]), f"schedule {row}")
            jobs[row["id"]] = slot(row["id"], *json.loads(row["id"][5:]), row["run_at"])
            need(jobs[row["id"]]["of"] == row["name"], f"name of {row}")
            continue
        held, failed, key = row["held_until"], row["failed_at"], row["job_key"] or ""
        prefix = json.dumps(row["name"], ensure_ascii=False) + ":"
        need(not key or key.startswith(prefix), f"key of {row}")
        need(row["state"] == ("queued" if failed is None else "failed") and not (failed and (held or key)), f"state of {row}")
        jobs[row["id"]] = {"id": row["id"], "name": row["name"], "payload": row["payload"], "key": key[len(prefix):], "runAt": row["run_at"], "requestId": row["request_id"] or "",
                           "attempt": row["attempts"], "createdAt": row["created_at"], "heldUntil": held, "heldTicks": 0, "failedAt": failed or 0, "error": row["error"] or "",
                           "state": "failed" if failed else "running" if held else "waiting", "time": max(row["run_at"], held)}
    return jobs


def order(job):
    """What comes first. PostgreSQL takes any of the jobs with the same time."""
    return (job["runAt"],) if options.postgres else (job["time"], job["id"])


def read(entries):
    """The jobs by id, after a check that keys and texts agree."""
    if options.postgres: return rows(entries)
    jobs, held = {}, {}
    for entry in entries:
        kind, rest = entry["key"].split("/", 2)[1:]
        if kind == "key":
            held[rest] = entry["text"]
            continue
        if kind == "slot":
            name, end = json.JSONDecoder().raw_decode(rest)
            jobs[rest] = slot(rest, name, *json.loads(rest[end + 1:]), int(entry["text"]))
            continue
        job = json.loads(entry["text"])
        prefix = json.dumps(job["name"], ensure_ascii=False) + "/"
        need(rest.startswith(prefix), f"name of {entry}")
        place = rest[len(prefix):].split("/")
        need(place[1] == job["id"] and job["id"] not in jobs, f"id of {entry}")
        if kind == "failed":
            job["state"] = "failed"
            need(int(place[0]) == 9999999999999 - job["failedAt"] and len(place) == 2 and not job["key"], f"place of {entry}")
        elif job["heldUntil"]:
            job["state"], job["time"] = "running", job["heldUntil"]
            need(place[2:] == [str(job["attempt"])] and int(place[0]) == job["heldUntil"], f"place of {entry}")
        else:
            job["state"], job["time"] = "waiting", job["runAt"]
            need(len(place) == 2 and int(place[0]) == job["runAt"], f"place of {entry}")
        jobs[job["id"]] = job
    wanted = {json.dumps(j["name"], ensure_ascii=False) + "/" + j["key"]: j["id"] for j in jobs.values() if j["key"] and j["state"] != "slot"}
    need(held == wanted, f"keys {held} instead of {wanted}")
    return jobs


def close(value, low, high): return low - 50 <= value <= high + 50


def check(before, after, command, answer, started):
    """Raise Wrong unless the operation did what it had to do, and only that."""
    op, name = command["op"], command.get("name", "")
    changed = set()

    def gone(job): need(job["id"] not in after, f"{op} left the job"); changed.add(job["id"])

    def new(job, state, **fields):
        got = after.get(job["id"])
        need(got and got["state"] == state, f"{op}: no {state} job")
        changed.add(job["id"])
        for field in ("payload", "key", "requestId", "name", "createdAt", "attempt", "error"):
            want = fields.get(field, job[field])
            need(got[field] == want, f"{op}: {field} {got[field]!r} instead of {want!r}")
        for field in ("runAt", "heldUntil", "failedAt"):
            if field in fields:
                low, high = fields[field]
                need(close(got[field], low, high), f"{op}: {field} {got[field]} outside of {low}..{high}")

    end = now()
    if op in ("add", "many"):
        jobs = [command["job"]] if op == "add" else command["more"]
        ids = [answer["ok"]] if op == "add" else answer["ok"]
        need(len(ids) == len(jobs), "number of ids")
        seen = {(j["name"], j["key"]): j["id"] for j in before.values() if j["key"] and j["state"] not in ("failed", "slot")}
        for job, id in zip(jobs, ids):
            other = seen.get((name, job["key"])) if job["key"] else None
            if other: need(id == other, f"another job instead of {other}"); continue
            need(id not in before, "an id twice")
            at = (job["runAt"],) * 2 if job["runAt"] > end else (started, end)
            full = {"id": id, "name": name, "attempt": 0, "error": "", "createdAt": after[id]["createdAt"], **{k: job[k] for k in ("payload", "key", "requestId")}}
            new(full, "waiting", runAt=at, heldUntil=(0, 0))
            need(close(after[id]["createdAt"], started, end), "time of creation")
            if job["key"]: seen[(name, job["key"])] = id
    elif op == "take":
        due = sorted((order(j), j["id"]) for j in before.values() if j["name"] == name and j["state"] in ("waiting", "running") and j["time"] <= started - 2)
        # PostgreSQL rounds its time to whole milliseconds, so it can be one ahead.
        maybe = {j["id"] for j in before.values() if j["name"] == name and j["state"] in ("waiting", "running") and j["time"] <= end + 1}
        got = answer["ok"]
        for when, id in due:
            job = before[id]
            if job["state"] == "running" and job["attempt"] >= ATTEMPTS:
                first = order(before[got["id"]]) if got else None
                if got and got["id"] != id and (when > first or when == first and after[id]["state"] != "failed"): continue
                new(job, "failed", key="", error=f"attempt {job['attempt']} did not come to its end", failedAt=(started, end), heldUntil=(0, 0))
                continue
            need(got, "a due job stays")
            break
        if got:
            job = before[got["id"]]
            need(got["id"] in maybe, "a job that is not due")
            need(not any(when < order(job) and id not in changed for when, id in due), "not the first job")
            error = f"attempt {job['attempt']} did not come to its end" if job["state"] == "running" else job["error"]
            new(job, "running", attempt=job["attempt"] + 1, error=error, heldUntil=(started + TIMEOUT + MARGIN, end + TIMEOUT + MARGIN))
            need({k: v for k, v in after[got["id"]].items() if k not in ("state", "time")} == got, "the answer is another job than the entry")
    elif op in ("done", "fail", "retry", "drop", "release", "keep"):
        job = before.get(command["job"]["id"])
        ours = bool(job and job["state"] == "running" and job["attempt"] == command["job"]["attempt"])
        need(answer["ok"] == ours, f"{op} says {answer['ok']}")
        if ours:
            reason = command.get("reason", "")
            kept = reason
            if len(reason.encode()) > 4000: kept = reason.encode()[:4000].decode(errors="ignore") + "..."
            if options.postgres: kept = kept.replace("\0", " ")
            if op == "done": gone(job)
            elif op == "keep": new(job, "running", heldUntil=(started + TIMEOUT + MARGIN, end + TIMEOUT + MARGIN))
            elif op == "release": new(job, "waiting", attempt=job["attempt"] - 1, runAt=(started, end), heldUntil=(0, 0))
            elif op == "retry": new(job, "waiting", error=kept, runAt=(command["at"],) * 2, heldUntil=(0, 0))
            elif op == "drop" or job["attempt"] >= ATTEMPTS: new(job, "failed", key="", error=kept, failedAt=(started, end), heldUntil=(0, 0))
            else:
                pause = min(DELAY * 2 ** (job["attempt"] - 1), TOP)
                new(job, "waiting", error=kept, runAt=(started + pause // 2, end + pause), heldUntil=(0, 0))
    elif op == "failed":
        dead = sorted((j for j in before.values() if j["state"] == "failed" and name in ("", j["name"])), key=lambda j: (-j["failedAt"], j["id"]))
        need([j["id"] for j in answer["ok"]] == [j["id"] for j in dead[:command["limit"]]], "the list of dead letters")
    elif op == "restart":
        job = before.get(command["id"])
        there = bool(job and job["state"] == "failed" and name in ("", job["name"]))
        need(answer["ok"] == there, "restart")
        if there: new(job, "waiting", attempt=0, runAt=(started, end), failedAt=(0, 0))
    elif op == "remove":
        job = before.get(command["id"])
        there = bool(job and job["state"] != "running" and name in ("", job["name"]))
        need(answer["ok"] == there, f"remove says {answer['ok']}")
        if there: gone(job)
    elif op == "count":
        mine = [j for j in before.values() if name in ("", j["name"]) and j["state"] != "slot"]
        alive = [j for j in mine if j["state"] != "failed"]
        # A job can come due while the program counts, and the time of PostgreSQL can be one ahead, as above.
        moments = {started, end + 1} | {j["time"] for j in alive if started < j["time"] <= end + 1}
        wants = []
        for moment in sorted(moments):
            due = [j["time"] for j in alive if j["time"] <= moment]
            running = sum(j["state"] == "running" and j["time"] > moment for j in alive)
            wants.append({"waiting": len(alive) - running, "due": len(due), "running": running, "failed": len(mine) - len(alive), "oldest": min(due, default=0)})
        need(answer["ok"] in wants, f"count {answer['ok']} instead of one of {wants}")
    elif op == "schedule":
        key, period = command["job"]["key"] or command["cron"] + " UTC", PERIODS[command["cron"]]
        mine = [next((j for j in jobs.values() if j["state"] == "slot" and (j["of"], j["cron"], j["key"]) == (name, command["cron"], key)), None) for jobs in (before, after)]
        need(mine[1], "no trace of the schedule")
        changed.add(mine[1]["id"])
        # Around a full minute both answers are right.
        last = {moment // period * period for moment in (started, end)}
        busy = any(j["state"] in ("waiting", "running") and (j["name"], j["key"]) == (name, key) for j in before.values())
        born = [j for id, j in after.items() if id not in before and j["state"] != "slot"]
        if not mine[0] or mine[0]["time"] > end + 86400000:
            need(not answer["ok"] and not born and close(mine[1]["time"], started, end), f"a new schedule: {answer['ok']}, {mine}")
        elif busy or max(last) <= mine[0]["time"]:
            need(not answer["ok"] and not born and mine[1] == mine[0], f"too early: {answer['ok']}, {mine}")
        elif answer["ok"] or min(last) > mine[0]["time"]:
            need(answer["ok"] and len(born) == 1 and mine[1]["time"] in last, f"a time has come: {answer['ok']}, {born}, {mine}")
            new({"id": born[0]["id"], "name": name, "attempt": 0, "error": "", "createdAt": mine[1]["time"], **{k: command["job"][k] for k in ("payload", "requestId")}, "key": key}, "waiting", runAt=(started, end), heldUntil=(0, 0))
        else: need(not born and mine[1] == mine[0], "around a full minute")
    for id in set(before) | set(after):
        if id not in changed: need(before.get(id) == after.get(id), f"{op} touched {before.get(id)} -> {after.get(id)}")


def job(delayed=.25):
    at = now() + r.randrange(10**7, 10**8) if r.random() < delayed else r.choice([0, 0, now() - 10**6])
    return {"payload": r.choice(["null", '{"to":"a\\"b"}', "[1,2]", '"' + "ß" * r.randrange(300) + '"']), "key": r.choice(KEYS), "runAt": at, "requestId": r.choice(["", "r1"])}


def command(jobs, claims):
    kind, name = r.random(), r.choice(NAMES)
    slots = [id for id, j in jobs.items() if j["state"] == "slot"]
    jobs = {id: j for id, j in jobs.items() if j["state"] != "slot"}
    ids = list(jobs) + ["nobody"]
    claim = r.choice(claims) if claims else None
    if kind < .2 and len(jobs) < 60: return {"op": "add", "name": name, "job": job()}
    if kind < .24 and len(jobs) < 60: return {"op": "many", "name": name, "more": [job() for _ in range(r.randrange(1, 8))]}
    if kind < .5: return {"op": "take", "name": name}
    if kind < .75 and claim:
        op = r.choice(["done", "done", "fail", "fail", "fail", "retry", "drop", "release", "keep"])
        reason = r.choice(["", "no answer", "é" * r.randrange(1990, 2010), "x" * 5000, "a\0b"])
        return {"op": op, "name": claim["name"], "job": claim, "reason": reason, "at": now() + 10**8}
    if kind < .82:
        id = r.choice(ids)
        return {"op": "age", "id": id}
    if kind < .9:
        cron = r.choice(list(PERIODS))
        # Set the last time back by up to three periods, or far ahead by a wrong clock.
        if slots and r.random() < .45: return {"op": "past", "id": r.choice(slots), "at": now() - r.choice([0, 1000, r.randrange(3 * PERIODS[cron]), 10**10, -10**9])}
        return {"op": "schedule", "name": name, "cron": cron, "job": job()}
    op = r.choice(["failed", "restart", "restart", "remove", "count", "count"])
    id = r.choice(ids)
    if r.random() < .7 and id in jobs: name = jobs[id]["name"]
    return {"op": op, "name": r.choice([name, name, ""]), "id": id, "limit": r.choice([1, 2, 100])}


def main():
    if not options.postgres: return check_all(None)
    with postgres_server.at(options.postgres) as (_own, url): return check_all(url)


def check_all(url):
    queues = steps = wrong = 0
    counts = {}
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        source = (TABLE.replace("EFFECTS", "connect, files") + SOURCE.replace("EFFECTS", "connect, files")) if options.postgres else STORE + SOURCE.replace("EFFECTS", "database")
        (folder / "app.duo").write_text(source.replace("\\\\\"", "\\\""))
        subprocess.run([DUO, "build", folder / "app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL)
        end = time.monotonic() + options.seconds
        while time.monotonic() < end and wrong < 3:
            queues += 1
            store = folder / f"{queues}.db"
            place = [f"jobs_fuzz_{os.getpid()}_{queues}", url] if url else [store]
            procs = [subprocess.Popen([folder / "app", *place], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(3)]
            jobs, claims = {}, []
            for _ in range(r.randrange(100, 600)):
                one = command(jobs, claims)
                proc, started = r.choice(procs), now()
                proc.stdin.write(json.dumps(one, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                lines = [proc.stdout.readline(), proc.stdout.readline()]
                try:
                    answer = json.loads(lines[0])
                    after = read(json.loads(lines[1])["ok"])
                    need("ok" in answer, f"{one['op']}: {answer}")
                    if one["op"] not in ("age", "past"): check(jobs, after, one, answer, started)
                except (Wrong, ValueError, KeyError) as reason:
                    wrong += 1
                    print(f"seed {options.seed}, queue {queues}: {type(reason).__name__} {reason}\n  {json.dumps(one)[:600]}\n  {lines[0][:600]}")
                    break
                steps += 1
                counts[one["op"]] = counts.get(one["op"], 0) + 1
                jobs = after
                if one["op"] == "take" and answer["ok"]: claims = claims[-9:] + [answer["ok"]]
                # As if the lease had been that short from the start.
                if one["op"] == "age":
                    for claim in claims:
                        job = jobs.get(claim["id"])
                        if job and job["state"] == "running" and job["attempt"] == claim["attempt"]: claim["heldUntil"] = job["heldUntil"]
            for proc in procs: proc.stdin.close(); proc.wait()
            store.unlink(missing_ok=True)
    print(f"jobs seed {options.seed}: {queues} queues, {steps} steps, {wrong} wrong " + " ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return wrong > 0


sys.exit(main())
