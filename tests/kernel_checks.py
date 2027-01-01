"""Programs that have the machine for themselves (build --target kernel), started in an emulator.

Needs qemu-system-x86_64. With --kvm the processor of this machine does the work, else the emulator does.
"""
import argparse
import atexit
import io
import json
from pathlib import Path
import socket
import struct
import subprocess
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
options = argparse.ArgumentParser()
options.add_argument("--duoryn", default=str(ROOT / "duoryn"))
options.add_argument("--kvm", action="store_true")
options.add_argument("--pictures", help="a folder for pictures of the screen")
options = options.parse_args()
PROCESSOR = ["-enable-kvm", "-cpu", "host"] if options.kvm else ["-cpu", "max"]
checks = 0


def check(what, name, seen=""):
    global checks
    if not what:
        raise SystemExit(f"FAIL {name}\n{seen}")
    checks += 1


class Machine:
    def __init__(self, folder, image, *more, memory="256", processor=PROCESSOR):
        self.folder, self.out = Path(folder), b""
        for name in "serial", "control":
            (self.folder / name).unlink(missing_ok=True)
        self.process = subprocess.Popen([
            "qemu-system-x86_64", "-kernel", str(image), "-m", memory, "-display", "none", "-no-reboot", *processor,
            "-serial", f"unix:{folder}/serial,server=on,wait=off", "-S", "-qmp", f"unix:{folder}/control,server=on,wait=off", *more])
        atexit.register(self.process.kill)
        self.serial, self.control = self.connect("serial"), self.connect("control").makefile("rw")
        self.serial.settimeout(0.05)
        self.control.readline()
        self.ask("qmp_capabilities")
        self.ask("cont")

    def connect(self, name):
        for _ in range(200):
            try:
                one = socket.socket(socket.AF_UNIX)
                one.connect(str(self.folder / name))
                return one
            except OSError:
                one.close()
                time.sleep(0.05)
        raise SystemExit("FAIL the emulator does not start")

    def ask(self, what, **values):
        self.control.write(json.dumps({"execute": what, "arguments": values}) + "\n")
        self.control.flush()
        while True:
            answer = json.loads(self.control.readline())
            if "return" in answer or "error" in answer:
                return answer

    def until(self, text, seconds=40):
        """What came over the serial port up to this text, which is then forgotten"""
        end = time.monotonic() + seconds
        while text.encode() not in self.out:
            if time.monotonic() > end:
                raise SystemExit(f"FAIL no {text!r} after {seconds} s\n{self.out.decode('latin1')}")
            try:
                self.out += self.serial.recv(65536)
            except TimeoutError:
                pass
        before, _, self.out = self.out.partition(text.encode())
        return before.decode("latin1").replace("\r\n", "\n")

    def say(self, line):
        self.serial.sendall(line.encode() + b"\r")

    def press(self, text):
        for letter in text:
            keys = ["shift", letter.lower()] if letter.isupper() else [{" ": "spc", "\n": "ret"}.get(letter, letter)]
            self.ask("send-key", keys=[{"type": "qcode", "data": key} for key in keys], **{"hold-time": 20})
            time.sleep(0.06)

    def picture(self, name):
        if options.pictures:
            self.ask("screendump", filename=str(Path(options.pictures).resolve() / name))

    def end(self):
        self.process.kill()
        self.process.wait()


def compiler(*arguments):
    return subprocess.run([options.duoryn, *map(str, arguments)], capture_output=True, text=True)


def built(folder, source, *more):
    (folder / "one.duo").write_text(source)
    done = compiler("build", folder / "one.duo", "-o", folder / "image", *more)
    check(done.returncode == 0, "build", done.stdout + done.stderr)
    return folder / "image"


def refused(folder, source, words, *more):
    (folder / "one.duo").write_text(source)
    done = compiler("build", folder / "one.duo", "-o", folder / "refused", *more)
    check(done.returncode != 0 and words in done.stdout + done.stderr, words, done.stdout + done.stderr)


KERNEL = "--target", "kernel"

