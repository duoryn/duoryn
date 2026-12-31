"""Compare the module unpack with other programs that pack and unpack.

Random texts and bytes are packed with Zstandard (the module of Python 3.14 or
the program zstd), and with LZ4 and Snappy by packers in this script that use
every form of these formats. The program has to give the same bytes back. Then
the packed data is damaged: the program may find an error or not, but it has to
answer. Where the reference still reads damaged Zstandard, both have to agree,
except that the program may refuse what the reference turns into other content.

    python3 -B tests/unpack_fuzz.py --seconds 60 --seed 1
"""
import argparse
import base64
import collections
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import time

try:
    from compression import zstd
except ImportError:
    zstd = None

HERE = Path(__file__).resolve().parent
SOURCE = '''use unpack
use crypto

record Command { kind: Text, data: Text, most: Int }
record Answer { data: Text, problem: Text }

fn main() uses console, input {
    while true {
        match readLine(1073741824)? {
            Some(line) {
                let c = fromJson<Command>(line)?
                let data = fromBase64(c.data)?
                let found = if c.kind == "zstd" { unpackZstd(data, c.most) } else if c.kind == "lz4" { unpackLz4(data, c.most) } else { unpackSnappy(data, c.most) }
                print(toJson(match found { Ok(text) { Answer { data: base64(text), problem: "" } } Err(reason) { Answer { data: "", problem: reason } } }))
            }
            None { return }
        }
    }
}
'''


def turned(value, by):
    return (value << by | value >> 32 - by) & 0xFFFFFFFF


def xxh32(data):
    p1, p2, p3, p4, p5, low = 2654435761, 2246822519, 3266489917, 668265263, 374761393, 0xFFFFFFFF
    at, h = 0, p5
    if len(data) > 15:
        lanes = [p1 + p2 & low, p2, 0, -p1 & low]
        while at + 16 <= len(data):
            for i, word in enumerate(struct.unpack_from("<4I", data, at)):
                lanes[i] = turned(lanes[i] + word * p2 & low, 13) * p1 & low
            at += 16
        h = sum(turned(lane, by) for lane, by in zip(lanes, (1, 7, 12, 18)))
    h = h + len(data) & low
    while at + 4 <= len(data):
        h = turned(h + struct.unpack_from("<I", data, at)[0] * p3 & low, 17) * p4 & low
        at += 4
    for byte in data[at:]:
        h = turned(h + byte * p5 & low, 11) * p1 & low
    h = (h ^ h >> 15) * p2 & low
    h = (h ^ h >> 13) * p3 & low
    return h ^ h >> 16


def repeats(r, data, start, end, floor, least, reach):
    """Letters and repeated parts of data[start:end] as (letters, length, distance), the last one without a part."""
    seen, at, last = {}, start, start
    for i in range(max(floor, start - reach), start):
        seen[data[i:i + 4]] = i
    while at < end:
        old = seen.get(data[at:at + 4])
        seen[data[at:at + 4]] = at
        if old is not None and at + least <= end and at - old <= reach and data[old:old + least] == data[at:at + least] and r.random() < 0.9:
            length = least
            while at + length < end and data[old + length] == data[at + length] and (length < 70 or r.random() < 0.999):
                length += 1
            yield data[last:at], length, at - old
            at += length
            last = at
        else:
            at += 1
    yield data[last:end], 0, 0


