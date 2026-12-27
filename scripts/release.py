"""Build the assets for a tagged Duoryn experimental release on a Linux runner."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from reproduce import reproduce

ROOT = Path(__file__).resolve().parents[1]
NODE = "v24.24.0"
# Published hashes for the exact upstream archives from nodejs.org/dist/v24.24.0/SHASUMS256.txt.
RUNTIMES = {
    "macos-arm64": ("darwin-arm64.tar.gz", "a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14"),
    "macos-x86_64": ("darwin-x64.tar.gz", "584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272"),
    "linux-arm64": ("linux-arm64.tar.gz", "b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8"),
    "windows-arm64": ("win-arm64.zip", "e182bd1026a6811c5ef22d8380dcc0bbb78006f752ee911f830f9b418e0da22f"),
    "windows-x86_64": ("win-x64.zip", "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc"),
}
EXAMPLES = ("hello", "future", "results", "blocks", "ai", "retention", "shop", "math", "generic", "orders", "report")


def run(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack(folder, out, windows=False):
    if windows:
        dest = out / (folder.name + ".zip")
        with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    item = zipfile.ZipInfo(path.relative_to(folder.parent).as_posix())
                    item.external_attr = 0o100644 << 16
                    archive.writestr(item, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    else:
        dest = out / (folder.name + ".tar.gz")
        # The same bytes every time, so the order, the owner, the time and the rights of the files are fixed.
        with tempfile.NamedTemporaryFile() as raw:
            subprocess.run(["tar", "--format=gnu", "--sort=name", "--mtime=@0", "--numeric-owner",
                            "--owner=0", "--group=0", "--mode=u=rwX,go=rX", "-cf", raw.name, folder.name],
                           cwd=folder.parent, check=True)
            with dest.open("xb") as stream:
                subprocess.run(["gzip", "-9nc", raw.name], stdout=stream, check=True)
    return dest


def portable(platform, work, source, stem, out):
    suffix, expected = RUNTIMES[platform]
    name = f"node-{NODE}-{suffix}"
    archive = work / name
    run("curl", "--proto", "=https", "-fsSL", "--max-time", "180", "--retry", "3",
        f"https://nodejs.org/dist/{NODE}/{name}", "-o", archive)
    if digest(archive) != expected:
        raise ValueError(f"Incorrect Node archive for {platform}")
    windows = suffix.endswith(".zip")
    dest = work / f"{stem}-{platform}"
    runtime = dest / "runtime"
    runtime.mkdir(parents=True)
    if windows:
        prefix = name.removesuffix(".zip")
        with zipfile.ZipFile(archive) as upstream:
            for file in ("node.exe", "LICENSE"):
                (runtime / file).write_bytes(upstream.read(f"{prefix}/{file}"))
        (dest / "duoryn.cmd").write_bytes(
            b'@echo off\r\nsetlocal DisableDelayedExpansion\r\n"%~dp0runtime\\node.exe" "%~dp0runtime\\duoryn.mjs" %*\r\n')
    else:
        prefix = name.removesuffix(".tar.gz")
        with tarfile.open(archive, "r:gz") as upstream:
            for file in ("bin/node", "LICENSE"):
                (runtime / Path(file).name).write_bytes(upstream.extractfile(f"{prefix}/{file}").read())
        (runtime / "node").chmod(0o755)
        (dest / "duoryn").write_text(
            '#!/bin/sh\nset -eu\nbase=$(CDPATH= cd -P "$(dirname "$0")" && pwd)\n'
            'exec "$base/runtime/node" "$base/runtime/duoryn.mjs" "$@"\n')
        (dest / "duoryn").chmod(0o755)
    shutil.copyfile(work / "duoryn.mjs", runtime / "duoryn.mjs")
    shutil.copyfile(ROOT / "portable/README.md", dest / "README.md")
    shutil.copyfile(ROOT / "LICENSE", dest / "LICENSE")
    (dest / "examples").mkdir()
    for example in EXAMPLES:
        filename = example + ".duo"
        shutil.copyfile(source / "examples" / filename, dest / "examples" / filename)
    return pack(dest, out, windows)


def build(tag, output, preview=False):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[1-9][0-9]*)?", tag):
        raise ValueError("Expected vMAJOR.MINOR.PATCH with optional -rc.N")
    revision = "HEAD" if preview else f"refs/tags/{tag}^{{commit}}"
    commit = run("git", "rev-parse", "--verify", revision).decode().strip()
    version = tag[1:]
    stem = "duoryn-" + version
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source = work / (stem + "-linux-x86_64")
        data = run("git", "archive", "--prefix=" + source.name + "/", commit)
        # The tagged files are trusted build inputs. Preserve the original Git modes.
        subprocess.run(["tar", "-xpf", "-"], input=data, cwd=work, check=True)
        compiler = source / "duoryn"
        if run(compiler, "--version", cwd=source).decode().split()[1] != version:
            raise ValueError("Mismatch between tag and embedded compiler version")
        # Nobody can read the compiler. What an older release makes of the same sources tells whether it belongs to them.
        reproduce(source)
        run(sys.executable, "scripts/package.py", work / "native", cwd=source)
        archive = output / (source.name + ".tar.gz")
        shutil.copyfile(work / "native" / archive.name, archive)
        subprocess.run([compiler, "verify", "--production"], cwd=source, check=True)
        run("bun", "portable/build.ts", source, version, work)
        shutil.copyfile(work / "duoryn.mjs", output / (stem + "-portable.mjs"))
        shutil.copyfile(ROOT / "LICENSE", output / (stem + "-LICENSE.txt"))
        run(sys.executable, "-B", "editors/vscode/package.py", output, cwd=source)
        # The site consumes just this bundle. It never assembles native releases.
        web = work / (stem + "-playground")
        web.mkdir()
        shutil.copyfile(ROOT / "LICENSE", web / "LICENSE")
        for name in ("docs", "std", "examples", "src", "src/core"):
            for file in (source / name).glob("*.md" if name == "docs" else "*.duo"):
                (web / name).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, web / name / file.name)
        for name in ("host.ts", "translate.ts", "ciphers.ts"):
            shutil.copyfile(ROOT / "portable" / name, web / name)
        # A browser must be able to load the host with nothing but these files.
        run("bun", "build", web / "host.ts", "--target=browser", "--outfile", work / "browser.js")
        shutil.copyfile(work / "compiler.wasm", web / "compiler.wasm")
        (web / "compiler.sha256").write_text(digest(compiler) + "\n")
        (web / "compiler.size").write_text(str(compiler.stat().st_size) + "\n")
        pack(web, output)
        with ThreadPoolExecutor(max_workers=3) as pool:
            for path in pool.map(lambda name: portable(name, work, source, stem, output), RUNTIMES):
                print("Built", path.name)
    lines = []
    for path in sorted(output.iterdir()):
        line = f"{digest(path)}  {path.name}\n"
        (output / (path.name + ".sha256")).write_text(line)
        lines.append(line)
    (output / "SHA256SUMS").write_text("".join(lines))
    print("".join(lines))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("output", type=Path)
    parser.add_argument("--preview", action="store_true", help="Package HEAD without creating a tag")
    args = parser.parse_args()
    build(args.tag, args.output.resolve(), args.preview)
