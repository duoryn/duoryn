#!/usr/bin/env python3
"""Kill the processes of a server with background jobs, again and again.

Handlers add jobs while several processes of runEvery work on them. Single
processes get SIGKILL, and the whole server is stopped or killed and started
again. Some jobs fail and some hang. In the end every job that a client got an
id for must have come to its end, none may have started again after it was
reported done, no two attempts and no two jobs with the same key may overlap.
Handlers also set back the last time of a schedule, and each time exactly one
job has to come of it.
The jobs lie in a store file, or in a table of a PostgreSQL server: the one at
a URL, or "own" for a new one, which then crashes now and then as well.
Run: python3 tests/jobs_kill.py --seed 1 --seconds 30 [--postgres own]
"""
import argparse, collections, datetime, http.client, itertools, json, os, random, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
import postgres_server

options = argparse.ArgumentParser(description=__doc__)
options.add_argument("--seed", type=int, default=1)
options.add_argument("--seconds", type=float, default=20)
options.add_argument("--folder", help="where the store lies, for a certain disk")
options.add_argument("--postgres", help="such as postgres://user:password@host/database, for std/pgjobs.duo")
options = options.parse_args()
DUO = Path(__file__).resolve().parents[1] / "duoryn"

STORE = '''use jobs

const QUEUE: JobQueue uses args = JobQueue { store: arg(0), name: "work", attempts: 200, delay: 30, maxDelay: 200, timeout: 250 }
fn clear() {}
fn place(n: Int) -> Text { return "jobs/slot/\\"work\\"/" + toJson([PLAN, "UTC", "s" + intText(n)]) }

// Set back the last time of a schedule, unless it still is.
fn back(n: Int, to: Int) -> Result<Bool> uses args, database {
    let text = dbGet(arg(0), place(n))?.getOr("")
    if parseInt(text).getOr(0) < SLOT { return Ok(false) }
    return dbChange(arg(0), place(n), Some(text), [place(n)], [Some(intText(to))])
}

fn behind() -> Result<Int> uses args, database {
    var n = 0
    for i in 0..PLANS {
        let text = dbGet(arg(0), place(i))?.getOr("")
        if parseInt(text).getOr(0) < SLOT { n += 1 }
    }
    return Ok(n)
}
'''
TABLE = '''use pgjobs
use postgres

const DB: Postgres uses args = postgresAt(arg(0)).getOr(Postgres { host: "", user: "", database: "" })
const QUEUE: JobQueue uses args = JobQueue { db: DB, table: arg(2), name: "work", attempts: 200, delay: 30, maxDelay: 200, timeout: 250 }
fn clear() uses args, files, connect, clock, random { let _gone = pgQuery(DB, "drop table " + arg(2), []) }

// Set back the last time of a schedule, unless it still is.
fn back(n: Int, to: Int) -> Result<Bool> uses args, files, connect, clock, random {
    let id = "slot " + toJson(["work", PLAN, "UTC", "s" + intText(n)])
    let rows = pgQuery(DB, "update " + arg(2) + " set run_at = $2::int8 where id = $1 and run_at >= $3::int8", [Some(id), Some(intText(to)), Some(intText(SLOT))])?
    return Ok(rows.affected == 1)
}

fn behind() -> Result<Int> uses args, files, connect, clock, random {
    let rows = pgSelect<Count>(DB, "select count(*) as n from " + arg(2) + " where state = 'slot' and run_at < $1::int8", [Some(intText(SLOT))])?
    return Ok(rows[0].n)
}
record Count { n: Int }
'''
SOURCE = '''use http

const PLAN = "0 0 1 MONTH *"
const PLANS = 10
const SLOT = LAST

record Work { kind: Text, millis: Int }
record Back { n: Int, to: Int }

fn note(line: Text) uses args, files, clock { let _done = appendFile(arg(1), (line + " " + intText(monotonicNanos()) + "\\n").asBytes()) }

fn run(job: Job) -> Result<Bool> uses clock, args, EFFECTS, random {
    let work = fromJson<Work>(job.payload)?
    if job.key.startsWith("s") && job.createdAt != SLOT { note("time " + job.id + " 1 " + job.key) }
    if work.kind == "hang" && job.attempt == 1 { while true { } }
    if work.kind == "slow" && job.attempt == 1 {
        sleepMillis(400)
        // A server that is asked to stop ends the pause, so this may be before the limit.
        note(if stopping() { "early " } else { "over " } + job.id + " 1 ")
    }
    if work.kind == "long" {
        for _part in 0..3 {
            sleepMillis(150)
            let kept = keepJob(QUEUE, job)?
            if !kept { return Err("lost") }
        }
    }
    sleepMillis(work.millis)
    if work.kind == "fail" && job.attempt < 3 { return Err("no luck") }
    return Ok(true)
}

fn next() -> Result<Bool> uses clock, args, EFFECTS, random {
    for i in 0..PLANS {
        let kind = if i == 0 { "fail" } else if i == 1 { "hang" } else if i == 2 { "long" } else { "plain" }
        let _added = scheduleJob(QUEUE, PLAN, "UTC", Job { payload: toJson(Work { kind: kind, millis: i % 3 }), key: "s" + intText(i) })?
    }
    let found = takeJob(QUEUE)?
    match found {
        Some(job) {
            let who = job.id + " " + intText(job.attempt)
            note("start " + who + " " + job.key)
            let outcome = run(job)
            note((if outcome.getOr(false) { "ran " } else { "failed " }) + who + " " + job.key)
            let settled = finishJob(QUEUE, job, outcome)?
            if settled && outcome.getOr(false) { note("done " + who + " " + job.key) }
            return Ok(true)
        }
        None { return Ok(false) }
    }
}

fn work() uses clock, args, EFFECTS, random, console {
    while true {
        match next() {
            Ok(more) { if !more { return } }
            Err(reason) { eprint(reason) return }
        }
    }
}

fn handle(req: Request) -> Response uses net, clock, args, EFFECTS, random {
    if req.path == "/count" { return jsonResponse(200, toJson(countJobs(QUEUE).getOr(JobCounts { waiting: -1 }))) }
    if req.path == "/clear" { clear() return jsonResponse(200, "true") }
    if req.path == "/behind" { return jsonResponse(200, intText(behind().getOr(-1))) }
    if req.path == "/back" {
        let ask = fromJson<Back>(req.body.asText()).getOr(Back { n: 0, to: 0 })
        // No answer to "try" means that nobody knows.
        let who = " " + intText(monotonicNanos()) + " 1 s" + intText(ask.n)
        note("try" + who)
        match back(ask.n, ask.to) {
            Ok(done) { note((if done { "back" } else { "not" }) + who) return jsonResponse(200, "true") }
            Err(reason) { return jsonResponse(500, toJson(reason)) }
        }
    }
    match fromJson<Job>(req.body.asText()) {
        Ok(job) {
            match addJob(QUEUE, job) {
                Ok(id) { return jsonResponse(202, toJson(id)) }
                Err(reason) { return jsonResponse(500, toJson(reason)) }
            }
        }
        Err(reason) { return jsonResponse(400, toJson(reason)) }
    }
}

fn main() uses net, clock, args, EFFECTS, random, console {
    CREATE    print(listen(0)?)
    for _i in 0..6 { runEvery(1000, work) }
    serveHttp(handle, 4)
}
'''
r = random.Random(options.seed)
# A time half a year ago for the schedules, so that none comes up by itself.
today = datetime.datetime.now(datetime.timezone.utc)
MONTH = (today.month + 5) % 12 + 1
LAST = int(datetime.datetime(today.year - (MONTH > today.month), MONTH, 1, tzinfo=datetime.timezone.utc).timestamp() * 1000)


