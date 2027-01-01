"""The module dbus with a bus of its own: every kind of value there and back, calls in both
directions, signals, and a bus that sends broken messages.

    python3 -B tests/dbus.py ./duoryn
"""
import os, random, shutil, socket, struct, subprocess, sys, tempfile, threading

duoryn = os.path.abspath(sys.argv[1])
folder = tempfile.mkdtemp(prefix="duoryn-dbus-")

SERVER = '''use dbus

fn main() uses args, clock, connect, console, env, files, workspace {
    let bus = openBus(arg(0)).getOr(Bus { id: -1, name: "" })
    if !nameOnBus(bus, "org.duoryn.Test").getOr(false) { print("no name") return }
    print("ready")
    while true {
        match busNews(bus, 20000) {
            Ok(news) {
                for one in news {
                    if one.name == "Echo" { let _ = answerBus(bus, one, Ok(one.values)) }
                    if one.name == "Types" { let _ = answerBus(bus, one, Ok([busText(one.values.map(v => busType(v)).join(" "))])) }
                    if one.name == "Fail" { let _ = answerBus(bus, one, Err("not today")) }
                    if one.name == "Tell" { let _ = signalBus(bus, "/a/b", "org.duoryn.Test", "Said", one.values) }
                    if one.name == "End" { let _ = answerBus(bus, one, Ok([])) return }
                }
            }
            Err(reason) { print(reason) return }
        }
    }
}
'''

CLIENT = '''use dbus

fn ask(bus: Bus, name: Text, values: List<BusValue>) -> Result<List<BusValue>> uses clock, connect, workspace {
    return askBus(bus, BusCall { to: "org.duoryn.Test", path: "/x", of: "org.duoryn.Test", name: name, values: values }, 5000)
}

fn main() uses args, clock, connect, console, env, files, workspace {
    match all(openBus(arg(0))) { Ok(_) { print("done") } Err(reason) { print(reason) } }
}

fn all(opened: Result<Bus>) -> Result<Bool> uses clock, connect, console, workspace {
    let bus = opened?
    let pair = BusValue.Pair(busText("k"), BusValue.Any(BusValue.List("i", [busInt(-5), busInt(7)])))
    let values = [
        BusValue.Number("y", 255), BusValue.Truth(true), BusValue.Number("n", -32768), BusValue.Number("q", 65535), busInt(-2147483648), busWord(4294967295),
        BusValue.Number("x", -9000000000000000000), BusValue.Number("t", 9000000000000000000), BusValue.Real(-0.1), busText("Grüße 日本"), BusValue.Words("o", "/a/b"), BusValue.Words("g", "a{sv}"),
        BusValue.List("{sv}", [pair, BusValue.Pair(busText(""), BusValue.Any(BusValue.Truth(false)))]), BusValue.List("x", []), BusValue.List("as", [BusValue.List("s", [busText("one"), busText("two")]), BusValue.List("s", [])]),
        BusValue.Group([BusValue.Number("y", 1), BusValue.Number("t", 2), BusValue.Group([busText("in")])]), BusValue.Any(BusValue.Any(busText("deep")))
    ]
    print(ask(bus, "Echo", values)? == values)
    // Each start of a list decides about the room in front of the next one.
    for n in 0..12 {
        let some = values.slice(n) + values.slice(0, n)
        if ask(bus, "Echo", some)? != some { print("wrong", n) }
    }
    let long = [busText("x".repeat(300000)), busInt(1)]
    print(ask(bus, "Echo", long)? == long)
    match ask(bus, "Fail", []) { Ok(_) { print("no failure") } Err(reason) { print(reason) } }
    print(askBus(bus, BusCall { to: "org.duoryn.Nobody", path: "/", of: "a.b", name: "C" }, 5000).isErr())
    hearBus(bus, "type='signal',interface='org.duoryn.Test'")?
    tellBus(bus, BusCall { to: "org.duoryn.Test", path: "/x", of: "org.duoryn.Test", name: "Tell", values: [busText("hi")] })?
    // The bus itself tells something as well, such as the name of this program.
    var news = emptyList<BusMessage>()
    while news.len == 0 { news = busNews(bus, 5000)?.filter(one => one.name == "Said") }
    print(toJson(news.map(one => one.path + " " + busTextOf(one.values[0]))))
    print(busNews(bus, 20)?.len)
    return Ok(closeBus(bus))
}
'''

BROKEN = '''use dbus

fn main() uses args, clock, connect, console, env, files, workspace {
    for _ in 0..parseInt(arg(1)).getOr(0) {
        match openBus(arg(0)) { Ok(bus) { let _ = busNews(bus, 300) let _ = closeBus(bus) } Err(_) { } }
    }
    print("still here")
}
'''

