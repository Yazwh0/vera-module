"""Convert a tb_frame PPM to PNG, and optionally compare it with a reference PNG.

    python frame.py sim.ppm sim.png [reference.png diff.png]

Uses only the standard library. Channels are 4-bit in the PPM and scaled to
8-bit by multiplying by 17, as VERA's DAC does. The diff image shows matching
pixels dimmed and differing pixels in magenta.
"""
import struct
import sys
import zlib


def read_ppm(path):
    with open(path) as f:
        tokens = f.read().split()
    assert tokens[0] == "P3"
    w, h, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    vals = [int(t) * 255 // maxval for t in tokens[4:4 + w * h * 3]]
    return w, h, [tuple(vals[i:i + 3]) for i in range(0, len(vals), 3)]


def write_png(path, w, h, pixels):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for r, g, b in pixels[y * w:(y + 1) * w]:
            raw += bytes((r, g, b))

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
        f.write(chunk(b"IEND", b""))


def read_png(path):
    with open(path, "rb") as f:
        data = f.read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat = 8, b""
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and ctype in (2, 6), "only 8-bit RGB/RGBA PNGs"
            bpp = 3 if ctype == 2 else 4
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = w * bpp
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        ftype, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if ftype == 1:
                line[x] = (line[x] + a) & 255
            elif ftype == 2:
                line[x] = (line[x] + b) & 255
            elif ftype == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    pixels = [tuple(row[x * bpp:x * bpp + 3]) for row in rows for x in range(w)]
    return w, h, pixels


def main():
    w, h, sim = read_ppm(sys.argv[1])
    write_png(sys.argv[2], w, h, sim)
    print(f"wrote {sys.argv[2]} ({w}x{h})")

    if len(sys.argv) < 5:
        return 0

    rw, rh, ref = read_png(sys.argv[3])
    if (rw, rh) != (w, h):
        print(f"reference is {rw}x{rh}, sim is {w}x{h}")
        return 1

    diff, bad = [], 0
    first = None
    for i, (s, r) in enumerate(zip(sim, ref)):
        if s == r:
            diff.append(tuple(v // 3 for v in s))
        else:
            bad += 1
            first = first or (i % w, i // w, s, r)
            diff.append((255, 0, 255))
    write_png(sys.argv[4], w, h, diff)

    if bad:
        x, y, s, r = first
        print(f"{bad} of {w * h} pixels differ; first at ({x},{y}): sim {s}, reference {r}")
        print(f"diff written to {sys.argv[4]}")
        return 1
    print("frame matches the reference")
    return 0


if __name__ == "__main__":
    sys.exit(main())
