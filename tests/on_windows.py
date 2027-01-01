"""Runs native programs for Windows and compares them with the same programs on Linux.

On Linux:   python3 tests/on_windows.py make COMPILER FOLDER   builds both and keeps what the ones for Linux say
On Windows: python tests/on_windows.py run FOLDER              runs the others, uses a window like a person, and installs a program
With Wine:  python3 tests/on_windows.py run FOLDER WINE        runs them without the window and the setup, which tests/windows.py tries there"""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROGRAMS = [f"tests/{name}.duo" for name in ("ciphers", "collections", "contracts", "future", "library", "postgres_fuzz", "selftest", "small", "values", "vectors")] + [
    f"examples/{name}.duo" for name in ("ai", "blocks", "generic", "hello", "math", "orders", "report", "results", "retention", "shop")]
SURROUNDINGS = r'''use time
fn main() uses args, clock, console, env, files, process, random {
    print(arg(0), arg(1), argCount())
    let folder = "Büro ä"
    let _ = createDir(folder)
    writeFile(folder + "/a b.txt", "first\n")?
    appendFile(folder + "/a b.txt", "second ü\n")?
    print(readText(folder + "/a b.txt")?.trim().replace("\n", "|"), listDir(folder)?.len)
    deleteFile(folder + "/a b.txt")?
    print(readText(folder + "/a b.txt").isOk())
    let began = monotonicNanos()
    sleepMillis(50)
    let slept = (monotonicNanos() - began) / 1000000
    print(slept >= 50 && slept < 1000, unixMillis() > 1700000000000, randomBytes(16)? != randomBytes(16)?)
    print(environment("DUORYN_TRIAL").getOr("none"))
    exitProgram(7)
}
'''
SETTINGS = """[package]
name = "setup-try"
version = "1.0.0"
title = "Trial of a setup"
license = "MIT"
[files]
"words.txt" = "more/"
[opens]
".setuptry" = ["Trial note", "text/x-try"]
"""


def said(command, folder):
    done = subprocess.run([*map(str, command)], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=dict(os.environ, DUORYN_TRIAL="grün"))
    return f"{done.stdout.decode('utf-8', 'replace')}{done.stderr.decode('utf-8', 'replace')}code {done.returncode}\n".replace("\r\n", "\n")


def make(compiler, folder):
    folder.mkdir(parents=True, exist_ok=True)
    compiler = Path(compiler).resolve()
    (folder / "surroundings.duo").write_text(SURROUNDINGS, encoding="utf-8")
    build = lambda *words: subprocess.run([compiler, *map(str, words)], cwd=folder, check=True, stdout=subprocess.DEVNULL)
    for source in [*(ROOT / name for name in PROGRAMS), folder / "surroundings.duo"]:
        build("build", source, "-o", "linux")
        build("build", source, "--target", "windows", "-o", source.stem + ".exe")
        (folder / (source.stem + ".said")).write_text(said([folder / "linux", "ä b", 'c "d" \\'], folder), encoding="utf-8")
    build("build", ROOT / "tests/window_app.duo", "--target", "windows", "-o", "window_app.exe")
    build("build", ROOT / "tests/bar_app.duo", "--target", "windows", "-o", "bar_app.exe")
    (folder / "opened.duo").write_text('fn main() uses args, console { print("opened", arg(0)) }\n')
    (folder / "words.txt").write_text("words")
    (folder / "duoryn.toml").write_text(SETTINGS)
    build("package", "opened.duo", "--setup", "-o", "setup.exe")
    (folder / "linux").unlink()