# The runtime without a system: memory, text, clock, tasks, and a failure with its message
RUNTIME = """use crypto
fn work(n: Int) -> Int uses clock {
    for i in 0..3 { sleepMillis(5 * n) }
    return n * 10
}
fn deep(n: Int) -> Int { return if n == 0 { 0 } else { 1 + deep(n - 1) } }
fn main() uses console, clock, machine, workspace, random {
    let begin = monotonicNanos()
    sleepMillis(300)
    let slept = (monotonicNanos() - begin) / 1000000
    print("slept", slept >= 300 && slept < 600)
    print("date", unixMillis() / 1000)
    var names: Map<Text, Int> = emptyMap()
    for i in 0..20000 { names["k" + intText(i)] = i }
    print("map", names.len, names["k777"])
    let before = machineMemory()[1]
    for round in 0..200 {
        var all = emptyList<Int>()
        for i in 0..20000 + 1000 * round { all.push(i) }
        let data = bytes(2000000 + 4096 * round, 7)
        if all[round] + data[round] != round + 7 { print("wrong") }
    }
    print("memory", machineMemory()[1] > before - 20000000)
    print("deep", deep(20000))
    print("tasks", [3, 1, 2].togetherMap(n => work(n), 3).map(n => intText(n)).join(" "))
    print("hash", hexText(sha256("abc".asBytes())))
    print("random", randomBytes(100).getOr(bytes(0)).len)
    workSet(5, 77)
    print("cell", workGet(5))
    print("line", bootLine().getOr("?"), bootFiles(), bootFile(0).asText())
    print("quiet", nextInterrupt(20))
    print(names.keys()[20000])
}
"""

FAILURES = [
    ('let items = [1, 2, 3]\n    print(items[bootFiles() + 7])', "list index 7 outside range"),
    ("deviceWrite(4194304, 8, 0)", "this is no memory of a device"),
    ("deviceWrite(1048576, 8, 0)", "this is no memory of a device"),
    ("deviceWrite(9223372036854775800, 8, 0)", "expected an address below 512 GiB"),
    ("print(deviceRead(-1, 1))", "expected an address below 512 GiB"),
    ("print(portRead(65536, 1))", "expected a port from 0 to 65535"),
    ("portWrite(128, 3, 1)", "a port has 1, 2 or 4 bytes"),
    ("interruptLine(0, true)", "expected an interrupt from 1 to 15 without 2"),
    ("setModelRegister(0xC0000082, 1)", "the program needs this register itself"),
    ("setControlRegister(4, 0x4000000000000000)", "fault 13 of the processor"),
    ("print(userRegister(4096, 0))", "there is no such user"),
    ("print(bootFile(0).len)", "0"),
    ("var all = [bytes(1)]\n    while all.len < 1000 { all.push(bytes(50000000, 1)) }\n    print(all.len)", "memory"),
]

# Programs of a user in machine code, and with what the kernel ends them
HOSTILE = {
    "halt": ("f4", 13),
    "silent": ("fa", 13),
    "port": ("e6 80", 13),
    "control": ("0f 20 d8", 13),
    "model": ("b9 82 00 00 c0 0f 30", 13),
    "zero": ("31 c9 f7 f1", 0),
    "unknown": ("0f 0b", 6),
    "software": ("cd 20", 13),
    "nothing": ("31 c0 48 8b 00", 14),
    "memory": ("48 b8 00 00 00 00 00 40 00 00 48 8b 00", 14),
    "words": ("48 b8 00 10 00 00 80 7f 00 00 48 8b 00", 14),
    "gate": ("48 b8 00 00 00 00 80 7f 00 00 ff e0", 14),
    "image": ("48 8b 04 25 00 00 40 00", 14),
    "code": ("48 8d 05 00 00 00 00 c6 00 01", 14),
    "stack": ("6a 90 ff e4", 14),
    "far": ("48 b8 00 00 00 00 00 00 00 80 48 8b 00", 13),
    "step": ("9c 81 0c 24 00 01 00 00 9d 90", 1),
}


def program(code, address=0x10000000000):
    """A file for Linux with this code"""
    data = bytes.fromhex(code)
    size = 120 + len(data)
    return (b"\x7fELF\x02\x01\x01".ljust(16, b"\0") + struct.pack("<HHIQQQIHHHHHH", 2, 62, 1, address + 120, 64, 0, 0, 64, 56, 1, 0, 0, 0)
            + struct.pack("<IIQQQQQQ", 1, 5, 0, address, address, size, size, 4096) + data)


