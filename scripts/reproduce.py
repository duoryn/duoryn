"""Build the compiler from its sources with the released compiler of an older version, and compare it with ./duoryn.

`./duoryn verify` asks the compiler about itself, and a changed one could say
anything. This asks an older one that is public already. Nobody can read the
file `duoryn`, so every change of it has to pass here.
"""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# The compiler to begin with. A newer release takes its place when the sources need more than it knows. The one of 0.21.0
# comes from 0.20.0 in the same way: this file in its sources says so.
SEED = "0.21.0"
SEED_SHA256 = "407f82c49f745334482dc88592f817f85ec7333dc3f2015a08879a1169e297f6"
ARCHIVE = f"duoryn-{SEED}-linux-x86_64.tar.gz"
ADDRESS = f"https://github.com/duoryn/duoryn/releases/download/v{SEED}/{ARCHIVE}"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reproduce(sources=ROOT, archive=None):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if archive is None:
            archive = work / ARCHIVE
            subprocess.run(["curl", "--proto", "=https", "-fsSL", "--max-time", "180", "--retry", "3", ADDRESS, "-o", archive], check=True)
        if digest(archive.read_bytes()) != SEED_SHA256:
            raise SystemExit(f"{archive} is not the released {ARCHIVE}")
        with tarfile.open(archive, "r:gz") as package:
            for file in package:
                name = file.name.split("/", 1)[1]
                if name == "duoryn" or re.fullmatch(r"src/core/\w+\.duo", name):
                    (work / name).parent.mkdir(parents=True, exist_ok=True)
                    (work / name).write_bytes(package.extractfile(file).read())
        seed = work / "duoryn"
        seed.chmod(0o755)

        def build(builder, core, name):
            subprocess.run([builder, "bootstrap", "src/compiler.duo", core, "-o", work / name], cwd=sources, check=True, stdout=subprocess.DEVNULL, timeout=300)
            return work / name

        # The old compiler only knows the machine operations of its own runtime, so that one comes first.
        first = build(seed, work / "src/core", "first")
        second = build(first, "src/core", "second")
        made, given = digest(second.read_bytes()), digest((sources / "duoryn").read_bytes())
    if made != given:
        raise SystemExit(f"{sources / 'duoryn'} is not what Duoryn {SEED} makes of these sources\nexpected {made}\nfound    {given}")
    print(f"Duoryn {SEED} makes the same compiler from these sources: {made}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=Path, help=f"{ARCHIVE} instead of a download")
    parser.add_argument("sources", type=Path, nargs="?", default=ROOT, help="The folder with duoryn and src/, by default this one")
    args = parser.parse_args()
    reproduce(args.sources.resolve(), args.seed)
