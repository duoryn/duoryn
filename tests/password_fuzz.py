#!/usr/bin/env python3
"""Compare Argon2id with the reference implementation or OpenSSL 3.2 and BLAKE2b with the one of Python, with random sizes.

    python3 -B tests/password_fuzz.py --seconds 45 --seed 1
"""
import argparse, base64, concurrent.futures, hashlib, json, os, random, subprocess, tempfile, time
from pathlib import Path

DUO = Path(__file__).resolve().parents[1] / "duoryn"
PROGRAM = """use crypto
record Job { kind: Text password: Text salt: Text memory: Int rounds: Int lanes: Int size: Int }
fn main() uses input, console {
    while true {
        match readLine()? {
            Some(line) {
                let job = fromJson<Job>(line)?
                let password = fromBase64(job.password)?
                let salt = fromBase64(job.salt)?
                if job.kind == "blake" { print(hexText(blake2b(password, job.size))) }
                if job.kind == "argon" { print(hexText(argon2id(password, salt, job.memory, job.rounds, job.lanes, job.size))) }
                if job.kind == "match" { print(passwordMatches(password.asText(), salt.asText())) }
            }
            None { return }
        }
    }
}
"""


def argon(password, salt, memory, rounds, lanes, size):
    try: from argon2.low_level import hash_secret_raw, Type
    except ImportError: return openssl(password, salt, memory, rounds, lanes, size)
    return hash_secret_raw(password, salt, rounds, memory, lanes, size, Type.ID)


def openssl(password, salt, memory, rounds, lanes, size):
    done = subprocess.run(["openssl", "kdf", "-keylen", str(size), "-kdfopt", "hexpass:" + password.hex(), "-kdfopt", "hexsalt:" + salt.hex(), "-kdfopt", f"memcost:{memory}",
                           "-kdfopt", f"iter:{rounds}", "-kdfopt", f"lanes:{lanes}", "ARGON2ID"], capture_output=True, text=True)
    if done.returncode: raise SystemExit(done.stderr)
    return bytes.fromhex(done.stdout.strip().replace(":", ""))


def jobs(r):
    coded = lambda b: base64.b64encode(b).decode()
    job = lambda kind, a, b, memory=0, rounds=0, lanes=0, size=0: json.dumps(dict(kind=kind, password=coded(a), salt=coded(b), memory=memory, rounds=rounds, lanes=lanes, size=size))
    for _ in range(40):
        data, size = r.randbytes(r.choice([0, 1, 63, 127, 128, 129, 255, 256, 257, r.randrange(3000)])), r.randint(1, 64)
        yield job("blake", data, b"", size=size), hashlib.blake2b(data, digest_size=size).hexdigest()
    for i in range(12):
        lanes = r.choice([1, 1, 1, 2, 3, 4, 7])
        memory, rounds = r.choice([8 * lanes, 8 * lanes + r.randrange(9 * lanes), r.randint(8 * lanes, 3000), r.randint(8 * lanes, 9000)]), r.choice([1, 1, 2, 3, 5])
        password, salt, size = r.randbytes(r.choice([1, 8, 64, 200])), r.randbytes(r.choice([8, 16, 33])), r.choice([4, 16, 32, 63, 64, 65, 96, 97, 200])
        yield job("argon", password, salt, memory, rounds, lanes, size), argon(password, salt, memory, rounds, lanes, size).hex()
        if i % 3: continue
        # A text as other programs store it, right and with one changed letter.
        password, size = "".join(r.choice("aä€z7 ") for _ in range(r.randint(1, 20))), r.choice([16, 32, 64])
        bare = lambda b: coded(b).rstrip("=")
        text = f"$argon2id$v=19$m={memory},t={rounds},p={lanes}${bare(salt)}${bare(argon(password.encode(), salt, memory, rounds, lanes, size))}"
        yield job("match", password.encode(), text.encode()), "true"
        yield job("match", (password + "x").encode(), text.encode()), "false"
        at = r.randrange(len(text))
        other = text[:at] + r.choice([c for c in "$=,A1" if c != text[at]]) + text[at + 1:]
        # The last letter of a base64 text may carry bits that nobody reads, and those are refused.
        yield job("match", password.encode(), other.encode()), "false"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=45)
    parser.add_argument("--seed", type=int, default=random.randrange(10**6))
    args = parser.parse_args()
    end, count, wrong = time.monotonic() + args.seconds, 0, 0
    with tempfile.TemporaryDirectory() as tmp:
        source, program = Path(tmp) / "app.duo", Path(tmp) / "app"
        source.write_text(PROGRAM)
        subprocess.run([DUO, "build", source, "-o", program], check=True, stdout=subprocess.DEVNULL)

        def round_of(seed):
            questions = list(jobs(random.Random(seed)))
            done = subprocess.run([program], input="\n".join(q for q, _ in questions) + "\n", capture_output=True, text=True, timeout=300)
            answers = done.stdout.split("\n")[:-1]
            if done.returncode or len(answers) != len(questions): return len(questions), [(questions[len(answers)][0] if len(answers) < len(questions) else "", done.stderr)]
            return len(questions), [(q, f"expected {want}, found {got}") for (q, want), got in zip(questions, answers) if want != got]
        seed = args.seed * 1000
        with concurrent.futures.ThreadPoolExecutor(max(1, len(os.sched_getaffinity(0)) // 2)) as pool:
            while time.monotonic() < end:
                for n, bad in pool.map(round_of, range(seed, seed + 8)):
                    count, wrong = count + n, wrong + len(bad)
                    for question, problem in bad[:3]: print(question[:400], problem[:400], flush=True)
                seed += 8
                if wrong: break
    print(f"password seed {args.seed}: {count} results, {wrong} wrong")
    return wrong > 0


if __name__ == "__main__": raise SystemExit(main())