def call(number, *values):
    """The code for a call of the system with these values"""
    registers = ["48 bf", "48 be", "48 ba", "49 ba"]
    parts = ["48 b8" + struct.pack("<Q", number).hex()]
    parts += [start + struct.pack("<Q", value % 2**64).hex() for start, value in zip(registers, values)]
    return "".join(parts) + "0f 05"


LARGE = 2**63 - 1
# Every call with values that no honest program has, with no stack, then a word and the end
CALLS = "31 e4" + "".join(call(number, *values) for number in (1, 7, 9, 11, 25, 28, 35, 97, 228, 318, 5000, 65537, 65545, 2**63, 2**64 - 1) for values in [
    (1, 0x400000000000, 100, 32), (1, 0x10000000000, LARGE, 34), (1, 0x10000000000, -1, 34), (0, LARGE, 3, 34), (0, -1, 3, 34), (LARGE, 4096, 3, 50),
    (0x7F8000000000, 4096, 3, 50), (0x7F7FFFFFF000, LARGE, 3, 50), (LARGE, LARGE, LARGE, LARGE), (-4096, 8192, 3, 50), (0x10000000000, 8, 8, 0),
    (0x7F8000001000, 0x7F8000001000, 8, 0), (-1, -1, -1, -1), (0, 0, 0, 0)]
    # It may take its own code away, and then it ends
    if (number, values[0]) != (11, 0x10000000000))


def survivor():
    data = CALLS + "48 8d 35 1f 00 00 00 48 c7 c7 01 00 00 00 48 c7 c2 09 00 00 00 48 c7 c0 01 00 00 00 0f 05 48 c7 c0 3c 00 00 00 0f 05"
    # The text stands behind the code: its distance from the end of the first instruction is 32 + 7
    data = data.replace("48 8d 35 1f", "48 8d 35 20")
    return program(data + b"survived\n".hex())


def archive(path, files):
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as out:
        for name, data in files.items():
            one = tarfile.TarInfo(name)
            one.size = len(data)
            out.addfile(one, io.BytesIO(data))


def runtime(folder):
    (folder / "file").write_text("from the loader")
    machine = Machine(folder, built(folder, RUNTIME, *KERNEL), "-initrd", str(folder / "file"), "-append", "one two")
    seen = machine.until("The program has ended with an error.")
    machine.end()
    lines = seen.split("\n")
    for line in ["slept true", "map 20000 777", "memory true", "deep 20000", "tasks 30 10 20", "cell 77", "line one two 1 from the loader", "quiet -1", "random 100",
                 "hash ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"]:
        check(line in lines, line, seen)
    date = next(int(line[5:]) for line in lines if line.startswith("date "))
    check(abs(date - time.time()) < 30, "the time of the board", seen)
    check("list index 20000 outside range" in seen, "a failure with its message", seen)


def failures(folder):
    for code, words in FAILURES:
        if "fault 13" in words and not options.kvm:
            continue  # the emulator has no fault for a register value that no processor takes
        source = "fn main() uses console, machine {\n    " + code + "\n}\n"
        if "bootFile(0)" in code:
            words = "0"
        machine = Machine(folder, built(folder, source, *KERNEL))
        seen = machine.until("The program has ended with an error." if "13 of" not in words and "memory" != words else "\n")
        machine.end()
        check(words in seen, words, seen)


def refusals(folder):
    for uses, code in ("files", 'print(readFile("/x").isOk())'), ("args", "print(argCount())"), ("env", 'print(environment("X").isOk())'), ("net", "print(listen(0).isOk())"), ("process", 'print(replaceProgram(["x"], [""], "").isOk())'):
        refused(folder, f"fn main() uses console, {uses} {{ {code} }}\n", "E416", *KERNEL)
    refused(folder, "fn main() uses console { print([1, 2].parallelMap(n => n * 2, 2).isOk()) }\n", "E416", *KERNEL)
    refused(folder, "fn main() uses machine { portWrite(128, 1, 1) }\n", "E417")
    refused(folder, "fn main() uses console { portWrite(128, 1, 1) }\n", "E303", *KERNEL)