def build(name, source):
    path = f"{folder}/{name}.duo"
    open(path, "w").write(source)
    subprocess.run([duoryn, "build", path, "-o", f"{folder}/{name}"], check=True, stdout=subprocess.DEVNULL)
    return f"{folder}/{name}"

def text(value): return struct.pack("<I", len(value)) + value.encode() + b"\0"

def room(data, size): return data + bytes(-len(data) % size)

def message(kind, number, parts, signature="", body=b""):
    """A message written down here by the rules of D-Bus, not by the module."""
    fields = b""
    for code, letter, value in parts + ([(8, "g", signature)] if signature else []):
        fields = room(fields, 8) + bytes([code, 1]) + letter.encode() + b"\0"
        if letter == "u": fields = room(fields, 4) + struct.pack("<I", value)
        elif letter == "g": fields += bytes([len(value)]) + value.encode() + b"\0"
        else: fields = room(fields, 4) + text(value)
    return room(struct.pack("<BBBBIII", 108, kind, 0, 1, len(body), number, len(fields)) + fields, 8) + body

def broken(rounds):
    """A bus whose messages have a wrong byte or end too early."""
    place, chance = f"{folder}/broken", random.Random(7)
    listener = socket.socket(socket.AF_UNIX); listener.bind(place); listener.listen(8)
    body = room(text("abc") + struct.pack("<I", 0), 4) + struct.pack("<I", 12) + text("x") + bytes(2) + struct.pack("<I", 7) + b"\1i\0\0" + struct.pack("<i", -3)
    good = message(4, 2, [(1, "o", "/a"), (2, "s", "a.b"), (3, "s", "News")], "sasuv", body)
    def serve():
        for n in range(rounds):
            one, _ = listener.accept()
            try:
                while b"\r\n" not in one.recv(512): pass
                one.sendall(b"OK 1234\r\n")
                data = b""
                while b"Hello" not in data: data += one.recv(4096)
                one.sendall(message(2, 1, [(5, "u", 1)], "s", text(":1.1")))
                bad = bytearray(good)
                for _ in range(chance.randint(1, 3)): bad[chance.randrange(len(bad))] = chance.choice([0, 1, 255, 128, chance.randrange(256), 97, 40, 118])
                one.sendall(bytes(bad[:chance.randrange(len(bad))] if n % 4 == 0 else bad))
                one.shutdown(socket.SHUT_WR)
                while one.recv(4096): pass
            except OSError: pass
            one.close()
    threading.Thread(target=serve, daemon=True).start()
    done = subprocess.run([build("broken_bus", BROKEN), f"unix:path={place}", str(rounds)], capture_output=True, text=True, timeout=120)
    assert done.stdout == "still here\n" and done.returncode == 0, (done.returncode, done.stdout[-200:], done.stderr[-600:])

def real():
    bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1", f"--address=unix:path={folder}/the%20bus"], stdout=subprocess.PIPE, text=True)
    try:
        address = bus.stdout.readline().strip()
        server = subprocess.Popen([build("server", SERVER), address], stdout=subprocess.PIPE, text=True)
        assert server.stdout.readline() == "ready\n"
        got = subprocess.run([build("client", CLIENT), address], capture_output=True, text=True, timeout=60)
        assert got.stdout == 'true\ntrue\nnot today\ntrue\n["/a/b hi"]\n0\ndone\n', got.stdout + got.stderr
        # Another implementation reads and writes the same values.
        def call(name, *values): return subprocess.run(["gdbus", "call", "--address", address, "-d", "org.duoryn.Test", "-o", "/x", "-m", f"org.duoryn.Test.{name}", *values], capture_output=True, text=True, timeout=20, check=True).stdout.strip()
        if shutil.which("gdbus"):
            values = ["@a{sv} {'a': <1>, 'b': <(byte 0x07, int64 -4, 'z')>}", "@(yx) (0x01, 99)", "@ad [0.5, -2.25]", "@aay [[0x01], [], [0x02, 0x03]]"]
            assert call("Types", *values) == "('a{sv} (yx) ad aay',)", call("Types", *values)
            assert call("Echo", *values) == "({'a': <1>, 'b': <(byte 0x07, int64 -4, 'z')>}, (byte 0x01, int64 99), [0.5, -2.25], [[byte 0x01], [], [0x02, 0x03]])", call("Echo", *values)
            call("End")
            assert server.wait(10) == 0
        else: server.kill()
    finally:
        bus.kill(); bus.wait()

try:
    real()
    broken(400)
    print("dbus: every kind of value, calls and signals of two programs, and 400 broken messages are right")
finally:
    shutil.rmtree(folder)
