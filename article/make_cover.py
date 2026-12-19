#!/usr/bin/env python3
"""Cover: the same four-agent loop twice, as a blueprint and then built.

Textless. Writes devto (1376x578) and builder (1200x675) covers named by a hash of the bytes.

usage: python3 article/make_cover.py
"""

import hashlib
import io
import math
from pathlib import Path

from PIL import Image, ImageDraw

SURFACE = (26, 26, 25)
PAPER = (236, 233, 226)
SHEET = (24, 62, 112)
GRID = (36, 78, 132)
LINE = (176, 206, 240)
BLUE = (57, 135, 229)
ORANGE = (217, 89, 38)
GREEN = (74, 160, 110)
MUTED = (128, 127, 120)
S = 2
HERE = Path(__file__).resolve().parent


def robot(d, cx, cy, r, colour, built):
    """A round-cornered head with an antenna and two eyes, outlined or solid."""
    box = (cx - r, cy - r * 0.78, cx + r, cy + r * 0.78)
    w = max(2, int(r * 0.09))
    pen = PAPER if built else LINE
    d.line((cx, cy - r * 0.78, cx, cy - r * 1.15), fill=pen, width=w)
    d.ellipse((cx - r * 0.13, cy - r * 1.38, cx + r * 0.13, cy - r * 1.12), fill=pen if built else None, outline=pen, width=w)
    d.rounded_rectangle(box, radius=r * 0.36, fill=colour if built else None, outline=None if built else LINE, width=w)
    for sx in (-0.4, 0.4):
        e = (cx + sx * r - r * 0.17, cy - r * 0.2, cx + sx * r + r * 0.17, cy + r * 0.14)
        d.ellipse(e, fill=PAPER if built else None, outline=None if built else LINE, width=w)


def arrow_head(d, x, y, ang, size, colour):
    pts = [(x + size * math.cos(ang + a), y + size * math.sin(ang + a)) for a in (0, 2.4, -2.4)]
    d.polygon(pts, fill=colour)


def loop(d, cx, cy, u, built):
    """Two agents on a ring, then an arrow out to the third and its finished page."""
    ring = u * 1.25
    pen = ORANGE if built else LINE
    w = int(u * (0.2 if built else 0.07))
    box = (cx - ring, cy - ring, cx + ring, cy + ring)
    if built:
        d.arc(box, 205, 318, fill=pen, width=w)
        d.arc(box, 25, 138, fill=pen, width=w)
    else:
        for a in [*range(212, 316, 13), *range(32, 136, 13)]:
            d.arc(box, a, a + 7, fill=pen, width=w)
    m = ring - w / 2
    for deg in (321, 141):
        a = math.radians(deg)
        arrow_head(d, cx + m * math.cos(a), cy + m * math.sin(a), a + math.pi / 2, u * 0.3, pen)
    robot(d, cx - ring, cy, u * 0.6, BLUE, built)
    robot(d, cx + ring, cy, u * 0.6, ORANGE, built)
    x0, x1 = cx + ring + u * 0.8, cx + ring + u * 1.4
    d.line((x0, cy, x1, cy), fill=pen if not built else PAPER, width=w if not built else int(u * 0.1))
    arrow_head(d, x1, cy, 0, u * 0.22, pen if not built else PAPER)
    robot(d, cx + ring + u * 2.3, cy, u * 0.6, GREEN, built)


def draw(w, h):
    W, H = w * S, h * S
    img = Image.new("RGB", (W, H), SURFACE)
    d = ImageDraw.Draw(img)
    u = W * 0.062
    mid = W * 0.5
    sheet = (W * 0.04, H * 0.14, mid - W * 0.03, H * 0.86)
    d.rounded_rectangle(sheet, radius=u * 0.15, fill=SHEET)
    step = u * 0.5
    x = sheet[0] + step
    while x < sheet[2] - 2:
        d.line((x, sheet[1], x, sheet[3]), fill=GRID, width=S)
        x += step
    y = sheet[1] + step
    while y < sheet[3] - 2:
        d.line((sheet[0], y, sheet[2], y), fill=GRID, width=S)
        y += step
    span = 1.85 + 3.55 + 0.6
    for left, right, built in ((sheet[0], sheet[2], False), (mid + W * 0.03, W * 0.96, True)):
        cx = (left + right) / 2 - u * (span / 2 - 1.85)
        loop(d, cx, H * 0.52, u, built)
    # arrow from the sheet to the built loop
    d.line((mid - W * 0.018, H * 0.52, mid + W * 0.008, H * 0.52), fill=PAPER, width=int(u * 0.14))
    arrow_head(d, mid + W * 0.01, H * 0.52, 0, u * 0.28, PAPER)
    return img.resize((w, h), Image.LANCZOS)


for name, size in (("devto-cover", (1376, 578)), ("builder-cover", (1200, 675))):
    buf = io.BytesIO()
    draw(*size).save(buf, "JPEG", quality=92)
    out = HERE / f"{name}.{hashlib.sha256(buf.getvalue()).hexdigest()[:8]}.jpg"
    out.write_bytes(buf.getvalue())
    print(out.name)
