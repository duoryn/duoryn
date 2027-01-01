"""An input method writes Japanese into a window: python3 tests/input_method.py COMPILER
Needs Linux, Xvfb, ibus with ibus-anthy, and dbus-daemon."""
import os, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
compiler = os.path.abspath(sys.argv[1])
number = next(n for n in range(90, 200) if not os.path.exists(f"/tmp/.X11-unix/X{n}"))
display = f":{number}"

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    subprocess.run([compiler, "build", HERE / "input_method_app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL)
    environment = {**os.environ, "DISPLAY": display, "HOME": str(folder), "XDG_CONFIG_HOME": str(folder / "config"), "XDG_CACHE_HOME": str(folder / "cache"), "XDG_RUNTIME_DIR": str(folder), "GSETTINGS_BACKEND": "memory", "LANG": "C.UTF-8"}
    for name in ("WAYLAND_DISPLAY", "IBUS_ADDRESS", "XAUTHORITY"): environment.pop(name, None)
    running = []
    try:
        running.append(subprocess.Popen(["Xvfb", display, "-screen", "0", "800x600x24", "-ac"], stderr=subprocess.DEVNULL))
        bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1", f"--address=unix:path={folder}/bus"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=environment)
        running.append(bus)
        environment["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
        while not os.path.exists(f"/tmp/.X11-unix/X{number}"): time.sleep(0.05)
        running.append(subprocess.Popen(["ibus-daemon", "--panel", "disable", "--config", "disable"], env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        def chosen(engine):
            """Another input method, as the user chooses it at the edge of the screen."""
            for _ in range(60):
                # It says 1 as long as no window has the keys, also when it has changed.
                subprocess.run(["ibus", "engine", engine], env=environment, capture_output=True)
                if subprocess.run(["ibus", "engine"], env=environment, capture_output=True, text=True).stdout.strip() == engine: return
                time.sleep(0.5)
            raise AssertionError(f"ibus does not start {engine}")

        def use(*words):
            app = subprocess.Popen([folder / "app"], env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            time.sleep(1)
            subprocess.run([sys.executable, HERE / "display.py", display, "focus", *words, "wait", "300", "close"], check=True, env=environment)
            output = app.communicate(timeout=20)[0]
            assert app.returncode == 0, output
            return output.splitlines()

        chosen("anthy")
        # It begins with Latin letters, and Control+j changes that for all windows.
        found = use("click", "100", "40", "wait", "300", "key", "Control+j", "wait", "100", "type", "nihongo", "wait", "300", "key", "Space", "wait", "500", "key", "Enter", "wait", "200", "key", "Enter")
        # The unfinished text stands in the field from the first letter on.
        assert found[:4] == ["|", "n|", "に|", "にh|"] and "にほんご|" in found and found[-1] == "日本語|", found
        # A password gets the keys alone, and the first field keeps what it has.
        found = use("click", "100", "40", "wait", "300", "type", "ka", "key", "Enter", "wait", "200", "key", "Tab", "wait", "200", "type", "ka")
        assert found[-1] == "か|ka", found
        # The unfinished text can go away again.
        found = use("click", "100", "40", "wait", "300", "type", "ka", "wait", "200", "key", "Backspace", "wait", "100", "key", "Backspace", "wait", "100", "key", "Backspace", "wait", "200", "type", "ki", "key", "Enter")
        assert found[-1] == "き|", found
        # After its end the keys go on to the program.
        app = subprocess.Popen([folder / "app"], env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1)
        subprocess.run([sys.executable, HERE / "display.py", display, "focus", "click", "100", "40", "wait", "300", "type", "ka", "wait", "200", "key", "Enter", "wait", "300"], check=True, env=environment)
        running.pop().kill()
        time.sleep(0.5)
        subprocess.run([sys.executable, HERE / "display.py", display, "focus", "type", "abc", "wait", "300", "close"], check=True, env=environment)
        output = app.communicate(timeout=20)[0].splitlines()
        assert output[-1] == "かabc|", output
    finally:
        for one in reversed(running): one.kill(); one.wait()
    print("input method: Japanese comes into a field, a password stays alone, and a program goes on without its input method")
