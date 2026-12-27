"""The files of the private runtime, in the order of src/runtime.duo.

    python3 scripts/runtime.py FILE     writes all of them into one file, for a compiler that knows another order
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def files(root=ROOT):
    order = re.search(r"const RUNTIME: List<Text> = \[(.*?)\]", (root / "src/runtime.duo").read_text(encoding="utf8"), re.S)[1]
    found = [root / "src/core" / f"{name}.duo" for name in re.findall(r'"(\w+)"', order)]
    assert set(found) == set((root / "src/core").iterdir()), "src/runtime.duo does not name the files of src/core"
    return found


def source(root=ROOT):
    """All of it as one text, which `duoryn bootstrap` takes as well."""
    return "".join(file.read_text(encoding="utf8") for file in files(root))


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(source(), encoding="utf8")