def window(folder):
    """Clicks and types in a window of the real desktop, and looks at what the program says."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.FindWindowW.restype = wintypes.HWND
    user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    app = subprocess.Popen([folder / "window_app.exe", "1"], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines = []
    reader = threading.Thread(target=lambda: [lines.append(line.decode("utf-8", "replace").strip()) for line in app.stdout], daemon=True)
    reader.start()

    def until(what, name):
        end = time.monotonic() + 20
        while not what():
            if time.monotonic() > end or app.poll() is not None: raise SystemExit(f"FAIL {name}: {lines[-5:]}, the program ended with {app.poll()}")
            time.sleep(0.05)
    found = []
    until(lambda: found.append(user.FindWindowW(None, "Trial")) or found[-1], "no window")
    until(lambda: lines, "the program says nothing")
    user.GetForegroundWindow.restype = wintypes.HWND

    def front():
        """A new user of Windows 11 gets questions about privacy, the menu and the search above all windows."""
        if user.GetForegroundWindow() == found[-1]: return True
        for name in "WWAHost.exe", "SearchHost.exe", "StartMenuExperienceHost.exe": subprocess.run(["taskkill", "/f", "/im", name], capture_output=True)
        time.sleep(1)
        click(250, -12)
        return user.GetForegroundWindow() == found[-1]

    def click(x, y):
        at = wintypes.POINT(x, y)
        user.ClientToScreen(found[-1], ctypes.byref(at))
        user.SetCursorPos(at.x, at.y)
        time.sleep(0.1)
        user.mouse_event(2, 0, 0, 0, 0)
        user.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.2)

    def key(code, *held):
        for one in held: user.keybd_event(one, 0, 0, 0)
        user.keybd_event(code, 0, 0, 0)
        user.keybd_event(code, 0, 2, 0)
        for one in held: user.keybd_event(one, 0, 2, 0)
        time.sleep(0.1)
    try:
        time.sleep(1)
        until(front, "another window stays in front")
        click(100, 75)
        for letter in "ANNA": key(ord(letter))
        until(lambda: lines[-1].startswith("anna|"), "typing")
        # Left, a capital letter, and the clipboard: all is marked, copied and put in twice.
        key(0x25)
        key(ord("X"), 0x10)
        until(lambda: lines[-1].startswith("annXa|"), "a key with shift")
        key(ord("A"), 0x11)
        key(ord("C"), 0x11)
        key(0x23)
        key(ord("V"), 0x11)
        until(lambda: lines[-1].startswith("annXaannXa|"), "the clipboard")
        clicks = lambda: int(lines[-1].split("|")[3])
        for y in range(240, 300, 12):
            click(40, y)
            if clicks(): break
        until(lambda: clicks() == 1, "a button")
    finally:
        picture = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $s=[Windows.Forms.Screen]::PrimaryScreen.Bounds; $b=New-Object Drawing.Bitmap $s.Width,$s.Height; "
                   "[Drawing.Graphics]::FromImage($b).CopyFromScreen($s.Location,[Drawing.Point]::Empty,$s.Size); $b.Save('window.png')")
        subprocess.run(["powershell", "-NoProfile", "-Command", picture], cwd=folder)
    user.PostMessageW(found[-1], 0x10, 0, 0)
    if app.wait(timeout=20) != 0: raise SystemExit(f"FAIL the end of the window: {lines[-5:]}")
    reader.join(5)
    assert lines[-1] == "closed", lines


def bar(folder):
    """A program without a window goes on in the bar: its notice, its picture and its menu."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.FindWindowW.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    app = subprocess.Popen([folder / "bar_app.exe", "notice"], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    watch = threading.Timer(40, app.kill)
    watch.start()

    def hears(*expected):
        for line in expected:
            told = app.stdout.readline().strip()
            assert told == line, f"the bar: expected {line}, heard {told}"
    hears("shown true", "notice true", "Hidden")
    found = user.FindWindowW(None, "Mail")
    assert found and not user.IsWindowVisible(found), "the window is not hidden"
    # What the bar of Windows sends when somebody clicks on the notice, and then on the picture.
    user.PostMessageW(found, 0x8001, 1, 0x405)
    hears("film open")
    user.PostMessageW(found, 0x8001, 1, 0x202)
    hears("used open", "Usual")
    assert user.IsWindowVisible(found), "the window does not come back"
    # The right button opens the menu. Up is its last line.
    user.PostMessageW(found, 0x8001, 1, 0x205)
    time.sleep(1)
    for code in 0x26, 0x0D: user.PostMessageW(found, 0x100, code, 1)
    hears("used Quit_now", "gone true")
    assert app.wait(timeout=20) == 0
    watch.cancel()


def setup(folder):
    """Installs a program for this user, looks at its files and entries, and takes it away again."""
    import winreg
    place = Path(os.environ["LOCALAPPDATA"]) / "Programs/setup-try"
    entry = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Trial of a setup.lnk"
    classes = "Software\\Classes\\"

    def value(key):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened: return winreg.QueryValueEx(opened, "")[0]
        except FileNotFoundError: return None
    told = said([folder / "setup.exe", "--quiet"], folder)
    assert "is installed" in told and told.endswith("code 0\n"), told
    files = sorted(path.relative_to(place).as_posix() for path in place.rglob("*") if path.is_file())
    assert files == ["LICENSE.txt", "more/words.txt", "setup-try.exe", "uninstall.exe"], files
    assert entry.is_file() and value(classes + ".setuptry") == "setup-try.setuptry", value(classes + ".setuptry")
    assert said([place / "setup-try.exe", "ä.setuptry"], folder) == "opened ä.setuptry\ncode 0\n"
    told = said([place / "uninstall.exe", "--quiet"], folder)
    assert told.endswith("code 0\n"), told
    end = time.monotonic() + 20
    while place.exists() and time.monotonic() < end: time.sleep(0.2)
    assert not place.exists() and not entry.exists() and value(classes + ".setuptry") is None, told


if sys.argv[1] == "make": make(sys.argv[2], Path(sys.argv[3]).resolve())
else:
    folder, wine = Path(sys.argv[2]).resolve(), sys.argv[3:]
    wrong = 0
    for wanted in sorted(folder.glob("*.said")):
        told, expected = said([*wine, folder / (wanted.stem + ".exe"), "ä b", 'c "d" \\'], folder), wanted.read_text(encoding="utf-8")
        if told != expected:
            wrong += 1
            print(f"FAIL {wanted.stem}\n--- on Linux\n{expected[:600]}--- here\n{told[:600]}")
    if os.name == "nt":
        for part in window, bar, setup:
            try: part(folder)
            except (AssertionError, SystemExit, OSError, subprocess.SubprocessError) as reason:
                wrong += 1
                print(f"FAIL {part.__name__}: {reason}")
    if wrong: raise SystemExit(f"{wrong} parts failed")
    print(f"{len(list(folder.glob('*.said')))} programs say the same as on Linux" + (", and a window, the bar and a setup work" if os.name == "nt" else ""))
