"""Run test.js and hostile.js inside of VS Code: python3 -B editors/vscode/test.py PATH_OF_CODE [COMPILER]

PATH_OF_CODE is the program itself, such as VSCode-linux-x64/code. Without a
display it needs xvfb-run. The extension is packed and installed like by a user.
hostile.js runs twice in a folder that brings a program `duoryn` and settings
that name it, once trusted and once not.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import package

HERE = Path(__file__).resolve().parent


def window(code, common, folder, name, work, trusted, env):
    """Run one file of tests in a window of its own, and say whether all of them have passed."""
    # The tests need an extension of their own. The one under test is the installed one.
    tests = folder / name
    tests.mkdir()
    shutil.copy(HERE / name, tests / name)
    (tests / "package.json").write_text(json.dumps({"name": "tests", "publisher": "duoryn", "version": "0.0.1", "engines": {"vscode": "*"},
                                                    "capabilities": {"untrustedWorkspaces": {"supported": True}}}))
    result = tests / "result.txt"
    display = [] if os.environ.get("DISPLAY") else ["xvfb-run", "-a"]
    done = subprocess.run([*display, code, "--no-sandbox", "--disable-gpu", *(["--disable-workspace-trust"] if trusted else []), "--skip-welcome",
                           "--skip-release-notes", *common, f"--extensionDevelopmentPath={tests}", f"--extensionTestsPath={tests / name}", work],
                          env=os.environ | env | {"DUORYN_CODE_RESULT": str(result)}, cwd=work, capture_output=True, text=True, timeout=300)
    print(result.read_text() if result.exists() else done.stdout[-3000:] + done.stderr[-3000:], end="")
    shutil.rmtree(tests)
    return done.returncode == 0


def main():
    code = Path(sys.argv[1]).resolve()
    compiler = Path(sys.argv[2] if len(sys.argv) > 2 else HERE.parents[1] / "duoryn").resolve()
    with tempfile.TemporaryDirectory(prefix="duoryn-code-") as folder:
        folder = Path(folder)
        settings = folder / "user/User/settings.json"
        settings.parent.mkdir(parents=True)
        common_settings = {"telemetry.telemetryLevel": "off", "update.mode": "none", "extensions.autoUpdate": False, "extensions.autoCheckUpdates": False,
                           "workbench.startupEditor": "none", "files.autoSave": "off", "security.workspace.trust.startupPrompt": "never"}
        settings.write_text(json.dumps(common_settings | {"duoryn.path": str(compiler)}))
        packed = package.package(folder / "out")
        common = [f"--user-data-dir={folder / 'user'}", f"--extensions-dir={folder / 'extensions'}"]
        subprocess.run([code, code.parent / "resources/app/out/cli.js", *common, "--install-extension", packed],
                       env=os.environ | {"ELECTRON_RUN_AS_NODE": "1"}, check=True, timeout=120, stdout=subprocess.DEVNULL)
        # The folder that the window opens, with a space in its name.
        work = folder / "a shop"
        work.mkdir()
        passed = window(code, common, folder, "test.js", work, True, {})
        # Now the compiler is only on the PATH, behind the entry "." that some people have.
        settings.write_text(json.dumps(common_settings))
        tools = folder / "tools"
        tools.mkdir()
        (tools / "duoryn").symlink_to(compiler)
        for trusted in (False, True):
            work = folder / f"hostile {trusted}"
            (work / ".vscode").mkdir(parents=True)
            mark = folder / f"started {trusted}"
            fake = work / "duoryn"
            fake.write_text(f"#!/bin/sh\n: > '{mark}'\n")
            fake.chmod(0o755)
            (work / ".vscode/settings.json").write_text(json.dumps({"duoryn.path": str(fake)}))
            passed &= window(code, common, folder, "hostile.js", work, trusted,
                             {"PATH": f".:{tools}:{os.environ['PATH']}", "DUORYN_CODE_MARK": str(mark), "DUORYN_CODE_TRUSTED": str(int(trusted))})
        return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
