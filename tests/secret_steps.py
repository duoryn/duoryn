#!/usr/bin/env python3
"""Check that work with secrets takes the same steps whatever the secret is.

Each operation runs twice with other secrets, one machine instruction at a
time. Both runs must execute the same instructions in the same order and use
the same addresses, and no instruction may divide different numbers. So a
branch or a look-up in a table that depends on a secret shows, also one that the
compiler has made. The secrets include those that a comparison would tell apart
late, such as numbers just below the order of a curve. Of the many calls of a
function in OFTEN, only the first, second, fourth, eighth and so on are followed.
The handshake of a server gets its random numbers from here, so both runs answer the
same greeting with other secrets. Needs the openssl command for its certificate.
Run: python3 tests/secret_steps.py --jobs 4
"""
import argparse, array, base64, bisect, ctypes, hashlib, hmac, json, os, random, re, signal, struct, subprocess, sys, tempfile, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import mlkem

SOURCE = '''use crypto
use https
use quantum

record Question { op: Text, a: Text, b: Text = "", c: Text = "" }

fn raw(text: Text) -> Bytes { return fromBase64(text).getOr(bytes(0)) }

fn told(r: Result<Bytes>) -> Text {
    match r {
        Ok(data) { return "ok " + hexText(sha256(data)) }
        Err(reason) { return reason }
    }
}

fn answer(q: Question) -> Text uses files, clock, random, net {
    let a = raw(q.a)
    let b = raw(q.b)
    if q.op == "p256-key" { return told(p256Key(a)) }
    if q.op == "p256-sign" { return told(p256Sign(a, b)) }
    if q.op == "p256-shared" { return told(curveShared(256, a, b)) }
    if q.op == "ed25519-sign" { return told(ed25519Sign(a, b)) }
    if q.op == "x25519" { return told(sharedSecret(a, b)) }
    if q.op == "rsa-sign" { return told(rsaSecretPower(b, a, raw(q.c))) }
    if q.op == "mlkem-open" { return told(mlkemOpen(b, a)) }
    if q.op == "mlkem-wrap" {
        match mlkemWrap(b, a) {
            Ok(both) { return told(Ok(both.shared)) }
            Err(reason) { return reason }
        }
    }
    if q.op == "mldsa-sign" { return told(mldsaSign(a, b)) }
    if q.op == "mlkem1024-open" { return told(mlkem1024Open(b, a)) }
    if q.op == "mlkem1024-wrap" {
        match mlkem1024Wrap(b, a) {
            Ok(both) { return told(Ok(both.shared)) }
            Err(reason) { return reason }
        }
    }
    if q.op == "mldsa87-sign" { return told(mldsa87Sign(a, b)) }
    if q.op == "compare" { return toJson(sameSecret(a, b)) }
    if q.op == "login-code" { return toJson(loginCodeStep(a, "none", 1000000, 0)) }
    if q.op == "greeting" {
        match useCertificate(q.c + ".pem", q.c + ".key") {
            Ok(_done) { return hexText(sha256(httpsAnswer([a, b])[1])) }
            Err(reason) { return reason }
        }
    }
    if q.op == "hkdf" { return told(hkdfSha256(a, b, "purpose", 64)) }
    if q.op == "hmac" { return told(Ok(hmacSha512(a, b))) }
    return "unknown " + q.op
}

fn main() uses console, input, files, clock, random, net {
    let line = readLine().getOr(None).getOr("")
    match fromJson<Question>(line) {
        Ok(q) { print(answer(q)) }
        Err(reason) { print(reason) }
    }
}
'''
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
NAMES = ("rax", 80), ("rcx", 88), ("rdx", 96), ("rbx", 40), ("rsp", 152), ("rbp", 32), ("rsi", 104), ("rdi", 112), ("r8", 72), ("r9", 64), ("r10", 56), ("r11", 48), ("r12", 24), ("r13", 16), ("r14", 8), ("r15", 0)
PLACES = {name: at // 8 for name, at in NAMES}
PLACES |= {name.replace("r", "e", 1) if name[1].isalpha() else name + "d": at // 8 for name, at in NAMES}
OFTEN = ["__run", "__sponge"] + ["quantum." + name for name in ("kemSpread", "kemForward", "kemInverse", "kemAddProduct", "kemNoise", "kemAdd", "latticePack", "latticeUnpack")]
b64 = lambda data: base64.b64encode(data).decode()
whole = lambda number: number.to_bytes(32, "big")


def read(program):
    """The functions of a program, and for its instructions the registers that make up an address or a division."""
    text = subprocess.run(["objdump", "-d", "-M", "intel", "--no-show-raw-insn", program], capture_output=True, text=True, check=True).stdout
    functions, uses, code = [], {}, {}
    for line in text.split("\n"):
        if m := re.match(r"([0-9a-f]+) <(.*)>:$", line): functions.append((int(m[1], 16), m[2])); continue
        if not (m := re.match(r"\s+([0-9a-f]+):\s+(\S.*)$", line)): continue
        at, words = int(m[1], 16), m[2]
        code[at], op = words, words.split()[0]
        if op.startswith("rep"): uses[at] = [(PLACES[r], n) for r, n in (("rdi", 1), ("rsi", 3), ("rcx", 5))]
        elif op in ("div", "idiv"): uses[at] = [(PLACES[r], n) for r, n in (("rax", 1), ("rdx", 3))] + [(PLACES[r], 5) for r in words.split()[1:] if r in PLACES]
        elif op not in ("lea", "nop") and (m := re.search(r"\[([^\]]+)\]", words)):
            parts = [p.split("*") for p in re.split(r"[+-]", m[1])]
            uses[at] = [(PLACES[p[0]], int(p[1]) if len(p) > 1 else 1) for p in parts if p[0] in PLACES]
    return functions, uses, code


def trace(program, question, start, uses, often, asks):
    """The instructions from the first call of a function to its return, with what their addresses come from.
    `often` has the places of the functions that are called often, and `asks` those that call the system."""
    random_bytes = random.Random(question[1])
    libc = ctypes.CDLL(None, use_errno=True)
    call = libc.ptrace
    call.argtypes, call.restype = (ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p), ctypes.c_long
    ready, give = os.pipe()
    os.write(give, question[0].encode() + b"\n")
    os.close(give)
    child = os.fork()
    if child == 0:
        libc.personality(0x0040000)  # the same addresses in every run
        os.dup2(ready, 0)
        os.dup2(os.open("/dev/null", os.O_WRONLY), 1)
        call(0, 0, None, None)
        os.execve(program, [str(program)], {})
    os.close(ready)
    os.waitpid(child, 0)
    call(0x4200, child, None, 0x100000)  # it ends together with this process
    registers = (ctypes.c_uint64 * 27)()
    here = ctypes.addressof(registers)
    # The program can stand at any place. Its first instruction tells how far that is from the one in the file.
    call(12, child, None, here)
    moved = registers[16] - struct.unpack("<Q", Path(program).read_bytes()[24:32])[0]

    def run_to(at, above=0):
        """Go on until the program comes to this place with fewer bytes on the stack than before."""
        old = call(1, child, at, None)
        while True:
            call(4, child, at, old & ~255 | 0xCC)
            call(7, child, None, None)
            if not os.WIFSTOPPED(os.waitpid(child, 0)[1]): raise RuntimeError("the program never came to the function")
            call(12, child, None, here)
            registers[16] = at
            call(13, child, None, here)
            call(4, child, at, old)
            if registers[19] > above: return
            call(9, child, None, None)
            os.waitpid(child, 0)

    run_to(start + moved)
    first, back = registers[19], call(2, child, registers[19], None) % 2**64
    steps, places, calls = array.array("Q"), array.array("Q"), dict.fromkeys(often, 0)
    while True:
        call(12, child, None, here)
        if registers[16] == back and registers[19] > first: break
        at = registers[16] - moved
        steps.append(at)
        places.append(sum(registers[r] * n for r, n in uses[at]) % 2**64 if at in uses else 0)
        if at in calls:
            calls[at] += 1
            if calls[at] & calls[at] - 1:
                run_to(call(2, child, registers[19], None) % 2**64, registers[19])
                continue
        call(9, child, None, None)
        if not os.WIFSTOPPED(os.waitpid(child, 0)[1]): break
        if at in asks and registers[10] == 318:
            # Random numbers of the system: put others in their place.
            with open(f"/proc/{child}/mem", "r+b", 0) as memory:
                memory.seek(registers[14])
                memory.write(random_bytes.randbytes(registers[13]))
    os.kill(child, signal.SIGKILL)
    os.waitpid(child, 0)
    return steps, places


def compared(program, name, function, one, two):
    functions, uses, code = read(program)
    start = next((at for at, known in functions if known == function), None)
    if start is None: return name, 0, f"there is no function {function}"
    often = [at for at, known in functions if known in OFTEN]
    asks = {at for at, words in code.items() if words.startswith("syscall")}
    (a, pa), (b, pb) = (trace(program, question, start, uses, often, asks) for question in ((one, 1), (two, 2)))
    if a == b and pa == pb: return name, len(a), ""
    i = next((i for i in range(min(len(a), len(b))) if a[i] != b[i] or pa[i] != pb[i]), min(len(a), len(b)) - 1)
    # Another way begins at the instruction before.
    if a[i] != b[i]: i -= 1
    at = functions[bisect.bisect([x for x, _ in functions], a[i]) - 1]
    return name, len(a), f"differs after {i} steps in {at[1]} at +{a[i] - at[0]:#x}: {code.get(a[i])}"


def second_number(secret, text):
    """The first candidate of RFC 6979 for the second secret number of a signature."""
    digest = hashlib.sha256(text).digest()
    known = secret + whole(int.from_bytes(digest, "big") % ORDER)
    mac = lambda key, data: hmac.digest(key, data, "sha256")
    key = mac(bytes(32), b"\1" * 32 + b"\0" + known)
    value = mac(key, b"\1" * 32)
    key = mac(key, value + b"\1" + known)
    return mac(key, mac(key, value))


def greeting(group, suite, share):
    """What a client of TLS 1.3 sends first."""
    sized = lambda size, data: len(data).to_bytes(size, "big") + data
    more = lambda kind, data: struct.pack(">H", kind) + sized(2, data)
    parts = more(43, b"\2\3\4") + more(10, sized(2, struct.pack(">H", group))) + more(13, sized(2, b"\x08\x07"))
    parts += more(51, sized(2, struct.pack(">H", group) + sized(2, share)))
    return b"\1" + sized(3, b"\3\3" + bytes(32) + b"\0" + sized(2, struct.pack(">H", suite)) + b"\1\0" + sized(2, parts))


def questions(r, ask, files):
    """A name, the function to follow and both questions."""
    q = lambda op, a, b=b"", c=b"": json.dumps({"op": op, "a": b64(a), "b": b64(b), "c": b64(c)})
    text, few, many = r.randbytes(40), whole(5), whole(ORDER - 5)
    # The second number of this signature starts like the order of the curve.
    close = next(s for s in iter(lambda: whole(r.randrange(1, ORDER)), None) if second_number(s, text)[0] == 255)
    far = next(s for s in iter(lambda: whole(r.randrange(1, ORDER)), None) if second_number(s, text)[0] < 200)
    point = bytes.fromhex("046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5")
    yield "P-256 key", "__curveSecret", q("p256-key", few), q("p256-key", many)
    yield "P-256 multiple of the base", "__curveBaseTimes", q("p256-key", few), q("p256-key", whole(r.randrange(1, ORDER)))
    yield "P-256 shared secret", "__curveSecret", q("p256-shared", few, point), q("p256-shared", many, point)
    yield "P-256 signature", "__curveSign", q("p256-sign", close, text), q("p256-sign", far, text)
    yield "Ed25519 multiple", "__edwardsKey", q("ed25519-sign", bytes(32), text), q("ed25519-sign", r.randbytes(32), text)
    yield "Ed25519 sum", "__edwardsSum", q("ed25519-sign", bytes(32), text), q("ed25519-sign", r.randbytes(32), text)
    yield "X25519", "__ladder", q("x25519", bytes(32), b"\t" + bytes(31)), q("x25519", b"\xff" * 32, b"\t" + bytes(31))
    modulus = b"\xc5" + r.randbytes(254) + b"\1"
    yield "RSA with 2048 bits", "__rsaSecretPower", q("rsa-sign", bytes(255) + b"\3", modulus, b"\1" * 256), q("rsa-sign", b"\xc4" + r.randbytes(255), modulus, b"\1" * 256)
    seed = r.randbytes(64)
    # The public part of the key comes out of the same program.
    key, sent = ask("key", seed), ask("sent", seed)
    yield "ML-KEM-768 wrap", "quantum.kemWrap", q("mlkem-wrap", bytes(32), key), q("mlkem-wrap", r.randbytes(32), key)
    yield "ML-KEM-768 open", "quantum.kemOpen", q("mlkem-open", sent, seed), q("mlkem-open", r.randbytes(1088), seed)
    for name, group, suite, share in (("X25519", 29, 0x1301, b"\t" + bytes(31)), ("P-256", 23, 0x1302, point), ("ML-KEM-768 and X25519", 4588, 0x1303, key + b"\t" + bytes(31))):
        same = json.dumps({"op": "greeting", "a": b64(greeting(group, suite, share)), "b": "", "c": str(files / "server")})
        yield f"handshake of a server with {name}", "https.httpsTry", same, same
    for function in ("dsaMask", "dsaLargest", "dsaInverse", "dsaProduct"): yield f"ML-DSA-65 {function}", f"quantum.{function}", q("mldsa-sign", bytes(32), text), q("mldsa-sign", seed[:32], text)
    strong_key = mlkem.pair(seed, 4)[0]
    strong_sent = mlkem.wrap(strong_key, r.randbytes(32))[0]
    yield "ML-KEM-1024 wrap", "quantum.kemWrap", q("mlkem1024-wrap", bytes(32), strong_key), q("mlkem1024-wrap", r.randbytes(32), strong_key)
    yield "ML-KEM-1024 open", "quantum.kemOpen", q("mlkem1024-open", strong_sent, seed), q("mlkem1024-open", r.randbytes(1568), seed)
    for function in ("dsaMask", "dsaLargest", "dsaInverse", "dsaProduct"): yield f"ML-DSA-87 {function}", f"quantum.{function}", q("mldsa87-sign", bytes(32), text), q("mldsa87-sign", seed[:32], text)
    yield "sameSecret", "sameSecret", q("compare", seed, seed), q("compare", seed, bytes(64))
    # The digits of a code come from a place in this digest that the digest names, as the standard wants it.
    yield "HMAC of a login code", "crypto.hmacSha1", q("login-code", seed[:20]), q("login-code", seed[20:40])
    yield "HKDF", "hkdfSha256", q("hkdf", seed[:32], text), q("hkdf", seed[32:], text)
    yield "HMAC", "__keyedDigest", q("hmac", seed[:32], text), q("hmac", seed[32:], text)


HELPER = '''use crypto
use quantum

fn main() uses console, input {
    let parts = readLine().getOr(None).getOr("").split(" ")
    let key = mlkemKey(fromBase64(parts[1]).getOr(bytes(0))).getOr(bytes(0))
    if parts[0] == "key" { print(base64(key)) } else {
        match mlkemWrap(key, bytes(32, 7)) {
            Ok(both) { print(base64(both.sent)) }
            Err(reason) { print(reason) }
        }
    }
}
'''


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--jobs", type=int, default=os.cpu_count())
    options.add_argument("--only", default="", help="names that contain this")
    options = options.parse_args()
    duo = os.environ.get("DUORYN", Path(__file__).resolve().parents[1] / "duoryn")
    r, wrong, begun = random.Random(options.seed), 0, time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        for name, source in (("app", SOURCE), ("helper", HELPER)):
            (folder / f"{name}.duo").write_text(source)
            subprocess.run([duo, "build", folder / f"{name}.duo", "--symbols", "-o", folder / name], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ed25519", "-nodes", "-keyout", folder / "server.key", "-out", folder / "server.pem",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], check=True, stderr=subprocess.DEVNULL)
        # The server does not trust the time of new files, and that would be another way.
        for end in ("key", "pem"): os.utime(folder / f"server.{end}", (1000000000, 1000000000))
        ask = lambda what, seed: base64.b64decode(subprocess.run([folder / "helper"], input=f"{what} {b64(seed)}\n", capture_output=True, text=True, check=True).stdout)
        with ProcessPoolExecutor(options.jobs) as pool:
            work = [pool.submit(compared, folder / "app", *one) for one in questions(r, ask, folder) if options.only in one[0]]
            for job in work:
                name, steps, problem = job.result()
                wrong += problem != ""
                print(f"{'WRONG ' if problem else ''}{name}: {problem or f'the same {steps} steps'}", flush=True)
    print(f"secrets seed {options.seed}: {len(work)} operations compared, {wrong} wrong, {time.monotonic() - begun:.0f} s")
    return wrong > 0


if __name__ == "__main__": sys.exit(main())
