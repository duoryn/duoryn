"""Build the deterministic Linux distributions for x86-64 and ARM64 from the files of the repository."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "duoryn"


def contents():
    """The names of all files of a package. A new kind of file needs a decision."""
    files = ["duoryn", "LICENSE", "README.md", "PENDING.md", "CHANGELOG.md", "SECURITY.md", "CONTRIBUTING.md"]
    kinds = {"docs": "md", "editors": "json js md py", "examples": "duo conf service", "portable": "md mjs py ts", "scripts": "py s sh ts",
             "src": "duo s", "std": "duo", "tests": "duo json py txt"}
    for folder, endings in kinds.items():
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                if path.suffix[1:] not in endings.split() and path.name != "Containerfile":
                    raise ValueError(f"Does {path} belong into the package?")
                files.append(str(path.relative_to(ROOT)))
    return sorted(files)


def package(destination):
    subprocess.run(["python3", "scripts/embed_std.py", "--check"], cwd=ROOT, check=True)
    subprocess.run([CLI, "verify", "--production"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    version = subprocess.check_output([CLI, "--version"], text=True).split()[1]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.]+)?", version):
        raise ValueError("Unexpected version")
    destination.mkdir(parents=True, exist_ok=False)
    # The compiler makes the one for ARM64 of its own source, like any other program.
    with tempfile.TemporaryDirectory() as tmp:
        other = Path(tmp) / "duoryn"
        subprocess.run([CLI, "bootstrap", "src/compiler.duo", "src/core", "-o", other, "--target", "arm64"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        lines = [archived(destination, f"duoryn-{version}-linux-{name}", compiler) for name, compiler in (("arm64", other), ("x86_64", CLI))]
    (destination / "SHA256SUMS").write_text("".join(lines))


def archived(destination, stem, compiler):
    archive = destination / f"{stem}.tar.gz"
    with archive.open("xb") as out, gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name in contents():
                path = compiler if name == "duoryn" else ROOT / name
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected a regular file at {path}")
                content = path.read_bytes()
                info = tarfile.TarInfo(f"{stem}/{name}")
                info.mode = 0o755 if name == "duoryn" else 0o644
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    print(digest, archive)
    return f"{digest}  {archive.name}\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New output directory")
    package(parser.parse_args().destination)
