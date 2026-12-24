"""Build a compiler from changed sources in a copy of the repository and test it there.

Used by junk_memory.py, checked_conclusions.py and few_registers.py, which name the changes.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def build(folder, changes):
    """Change the sources in this copy and build its compiler until it reproduces itself."""
    for name, count, old, new in changes:
        file = folder / name
        text = file.read_text(encoding="utf8")
        assert text.count(old) == count, f"{name} has {text.count(old)} times instead of {count}:\n{old}"
        file.write_text(text.replace(old, new), encoding="utf8")
    subprocess.run([sys.executable, "-B", "scripts/machine.py"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
    compiler = folder / "duoryn"
    for _ in range(4):
        subprocess.run([compiler, "bootstrap", "src/compiler.duo", "src/core.duo", "-o", "next"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
        same = compiler.read_bytes() == (folder / "next").read_bytes()
        (folder / "next").replace(compiler)
        if same: return
    sys.exit("the compiler does not reproduce itself")


def main(description, changes, good, bad):
    """Run the application tests and the random testers. `changes` lists files, how often a text stands there, the text
    and what replaces it. `good` and `bad` say what the result means."""
    options = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--seconds", type=int, default=60, help="time for the random testers")
    options.add_argument("--seed", type=int, default=1)
    options.add_argument("--only-build", type=Path, metavar="FOLDER", help="make the copy in this new folder and stop")
    options = options.parse_args()
    with tempfile.TemporaryDirectory() as place:
        folder = options.only_build or Path(place, "duoryn")
        shutil.copytree(ROOT, folder, ignore=shutil.ignore_patterns(".git", "build"))
        build(folder, changes)
        print("built", folder / "duoryn", flush=True)
        if options.only_build: return
        for command in (["tests/application_checks.py"], ["tests/fuzz.py", "--seconds", str(options.seconds), "--seed", str(options.seed)]):
            if subprocess.run([sys.executable, "-B", *command], cwd=folder).returncode: sys.exit(f"{command[0]} failed: {bad}")
    print(good)