def lz4(r, data):
    out = b""
    for part in cut(r, data, r.choice([1, 1, 1, 3])):
        if r.random() < 0.1:
            out += struct.pack("<II", 0x184D2A50 + r.randrange(16), 5) + b"other"
        linked, summed, sized, whole, room = r.random() < 0.5, r.random() < 0.5, r.random() < 0.5, r.random() < 0.5, r.choice([4, 5, 6, 7])
        head = bytes([64 | (not linked) << 5 | summed << 4 | sized << 3 | whole << 2, room << 4]) + (struct.pack("<Q", len(part)) if sized else b"")
        out += struct.pack("<I", 0x184D2204) + head + bytes([xxh32(head) >> 8 & 255])
        most = 1 << 8 + 2 * room
        at = 0
        while at < len(part):
            end = min(len(part), at + r.choice([most, 1 + r.randrange(most)]))
            block = b""
            # The last five letters of a block stand as they are.
            parts = list(repeats(r, part, at, max(at, end - 5), 0 if linked else at, 4, 65535))
            letters, _, _ = parts.pop()
            parts.append((letters + part[max(at, end - 5):end], 0, 0))
            for letters, length, distance in parts:
                plain, again = len(letters), max(0, length - 4)
                block += bytes([min(plain, 15) << 4 | min(again, 15)])
                if plain >= 15:
                    block += b"\xff" * ((plain - 15) // 255) + bytes([(plain - 15) % 255])
                block += letters
                if length:
                    block += struct.pack("<H", distance)
                    if again >= 15:
                        block += b"\xff" * ((again - 15) // 255) + bytes([(again - 15) % 255])
            mark = 0
            if len(block) >= end - at:
                block, mark = part[at:end], 1 << 31
            out += struct.pack("<I", len(block) | mark) + block + (struct.pack("<I", xxh32(block)) if summed else b"")
            at = end
        out += bytes(4) + (struct.pack("<I", xxh32(part)) if whole else b"")
    return out


def snappy(r, data):
    def block(part):
        out, size = b"", len(part)
        while size > 127:
            out += bytes([128 | size & 127])
            size >>= 7
        out += bytes([size])
        for letters, length, distance in repeats(r, part, 0, len(part), 0, 4, 1 << 20):
            n = len(letters) - 1
            if n >= 0:
                wide = 0 if n < 60 and r.random() < 0.9 else r.randrange(max(1, (n.bit_length() + 7) // 8), 5)
                out += (bytes([n << 2]) if wide == 0 else bytes([(59 + wide) << 2]) + n.to_bytes(wide, "little")) + letters
            while length:
                if 4 <= length <= 11 and distance < 2048:
                    out += bytes([1 | (length - 4) << 2 | distance >> 8 << 5, distance & 255])
                    break
                some = min(length, 64, r.choice([64, 64, 5]))
                out += bytes([2 | some - 1 << 2]) + struct.pack("<H", distance) if distance < 65536 and r.random() < 0.8 else bytes([3 | some - 1 << 2]) + struct.pack("<I", distance)
                length -= some
        return out
    if r.random() < 0.5:
        return block(data)
    out = b"\x82SNAPPY\0" + struct.pack(">II", 1, 1)
    for part in cut(r, data, r.choice([1, 2, 5])) if data else []:
        packed = block(part)
        out += struct.pack(">I", len(packed)) + packed
    return out


def cut(r, data, count):
    places = sorted(r.randrange(len(data) + 1) for _ in range(count - 1))
    return [data[a:b] for a, b in zip([0] + places, places + [len(data)])]


def packed_zstd(r, data):
    out = b""
    for part in cut(r, data, r.choice([1, 1, 1, 3])):
        if r.random() < 0.1:
            out += struct.pack("<II", 0x184D2A50 + r.randrange(16), 5) + b"other"
        level = r.choice([-7, -1, 1, 3, 6, 12, 19, 22])
        if zstd:
            p = zstd.CompressionParameter
            options = {p.compression_level: level, p.checksum_flag: r.randrange(2), p.content_size_flag: r.randrange(2)}
            if r.random() < 0.3:
                options[p.window_log] = r.randrange(10, 22)
            if r.random() < 0.3:
                options[p.enable_long_distance_matching] = 1
            if r.random() < 0.5:
                out += zstd.compress(part, options=options)
            else:
                # In pieces, whose blocks end anywhere
                packer = zstd.ZstdCompressor(options=options)
                for piece in cut(r, part, r.choice([1, 3, 10])):
                    out += packer.compress(piece, r.choice([packer.CONTINUE, packer.FLUSH_BLOCK]))
                out += packer.flush()
        else:
            command = ["zstd", "-c", "-q", "--check" if r.random() < 0.5 else "--no-check"] + (["--fast=5"] if level < 0 else ["--ultra", "-%d" % level])
            out += subprocess.run(command, input=part, capture_output=True, check=True).stdout
    return out


def text(r, size):
    kind = r.randrange(6)
    if kind == 0:
        return r.randbytes(size)
    if kind == 1:
        return bytes([r.randrange(256)]) * size
    if kind == 2:
        letters = bytes(r.randrange(256) for _ in range(r.choice([2, 5, 60])))
        return bytes(r.choices(letters, k=size))
    if kind == 3:
        # Letters whose frequency falls off quickly
        return bytes(min(255, int(r.expovariate(0.08))) for _ in range(size))
    words = [r.randbytes(r.randrange(1, 12)) if kind == 5 else ("%x" % r.randrange(1 << 40)).encode() for _ in range(200)]
    out = b""
    while len(out) < size:
        out += b"".join(r.choices(words, weights=range(1, 201), k=100)) + b"-" * r.choice([0, 1, 3, 300])
    return out[:size]


def damaged(r, data):
    data = bytearray(data)
    for _ in range(r.choice([1, 1, 2, 5])):
        if not data:
            break
        at = r.randrange(len(data)) if r.random() < 0.5 else r.randrange(min(len(data), 60))
        what = r.randrange(5)
        if what == 0:
            data[at] = r.randrange(256)
        elif what == 1:
            data[at] ^= 1 << r.randrange(8)
        elif what == 2:
            del data[at:at + r.randrange(1, 5)]
        elif what == 3:
            data[at:at] = r.randbytes(r.randrange(1, 5))
        else:
            del data[at:]
    return bytes(data)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--compiler", default=str(HERE.parent / "duoryn"))
    options = p.parse_args()
    counts = collections.Counter()
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "app.duo"
        source.write_text(SOURCE)
        built = subprocess.run([options.compiler, "build", str(source), "-o", str(Path(folder) / "app")], capture_output=True, text=True)
        if built.returncode:
            sys.exit(built.stdout + built.stderr)
        program = subprocess.Popen([str(Path(folder) / "app")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

        def ask(kind, data, most):
            program.stdin.write(json.dumps({"kind": kind, "data": base64.b64encode(data).decode(), "most": most}) + "\n")
            program.stdin.flush()
            line = program.stdout.readline()
            if not line:
                Path("unpack-failure.bin").write_bytes(data)
                sys.exit("seed %d, run %d: the program ended with %s for %s, see unpack-failure.bin" % (options.seed, n, program.wait(5), kind))
            answer = json.loads(line)
            return base64.b64decode(answer["data"]), answer["problem"]

        end, n = time.time() + options.seconds, 0
        while time.time() < end:
            r = random.Random(options.seed * 1000000 + n)
            data = text(r, r.choice([0, 1, 2, 7, 50, 300, 1000, 5000, 70000, 140000, 400000 if r.random() < 0.3 else 20]) + r.randrange(20))
            kind = r.choice(["zstd", "zstd", "lz4", "snappy"])
            packed = {"zstd": packed_zstd, "lz4": lz4, "snappy": snappy}[kind](r, data)
            most = r.choice([len(data), len(data) + 1, 10000000])
            found, problem = ask(kind, packed, most)
            if problem or found != data:
                Path("unpack-failure.bin").write_bytes(packed)
                sys.exit("seed %d, run %d: %s of %d bytes gave %d bytes, %r, see unpack-failure.bin" % (options.seed, n, kind, len(data), len(found), problem))
            counts[kind] += 1
            if data and ask(kind, packed, r.randrange(len(data)))[1] == "":
                sys.exit("seed %d, run %d: %s gave more than it was allowed" % (options.seed, n, kind))
            for _ in range(5):
                bad = damaged(r, packed)
                found, problem = ask(kind, bad, 10000000)
                counts["damaged"] += 1
                counts["found"] += problem != ""
                if kind != "zstd" or not zstd:
                    continue
                try:
                    right = zstd.decompress(bad) if bad else None
                except zstd.ZstdError:
                    right = None
                place = int(problem.split()[-1]) if problem.startswith("the packed data is damaged") else 0
                if bad[place - 3:place] in (b"\4\0\0", b"\5\0\0"):
                    # The reference takes a packed block without a single byte, which the standard does not have.
                    continue
                if problem == "" and right is None:
                    counts["only here"] += 1
                if right is not None and len(right) <= 10000000 and (right == data if problem else found != right):
                    Path("unpack-failure.bin").write_bytes(bad)
                    sys.exit("seed %d, run %d: the reference reads %d bytes, the program found %d and %r, see unpack-failure.bin" % (options.seed, n, len(right), len(found), problem))
            n += 1
        program.stdin.close()
        program.wait(10)
    print("%d runs, 0 failed: %s" % (n, ", ".join("%s %d" % item for item in sorted(counts.items()))))


if __name__ == "__main__":
    main()
