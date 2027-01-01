"""Uses windows like a person, on a display in memory: python3 tests/windows.py COMPILER [WINE]
Needs Linux, Xvfb and a TrueType font. With Wine it also tries a setup and later starts of a program for Windows."""
import os
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
compiler = os.path.abspath(sys.argv[1])
wine = sys.argv[2:3]
number = next(n for n in range(90, 200) if not os.path.exists(f"/tmp/.X11-unix/X{n}"))
display = f":{number}"

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    cookie = secrets.token_bytes(16)
    entry = lambda *parts: b"".join(struct.pack(">H", len(part)) + part for part in parts)
    host = Path("/proc/sys/kernel/hostname").read_text().strip().encode()
    # A wrong key for another display stands in front of the right one.
    (folder / "keys").write_bytes(
        struct.pack(">H", 256) + entry(host, b"1", b"MIT-MAGIC-COOKIE-1", bytes(16))
        + struct.pack(">H", 256) + entry(host, str(number).encode(), b"MIT-MAGIC-COOKIE-1", cookie))
    environment = dict(os.environ, DISPLAY=display, XAUTHORITY=str(folder / "keys"), COOKIE=cookie.hex())
    for name, source in [("app", HERE / "window_app.duo"), ("monitor", HERE.parent / "examples/monitor.duo"), ("notebook", HERE.parent / "examples/notebook.duo"), ("start", HERE / "start_app.duo")]:
        subprocess.run([compiler, "build", source, "-o", folder / name], check=True, stdout=subprocess.DEVNULL)
    if wine:
        subprocess.run([compiler, "build", HERE / "start_app.duo", "-o", folder / "start.exe", "--target", "windows"], check=True, stdout=subprocess.DEVNULL)
    server = subprocess.Popen(["Xvfb", display, "-screen", "0", "1280x900x24", "-auth", folder / "keys"], stderr=subprocess.DEVNULL)
    try:
        while not os.path.exists(f"/tmp/.X11-unix/X{number}"):
            time.sleep(0.05)

        def use(*words, program=("app", "1")):
            app = subprocess.Popen([folder / program[0], *program[1:]], env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=folder)
            time.sleep(1)
            subprocess.run([sys.executable, HERE / "display.py", display, "focus", *words, "wait", "200", "close"], check=True, env=environment, cwd=folder)
            output = app.communicate(timeout=20)[0].decode()
            assert app.returncode == 0, output
            return output.splitlines()

        start = "|geheim|A longer text over several lines, which goes on where the room ends.//Third paragraph.|0|false|0|false"
        found = use("click", "100", "75", "type", "Anna 1", "key", "Left", "key", "Left", "type", "x", "wait", "50",
                    # A key gets the accent that waits for the next letter.
                    "map", "91", "65105", "wait", "100", "code", "91", "type", "e",
                    "key", "End", "key", "Shift+Home", "key", "Control+c", "key", "End", "key", "Control+v", "wait", "50", "key", "Enter")
        assert found[0] == start and "Annaxé 1Annaxé 1" + start in found and "entered Annaxé 1Annaxé 1" in found, found

        found = use("click", "100", "75", "type", "ab cd", "key", "Control+z", "key", "Control+z", "key", "Control+y", "key", "Control+z", "type", "ab",  "key", "Tab", "type", "q", "key", "Tab",
                    "key", "Control+Home", "type", "UP ", "key", "Down", "key", "Down", "key", "End", "key", "Enter", "type", "new")
        assert found[-2] == "ab|q|UP A longer text over several lines, which goes on where the room ends.//new/Third paragraph.|0|false|0|false", found

        # Another program gives a very long text in pieces.
        if shutil.which("xclip"):
            long = "".join(f"Grüße {n}, " for n in range(150000))
            subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=long.encode(), check=True, env=environment)
            found = use("click", "100", "75", "key", "Control+v", "wait", "1500")
            assert found[-2].startswith(long + "|geheim|"), (len(found), found[-2][:200])

        # Another program drags files over a window and lets them go.
        subprocess.run([compiler, "build", HERE / "drops_app.duo", "-o", folder / "drops"], check=True, stdout=subprocess.DEVNULL)
        app = subprocess.Popen([folder / "drops"], env=environment, stdout=subprocess.PIPE, text=True)
        time.sleep(.5)
        files = "file:///tmp/Gr%C3%BC%C3%9Fe%20100%25.txt\r\nhttp://other/one\r\nfile://here/b%2\r\n"
        told = [subprocess.run([sys.executable, HERE / "display.py", display, "drag", *words], check=True, env=environment, capture_output=True, text=True).stdout.split("\n")[:-1]
                for words in (("100", "50", "drop", files), ("300", "50", "leave", files), ("300", "50", "drop", files), ("300", "50", "drop", "http://other/one"))]
        subprocess.run([sys.executable, HERE / "display.py", display, "wait", "200", "close"], check=True, env=environment)
        assert told == [["status 1 True", "finished 1"], ["status 1 True"], ["status 1 True", "finished 1"], ["status 1 True", "finished 0"]], told
        said = app.communicate(timeout=10)[0].splitlines()
        assert said == ["left /tmp/Grüße 100%.txt", "left /b%2", "all 2", "over true", "over false", "over true", "right /tmp/Grüße 100%.txt", "right /b%2", "all 2", "over false", "over true", "over false"], said

        # A window becomes as large as the desktop allows, covers all of it, comes back where it was and remembers that.
        if shutil.which("openbox"):
            desktop = subprocess.Popen(["openbox"], env=environment, stderr=subprocess.DEVNULL)
            subprocess.run([compiler, "build", HERE / "forms_app.duo", "-o", folder / "forms"], check=True, stdout=subprocess.DEVNULL)
            def forms(*words, more=()):
                app = subprocess.Popen([folder / "forms", folder / "memory", *more], env=environment, stdout=subprocess.PIPE, text=True)
                time.sleep(.7)
                subprocess.run([sys.executable, HERE / "display.py", display, *words, "wait", "300", "close", "wait", "300", *["close"] * len(more)], check=True, env=environment)
                return app.communicate(timeout=10)[0].splitlines(), (folder / "memory").read_text()
            time.sleep(.5)
            said, memory = forms("key", "w", "wait", "300", "key", "m", "wait", "300", "key", "w", "wait", "300", "key", "f", "wait", "300", "key", "w", "wait", "300", "key", "u", "wait", "300", "key", "w", "wait", "300", "key", "b", "wait", "800")
            # Only the last of several sizes counts.
            said = [line for line, more in zip(said, said[1:] + [""]) if not (line[0].isdigit() and more[:1].isdigit())]
            assert said[0] == "400 300" and said[1] == "Usual" and said[3] == "Maximized" and said[4:] == ["1280 900", "FullScreen", "400 300", "Usual", "Minimized", "Usual", "ends false"], said
            assert memory.endswith(" 400 300 Usual"), memory
            # The same place again and again, without a step for the frame each time.
            (folder / "memory").write_text("210 160 500 330 Usual")
            for _ in range(3): assert forms() == (["500 330", "ends false"], "210 160 500 330 Usual"), (folder / "memory").read_text()
            said, memory = forms("key", "m")
            assert memory.endswith(" 500 330 Maximized"), memory
            said, memory = forms(more=["asks"])
            assert said[-1] == "ends true" and said[-2] not in ("400 300", "500 330") and memory.endswith("Maximized"), (said, memory)
            # A place outside of the screen counts for nothing.
            (folder / "memory").write_text("5000 160 500 330 Usual")
            assert forms()[0][0] == "400 300"
            desktop.kill()

        # Buttons, a tick box, a choice, and a dialog that hides what lies below.
        found = use("click", "40", "268", "click", "40", "268", "click", "160", "268", "click", "275", "268", "click", "110", "268", "wait", "50",
                    "click", "40", "268", "wait", "50", "key", "Escape", "wait", "50", "click", "40", "268")
        assert found[-2].endswith("|3|true|1|false"), found

        # The Tab key reaches a button below the edge, which then comes into sight.
        found = use(*["key", "Tab"] * 9, "key", "Enter", "wait", "50", "key", "Control+d", "wait", "300", "shot", "@0,0,500,420", "last.png")
        assert found[-2].endswith("|100|false|0|false"), found

        # A screen with twice as many pixels, and another size.
        found = use("click", "200", "150", "type", "Two", "size", "900", "700", "wait", "200", program=("app", "2"))
        assert found[-2].startswith("Two|geheim|"), found

        assert use("click", "150", "280", "type", "no such program", "wait", "1200", program=("monitor",)) == []

        # Notes: change one, copy it into a new one, open a file, and close with a change that nobody has saved.
        notes = folder / "notes"
        notes.mkdir()
        (notes / "Work.txt").write_bytes("Call Ada\r\nGrüße\r\n".encode())
        (folder / "plain.txt").write_text("From outside")
        pause = ["wait", "150"]
        found = use("click", "400", "300", "key", "Control+End", "type", "New (a@b)", "key", "Control+s", *pause, "click", "730", "37", *pause,
                    "click", "195", "31", *pause, "click", "400", "300", "key", "Control+v", *pause, "click", "400", "37", "key", "Control+a", "type", "A: b", "key", "Control+s", *pause,
                    "click", "62", "529", *pause, "type", "plain.txt", "key", "Enter", *pause, "click", "400", "300", "type", "!", program=("notebook", notes))
        assert found == [], found
        kept = {path.name: path.read_bytes().decode() for path in notes.iterdir()}
        text = "Call Ada\nGrüße\nNew (a@b)"
        assert kept == {"Work.txt": text, "A- b.txt": text, "plain.txt": "From outside!"}, kept

        # Their words go to files, because programs of Wine in the background keep a pipe open.
        def started(*words, where=folder):
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as output:
                app = subprocess.Popen([*start, *words], env=environment, stdout=output, stderr=subprocess.STDOUT, cwd=where)
            app.output = Path(output.name)
            return app

        def said(app):
            app.wait(timeout=30)
            return app.output.read_bytes().decode(errors="replace").replace("\r", "").splitlines()

        # Later starts hand over their arguments. One of many at once is the first, and a first one that crashes or hangs is in nobody's way.
        for start in [[folder / "start"]] + ([[*wine, folder / "start.exe"]] if wine else []):
            first = started("a")
            time.sleep(2)
            assert said(started("zwei ä", 'x"y\nz', "", where=notes)) == ["handed over"]
            assert said(started("b" * 20000)) == ["handed over"] == said(started("end"))
            found = said(first)
            assert found[0] == "first" and found[1].endswith('/notes/ ["zwei ä","x\\"y\\nz",""]') and found[2].endswith(f' ["{"b" * 20000}"]') and found[3].endswith(' ["end"]') and len(found) == 4, found
            many = [started(str(n)) for n in range(8)]
            time.sleep(4)
            assert said(started("end")) == ["handed over"]
            found = sorted((said(app) for app in many), key=len)
            assert found[:7] == [["handed over"]] * 7 and found[7][0] == "first" and len({line.split(" ")[-1] for line in found[7][1:]}) == 8, found
            assert "crashed" in " ".join(said(started("crash")))
            hangs = started("hang")
            time.sleep(1.5)
            alone = started("alone")
            time.sleep(4.5)
            assert hangs.poll() is None and said(started("end")) == ["handed over"]
            found = said(alone)
            assert found[0] == "first" and found[1].endswith(' ["end"]'), found
            hangs.wait(timeout=20)

        # A setup puts its files, its entry in the menu and what it opens in place, an update replaces them, and nothing stays behind.
        if wine:
            (folder / "app.duo").write_text('fn main() uses args, console { print("opened", arg(0)) }\n')
            (folder / "words ä.txt").write_text("words")
            settings = '[package]\nname = "setup-try"\nversion = "1.0.0"\ntitle = "Büro: %1 & more"\nlicense = "MIT"\n[files]\n"words ä.txt" = "more/"\n[opens]\n".setuptry" = ["Note %1", "text/x-try"]\nlinks = ["setup-try"]\n'
            start = wine
            def run(*words):
                app = started(*words)
                return app.wait(timeout=60), "\n".join(said(app)).strip()
            local, roaming = [Path(run("winepath", "-u", run("cmd", "/c", f"echo %{name}%")[1])[1]) for name in ("LOCALAPPDATA", "APPDATA")]
            place, entry = local / "Programs/setup-try", roaming / "Microsoft/Windows/Start Menu/Programs/Büro  %1 & more.lnk"
            classes = "HKCU\\Software\\Classes\\"
            for version in "1.0.0", "1.1.0":
                (folder / "duoryn.toml").write_text(settings.replace("1.0.0", version))
                subprocess.run([compiler, "package", "app.duo", "--setup", "-o", "setup.exe"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
                found = run(folder / "setup.exe", "--quiet")
                assert found[0] == 0 and f"{version} is installed. You find it in the menu." in found[1], found
                assert sorted(str(path.relative_to(place)) for path in place.rglob("*") if path.is_file()) == ["LICENSE.txt", "more/words ä.txt", "setup-try.exe", "uninstall.exe"]
                assert entry.is_file()
                for key, name, value in [
                    (".setuptry", "", "setup-try.setuptry"), ("setup-try.setuptry", "", "Note %1"), ("setup-try\\shell\\open\\command", "", '\\setup-try\\setup-try.exe" "%1"'),
                    ("setup-try.setuptry\\shell\\open\\command", "", '\\setup-try\\setup-try.exe" "%1"'), ("..\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\setup-try", "DisplayVersion", version)]:
                    found = run("reg", "query", "HKCU\\Software" + key[2:] if key.startswith("..") else classes + key, *(["/v", name] if name else ["/ve"]))
                    assert found[0] == 0 and value in found[1], found
            (place / "mine.txt").write_text("mine")
            found = run(place / "uninstall.exe", "--quiet")
            assert found[0] == 0 and "is gone. Files that did not come with it are still in" in found[1], found
            assert [path.name for path in place.iterdir()] == ["mine.txt"] and not entry.exists()
            (place / "mine.txt").unlink()
            place.rmdir()
            for key in ".setuptry", "setup-try.setuptry", "setup-try": assert run("reg", "query", classes + key)[0] != 0, key
    finally:
        server.terminate()
        server.wait()
print("windows: fields, buttons, dialogs, lists, accents, the clipboard, a fine screen, later starts and the examples work" + (", and a setup under Wine" if wine else ""))
