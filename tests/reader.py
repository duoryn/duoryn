"""Reads a window as a screen reader does, over AT-SPI: python3 tests/reader.py COMPILER
Needs Linux, Xvfb, dbus-daemon, at-spi2-core and the Python packages python3-gi and gir1.2-atspi-2.0."""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if len(sys.argv) > 2:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, GLib
    Atspi.init()
    heard = []
    def hear(e):
        # The library itself says this about things that Python has let go.
        if not e.type.endswith(":defunct"): heard.append((e.type, e.source.get_name() if e.source else "", e.detail1, e.any_data if isinstance(e.any_data, str) else ""))
    listener = Atspi.EventListener.new(hear)
    for kind in ("object:state-changed", "object:text-changed", "object:children-changed", "object:property-change", "object:text-caret-moved", "object:announcement", "window"): listener.register(kind)
    def rest(seconds=0.4):
        end = time.time() + seconds
        while time.time() < end:
            while GLib.MainContext.default().iteration(False): pass
            time.sleep(0.01)
    def program():
        desk = Atspi.get_desktop(0)
        return next((a for a in (desk.get_child_at_index(i) for i in range(desk.get_child_count())) if a and a.get_toolkit_name() == "Duoryn"), None)
    for _ in range(50):
        if program() and program().get_child_count(): break
        rest(0.1)
    frame = program().get_child_at_index(0)
    def things(one=None, out=None):
        out = [] if out is None else out
        for i in range((one or frame).get_child_count()):
            child = (one or frame).get_child_at_index(i)
            if child: out.append(child); things(child, out)
        return out
    def find(name): return next(t for t in things() if t.get_name() == name)
    def has(one, state): return one.get_state_set().contains(getattr(Atspi.StateType, state))
    print("frame", frame.get_name(), frame.get_role_name(), has(frame, "ACTIVE"))
    for t in things(): print(" ", t.get_role_name(), repr(t.get_name()), [s.value_nick for s in t.get_state_set().get_states()])
    rest()
    name = find("name")
    assert name.get_role_name() == "entry" and has(name, "EDITABLE") and Atspi.Text.get_text(name.get_text_iface(), 0, -1) == "Ann"
    assert find("word").get_role_name() == "password text" and find("Settings").get_role_name() == "heading" and find("Count: 0").get_role_name() == "label"
    box = find("More").get_component_iface().get_extents(Atspi.CoordType.WINDOW)
    assert box.width > 30 and box.height > 15 and box.x >= 20, (box.x, box.y, box.width, box.height)
    hit = frame.get_component_iface().get_accessible_at_point(box.x + 5, box.y + 5, Atspi.CoordType.WINDOW)
    assert hit.get_name() == "More"
    # It presses, ticks, writes and moves for the user, and hears what has changed.
    heard.clear()
    assert find("More").get_action_iface().do_action(0)
    rest()
    assert find("Count: 1") and ("object:property-change:accessible-name", "Count: 1", 0, "Count: 1") in heard, heard
    find("More").get_action_iface().do_action(0)
    rest()
    assert find("Many") and any(h[0] == "object:children-changed:add" for h in heard), heard
    heard.clear()
    find("Loud").get_action_iface().do_action(0)
    rest()
    assert has(find("Loud"), "CHECKED") and ("object:state-changed:checked", "Loud", 1, "") in heard, heard
    heard.clear()
    name = find("name")
    assert name.get_component_iface().grab_focus()
    rest()
    assert has(find("name"), "FOCUSED") and heard[-1][:3] == ("object:state-changed:focused", "name", 1), heard
    heard.clear()
    assert name.get_editable_text_iface().set_text_contents("Grüße, Bo")
    rest()
    text = find("name").get_text_iface()
    assert Atspi.Text.get_text(text, 0, -1) == "Grüße, Bo" and Atspi.Text.get_caret_offset(text) == 9 and any(h[0] == "object:text-changed:insert" for h in heard), heard
    word = Atspi.Text.get_string_at_offset(text, 8, Atspi.TextGranularity.WORD)
    assert (word.content, word.start_offset, word.end_offset) == ("Bo", 7, 9), (word.content, word.start_offset)
    assert Atspi.Text.set_caret_offset(text, 2)
    rest()
    assert Atspi.Text.get_caret_offset(find("name").get_text_iface()) == 2
    assert find("word").get_editable_text_iface().set_text_contents("geheim")
    rest()
    assert Atspi.Text.get_text(find("word").get_text_iface(), 0, -1) == "••••••"
    size = find("Size").get_value_iface()
    assert (size.get_minimum_value(), size.get_maximum_value(), size.get_current_value()) == (0, 50, 20)
    size.set_current_value(35)
    rest()
    assert find("Size").get_value_iface().get_current_value() == 35
    heard.clear()
    find("More").get_action_iface().do_action(0)
    rest()
    assert any(h[0] == "object:announcement" and "Saved" in h[3] for h in heard), heard
    find("Outside").get_action_iface().do_action(0)
    rest(1)
    sys.exit(0)

