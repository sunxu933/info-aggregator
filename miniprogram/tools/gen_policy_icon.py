"""Generate WeChat tabbar PNG icons (81x81) without PIL - pure zlib PNG.

Shapes rendered on an RGBA canvas:
  home: house (roof triangle + body) | discover: compass circle + needle
  top20: podium bars | profile: head circle + shoulders
Colors: normal #94A3B8, active #E63946 (媒体红).
"""
import math
import os
import struct
import zlib

SIZE = 81
NORMAL = (148, 163, 184, 255)   # #94A3B8
ACTIVE = (230, 57, 70, 255)     # #E63946
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "assets", "tabbar")


def canvas():
    return [[(0, 0, 0, 0)] * SIZE for _ in range(SIZE)]


def fill_round_rect(c, x0, y0, x1, y1, r, col):
    for y in range(int(y0), int(y1) + 1):
        for x in range(int(x0), int(x1) + 1):
            if x < x0 + r and y < y0 + r and (x0 + r - x) ** 2 + (y0 + r - y) ** 2 > r * r:
                continue
            if x > x1 - r and y < y0 + r and (x - (x1 - r)) ** 2 + (y0 + r - y) ** 2 > r * r:
                continue
            if x < x0 + r and y > y1 - r and (x0 + r - x) ** 2 + (y - (y1 - r)) ** 2 > r * r:
                continue
            if x > x1 - r and y > y1 - r and (x - (x1 - r)) ** 2 + (y - (y1 - r)) ** 2 > r * r:
                continue
            c[y][x] = col


def fill_circle(c, cx, cy, r, col):
    for y in range(int(cy - r), int(cy + r) + 1):
        for x in range(int(cx - r), int(cx + r) + 1):
            if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                if 0 <= x < SIZE and 0 <= y < SIZE:
                    c[y][x] = col


def fill_poly(c, pts, col):
    n = len(pts)
    for y in range(SIZE):
        xs = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if y1 <= y < y2 or y2 <= y < y1:
                xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            for x in range(int(math.ceil(xs[i])), int(math.floor(xs[i + 1])) + 1):
                if 0 <= x < SIZE:
                    c[y][x] = col


def write_png(c, path):
    raw = b""
    for y in range(SIZE):
        raw += b"\x00" + b"".join(struct.pack("4B", *c[y][x]) for x in range(SIZE))

    def chunk(tag, data):
        piece = tag + data
        return struct.pack(">I", len(data)) + piece + struct.pack(">I", zlib.crc32(piece) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)


def icon_home(color):
    c = canvas()
    fill_poly(c, [(40, 12), (70, 38), (11, 38)], color)
    fill_round_rect(c, 18, 36, 63, 68, 4, color)
    # 门（镂空）
    for y in range(48, 69):
        for x in range(35, 47):
            c[y][x] = (0, 0, 0, 0)
    return c


def icon_discover(color):
    c = canvas()
    fill_circle(c, 40, 40, 29, color)
    for y in range(SIZE):
        for x in range(SIZE):
            if (x - 40) ** 2 + (y - 40) ** 2 <= 22 ** 2:
                c[y][x] = (0, 0, 0, 0)
    fill_poly(c, [(52, 28), (44, 44), (28, 52), (36, 36)], color)
    return c


def icon_top20(color):
    c = canvas()
    fill_round_rect(c, 10, 44, 26, 69, 3, color)
    fill_round_rect(c, 33, 26, 49, 69, 3, color)
    fill_round_rect(c, 56, 36, 72, 69, 3, color)
    return c


def icon_profile(color):
    c = canvas()
    fill_circle(c, 40, 27, 15, color)
    fill_round_rect(c, 14, 48, 67, 74, 16, color)
    return c


def main():
    icons = {"home": icon_home, "discover": icon_discover, "top20": icon_top20, "profile": icon_profile}
    for name, fn in icons.items():
        write_png(fn(NORMAL), os.path.join(OUT_DIR, f"{name}.png"))
        write_png(fn(ACTIVE), os.path.join(OUT_DIR, f"{name}-active.png"))
        print("generated", name)


main()


def icon_policy(color):
    c = canvas()
    # 文件纸张
    fill_round_rect(c, 22, 12, 59, 69, 4, color)
    # 右上折角镂空
    for y in range(12, 30):
        for x in range(45, 60):
            if (x - 45) + (y - 12) < 15:
                c[y][x] = (0, 0, 0, 0)
    # 文字横线镂空
    for y in (28, 38, 48):
        for x in range(30, 52):
            c[y][x] = (0, 0, 0, 0)
    return c


ICONS_EXT = {"policy": icon_policy}
for _name, _fn in ICONS_EXT.items():
    write_png(_fn(NORMAL), os.path.join(OUT_DIR, f"{_name}.png"))
    write_png(_fn(ACTIVE), os.path.join(OUT_DIR, f"{_name}-active.png"))
    print("generated", _name)
