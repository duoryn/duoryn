#!/usr/bin/env python3
"""Compare the runtime with what it does on Windows, without running anything.

Every function of the runtime with a system call that __winSys does not answer must stand in
NOT_ON_WINDOWS or ON_WINDOWS of src/windows.duo, so that the compiler refuses a program that
needs it. The numbers of the functions of Windows must be the same on both sides."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
compiler = (ROOT / "src/windows.duo").read_text()
runtime = (ROOT / "src/core/windows.duo").read_text()


def table(name):
    return re.search(rf"^const {name}\b[^=]*= \[(.*?)\]$", compiler, re.S | re.M)[1]


def names(text):
    return re.findall(r'"([^"]+)"', text)


wrong = []
place = 0
places = {}
for library in re.findall(r"\[(.*?)\]", table("WINDOWS_FUNCTIONS"), re.S):
    for name in names(library)[1:]:
        places[name] = place
        place += 1
    place += 1
# Those from 100 on come from libraries that the runtime loads itself.
own = {name: int(number) for name, number in re.findall(r"^const __([A-Z][a-z]\w+) = (\d+)$", runtime, re.M) if int(number) < 100}
for name in sorted(own.keys() | places.keys()):
    if own.get(name) != places.get(name):
        wrong.append(f"{name} is number {own.get(name)} in the runtime and {places.get(name)} in the compiler")

answered = set(map(int, re.findall(r"n == (\d+)", re.search(r"^fn __winSys\(.*?^}$", runtime, re.S | re.M)[0])))
replaced = set(names(table("ON_WINDOWS"))[::2])
needed = set()
for path in sorted((ROOT / "src/core").glob("*.duo")):
    if path.name not in ("windows.duo", "arm64.duo", "bare.duo"):
        for name, body in re.findall(r"^fn (\w+)\((.*?)(?=^fn |\Z)", path.read_text(), re.S | re.M):
            numbers = re.findall(r"__sys\(([^,()]+),", re.sub(r"//.*", "", body))
            if any(not n.isdigit() or int(n) not in answered for n in numbers if n != "n: Int"):
                needed.add(name)
refused = set(names(table("NOT_ON_WINDOWS")))
replaced |= set(names(table("IN_SERVERS")))
wrong += [f"{name} does not work on Windows and is not in NOT_ON_WINDOWS" for name in sorted(needed - replaced - refused)]
wrong += [f"{name} is in NOT_ON_WINDOWS and would work" for name in sorted(refused - needed)]
if "--names" in sys.argv:
    print(", ".join(f'"{name}"' for name in sorted(needed - replaced)))
elif wrong:
    sys.exit("\n".join(wrong))
else:
    print(f"{len(places)} functions of Windows, {len(refused)} functions of the runtime are refused there")
