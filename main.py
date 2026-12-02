#!/usr/bin/env python3
"""Cutest Kitten Picture Showdown - entry.

Program Python stdlib-only yang menggambar satu gambar anak kucing oranye
yang menggemaskan sedang duduk di dalam keranjang anyaman, lalu
menyimpannya sebagai PNG 1024x1024 ke /output/entry.png.

Tidak ada dependensi eksternal: PNG ditulis sendiri (chunk IHDR/IDAT/IEND,
kompresi zlib) dan semua bentuk digambar prosedural piksel demi piksel
dengan anti-aliasing tepi.
"""

import math
import os
import struct
import zlib

W = 1024
H = 1024
OUT = "/output/entry.png"

# --- Palet ---
ORANGE = (245, 165, 74)       # bulu utama
ORANGE_DARK = (214, 128, 48)  # belang
CREAM = (255, 224, 178)       # perut / pipi terang
WHITE = (255, 255, 255)
GREEN = (110, 170, 100)       # iris mata
PUPIL = (35, 35, 35)
NOSE = (235, 120, 130)
MOUTH = (120, 70, 50)
PINK_IN = (255, 170, 180)    # dalam telinga
BASKET = (176, 124, 72)       # anyaman keranjang
BASKET_DARK = (140, 92, 50)


def clamp(v, lo=0.0, hi=1.0):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def lerp(a, b, t):
    return a + (b - a) * t


class Canvas:
    """Kanvas RGB 8-bit dengan blending alpha sederhana."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.buf = bytearray(w * h * 3)

    def blend(self, x, y, color, a):
        if a <= 0.0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        i = (y * self.w + x) * 3
        buf = self.buf
        if a >= 1.0:
            buf[i] = color[0]
            buf[i + 1] = color[1]
            buf[i + 2] = color[2]
            return
        buf[i] = int(buf[i] + (color[0] - buf[i]) * a + 0.5)
        buf[i + 1] = int(buf[i + 1] + (color[1] - buf[i + 1]) * a + 0.5)
        buf[i + 2] = int(buf[i + 2] + (color[2] - buf[i + 2]) * a + 0.5)


def vgrad(cv, top, bottom):
    """Isi kanvas dengan gradient vertikal (cepat, per baris)."""
    w, h = cv.w, cv.h
    buf = cv.buf
    for y in range(h):
        t = y / (h - 1)
        r = int(lerp(top[0], bottom[0], t) + 0.5)
        g = int(lerp(top[1], bottom[1], t) + 0.5)
        b = int(lerp(top[2], bottom[2], t) + 0.5)
        buf[y * w * 3:(y + 1) * w * 3] = bytes((r, g, b)) * w


def ellipse(cv, cx, cy, rx, ry, color, alpha=1.0):
    """Elips terisi dengan anti-aliasing tepi (coverage analitik)."""
    buf = cv.buf
    w, h = cv.w, cv.h
    x0 = max(0, int(cx - rx - 1))
    x1 = min(w - 1, int(cx + rx + 1))
    y0 = max(0, int(cy - ry - 1))
    y1 = min(h - 1, int(cy + ry + 1))
    inv_rx = 1.0 / rx
    inv_ry = 1.0 / ry
    edge = 0.5 / min(rx, ry)
    cr, cg, cb = color
    for y in range(y0, y1 + 1):
        dy = (y - cy) * inv_ry
        row = y * w
        for x in range(x0, x1 + 1):
            dx = (x - cx) * inv_rx
            q = math.sqrt(dx * dx + dy * dy)
            if q >= 1.0 + edge:
                continue
            if q <= 1.0 - edge:
                cov = 1.0
            else:
                cov = clamp((1.0 + edge - q) / (2.0 * edge))
            a = alpha * cov
            if a <= 0.0:
                continue
            i = (row + x) * 3
            if a >= 1.0:
                buf[i] = cr
                buf[i + 1] = cg
                buf[i + 2] = cb
            else:
                buf[i] = int(buf[i] + (cr - buf[i]) * a + 0.5)
                buf[i + 1] = int(buf[i + 1] + (cg - buf[i + 1]) * a + 0.5)
                buf[i + 2] = int(buf[i + 2] + (cb - buf[i + 2]) * a + 0.5)


def circle(cv, cx, cy, r, color, alpha=1.0):
    ellipse(cv, cx, cy, r, r, color, alpha)


def _point_in_poly(px, py, pts):
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > py) != (yj > py)) and \
                (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def poly(cv, pts, color, alpha=1.0):
    """Poligon terisi, anti-aliasing via supersampling 2x2."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0 = max(0, int(min(xs)) - 1)
    x1 = min(cv.w - 1, int(max(xs)) + 1)
    y0 = max(0, int(min(ys)) - 1)
    y1 = min(cv.h - 1, int(max(ys)) + 1)
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            hits = 0
            for sy in (0.25, 0.75):
                for sx in (0.25, 0.75):
                    if _point_in_poly(x + sx, y + sy, pts):
                        hits += 1
            if hits:
                cv.blend(x, y, color, alpha * hits / 4.0)


