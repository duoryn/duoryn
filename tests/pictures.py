"""Writes PNG files of every kind and compares what the module `png` reads: python3 tests/pictures.py COMPILER"""
import random
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PASSES = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
chance = random.Random(7)


def chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def packed(row, depth):
    if depth == 16:
        return b"".join(struct.pack(">H", v) for v in row)
    bits = "".join(format(v, f"0{depth}b") for v in row)
    bits += "0" * (-len(bits) % 8)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


def filtered(kind, row, above, step):
    out = bytearray([kind])
    for i, value in enumerate(row):
        left = row[i - step] if i >= step else 0
        up = above[i] if above else 0
        corner = above[i - step] if above and i >= step else 0
        p = left + up - corner
        nearest = min((abs(p - left), 0, left), (abs(p - up), 1, up), (abs(p - corner), 2, corner))[2]
        out.append((value - [0, left, up, (left + up) // 2, nearest][kind]) % 256)
    return bytes(out)


def picture(kind, depth, woven, width, height, clear):
    """A file, and the pixels that it stands for: blue, green, red and how solid, multiplied."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    top = 2 ** depth - 1
    colors = [tuple(chance.randrange(256) for _ in range(3)) for _ in range(min(256, top + 1))]
    solids = [chance.randrange(256) for _ in range(len(colors) // 2)]
    grid = [[[chance.randint(0, top) for _ in range(channels)] for _ in range(width)] for _ in range(height)]
    rows = b""
    for x0, y0, dx, dy in PASSES if woven else [(0, 0, 1, 1)]:
        above = None
        if x0 >= width:
            continue
        for y in range(y0, height, dy):
            row = packed([v for x in range(x0, width, dx) for v in grid[y][x]], depth)
            rows += filtered(chance.randrange(5), row, above, max(1, channels * depth // 8))
            above = row
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, kind, 0, 0, woven)) + chunk(b"tEXt", b"more")
    if kind == 3:
        data += chunk(b"PLTE", bytes(v for color in colors for v in color)) + (chunk(b"tRNS", bytes(solids)) if clear else b"")
    elif clear:
        data += chunk(b"tRNS", b"".join(struct.pack(">H", v) for v in grid[0][0]))
    all_rows = zlib.compress(rows)
    data += chunk(b"IDAT", all_rows[:9]) + chunk(b"IDAT", all_rows[9:]) + chunk(b"IEND", b"")
    want = b""
    for line in grid:
        for v in line:
            solid = 255
            if kind == 3:
                red, green, blue = colors[v[0]]
                if clear and v[0] < len(solids):
                    solid = solids[v[0]]
            else:
                full = [n * 255 // top for n in v]
                red, green, blue = full[:3] if channels > 2 else full[:1] * 3
                if kind > 3:
                    solid = full[-1]
                elif clear and v == grid[0][0]:
                    solid = 0
            want += bytes([c if solid == 255 else c * (solid + 1) >> 8 for c in (blue, green, red)] + [solid])
    return data, want


with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    subprocess.run([sys.argv[1], "build", HERE / "pictures_app.duo", "-o", folder / "app"], check=True, stdout=subprocess.DEVNULL)
    files, wanted = [], []
    for kind, depths in {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}.items():
        for depth in depths:
            for woven in (0, 1):
                for width, height in ((1, 1), (3, 2), (13, 11)):
                    data, want = picture(kind, depth, woven, width, height, kind < 4 and chance.random() < 0.5)
                    files.append(folder / f"{len(files)}.png")
                    files[-1].write_bytes(data)
                    wanted.append((width, height, want))
    for file, (width, height, want), line in zip(files, wanted, subprocess.run([folder / "app", *files], check=True, stdout=subprocess.PIPE).stdout.decode().splitlines(), strict=True):
        assert line == f"{width} {height}" and Path(f"{file}.pixels").read_bytes() == want, (file, line, want)
    # Damaged files give a reason and never end the program, wherever they are cut or changed.
    good = files[-1].read_bytes()
    broken = [good[:n] for n in range(0, len(good), 7)] + [good[:n] + bytes([good[n] ^ 1 << chance.randrange(8)]) + good[n + 1:] for n in range(0, len(good), 3)]
    broken.append(good[:16] + struct.pack(">II", 2 ** 31 - 1, 2 ** 31 - 1) + good[24:])
    for i, data in enumerate(broken):
        (folder / f"broken{i}.png").write_bytes(data)
    lines = subprocess.run([folder / "app", *(folder / f"broken{i}.png" for i in range(len(broken)))], check=True, stdout=subprocess.PIPE).stdout.decode().splitlines()
    assert len(lines) == len(broken) and lines[0].startswith("error: this is not") and "more than the 10000 that are allowed" in lines[-1], lines
print(f"pictures: {len(files)} PNG files of every kind are right, and {len(broken)} damaged ones give a reason or a picture")
