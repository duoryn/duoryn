"""Run test.js inside of VS Code: python3 -B editors/vscode/test.py PATH_OF_CODE [COMPILER]

PATH_OF_CODE is the program itself, such as VSCode-linux-x64/code. Without a
display it needs xvfb-run. The extension is packed and installed like by a user.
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


def main():
    code = Path(sys.argv[1]).resolve()
    compiler = Path(sys.argv[2] if len(sys.argv) > 2 else HERE.parents[1] / "duoryn").resolve()
    with tempfile.TemporaryDirectory(prefix="duoryn-code-") as folder:
        folder = Path(folder)
        settings = folder / "user/User/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"duoryn.path": str(compiler), "telemetry.telemetryLevel": "off", "update.mode": "none", "extensions.autoUpdate": False,
                                        "extensions.autoCheckUpdates": False, "workbench.startupEditor": "none", "files.autoSave": "off"}))
        packed = package.package(folder / "out")
        common = [f"--user-data-dir={folder / 'user'}", f"--extensions-dir={folder / 'extensions'}"]
        subprocess.run([code, code.parent / "resources/app/out/cli.js", *common, "--install-extension", packed],
                       env=os.environ | {"ELECTRON_RUN_AS_NODE": "1"}, check=True, timeout=120, stdout=subprocess.DEVNULL)
        # The tests need an extension of their own. The one under test is the installed one.
        tests = folder / "tests"
        tests.mkdir()
        shutil.copy(HERE / "test.js", tests / "test.js")
        (tests / "package.json").write_text(json.dumps({"name": "tests", "publisher": "duoryn", "version": "0.0.1", "engines": {"vscode": "*"}}))
        result = folder / "result.txt"
        # The folder that the window opens, with a space in its name.
        work = folder / "a shop"
        work.mkdir()
        display = [] if os.environ.get("DISPLAY") else ["xvfb-run", "-a"]
        done = subprocess.run([*display, code, "--no-sandbox", "--disable-gpu", "--disable-workspace-trust", "--skip-welcome", "--skip-release-notes", *common,
                               f"--extensionDevelopmentPath={tests}", f"--extensionTestsPath={tests / 'test.js'}", work],
                              env=os.environ | {"DUORYN_CODE_RESULT": str(result)}, capture_output=True, text=True, timeout=300)
        print(result.read_text() if result.exists() else done.stdout[-3000:] + done.stderr[-3000:], end="")
        return done.returncode


if __name__ == "__main__":
    sys.exit(main())