def thick_line(cv, x1, y1, x2, y2, width, color, alpha=1.0):
    """Garis tebal dengan ujung membulat (jarak titik-ke-segmen)."""
    hw = width / 2.0
    x0 = max(0, int(min(x1, x2) - hw - 1))
    x1b = min(cv.w - 1, int(max(x1, x2) + hw + 1))
    y0 = max(0, int(min(y1, y2) - hw - 1))
    y1b = min(cv.h - 1, int(max(y1, y2) + hw + 1))
    dx = x2 - x1
    dy = y2 - y1
    seg2 = dx * dx + dy * dy
    for y in range(y0, y1b + 1):
        for x in range(x0, x1b + 1):
            if seg2 == 0:
                d = math.hypot(x - x1, y - y1)
            else:
                t = clamp(((x - x1) * dx + (y - y1) * dy) / seg2)
                px = x1 + t * dx
                py = y1 + t * dy
                d = math.hypot(x - px, y - py)
            cov = clamp(hw + 0.5 - d)
            if cov > 0:
                cv.blend(x, y, color, alpha * cov)


def thick_polyline(cv, pts, width, color, alpha=1.0):
    for i in range(len(pts) - 1):
        thick_line(cv, pts[i][0], pts[i][1],
                   pts[i + 1][0], pts[i + 1][1], width, color, alpha)
    for (x, y) in pts:
        circle(cv, x, y, width / 2.0, color, alpha)


def heart(cv, cx, cy, s, color, alpha=1.0):
    """Hati dari dua lingkaran + satu segitiga."""
    circle(cv, cx - s * 0.32, cy - s * 0.18, s * 0.38, color, alpha)
    circle(cv, cx + s * 0.32, cy - s * 0.18, s * 0.38, color, alpha)
    poly(cv, [(cx - s * 0.62, cy - s * 0.05),
              (cx + s * 0.62, cy - s * 0.05),
              (cx, cy + s * 0.75)], color, alpha)


def sparkle(cv, cx, cy, s, color, alpha=1.0):
    """Bintang empat ujung (kilau)."""
    k = 0.28
    poly(cv, [
        (cx, cy - s), (cx + s * k, cy - s * k), (cx + s, cy),
        (cx + s * k, cy + s * k), (cx, cy + s), (cx - s * k, cy + s * k),
        (cx - s, cy), (cx - s * k, cy - s * k),
    ], color, alpha)


# --- PNG writer (stdlib saja: struct + zlib) ---

def _chunk(typ, data):
    out = struct.pack(">I", len(data)) + typ + data
    out += struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)
    return out


def write_png(cv, path):
    raw = bytearray()
    w, h = cv.w, cv.h
    buf = cv.buf
    for y in range(h):
        raw.append(0)  # filter None per baris
        raw += buf[y * w * 3:(y + 1) * w * 3]
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += _chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)


