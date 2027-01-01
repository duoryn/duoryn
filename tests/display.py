"""Moves the mouse, presses keys and takes pictures on an X display, without other tools:
python3 display.py :77 focus move 10 20 click 30 40 right 30 40 wheel 2 key Control+a type text size 500 400 wait 200 shot @0,0,500,400 out.png close
The variable COOKIE has the key of the display, if it wants one."""
import os
import socket
import struct
import sys
import time
import zlib

d = sys.argv[1]; s = socket.socket(socket.AF_UNIX); s.connect('/tmp/.X11-unix/X' + d[1:])
c = bytes.fromhex(os.environ.get('COOKIE', '')); n = b'MIT-MAGIC-COOKIE-1' if c else b''
s.sendall(struct.pack('<BxHHHHxx', 108, 11, 0, len(n), len(c)) + n + b'\0' * (-len(n) % 4) + c)
def rd(n):
    b = b''
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c: raise SystemExit('closed')
        b += c
    return b
h = rd(8); st = rd(4 * struct.unpack('<H', h[6:8])[0]); assert h[0] == 1, st
v = struct.unpack('<H', st[16:18])[0]; scr = 32 + (v + 3) // 4 * 4 + 8 * st[21]
root = struct.unpack('<I', st[scr:scr+4])[0]; W, H = struct.unpack('<HH', st[scr+20:scr+24]); lo, hi = st[26], st[27]
def reply():
    while True:
        r = rd(32)
        if r[0] == 1: return r + rd(4 * struct.unpack('<I', r[4:8])[0])
        if r[0] == 0: print('error', r[:12])