class Server:
    def __init__(self, command, errors):
        self.command, self.errors = command, errors
        self.start()

    def start(self):
        self.proc = subprocess.Popen(self.command, stdout=subprocess.PIPE, stderr=self.errors, start_new_session=True)
        # A process that has just been killed may still hold the old port.
        self.port = int(self.proc.stdout.readline())

    def children(self):
        try: return [int(p) for p in Path(f"/proc/{self.proc.pid}/task/{self.proc.pid}/children").read_text().split()]
        except OSError: return []

    def ask(self, method, path, body=None):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            client.request(method, path, body)
            answer = client.getresponse()
            return answer.status, json.loads(answer.read())
        finally: client.close()


def main():
    if not options.postgres: return check(None, None)
    with postgres_server.at(options.postgres) as (own, url): return check(own, url)


def check(own, url):
    wrong, given, sent, stop = [], {}, [0], threading.Event()
    with tempfile.TemporaryDirectory(dir=options.folder) as folder, tempfile.TemporaryFile() as errors:
        folder = Path(folder)
        if options.postgres: source = TABLE + SOURCE.replace("EFFECTS", "files, connect").replace("CREATE", "assert(isOk(createJobs(QUEUE)))\n    ")
        else: source = STORE + SOURCE.replace("EFFECTS", "files, database").replace("CREATE", "")
        (folder / "app.duo").write_text(source.replace("1 MONTH *", f"1 {MONTH} *").replace("LAST", str(LAST)))
        subprocess.run([DUO, "build", folder / "app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL)
        log, store = folder / "log", folder / "jobs.db"
        log.touch()
        server = Server([folder / "app", url or store, log, f"jobs_kill_{os.getpid()}"], errors)

        # No time comes twice, so that a process can tell the one that it has read from a later one.
        earlier = (1 + n * 1000003 % 10 ** 11 for n in itertools.count())

        def client(seed):
            own = random.Random(seed)
            while not stop.is_set():
                if own.random() < .15:
                    try: server.ask("POST", "/back", json.dumps({"n": own.randrange(10), "to": LAST - next(earlier)}))
                    except (OSError, http.client.HTTPException, ValueError): time.sleep(.005)
                    continue
                kind = own.choices(["plain", "fail", "hang", "slow", "long"], [90, 8, 1, 1, 2])[0]
                job = {"payload": json.dumps({"kind": kind, "millis": own.choice([0, 0, 1, 3])}), "key": own.choice(["", "", "", "a", "b"])}
                if own.random() < .1: job["runAt"] = int(time.time() * 1000) + own.randrange(500)
                sent[0] += 1
                try:
                    if sent[0] % 50 == 0:
                        while server.ask("GET", "/count")[1]["waiting"] > 200 and not stop.is_set(): time.sleep(.05)
                    status, id = server.ask("POST", "/jobs", json.dumps(job))
                    if status == 202: given[id] = job["key"]
                    elif status != 502 and not own: wrong.append(f"status {status} {id}")
                except (OSError, http.client.HTTPException, ValueError): time.sleep(.005)
                time.sleep(own.random() * .01)

        threads = [threading.Thread(target=client, args=(options.seed * 100 + i,)) for i in range(4)]
        for thread in threads: thread.start()
        end, kills, restarts, crashes, stops = time.monotonic() + options.seconds, 0, 0, 0, []
        while time.monotonic() < end:
            time.sleep(r.random() * .1)
            if own and r.random() < .02: own.crash(); crashes += 1
            if r.random() < .01:
                restarts += 1
                if r.random() < .5:
                    started = time.monotonic()
                    server.proc.terminate()
                    server.proc.wait()
                    stops.append(time.monotonic() - started)
                else: os.killpg(server.proc.pid, signal.SIGKILL); server.proc.wait()
                server.start()
            else:
                for pid in r.sample(server.children(), k=min(1, len(server.children()))):
                    try: os.kill(pid, signal.SIGKILL); kills += 1
                    except OSError: pass
        stop.set()
        for thread in threads: thread.join()
        # Leases of dead processes run out, then the queue must become empty.
        left, limit = {"waiting": 1}, time.monotonic() + 40
        while time.monotonic() < limit:
            try: left = {"schedules": server.ask("GET", "/behind")[1], **server.ask("GET", "/count")[1]}
            except (OSError, http.client.HTTPException, ValueError): left = {"waiting": 1}
            if not left["waiting"] and not left["running"] and not left["schedules"]: break
            time.sleep(.1)
        server.ask("GET", "/clear")
        server.proc.terminate()
        code = server.proc.wait(timeout=15)
        if not options.postgres: subprocess.run([DUO, "db", "verify", store], check=True, stdout=subprocess.DEVNULL)
        if code: wrong.append(f"the server ended with {code}")
        if any(left.get(kind, 1) for kind in ("waiting", "running", "failed", "schedules")): wrong.append(f"left over {left}")
        if stops and max(stops) > 11: wrong.append(f"stopping took {max(stops):.1f} s")
        errors.seek(0)
        said = errors.read().decode()
        # A process that is killed while it writes can leave a part of its line in front of the next one.
        words = re.compile("(try|back|not|time|over|early|start|ran|failed|done) ([^ ]+) ([0-9]+) ([^ ]*) [0-9]+$")
        with log.open() as file: events = [found.groups() for found in map(words.search, file) if found]
    done, running, keys, last, attempts, early = {}, {}, {}, {}, collections.Counter(), 0
    backs, planned = collections.Counter(), collections.defaultdict(set)
    for event, id, attempt, key in events:
        attempt = int(attempt)
        if event in ("try", "back", "not"):
            backs[event, key] += 1
            continue
        if key.startswith("s"): planned[key].add(id)
        if event == "early":
            early += 1
            continue
        if event == "time": wrong.append(f"{id} has another time than its schedule")
        elif event == "over": wrong.append(f"{id} went on after its time limit")
        elif event == "start":
            attempts[id] += 1
            if id in done: wrong.append(f"{id} started again after it was done")
            running[id] = attempt
            if key and keys.get(key, id) != id: wrong.append(f"{id} started while {keys[key]} holds the key {key}")
            if key: keys[key] = id
        elif event in ("ran", "failed"):
            last[id] = event
            if running.get(id) != attempt: wrong.append(f"attempt {attempt} of {id} ran beside attempt {running.get(id)}")
        else:
            if id in done: wrong.append(f"{id} was done twice")
            done[id] = attempt
            if key: keys.pop(key, None)
        # A process that died between its commit and this log leaves the key.
        if event == "ran" and key and id not in done: keys.pop(key, None)
    # The store is empty now. Whoever left it without a word must have come to
    # its end, and only the line after the commit is missing.
    lost = [id for id in {**given, **attempts} if id not in done and last.get(id) != "ran"]
    if lost: wrong.append(f"{len(lost)} jobs were lost, such as {lost[0]}")
    for key in sorted({key for _, key in backs}):
        sure, unknown, jobs = backs["back", key], backs["try", key] - backs["back", key] - backs["not", key], len(planned[key])
        if not sure <= jobs <= sure + unknown: wrong.append(f"{jobs} jobs of the schedule {key} for {sure} to {sure + unknown} times")
    late = said.count("time limit over while running work")
    print(f"jobs kill seed {options.seed}: {sent[0]} sent, {len(given)} ids, {len(done)} reported done and {sum(id not in done for id in attempts)} killed after it, {sum(attempts.values())} attempts, {kills} kills, {late} by the time limit, {restarts} restarts, {early} pauses ended by them, {sum(map(len, planned.values()))} jobs of schedules for {sum(n for (event, _), n in backs.items() if event == 'back')} times, {crashes} crashes of the database, {len(wrong)} wrong")
    for one in wrong[:5]: print("  " + one)
    if wrong: print(said[:1000])
    return len(wrong) > 0


sys.exit(main())
