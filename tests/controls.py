"""Uses the controls of the module `ui` like a person, on a display in memory, all parts side
by side: python3 tests/controls.py COMPILER [PART ...]
Needs Linux, Xvfb and a TrueType font. WINE=COMMAND tries the program for Windows."""
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
WINE = os.environ.get("WINE", "").split()
PARTS = ["menus", "code", "table", "values", "files", *([] if WINE else ["calm"])]
SLOW = 4 if WINE else 1
# Where the inside of a window begins on the screen: below its title, which Wine draws itself.
LEFT, TOP = (4, 23) if WINE else (0, 0)


class App:
    """One program on a display of its own."""
    def __init__(self, program, number, *words):
        self.display = f":{number}"
        self.server = subprocess.Popen(["Xvfb", self.display, "-screen", "0", "820x660x24", "-nolisten", "tcp"], stderr=subprocess.DEVNULL)
        while not os.path.exists(f"/tmp/.X11-unix/X{number}"):
            time.sleep(0.02)
        self.app = subprocess.Popen([*WINE, program, *map(str, words)], env=dict(os.environ, DISPLAY=self.display), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.lines, self.said = queue.Queue(), []
        threading.Thread(target=lambda: [self.lines.put(line.rstrip("\n")) for line in self.app.stdout], daemon=True).start()
        time.sleep(0.5 if not WINE else 9)
        self.do("focus")

    def do(self, *words):
        subprocess.run([sys.executable, HERE / "display.py", self.display, *map(str, words), "wait", str(40 * SLOW)], check=True)

    def controls(self):
        """What the program says of its controls, by kind and name. Everything else it has said goes to `said`."""
        self.do("key", "F12")
        out = {}
        while True:
            line = self.lines.get(timeout=10 * SLOW)
            if line == "#":
                return out
            if line.startswith("# "):
                role, name, value, on, off, x, y = line[2:].split("|")
                out[f"{role} {name}"] = dict(value=value, on=on == "true", off=off == "true", x=int(x) + LEFT, y=int(y) + TOP)
            else:
                self.said.append(line)

    def click(self, name, button="click", *more):
        place = self.controls()[name]
        self.do(button, place["x"], place["y"], *more)

    def expect(self, *last):
        """These were the last lines that the program printed."""
        self.controls()
        assert self.said[-len(last):] == list(last), (last, self.said[-8:])

    def finish(self):
        self.do("focus", "close")
        code = self.app.wait(timeout=10 * SLOW)
        assert code == 0, (code, list(self.lines.queue))

    def stop(self):
        self.app.kill()
        self.server.terminate()
        self.server.wait()


def menus(app, folder):
    # Keys of entries work while the menu is closed, but not those of an entry that is switched off.
    app.do("key", "Control+s", "key", "Control+o")
    app.expect("save")
    # With the mouse: a menu in a menu opens after a moment, also when the pointer crosses others on its way.
    app.click("menu File")
    app.click("menu Recent", "move", "wait", 300)
    place = app.controls()["item Second"]
    bold = app.controls()["item Bold"]
    app.do("move", bold["x"] + 30, bold["y"], "move", place["x"], place["y"], "wait", 300, "down", 1, "up", 1)
    app.expect("second")
    assert "item Second" not in app.controls()
    # With the keys: F10, letters, arrows. An entry that stays keeps the menu open.
    app.do("key", "F10", "key", "b", "key", "Enter")
    assert app.controls()["item Bold"]["on"]
    app.do("key", "r", "key", "Right", "key", "Enter")
    app.expect("first")
    app.do("key", "F10", "key", "Right", "key", "Enter")
    app.expect("about")
    app.do("key", "F10", "key", "Escape")
    assert "item Save" not in app.controls()
    # A menu for each row, with the mouse and with its key.
    app.click("row row 1", "right")
    app.do("key", "Down", "key", "Enter")
    app.expect("use row 1")
    app.click("row row 2")
    app.do("key", "Menu", "key", "Enter")
    app.expect("row 2", "use row 2")
    # Its keys belong to the row that has the focus.
    app.do("key", "Delete")
    app.expect("use row 2", "drop 2")
    # The long list: a search, arrows, Enter, and Escape without a choice.
    app.click("list Names")
    app.do("type", "an", "wait", 50, "key", "Down", "key", "Down", "key", "Enter")
    app.expect("chosen Jan")
    app.click("list Names")
    app.do("key", "Escape")
    assert app.controls()["list Names"]["value"] == "Jan"
    app.click("list Few")
    app.do("key", "t", "key", "Enter")
    app.expect("few 1")
    app.click("button Same")
    app.expect("few 1", "same 2")
    # The popup keeps the focus inside, and a click beside it closes it and does nothing else.
    app.click("button Popup")
    app.do("key", "Control+s", "key", "Tab", "key", "Tab", "key", "Enter")
    app.expect("same 2", "inside")
    row = app.controls()["row row 1"]
    app.do("click", row["x"], row["y"])
    app.expect("inside", "popup closed")
    app.do("key", "Enter")
    assert "button Inside" in app.controls()
    app.do("key", "Escape")
    # Two notices of one round are two, the pointer holds them, and each has its own action.
    app.click("button Notices")
    app.click("notice One", "move", "wait", 1200)
    found = app.controls()
    assert "notice One" in found and "notice Two" in found, found
    undo = found["button Undo"]
    app.do("click", undo["x"], undo["y"], "move", 5, 600)
    app.expect("undo two")
    assert "notice One" in app.controls() and "notice Two" not in app.controls()
    app.do("wait", 1000)
    assert "notice One" not in app.controls()


def code(app, folder):
    app.click("field code")
    app.do("key", "Control+Home", "key", "End", "key", "Enter", "type", "x", "key", "Enter")
    app.expect("one {/x//    two/}/")
    # A new line begins where the one before did, and Tab moves lines in and out.
    app.do("key", "Backspace", "key", "Down", "key", "End", "key", "Enter", "type", "y")
    app.expect("one {/x/    two/    y/}/")
    app.do("key", "Shift+Up", "key", "Tab")
    app.expect("one {/x/        two/        y/}/")
    app.do("key", "Shift+Tab", "key", "Shift+Tab")
    app.expect("one {/x/two/y/}/")
    for _ in range(3):
        app.do("key", "Control+z")
    app.expect("one {/x/    two/    y/}/")
    app.do("key", "Control+y")
    app.expect("one {/x/        two/        y/}/")
    app.do("key", "Control+a", "key", "Control+c", "key", "Control+x")
    app.controls()
    app.do("key", "Control+v")
    app.expect("one {/x/        two/        y/}/")
    # Typing replaces what is selected, as one step.
    app.do("key", "Control+Home", "key", "Shift+End", "type", "abc", "key", "Control+z", "key", "Control+z")
    app.expect("one {/x/        two/        y/}/")


def table(app, folder):
    app.click("row 0")
    app.expect("0|-1||100")
    app.do("key", "Down", "key", "Shift+Down", "key", "Shift+Down")
    app.expect("7,14,21|-1||100")
    place = app.controls()["row 5"]
    # Control and a click takes one more.
    app.do("move", place["x"], place["y"], "hold", "Control", "down", 1, "up", 1, "free", "Control")
    app.expect("7,14,21,35|-1||100")
    app.click("column Number")
    assert "row 143" in app.controls()
    app.expect("7,14,21,35|-1||100")
    app.do("key", "Home", "key", "End", "key", "Enter")
    app.expect("999|-1||100", "999|857||100", "999|-1||100")
    app.click("column Number")
    assert app.controls()["column Number"]["value"] == "down"
    app.do("key", "Home")
    app.expect("999|-1||100")
    # The line between two titles.
    found = app.controls()
    edge = found["column Number"]["x"] + 50
    app.do("move", edge, found["column Number"]["y"], "down", 1, "move", edge + 40, 200, "up", 1)
    app.expect("999|-1||140")
    # The tree.
    app.click("branch a")
    app.do("key", "Down")
    app.expect("999|-1|a|140", "leaf one; 999|-1|a/one|140", "999|-1|a/one|140")
    app.do("key", "Down", "key", "Right", "key", "Right")
    app.expect("999|-1|a/b|140", "leaf two; 999|-1|a/b/two|140", "999|-1|a/b/two|140")
    app.do("key", "Left", "key", "Left", "key", "Left")
    assert "leaf two" not in app.controls()
    app.expect("999|-1|a/b|140", "999|-1|a|140")


def values(app, folder):
    start = "0|200|50|10|2027-01-31"
    app.expect(start)
    app.click("tab First tab")
    app.do("key", "Right", "key", "Right")
    app.expect("2|200|50|10|2027-01-31")
    app.do("key", "Delete")
    app.expect("close 2; 2|200|50|10|2027-01-31", "2|200|50|10|2027-01-31")
    bar = app.controls()["bar bar"]
    app.do("move", bar["x"], bar["y"], "down", 1, "move", bar["x"] + 60, bar["y"], "wait", 50, "move", 10, bar["y"], "up", 1)
    app.expect("2|260|50|10|2027-01-31", "2|100|50|10|2027-01-31")
    app.click("slider slider")
    app.do("key", "Right", "key", "End")
    app.expect("2|100|55|10|2027-01-31", "2|100|100|10|2027-01-31")
    app.click("field price")
    app.do("key", "Up", "key", "Control+a", "type", "3.")
    app.expect("2|100|100|3|2027-01-31")
    app.do("type", "25", "wait", 50, "key", "Control+a", "type", "99")
    app.expect("2|100|100|3.25|2027-01-31", "2|100|100|9|2027-01-31")
    app.click("field day")
    app.do("key", "Down", "key", "Right", "key", "Enter")
    app.expect("2|100|100|9|2027-02-01")
    # A day after the last one that is allowed cannot be taken.
    app.do("key", "Down", "key", "PageDown", "key", "PageDown", "key", "Enter")
    app.expect("2|100|100|9|2027-02-01")
    app.do("key", "PageUp", "key", "Enter")
    app.expect("2|100|100|9|2027-03-01")
    app.do("key", "Control+a", "type", "2027-02-29")
    app.expect("2|100|100|9|2027-03-01")


def files(app, folder):
    app.click("button Open")
    app.controls()
    app.do("key", "Home", "key", "Enter", "wait", 50, "key", "End", "key", "Shift+Up", "key", "Enter")
    app.expect("path /inner/a.txt; path /inner/b.txt; shared ", "shared ")
    # A name that is there already asks first.
    app.click("button Save")
    app.do("key", "Control+a", "type", "old.txt", "key", "Enter")
    app.expect("shared ")
    app.click("button Replace")
    app.expect("path /old.txt; shared ", "shared ")
    app.click("button Save")
    app.do("type", "x", "key", "Enter")
    app.expect("path /x.txt; shared ", "shared ")
    app.click("button Folder")
    app.do("key", "Escape")
    app.expect("shared ")
    # Another window shares what the program holds, and the first one goes on without it.
    app.click("button Window")
    app.do("wait", 300 * SLOW, "focus", "click", 150 + LEFT, 30 + TOP, "type", "both")
    app.expect("shared both")
    app.do("focus", "close", "wait", 200)
    app.expect("second closed; shared both", "shared both")
    app.do("focus")
    app.click("field shared")
    app.do("key", "End", "type", "!")
    app.expect("shared both!")


def calm(app, folder):
    """The desktop says that the user wants less motion, and then that this is over."""
    app.expect("moves true")
    for wanted, said in (0, "moves false"), (1, "moves true"):
        desktop = subprocess.Popen([sys.executable, HERE / "display.py", app.display, "moves", str(wanted)], stdout=subprocess.PIPE)
        desktop.stdout.readline()
        app.do("nobody", "focus")
        app.expect(said)
        desktop.kill()
        desktop.wait()


def part(name, program, number, folder):
    """Runs one part and gives its fault, or nothing."""
    place = Path(folder) / name
    (place / "inner").mkdir(parents=True)
    for file in ("old.txt", "other.md", "inner/a.txt", "inner/b.txt", ".hidden.txt"):
        (place / file).write_text("text")
    app = None
    try:
        app = App(program, number, name, f"Z:{place}" if WINE else place)
        globals()[name](app, place)
        app.finish()
    except BaseException:
        said = "" if app is None else "\n".join([*app.said[-10:], *list(app.lines.queue)[-10:]])
        return f"{name}: {traceback.format_exc(limit=-2)}\n{said}"
    finally:
        if app:
            app.stop()


if __name__ == "__main__":
    wanted = sys.argv[2:] or PARTS
    numbers = [n for n in range(61, 88) if not os.path.exists(f"/tmp/.X11-unix/X{n}")]
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / ("app.exe" if WINE else "app")
        subprocess.run([sys.argv[1], "build", HERE / "controls_app.duo", "-o", program, *(["--target", "windows"] if WINE else [])], check=True, stdout=subprocess.DEVNULL)
        with ThreadPoolExecutor(1 if WINE else 3) as pool:
            faults = [fault for fault in pool.map(lambda job: part(job[1], program, numbers[job[0]], folder), enumerate(wanted)) if fault]
    if faults:
        raise SystemExit("\n".join(faults))
    print("controls:", ", ".join(wanted), "work")
