"""Smoke-test an extracted GitHub asset on its actual host, including paths with spaces."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(asset):
    checksum = asset.with_name(asset.name + ".sha256").read_text().strip()
    require(checksum == hashlib.sha256(asset.read_bytes()).hexdigest() + "  " + asset.name,
            f"Incorrect digest for {asset.name}")


def check_prompt(command, root):
    with subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        lines = []
        read = threading.Thread(target=lambda: lines.append(child.stdout.readline()), daemon=True)
        read.start()
        read.join(15)
        # Supply input even on failure, so a buffered CLI can exit normally.
        timely = not read.is_alive()
        child.stdin.write(b"Ada\n")
        child.stdin.close()
        read.join(10)
        require(child.wait(timeout=15) == 0 and timely and lines[0].strip() == b"Name?"
                and child.stdout.read().strip() == b"Ada", "Prompt must precede input")


def interactive(command, root, runtime=None):
    program = root / "prompt.duo"
    program.write_text('fn main() uses console,input {print("Name?") print(readLine()?.getOr(""))}')
    check_prompt([*command, "run", str(program)], root)
    # Compiled modules embed their own copy of the application runtime.
    if runtime:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            module = Path(tmp) / "compiled prompt.mjs"
            subprocess.run([*command, "build", str(program), "-o", str(module)], cwd=root,
                           check=True, timeout=30)
            check_prompt([str(runtime), str(module)], root)
    program.write_text("fn depth(n:Int)->Int{if n<1{return 0} return 1+depth(n-1)}"
                       "fn main() {print(depth(50000))}")
    answer = subprocess.check_output([*command, "run", str(program)], cwd=root, timeout=30)
    require(answer.strip() == b"50000", "Portable recursion was truncated")
    program.write_text("fn main() uses console {writeBytes(bytes(100000, 255))}")
    data = subprocess.check_output([*command, "run", str(program)], cwd=root, timeout=30)
    require(data == b"\xff" * 100000, "Binary output was truncated or decoded")


def runner(folder):
    def run(*args, data="", ok=True):
        proc = subprocess.run([str(arg) for arg in args], input=data.encode(), cwd=folder, capture_output=True, timeout=60)
        require((proc.returncode == 0) == ok, f"{args} returned {proc.returncode}: {proc.stderr[-1000:]!r}")
        return proc.stdout.decode().replace("\r\n", "\n")
    return run


def commands(cli, runtime, examples, root):
    """What the portable edition does with a program, its arguments and its input, on every system."""
    from release import EXAMPLES
    run = runner(root)
    program, hello = root / "program with spaces.duo", examples / "hello.duo"
    program.write_text('fn main() uses args,input,console { print(arg(0)) print(readLine()?.getOr("")) }')
    require(run(*cli, "run", program, "--", "hello world", data="Ada\n").strip() == "hello world\nAda", "Argument or stdin mismatch")
    # Options of the compiler are arguments like all others behind --.
    words = ["--target", "arm64", "--json", "-o", "x", "--max-memory", "--", "--help"]
    program.write_text('fn main() uses args,console { for i in 0..argCount() { print(arg(i)) } }')
    require(run(*cli, "run", program, "--", *words).split("\n") == [*words, ""], "Arguments of the program were changed")
    require(run(*cli, "run", program, "--") == "", "No argument is one too many")
    program.write_text('fn main() uses args,input,console { print(arg(0)) print(readLine()?.getOr("")) }')
    app = root / "result.mjs"
    run(*cli, "build", program, "-o", app)
    require(run(runtime, app, "compiled", data="Ada\n") == "compiled\nAda\n", "Build failed")
    run(*cli, "check", program, "--json")
    # A new build replaces an earlier one, and never a file of somebody else.
    run(*cli, "build", hello, "-o", app)
    require(run(runtime, app) == "Hello, humanity!\n", "An earlier build was not replaced")
    app.write_text("console.log(1)\n")
    run(*cli, "build", hello, "-o", app, ok=False)
    require(app.read_text() == "console.log(1)\n", "A file of somebody else was replaced")
    program.write_text("fn main() { print(noSuchValue) }")
    run(*cli, "check", program, ok=False)
    program.write_text('fn main() uses files,console {print(readFile("missing").asText())}')
    run(*cli, "run", program, ok=False)
    for example in EXAMPLES:
        run(*cli, "run", examples / (example + ".duo"))
    require(run(*cli, "run", examples / "math.duo") == "6765\n", "Recursion failed")


def packing():
    """The bytes of a package depend on its files and not on who builds it."""
    sys.dont_write_bytecode = True
    from release import digest, pack
    made = set()
    for mask in (0o022, 0o002, 0o077):
        with tempfile.TemporaryDirectory() as tmp:
            before = os.umask(mask)
            folder = Path(tmp) / "package"
            (folder / "examples").mkdir(parents=True)
            (folder / "examples/hello.duo").write_text("fn main() {}")
            (folder / "duoryn").write_text("#!/bin/sh")
            (folder / "duoryn").chmod(0o777 & ~mask)
            archive = pack(folder, Path(tmp))
            os.umask(before)
            with tarfile.open(archive) as files:
                rights = {file.name: file.mode for file in files}
            require(rights == {"package": 0o755, "package/duoryn": 0o755, "package/examples": 0o755,
                               "package/examples/hello.duo": 0o644}, f"Unexpected rights {rights}")
            made.add(digest(archive))
    require(len(made) == 1, "The rights of new files change the package")
    print("Packages have the same bytes for every umask")


def test(tag, target, output):
    version = tag.removeprefix("v")
    name = f"duoryn-{version}-{target}"
    windows = target.startswith("windows")
    archive = output / (name + (".zip" if windows else ".tar.gz"))
    verify(archive)
    with tempfile.TemporaryDirectory(prefix="duoryn test ") as tmp:
        root = Path(tmp)
        shutil.unpack_archive(archive, root)
        folder = root / name
        cli = folder / ("duoryn.cmd" if windows else "duoryn")
        hello = folder / "examples/hello.duo"

        run = runner(folder)

        require("MIT License" in (folder / "LICENSE").read_text(encoding="utf-8"), "Duoryn license is missing")
        runtime = folder / "runtime" / ("node.exe" if windows else "node")
        native = target.startswith("linux")
        interactive([str(cli)], root, None if native else runtime)
        expected = "Hello, humanity!\n"
        require(version in run(cli, "--version"), "Wrong version")
        require(run(cli, "run", hello) == expected, "Hello output mismatch")
        run(cli, "check", hello)
        require("checksum" in run(cli, "explain", folder / "examples/future.duo", "--memory"),
                "Missing memory explanation")
        if native:
            require(platform.machine() == {"linux-x86_64": "x86_64", "linux-arm64": "aarch64"}[target] and sys.platform == "linux", "Wrong native host")
            require("Extended local verification passed" in run(cli, "verify", "--production"),
                    "Native verification failed")
            module = output / f"duoryn-{version}-portable.mjs"
            verify(module)
            interactive(["node", str(module)], root, "node")
            commands(["node", module], "node", folder / "examples", root)
            run(cli, "build", hello, "-o", root / "hello")
            require(run(root / "hello") == expected, "Native program failed")
        else:
            host = run(runtime, "-p", "process.platform+'-'+process.arch").strip()
            expected_host = target.replace("macos", "darwin").replace("windows", "win32").replace("x86_64", "x64")
            require(host == expected_host, f"Got {host}, expected {expected_host}")
            require((folder / "runtime/LICENSE").stat().st_size > 1000, "Missing runtime notices")
            commands([cli], runtime, folder / "examples", root)
        print(f"Verified {archive.name} on {platform.system()} {platform.machine()}")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    if sys.argv[1] == "--packing":
        packing()
    elif sys.argv[1] == "--console":
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(sys.argv[2]).resolve()
            interactive(["node", str(module)], Path(tmp), "node")
            commands(["node", module], "node", Path(__file__).resolve().parents[1] / "examples", Path(tmp))
    else:
        test(sys.argv[1], sys.argv[2], Path(sys.argv[3]).resolve())
