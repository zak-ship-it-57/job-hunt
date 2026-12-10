"""Draws icon.ico (gold briefcase on a navy tile) with the standard library. Run once: python make_icon.py"""
import struct, zlib

NAVY, GOLD = (31, 42, 55), (217, 180, 74)

def rrect(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x <= x1 and y0 <= y <= y1): return False
    cx, cy = min(max(x, x0 + r), x1 - r), min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r

def color(x, y):
    """Colour at (x, y) in 0..1, or None outside the tile."""
    if not rrect(x, y, 0.02, 0.02, 0.98, 0.98, 0.2): return None
    handle = rrect(x, y, 0.36, 0.2, 0.64, 0.45, 0.05) and not rrect(x, y, 0.42, 0.26, 0.58, 0.45, 0.02)
    body = rrect(x, y, 0.17, 0.36, 0.83, 0.79, 0.07)
    if body and (0.545 <= y <= 0.585) and not (0.45 <= x <= 0.55): return NAVY
    return GOLD if handle or body else NAVY

def png(n):
    ss, rows = 4, []
    for py in range(n):
        row = bytearray([0])
        for px in range(n):
            acc, a = [0, 0, 0], 0
            for sy in range(ss):
                for sx in range(ss):
                    c = color((px + (sx + .5) / ss) / n, (py + (sy + .5) / ss) / n)
                    if c: a += 1; acc = [acc[i] + c[i] for i in range(3)]
            row += bytes([acc[i] // a for i in range(3)] + [255 * a // (ss * ss)] if a else [0, 0, 0, 0])
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")

sizes = [16, 24, 32, 48, 64, 128, 256]
imgs = [png(n) for n in sizes]
out, off = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
for n, d in zip(sizes, imgs):
    out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(d), off); off += len(d)
open("icon.ico", "wb").write(out + b"".join(imgs))
open("icon.png", "wb").write(imgs[-1])
print("icon.ico written")