def draw_scene(cv):
    # Latar: gradient krem hangat
    vgrad(cv, (255, 244, 226), (255, 222, 176))

    # Bokeh lembut di latar
    circle(cv, 180, 220, 90, (255, 255, 255), 0.18)
    circle(cv, 850, 300, 110, (255, 205, 210), 0.22)
    circle(cv, 780, 130, 60, (255, 236, 179), 0.25)
    circle(cv, 120, 480, 70, (255, 205, 210), 0.18)
    circle(cv, 900, 600, 80, (255, 255, 255), 0.15)

    # Kilau kecil
    sparkle(cv, 200, 180, 16, (255, 215, 130), 0.95)
    sparkle(cv, 830, 150, 13, (255, 215, 130), 0.95)
    sparkle(cv, 880, 560, 11, (255, 255, 255), 0.9)
    sparkle(cv, 150, 620, 11, (255, 255, 255), 0.9)

    # Karpet oval di bawah
    ellipse(cv, 512, 930, 380, 70, (255, 205, 170), 1.0)
    ellipse(cv, 512, 925, 330, 55, (255, 220, 195), 1.0)

    # Keranjang belakang (badan kucing akan menutup bagian tengahnya)
    ellipse(cv, 512, 850, 320, 150, BASKET, 1.0)

    # --- Ekor (di belakang badan, menjulur ke kanan atas) ---
    thick_polyline(cv, [(700, 830), (790, 800), (850, 720), (860, 620)],
                   46, ORANGE, 1.0)
    circle(cv, 860, 615, 24, CREAM, 1.0)  # ujung ekor terang

    # --- Badan + perut terang ---
    ellipse(cv, 512, 770, 230, 185, ORANGE, 1.0)
    ellipse(cv, 512, 800, 150, 130, CREAM, 1.0)
    # Belang di badan
    thick_line(cv, 380, 640, 430, 700, 12, ORANGE_DARK, 0.85)
    thick_line(cv, 644, 640, 594, 700, 12, ORANGE_DARK, 0.85)

    # --- Telinga (sebelum kepala, supaya pangkalnya tertutup) ---
    poly(cv, [(352, 330), (392, 190), (478, 300)], ORANGE, 1.0)
    poly(cv, [(672, 330), (632, 190), (546, 300)], ORANGE, 1.0)
    poly(cv, [(382, 305), (402, 225), (448, 290)], PINK_IN, 1.0)
    poly(cv, [(642, 305), (622, 225), (576, 290)], PINK_IN, 1.0)

    # --- Kepala ---
    circle(cv, 512, 430, 210, ORANGE, 1.0)
    # Pipi terang
    circle(cv, 400, 520, 62, CREAM, 0.9)
    circle(cv, 624, 520, 62, CREAM, 0.9)
    # Belang di dahi
    thick_line(cv, 512, 232, 512, 300, 14, ORANGE_DARK, 0.9)
    thick_line(cv, 452, 240, 470, 305, 12, ORANGE_DARK, 0.85)
    thick_line(cv, 572, 240, 554, 305, 12, ORANGE_DARK, 0.85)

    # --- Mata besar berbinar (kunci keimutan) ---
    for ex in (440, 584):
        circle(cv, ex, 420, 54, WHITE, 1.0)
        circle(cv, ex, 424, 38, GREEN, 1.0)
        ellipse(cv, ex, 424, 15, 28, PUPIL, 1.0)
        circle(cv, ex - 13, 408, 12, WHITE, 1.0)
        circle(cv, ex + 12, 436, 6, WHITE, 0.9)

    # --- Hidung & mulut mungil ---
    poly(cv, [(492, 498), (532, 498), (512, 522)], NOSE, 1.0)
    thick_line(cv, 512, 522, 512, 540, 6, MOUTH, 1.0)
    thick_polyline(cv, [(512, 540), (496, 556), (478, 552)], 6, MOUTH, 1.0)
    thick_polyline(cv, [(512, 540), (528, 556), (546, 552)], 6, MOUTH, 1.0)

    # --- Kumis ---
    for (x1, y1, x2, y2) in [
        (392, 500, 268, 470), (392, 520, 272, 520), (392, 540, 276, 570),
        (632, 500, 756, 470), (632, 520, 752, 520), (632, 540, 748, 570),
    ]:
        thick_line(cv, x1, y1, x2, y2, 4, (250, 248, 245), 0.9)

    # Bibir keranjang depan (menutupi bawah badan kucing)
    ellipse(cv, 512, 900, 330, 78, BASKET_DARK, 1.0)
    ellipse(cv, 512, 890, 300, 60, BASKET, 1.0)
    # Anyaman vertikal pada bibir keranjang
    for x in range(230, 800, 45):
        thick_line(cv, x, 872, x, 928, 5, BASKET_DARK, 0.8)

    # --- Cakar depan bertumpu di bibir keranjang ---
    ellipse(cv, 442, 878, 58, 42, ORANGE, 1.0)
    ellipse(cv, 582, 878, 58, 42, ORANGE, 1.0)
    ellipse(cv, 442, 892, 34, 22, CREAM, 1.0)
    ellipse(cv, 582, 892, 34, 22, CREAM, 1.0)
    # Jari-jari mungil
    for cx in (442, 582):
        for dx in (-18, 0, 18):
            thick_line(cv, cx + dx, 872, cx + dx, 896, 4, ORANGE_DARK, 0.7)

    # Hati-hati kecil melayang di sekitar kepala
    heart(cv, 250, 300, 42, (255, 130, 150), 0.95)
    heart(cv, 780, 260, 34, (255, 170, 190), 0.95)
    heart(cv, 830, 430, 26, (255, 130, 150), 0.9)


def main():
    cv = Canvas(W, H)
    draw_scene(cv)
    write_png(cv, OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