def kernel(folder):
    image = folder / "kernel"
    for source, target, more in ("main", image, KERNEL), ("programs/primes", folder / "primes", ()), ("programs/ticks", folder / "ticks", ()):
        done = compiler("build", ROOT / "examples/kernel" / (source + ".duo"), "-o", target, *more)
        check(done.returncode == 0, source, done.stdout + done.stderr)
    whole = program("f4")
    files = {name: program(code) for name, (code, _) in HOSTILE.items()}
    files |= {"endless": program("eb fe"), "calls": survivor(), "primes": (folder / "primes").read_bytes(), "ticks": (folder / "ticks").read_bytes()}
    files |= {"cut": whole[:90], "parts": whole[:32] + b"\xff" * 7 + b"\x7f" + whole[40:], "size": whole[:96] + b"\xff" * 7 + b"\x7f" + whole[104:],
              "high": whole[:80] + struct.pack("<Q", 0x7F8000000000) + whole[88:], "begin": whole[:24] + b"\xff" * 8 + whole[32:], "text": b"no program"}
    archive(folder / "programs.tar", files)
    machine = Machine(folder, image, "-initrd", str(folder / "programs.tar"), "-append", "ticks")
    machine.until("ticks: round 5")
    machine.say("memory")
    free = int(machine.until(" KiB of").split("\n")[-1])
    machine.press("help\n")
    machine.until("run NAME")
    machine.press("Hello\n")
    machine.until("there is no command Hello")

    def ends(name, number):
        machine.until(f"{name} ends: fault ")
        seen = int(machine.until(" at"))
        # Emulators before version 9 take an address that cannot exist for a missing page. Processors say 13.
        check(seen == number or (seen, number, options.kvm) == (14, 13, False), f"{name} ends with fault {number} and not {seen}")
    for name, (_, number) in HOSTILE.items():
        machine.say("run " + name)
        ends(name, number)
    for name in "cut", "parts", "size", "high", "text":
        machine.say("run " + name)
        machine.until(f"{name} does not start:")
    machine.say("run begin")
    ends("begin", 13)
    machine.say("run calls")
    machine.until("survived", 120)
    # Two programs that never wait, and the kernel still answers and lets another one finish.
    machine.say("run endless")
    machine.say("run endless")
    machine.say("run primes")
    machine.until("there are 348513 below 5 million", 200)
    machine.press("time\n")
    machine.until(" UTC, up")
    machine.say("tasks")
    machine.until("are tasks of the kernel")
    first, second = [int(line.split()[0]) for line in machine.until("> ").split("\n") if "endless has worked" in line]
    machine.picture("kernel.ppm")
    for number in first, second:
        machine.say(f"stop {number}")
        machine.until("endless has been stopped")
    machine.say("run absent")
    machine.until("there is no program absent")
    machine.say("memory")
    left = int(machine.until(" KiB of").split("\n")[-1])
    check(left > free - 1024, "all memory of the programs came back", f"{free} KiB before, {left} after")
    machine.say("off")
    check(machine.process.wait(20) == 0, "off")


def machines(folder):
    """Other sizes of memory and other boards"""
    source = 'fn main() uses console, machine { print("MiB", machineMemory()[0] / 1048576, bytes(3000000, 1).len) }\n'
    image = built(folder, source, *KERNEL)
    for memory, board in ("16", "pc"), ("64", "q35"), ("3000", "q35"), ("6000", "q35"), ("6000", "pc"):
        machine = Machine(folder, image, "-machine", board, memory=memory)
        seen = machine.until("The program has ended.")
        machine.end()
        found = int(seen.split("MiB ")[1].split()[0])
        check(int(memory) - 8 < found <= int(memory), f"{memory} MiB on {board}", seen)


if __name__ == "__main__":
    for part in refusals, runtime, failures, machines, kernel:
        with tempfile.TemporaryDirectory() as folder:
            begin = time.monotonic()
            part(Path(folder))
            print(f"OK   {part.__name__}, {time.monotonic() - begin:.0f} s", flush=True)
    print(f"{checks} checks passed")