def req(op, det, body=b''):
    body += b'\0' * (-len(body) % 4); s.sendall(struct.pack('<BBH', op, det, 1 + len(body) // 4) + body)
req(98, 0, struct.pack('<Hxx', 5) + b'XTEST'); xt = reply()[9]
req(101, 0, struct.pack('<BBxx', lo, hi - lo + 1)); k = reply(); per = k[1]
syms = struct.unpack('<%dI' % ((len(k) - 32) // 4), k[32:])
NAMES = dict(Enter=65293, Escape=65307, Backspace=65288, Delete=65535, Tab=65289, Left=65361, Right=65363, Up=65362, Down=65364, Home=65360, End=65367, PageUp=65365, PageDown=65366, Shift=65505, Control=65507, Alt=65513, Menu=65383, Space=32, **{'F%d' % i: 65469 + i for i in range(1, 13)})
def fake(t, det, x=0, y=0): s.sendall(struct.pack("<BBHBBxxII8xhh8x", xt, 2, 9, t, det, 0, 0, x, y))
def find(sym):
    for i, x in enumerate(syms):
        if x == sym: return lo + i // per, i % per % 2
    raise SystemExit('no key %x' % sym)
def press(name):
    mods = name.split('+')[:-1] if name != '+' else []; n = name.split('+')[-1] if name != '+' else '+'
    c, sh = find(NAMES.get(n) or ord(n))
    ms = [find(NAMES[m])[0] for m in mods] + ([find(65505)[0]] if sh else [])
    for m in ms: fake(2, m)
    fake(2, c); fake(3, c)
    for m in ms[::-1]: fake(3, m)
def inside(w):
    req(15, 0, struct.pack('<I', w)); r = reply(); n = struct.unpack('<H', r[16:18])[0]
    return struct.unpack('<%dI' % n, r[32:32+4*n])[::-1]
def named(w):
    # The window of a program below this one, or 0. A desktop puts its own frame around each.
    req(16, 0, struct.pack('<Hxx', 12) + b'WM_PROTOCOLS'); ends = struct.unpack('<I', reply()[8:12])[0]
    req(20, 0, struct.pack('<IIIII', w, ends, 0, 0, 1))
    if struct.unpack('<I', reply()[8:12])[0]: return w
    return next((n for n in map(named, inside(w)) if n), 0)
def child():
    # The highest window that can be seen.
    seen = []
    for w in inside(root):
        req(3, 0, struct.pack('<I', w))
        if reply()[26] == 2: seen.append(w)
    for w in seen:
        if n := named(w): return n
    if seen: return seen[0]
    raise SystemExit('no window')
a = sys.argv[2:]
while a:
    c = a.pop(0)
    if c == 'move': fake(6, 0, int(a.pop(0)), int(a.pop(0)))
    elif c == 'down': fake(4, int(a.pop(0)))
    elif c == 'up': fake(5, int(a.pop(0)))
    elif c == 'click': fake(6, 0, int(a.pop(0)), int(a.pop(0))); fake(4, 1); fake(5, 1)
    elif c == 'right': fake(6, 0, int(a.pop(0)), int(a.pop(0))); fake(4, 3); fake(5, 3)
    elif c == 'wheel':
        n = int(a.pop(0))
        for _ in range(abs(n)): fake(4, 5 if n > 0 else 4); fake(5, 5 if n > 0 else 4)
    elif c == 'key': press(a.pop(0))
    elif c == 'hold': fake(2, find(NAMES[a.pop(0)])[0])
    elif c == 'free': fake(3, find(NAMES[a.pop(0)])[0])
    elif c == 'type':
        for ch in a.pop(0): press('Space' if ch == ' ' else ch)
    elif c == 'map':
        code, sym = int(a.pop(0)), int(a.pop(0)); req(100, 1, struct.pack('<BBxxII', code, 2, sym, sym)); i = (code - lo) * per
        syms = syms[:i] + (sym, sym) + syms[i+2:]
    elif c == 'code': n = int(a.pop(0)); fake(2, n); fake(3, n)
    elif c == 'close':
        def atom(n): req(16, 0, struct.pack('<Hxx', len(n)) + n); return struct.unpack('<I', reply()[8:12])[0]
        w = child(); req(25, 0, struct.pack('<II', w, 0) + struct.pack('<BBHIIIIIII', 33, 32, 0, w, atom(b'WM_PROTOCOLS'), atom(b'WM_DELETE_WINDOW'), 0, 0, 0, 0))
    elif c == 'wait': req(43, 0); reply(); time.sleep(int(a.pop(0)) / 1000)
    elif c == 'nobody': req(42, 1, struct.pack('<II', 0, 0))
    elif c == 'moves':
        # Settings as a desktop has them for all programs, until this one ends.
        def atom(n): req(16, 0, struct.pack('<Hxx', len(n)) + n); return struct.unpack('<I', reply()[8:12])[0]
        def one(kind, name, value): return struct.pack('<BxH', kind, len(name)) + name + b'\0' * (-len(name) % 4) + struct.pack('<I', 0) + value
        data = struct.pack('<BxxxII', 0, 1, 4) + one(1, b'Net/ThemeName', struct.pack('<I', 5) + b'Plain\0\0\0') + one(2, b'Some/Color', bytes(8)) + one(0, b'Gtk/EnableAnimations', struct.pack('<I', int(a.pop(0)))) + one(0, b'Xft/DPI', struct.pack('<I', 98304))
        own = struct.unpack('<I', st[4:8])[0] + 1; kind = atom(b'_XSETTINGS_SETTINGS')
        req(1, 0, struct.pack('<IIhhHHHHII', own, root, 0, 0, 1, 1, 0, 0, 0, 0)); req(18, 0, struct.pack('<IIIBxxxI', own, kind, kind, 8, len(data)) + data)
        req(22, 0, struct.pack('<III', own, atom(b'_XSETTINGS_S0'), 0)); req(43, 0); reply(); print('there', flush=True); time.sleep(600)
    elif c == 'drag':
        # Another program brings these addresses over the window: 'drag 40 50 drop file:///a', or 'leave' instead of 'drop'.
        def atom(n): req(16, 0, struct.pack('<Hxx', len(n)) + n); return struct.unpack('<I', reply()[8:12])[0]
        x, y, ends, text = int(a.pop(0)), int(a.pop(0)), a.pop(0), a.pop(0).encode(); to = child(); own = struct.unpack('<I', st[4:8])[0] + 2
        A = {n: atom(n.encode()) for n in ('XdndEnter', 'XdndPosition', 'XdndStatus', 'XdndLeave', 'XdndDrop', 'XdndFinished', 'XdndSelection', 'XdndTypeList', 'XdndActionCopy', 'XdndAware', 'text/uri-list', 'A', 'B')}
        req(20, 0, struct.pack('<IIIII', to, A['XdndAware'], 0, 0, 1)); aware = reply()
        if struct.unpack('<I', aware[16:20])[0] == 0: print('takes nothing', flush=True); continue
        req(1, 0, struct.pack('<IIhhHHHHII', own, root, 0, 0, 1, 1, 0, 0, 0, 0)); req(22, 0, struct.pack('<III', own, A['XdndSelection'], 0))
        kinds = [A['A'], A['B'], 1, A['text/uri-list']]; req(18, 0, struct.pack('<IIIBxxxI', own, A['XdndTypeList'], 4, 32, 4) + struct.pack('<4I', *kinds))
        def tell(kind, *words): req(25, 0, struct.pack('<II', to, 0) + struct.pack('<BBHII5I', 33, 32, 0, to, A[kind], *(words + (0,) * 5)[:5]))
        def heard(kind):
            while True:
                r = rd(32)
                if r[0] & 127 == 33 and struct.unpack('<I', r[8:12])[0] == A[kind]: return struct.unpack('<5I', r[12:32])
                if r[0] == 30:
                    asker, _, target, where = struct.unpack('<4I', r[12:28]); knows = target == A['text/uri-list']
                    if knows: req(18, 0, struct.pack('<IIIBxxxI', asker, where, target, 8, len(text)) + text)
                    req(25, 0, struct.pack('<II', asker, 0) + b'\x1f\0\0\0' + r[4:8] + r[12:24] + (r[24:28] if knows else bytes(4)) + bytes(8))
        tell('XdndEnter', own, 5 << 24 | (1 if ends == 'drop' else 0), *([] if ends == 'drop' else [A['text/uri-list']]))
        for step in range(3): tell('XdndPosition', own, 0, x - 2 + step << 16 | y, 0, A['XdndActionCopy']); status = heard('XdndStatus')
        print('status', status[1] & 1, status[4] == A['XdndActionCopy'], flush=True); time.sleep(.3)
        if ends == 'leave': tell('XdndLeave', own)
        else: tell('XdndDrop', own); print('finished', heard('XdndFinished')[1], flush=True)
    elif c == 'focus': req(42, 1, struct.pack('<II', child(), 0))
    elif c == 'size': req(12, 0, struct.pack('<IHxxII', child(), 12, int(a.pop(0)), int(a.pop(0))))
    elif c == 'shot':
        req(73, 2, struct.pack('<IHHHHI', root, 0, 0, W, H, 0xffffffff)); p = reply()[32:]
        cut = None
        if a and a[0].startswith('@'): cut = list(map(int, a.pop(0)[1:].split(',')))
        x0, y0, w, h = cut or (0, 0, W, H); rows = []
        for y in range(y0, y0 + h):
            r = p[4 * (y * W + x0):4 * (y * W + x0 + w)]; o = bytearray(3 * w); o[0::3] = r[2::4]; o[1::3] = r[1::4]; o[2::3] = r[0::4]; rows.append(b'\0' + bytes(o))
        ch = lambda t, b: struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b))
        open(a.pop(0), 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(b''.join(rows), 6)) + ch(b'IEND', b''))
    else: raise SystemExit('unknown ' + c)
req(43, 0); reply()
