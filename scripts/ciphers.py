"""Assemble scripts/ciphers.s into the machine code of src/ciphers.duo."""
import argparse, re, subprocess, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / "scripts/ciphers.s").read_text()
output = root / "src/ciphers.duo"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
marked, names = "", []
for line in source.splitlines(keepends=True):
    if line.startswith("# PRIMITIVE "):
        names.append(line.split()[2:])
        line = f".globl begin{len(names)}\nbegin{len(names)}:\n"
    elif line.startswith("# END"):
        line = f".globl end{len(names)}\nend{len(names)}:\n.balign 64\n"
    marked += line
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    (folder / "a.s").write_text(marked)
    subprocess.run(["as", "-o", folder / "a.o", folder / "a.s"], check=True)
    subprocess.run(["objcopy", "-O", "binary", "-j", ".text", folder / "a.o", folder / "a.bin"], check=True)
    code = (folder / "a.bin").read_bytes()
    listing = subprocess.run(["nm", folder / "a.o"], capture_output=True, text=True, check=True).stdout
places = {name: int(at, 16) for at, name in re.findall(r"^([0-9a-f]+) T (\w+)$", listing, re.M)}
notes = re.findall(r"^# PRIMITIVE .*\n((?:# .*\n)+)", source, re.M)
body = ""
for i, (name, signature, result) in enumerate(names):
    data = code[places[f"begin{i + 1}"]:places[f"end{i + 1}"]]
    # The portable edition cannot run this. A NOP in front tells its translator
    # the length, the number and how many arguments leave the stack.
    data = bytes([0x0f, 0x1f, 0x84, 0]) + len(data).to_bytes(2, "little") + bytes([i + 1, len(signature)]) + data
    body += "".join("    //" + line[1:] + "\n" for line in notes[i].splitlines())
    body += f'    if named(id, "{name}") {{\n        checkType(signature, {signature})\n'
    for at in range(0, len(data), 48):
        body += f'        emit("{data[at:at + 48].hex()}")\n'
    body += f"        return {result}\n    }}\n"
old = output.read_text()
start, stop = old.index("    // Generated code starts here.\n"), old.index("    // Generated code ends here.\n")
new = old[:start] + "    // Generated code starts here.\n" + body + old[stop:]
if args.check:
    if new != old:
        raise SystemExit("Run python3 scripts/ciphers.py before rebuilding the compiler.")
else:
    output.write_text(new)
    print(", ".join(f"{n[0]} {places[f'end{i + 1}'] - places[f'begin{i + 1}']}" for i, n in enumerate(names)))