compiler = os.path.abspath(sys.argv[1])
number = next(n for n in range(90, 200) if not os.path.exists(f"/tmp/.X11-unix/X{n}"))
display = f":{number}"
with tempfile.TemporaryDirectory() as folder:
    subprocess.run([compiler, "build", HERE / "reader_app.duo", "-o", f"{folder}/app"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([compiler, "build", HERE / "notices_app.duo", "-o", f"{folder}/notices"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([compiler, "build", HERE / "bar_app.duo", "-o", f"{folder}/bar"], check=True, stdout=subprocess.DEVNULL)
    environment = {**os.environ, "DISPLAY": display, "HOME": folder, "XDG_RUNTIME_DIR": folder, "XDG_CONFIG_HOME": folder, "GSETTINGS_BACKEND": "memory", "LANG": "C.UTF-8"}
    for name in ("WAYLAND_DISPLAY", "XAUTHORITY", "AT_SPI_BUS_ADDRESS", "IBUS_ADDRESS"): environment.pop(name, None)
    running = []
    try:
        running.append(subprocess.Popen(["Xvfb", display, "-screen", "0", "800x600x24", "-ac"], stderr=subprocess.DEVNULL))
        bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1", f"--address=unix:path={folder}/bus"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=environment)
        running.append(bus)
        environment["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
        while not os.path.exists(f"/tmp/.X11-unix/X{number}"): time.sleep(0.05)
        desktop = subprocess.Popen([f"{folder}/notices", "on"], env=environment, stdout=open(f"{folder}/told", "w"))
        running.append(desktop)
        # The program runs before there is any reader, and learns of it later.
        app = subprocess.Popen([f"{folder}/app"], env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        running.append(app)
        time.sleep(1)
        status = ["gdbus", "call", "--session", "--dest", "org.a11y.Bus", "--object-path", "/org/a11y/bus", "--method", "org.freedesktop.DBus.Properties.Set", "org.a11y.Status", "ScreenReaderEnabled"]
        subprocess.run([*status, "<true>"], check=True, env=environment, stdout=subprocess.DEVNULL)
        reader = subprocess.run([sys.executable, __file__, compiler, "read"], env=environment, timeout=60)
        # It goes on alone when the reader has gone.
        subprocess.run([*status, "<false>"], check=True, env=environment, stdout=subprocess.DEVNULL)
        subprocess.run([sys.executable, HERE / "display.py", display, "focus", "wait", "300", "close"], check=True, env=environment)
        told = app.communicate(timeout=20)[0]
        assert reader.returncode == 0 and app.returncode == 0, told
        assert told.splitlines()[-3:] == ["Grüße, Bo|geheim|loud|35|4", "true", "outside Play true"], told
        assert Path(f"{folder}/told").read_text() == "Reader|Done <b>|1 &lt; 2 &amp; more default,,button 0,Play\n"
        # Without a bar on the desktop the program hears it.
        alone = subprocess.Popen([f"{folder}/bar"], env=environment, stdout=subprocess.PIPE, text=True)
        assert alone.stdout.readline() == "shown false\n"
        alone.kill()
        alone.communicate()
        bar = subprocess.Popen([f"{folder}/bar", "desktop"], env=environment, stdout=subprocess.PIPE, text=True)
        running.append(bar)
        assert bar.stdout.readline() == "bar ready\n"
        app = subprocess.Popen([f"{folder}/bar"], env=environment, stdout=subprocess.PIPE, text=True)
        running.append(app)
        seen, used = bar.communicate(timeout=20)[0], app.communicate(timeout=20)[0]
        assert sorted(seen.splitlines()) == ["hint 3 new", "line 1 Open", "line 2 separator", "line 3 Quit__now", "picture 64 64 16384 255 30 144 255", "title Mail"], seen
        assert used.splitlines() == ["shown true", "Hidden", "used open", "Usual", "used Quit_now", "gone true"], used
    finally:
        for one in reversed(running): one.kill(); one.wait()
print("reader: kinds, names, states, texts, numbers, actions and news of a window are right, and so are notices and the bar")
