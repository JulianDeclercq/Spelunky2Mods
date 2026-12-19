"""Heihachi - full character sheet for Spelunky 2 (Playlunky pack, replaces Au / char_gold).

A fan reskin: a stern old karate master, bald on top, two swept-up grey hair
tufts, thick grey brows and moustache, bare chest, dark hakama, red sash,
bare feet. Everything is made by this script from the game's own sheet
(per-pixel recolour + painted hair strands); no outside art is used. The
original sheet is never changed.

How it works
  1. Recolour, per pixel: Au is one gold, so brightness goes through a skin
     ramp that runs to black (the original shading and line art survive).
     The waist cloth is the same gold, only paler; that picks it out, and its
     distance from the head splits it into sash and hakama.
  2. Head placement: every frame is matched against a few head-pose templates
     (3/4, front, three looking-up steps, back) over shifts and rotations.
     The result is cached in head_placements.json next to this file.
  3. Hair: tufts, brows, moustache and nape hair are painted once per template
     as tapered strands (dark roots, light tips, dark rim), then rotated and
     shifted onto each frame. The near tuft goes over the head, the far one
     under it. The forehead gem and the closed-eye arcs are filled from the
     skin around them.
  4. OVERRIDES holds per-frame hand corrections.
  5. Turkey row, bag, balloon, block and the portrait have their own code.
     Rope, whip, chicks and the ghost icon stay byte-identical.

Commands
  python heihachi.py build --out <file.png> [--previews <folder>] [--replace] [--rematch]
"""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ORIG = Path(r"C:/Program Files (x86)/Steam/steamapps/common/Spelunky 2/Mods/Packs"
            r"/.db/Original/Data/Textures")
CELL = 128
BG = (46, 46, 58, 255)
# The portrait is taller than its 4x4 cells: the head reaches into row 1 and the feet into row 6.
PORTRAIT = (12 * CELL, 2 * CELL - 32, 16 * CELL, 6 * CELL + 32)
P_OY = 32                                 # portrait paint coordinates have y = 0 at row 2's top
SS = 6                                    # supersampling for region masks


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def rgb(h):
    if not isinstance(h, str):
        return tuple(h)
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def to_hsv(a):
    f = a[..., :3].astype(np.float32) / 255.0
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    mx, mn = f.max(-1), f.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-6
    rm = nz & (mx == r)
    gm = nz & (mx == g) & ~rm
    bm = nz & ~rm & ~gm
    h[rm] = ((g - b)[rm] / d[rm]) % 6
    h[gm] = (b - r)[gm] / d[gm] + 2
    h[bm] = (r - g)[bm] / d[bm] + 4
    h *= 60.0
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0)
    return h, s, mx


def ramp(v, stops, lo, hi, toe=1.0):
    """Gradient-map brightness v (HxW) through colour stops; below lo fade to black."""
    st = np.array([rgb(c) for c in stops], np.float32)
    n = len(st) - 1
    t = np.clip((v - lo) / (hi - lo), 0, 1) * n
    i = np.clip(np.floor(t).astype(int), 0, n - 1)
    f = (t - i)[..., None]
    col = st[i] * (1 - f) + st[i + 1] * f
    return col * (np.clip(v / lo, 0, 1) ** toe)[..., None]


def sstep(x, a, b):
    """Soft step: 0 at a, 1 at b (a may be > b)."""
    return np.clip((x - a) / (b - a), 0, 1)


def hue_band(h, lo, hi, soft=6.0):
    """Soft membership of hue (degrees) in [lo, hi]; handles wrap when lo > hi."""
    if lo <= hi:
        return np.minimum(sstep(h, lo - soft, lo), sstep(h, hi + soft, hi))
    return np.maximum(sstep(h, lo - soft, lo), sstep(h, hi + soft, hi))


def shift_or(mask, r=1):
    p = np.pad(mask, r)
    out = np.zeros_like(mask)
    n = mask.shape
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out |= p[dy:dy + n[0], dx:dx + n[1]]
    return out


def erode(mask, r=1):
    return ~shift_or(~mask, r)


def box_blur(arr, r):
    if r <= 0:
        return arr.astype(np.float32)
    p = np.pad(arr.astype(np.float32), r, mode="edge")
    out = np.zeros(arr.shape, np.float32)
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out += p[dy:dy + arr.shape[0], dx:dx + arr.shape[1]]
    return out / (2 * r + 1) ** 2


def components(mask):
    hgt, wid = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        q = deque([(y0, x0)])
        pts = []
        while q:
            y, x = q.popleft()
            pts.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < hgt and 0 <= nx < wid and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        out.append(np.array(pts))
    return out


def fill_holes(mask):
    hgt, wid = mask.shape
    p = np.pad(mask, 1)
    reach = np.zeros_like(p)
    q = deque([(0, 0)])
    reach[0, 0] = True
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < hgt + 2 and 0 <= nx < wid + 2 and not p[ny, nx] and not reach[ny, nx]:
                reach[ny, nx] = True
                q.append((ny, nx))
    return ~reach[1:-1, 1:-1]


class Canvas:
    """Supersampled RGBA layer the size of a frame, for small painted shapes."""

    def __init__(self, shape):
        self.h, self.w = shape[:2]
        self.im = Image.new("RGBA", (self.w * SS, self.h * SS), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def poly(self, pts, col, a=255):
        self.d.polygon([(x * SS, y * SS) for x, y in pts], fill=rgb(col) + (a,))

    def ellipse(self, cx, cy, rx, ry, col, rot=0.0, a=255):
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        pts = []
        for i in range(40):
            t = 2 * math.pi * i / 40
            x, y = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + x * c - y * s, cy + x * s + y * c))
        self.poly(pts, col, a)

    def line(self, pts, col, width, a=255):
        self.d.line([(x * SS, y * SS) for x, y in pts], fill=rgb(col) + (a,),
                    width=max(1, int(round(width * SS))), joint="curve")

    def arr(self):
        return np.array(self.im.resize((self.w, self.h), Image.BOX)).astype(np.float32)


def region(shape, pts):
    """Soft 0..1 mask of a polygon (anti-aliased edge)."""
    c = Canvas(shape)
    c.poly(pts, (255, 255, 255))
    return c.arr()[..., 3] / 255.0


def ell_region(shape, cx, cy, rx, ry, rot=0.0):
    c = Canvas(shape)
    c.ellipse(cx, cy, rx, ry, (255, 255, 255), rot)
    return c.arr()[..., 3] / 255.0


def over(dst, layer, clip=None, shade=None):
    """Composite a painted layer over dst (float RGBA). clip = 0..1 mask (e.g. the
    sprite's own alpha, so paint never leaves the silhouette). shade = HxW
    multiplier so the paint picks up the source shading."""
    la = layer[..., 3:4] / 255.0
    if clip is not None:
        la = la * clip[..., None]
    col = layer[..., :3]
    if shade is not None:
        col = col * shade[..., None]
    dst[..., :3] = dst[..., :3] * (1 - la) + col * la


def under(dst, layer):
    """Put a painted layer behind dst; the alpha grows where the layer shows."""
    da = dst[..., 3:4] / 255.0
    la = layer[..., 3:4] / 255.0
    oa = da + la * (1 - da)
    col = (dst[..., :3] * da + layer[..., :3] * la * (1 - da)) / np.maximum(oa, 1e-6)
    dst[..., :3] = np.where(oa > 0, col, dst[..., :3])
    dst[..., 3:4] = oa * 255.0


def off(pts, dx, dy, k=1.0):
    return [(x * k + dx, y * k + dy) for x, y in pts]


def load_sheet(colour):
    return np.array(Image.open(ORIG / f"char_{colour}.png").convert("RGBA"))


def cell(sheet, r, c):
    return sheet[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL]


def font(size):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default()


def on_bg(arr, scale=1, bg=BG, resample=Image.NEAREST):
    im = Image.fromarray(arr, "RGBA")
    if scale != 1:
        im = im.resize((int(im.width * scale), int(im.height * scale)), resample)
    out = Image.new("RGBA", im.size, bg)
    out.alpha_composite(im)
    return out


def next_free(folder, stem, ext=".png"):
    n = 1
    while (folder / f"{stem}-v{n}{ext}").exists():
        n += 1
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{stem}-v{n}{ext}"


# ----------------------------------------------------------------------------
# Palettes
# ----------------------------------------------------------------------------
SKIN = ("#3e1f0e", "#7d4a2e", "#b0754e", "#d49c72", "#ecc097")     # tanned
HAKAMA = ("#090a11", "#181c2e", "#2b3250", "#47527c")              # dark indigo
SASH = ("#3a090d", "#84181c", "#bd2c29", "#ea634b")                # dark red
FEATHER = ("#3a3f4c", "#868d9c", "#c9ced6", "#f4f6f8")             # grey-white turkey
WOOD = ("#24130a", "#55341b", "#8a5c33", "#bb8a55", "#dfb984")
HAIR = ("#434852", "#727986", "#a9afba", "#d9dde3", "#f8f9fb")     # roots -> tips
HAIR_RIM = "#07070a"
HAIR_SEP = "#2b2e36"

WHIP_CELLS = {(12, c) for c in range(10, 16)}      # redrawn as the EWGF by heihachi_ewgf.py
UNTOUCHED = ({(9, c) for c in range(12, 16)} | {(r, c) for r in (12, 13) for c in range(16)} | {(11, 2)}) - WHIP_CELLS
TURKEY_ROW = 10
ITEMS = {(11, 1): "bag", (11, 3): "balloon", (11, 10): "block"}
TPL_PAD = 64                          # template canvas margin, so tufts can pass the cell edge before clipping
TSS = 4                               # supersampling of the painted hair layers


def in_portrait(r, c):
    return c >= 12 and 1 <= r <= 6


# ----------------------------------------------------------------------------
# Painted hair: strands
# ----------------------------------------------------------------------------
class Paint:
    """Supersampled RGBA canvas in template units (with a margin)."""

    def __init__(self, units, pad, ss):
        self.units, self.pad, self.ss = units, pad, ss
        n = (units + 2 * pad) * ss
        self.im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def _p(self, pts):
        return [((x + self.pad) * self.ss, (y + self.pad) * self.ss) for x, y in pts]

    def poly(self, pts, col, a=255):
        self.d.polygon(self._p(pts), fill=rgb(col) + (a,))

    def line(self, pts, col, width, a=255):
        self.d.line(self._p(pts), fill=rgb(col) + (a,), width=max(1, int(round(width * self.ss))), joint="curve")

    def ellipse(self, cx, cy, rx, ry, col, a=255):
        self.poly([(cx + rx * math.cos(2 * math.pi * i / 36), cy + ry * math.sin(2 * math.pi * i / 36))
                   for i in range(36)], col, a)


def mixc(stops, t):
    st = [rgb(c) for c in stops]
    t = min(max(t, 0.0), 1.0) * (len(st) - 1)
    i = min(int(t), len(st) - 2)
    f = t - i
    return tuple(int(round(st[i][j] * (1 - f) + st[i + 1][j] * f)) for j in range(3))


def strand_geo(p0, c, p1, w, n=28):
    """Centre line + half widths of one tapered, curved strand (quadratic bezier)."""
    out = []
    for i in range(n + 1):
        t = i / n
        x = (1 - t) ** 2 * p0[0] + 2 * t * (1 - t) * c[0] + t * t * p1[0]
        y = (1 - t) ** 2 * p0[1] + 2 * t * (1 - t) * c[1] + t * t * p1[1]
        tx = 2 * (1 - t) * (c[0] - p0[0]) + 2 * t * (p1[0] - c[0])
        ty = 2 * (1 - t) * (c[1] - p0[1]) + 2 * t * (p1[1] - c[1])
        ln = math.hypot(tx, ty) or 1.0
        hw = 0.5 * w * (1 - t) ** 0.8 * (0.62 + 0.38 * min(1.0, t * 5))
        out.append((x, y, -ty / ln, tx / ln, hw, t))
    return out


def strand_poly(geo, grow=0.0, side=0.0, frac=1.0):
    a = [(x + nx * (hw * (side + frac) + grow), y + ny * (hw * (side + frac) + grow)) for x, y, nx, ny, hw, t in geo]
    b = [(x + nx * (hw * (side - frac) - grow), y + ny * (hw * (side - frac) - grow)) for x, y, nx, ny, hw, t in geo]
    return a + b[::-1]


def paint_strands(pc, strands, rim=2.2, sep=0.7, lo=0.0, hi=1.0, light=(-0.5, -0.8), fibres=2):
    """strands = [(root, ctrl, tip, width), ...], painted back to front.
    A black rim under everything (the sprite's outline), a thin dark separation
    line per strand, then each strand as a root-dark to tip-light gradient with
    a lighter stroke on the side facing the light and a darker one opposite."""
    geos = [strand_geo(p0, c, p1, w) for p0, c, p1, w in strands]
    if rim > 0:
        for g in geos:
            pl = strand_poly(g, grow=rim)
            pc.poly(pl, HAIR_RIM)
            tipx, tipy = g[-1][0], g[-1][1]
            pc.ellipse(tipx, tipy, rim * 0.9, rim * 0.9, HAIR_RIM)
    for g in geos:
        pc.poly(strand_poly(g, grow=sep), HAIR_SEP)
        for i in range(len(g) - 1):
            x0, y0, nx0, ny0, h0, t0 = g[i]
            x1, y1, nx1, ny1, h1, t1 = g[i + 1]
            t = lo + (hi - lo) * ((t0 + t1) / 2) ** 0.85
            lit = 1.0 if (nx0 * light[0] + ny0 * light[1]) > 0 else -1.0
            quad = lambda s0, s1: [(x0 + nx0 * h0 * s0, y0 + ny0 * h0 * s0), (x1 + nx1 * h1 * s0, y1 + ny1 * h1 * s0),
                                   (x1 + nx1 * h1 * s1, y1 + ny1 * h1 * s1), (x0 + nx0 * h0 * s1, y0 + ny0 * h0 * s1)]
            pc.poly(quad(-1.0, 1.0), mixc(HAIR, t))
            pc.poly(quad(lit * 0.30, lit * 0.95), mixc(HAIR, t + 0.16))            # lit side
            pc.poly(quad(-lit * 0.40, -lit * 1.0), mixc(HAIR, t - 0.20))           # shade side
        # fibres: thin streaks along the strand, alternately lighter and darker, so it reads as hair
        for j in range(fibres):
            off_ = -0.78 + 1.56 * (j + 0.5) / fibres
            tone = 0.20 if j % 2 == 0 else -0.24
            for i in range(2, len(g) - 3):
                x0, y0, nx0, ny0, h0, t0 = g[i]
                x1, y1, nx1, ny1, h1, t1 = g[i + 1]
                t = lo + (hi - lo) * ((t0 + t1) / 2) ** 0.85
                a_, b_ = off_ - 0.10, off_ + 0.10
                pc.poly([(x0 + nx0 * h0 * a_, y0 + ny0 * h0 * a_), (x1 + nx1 * h1 * a_, y1 + ny1 * h1 * a_),
                         (x1 + nx1 * h1 * b_, y1 + ny1 * h1 * b_), (x0 + nx0 * h0 * b_, y0 + ny0 * h0 * b_)],
                        mixc(HAIR, t + tone), a=190)


def tuft_strands(root, side, k=1.0, sx=1.0):
    """Five strands swept out and up into horn-like points.
    root = where the tuft sits on the temple; side = -1 left of the head, +1 right."""
    S = [((4, 13), (-4, 15), (-10, 10), 7.5),
         ((3, 8), (-8, 8), (-16, -3), 10.0),
         ((4, 0), (-11, -3), (-14, -26), 13.5)]
    f = lambda p: (root[0] - side * p[0] * k * sx * -1 if False else root[0] + (p[0] * k * sx if side < 0 else -p[0] * k * sx),
                   root[1] + p[1] * k)
    return [(f(a), f(b), f(c), w * k) for a, b, c, w in S]


def brow_strands(inner, outer, w):
    """Three short strands from the nose side out to a flick past the brow's end."""
    dx, dy = outer[0] - inner[0], outer[1] - inner[1]
    ln = math.hypot(dx, dy) or 1.0
    ux, uy = dx / ln, dy / ln
    nx, ny = (uy, -ux) if -ux < 0 else (-uy, ux)          # normal pointing up
    if ny > 0:
        nx, ny = -nx, -ny
    P = lambda a, b: (inner[0] + ux * ln * a + nx * w * b, inner[1] + uy * ln * a + ny * w * b)
    return [(P(-0.05, -0.10), P(0.45, -0.25), P(0.95, 0.10), w * 0.95),
            (P(0.0, 0.25), P(0.55, 0.30), P(1.12, 0.55), w * 0.90),
            (P(0.25, 0.45), P(0.75, 0.70), P(1.22, 1.05), w * 0.70)]


def moustache_strands(centre, tip_l, tip_r, w):
    out = []
    for tip in (tip_l, tip_r):
        dx, dy = tip[0] - centre[0], tip[1] - centre[1]
        mid = (centre[0] + dx * 0.5, centre[1] + dy * 0.5 - w * 0.55)
        out += [((centre[0], centre[1] + w * 0.30), (mid[0], mid[1] + w * 0.75), (tip[0] - dx * 0.12, tip[1] + w * 0.30), w * 0.85),
                ((centre[0], centre[1] - w * 0.05), (mid[0], mid[1] + w * 0.15), (tip[0], tip[1]), w * 1.0),
                ((centre[0], centre[1] - w * 0.32), (mid[0], mid[1] - w * 0.25), (tip[0] - dx * 0.22, tip[1] - w * 0.55), w * 0.70)]
    return out


# ----------------------------------------------------------------------------
# Head-pose templates. Coordinates are frame pixels of the template's own cell.
# ----------------------------------------------------------------------------
FULL = list(range(-180, 180, 6))
NEAR = list(range(-36, 37, 6))
TEMPLATES = {
    # the standard 3/4 head
    "q": {"cell": (0, 0), "ymax": 85, "hc": (64, 56), "angles": FULL,
          "gem": (77.5, 46, 4.6, 6.6), "eyes_out": [(61, 61.2, 8.6, 3.3), (89, 61.2, 6.6, 3.3)],
          "tuft_over": [((37, 47), -1, 1.0)], "tuft_under": [((93, 45), +1, 0.92)],
          "brows": [((69.5, 61), (52.5, 56), 3.3), ((82.5, 60.6), (93, 56.2), 3.0)],
          "eyes": [((55.5, 63.2), (67.5, 64.2)), ((84, 64.0), (92.3, 63.2))],
          "mo": ((77.5, 75.2), (56, 81.5), (93, 79.8), 6.0), "mouth": [(69.5, 84.6), (76, 83.4), (84, 84.4)]},
    # 3/4 head turned a little more to the front (the throw frames)
    "g": {"cell": (6, 6), "ymax": 78, "hc": (72, 50), "angles": NEAR,
          "gem": (80, 42, 4.4, 6.2), "eyes_out": [(62, 54.5, 8, 3.2), (91, 57, 6.5, 3.2)],
          "tuft_over": [((44, 40), -1, 1.0)], "tuft_under": [((100, 42), +1, 0.92)],
          "brows": [((70, 55), (54, 49.5), 3.2), ((84, 56.5), (96, 53), 3.0)],
          "eyes": [((56.5, 56.5), (68, 57.5)), ((86, 59.2), (95, 58.8))],
          "mo": ((77, 70.5), (57, 75.5), (93.5, 76), 5.8), "mouth": [(70, 80), (77, 79), (85, 80)]},
    # true front view (falling / flattened frames)
    "f": {"cell": (2, 6), "ymax": 96, "hc": (61, 68), "angles": NEAR,
          "gem": (60, 58, 4.4, 6.4), "eyes_out": [(44, 71, 8.2, 3.3), (76, 71, 8.2, 3.3)],
          "tuft_over": [((34, 60), -1, 0.9), ((87, 60), +1, 0.9)], "tuft_under": [],
          "brows": [((52, 69.6), (37, 65), 3.2), ((68, 69.6), (83, 65), 3.2)],
          "eyes": [((39, 72.8), (50, 73.8)), ((70, 73.8), (81, 72.8))],
          "mo": ((60, 85.6), (40.5, 91.5), (79.5, 91.5), 5.8), "mouth": [(53, 94), (60, 93), (67, 94)]},
    # looking up, three steps
    "u1": {"eye_sq": 0.85, "cell": (8, 1), "ymax": 84, "hc": (64, 56), "angles": NEAR,
           "gem": (65.5, 41, 4.4, 6.0), "eyes_out": [(52, 55, 7.6, 3.2), (81, 52.5, 5.0, 3.0)],
           "tuft_over": [((33, 49), -1, 1.0)], "tuft_under": [((88, 43), +1, 0.9)],
           "brows": [((58.5, 54.2), (44, 50), 3.1), ((76.5, 50.4), (85.5, 46.8), 2.7)],
           "eyes": [((46.5, 56.6), (57.5, 57.0)), ((78, 53.8), (84.5, 52.8))],
           "mo": ((69, 64.2), (50, 70.5), (84, 67), 5.6), "mouth": [(62, 73.6), (68, 72.6), (75, 73)]},
    "u2": {"eye_sq": 0.66, "cell": (8, 2), "ymax": 84, "hc": (64, 56), "angles": NEAR,
           "gem": (66, 39, 4.0, 5.4), "eyes_out": [(51, 51.5, 7.0, 3.0), (79, 49.5, 4.6, 2.8)],
           "tuft_over": [((31, 46), -1, 1.0)], "tuft_under": [((87, 40), +1, 0.9)],
           "brows": [((57, 50.6), (43, 47.2), 2.9), ((75.5, 47.4), (84.5, 44.2), 2.5)],
           "eyes": [((45.5, 53.0), (56, 53.2)), ((76.5, 50.6), (82.5, 49.6))],
           "mo": ((67, 58.2), (48.5, 63.5), (83.5, 60), 5.2), "mouth": [(60, 66.6), (67, 65.6), (74, 66)]},
    "u3": {"cell": (8, 3), "ymax": 84, "hc": (64, 56), "angles": NEAR,
           "gem": (64, 37, 3.8, 4.4), "eyes_out": [],
           "tuft_over": [((31, 45), -1, 1.0)], "tuft_under": [((87, 41), +1, 0.9)],
           "brows": [((56.5, 46.6), (43, 44.4), 2.5), ((74.5, 46.6), (84, 44.4), 2.3)],
           "eyes": [],
           "mo": ((66, 52.0), (50, 56), (80.5, 55), 4.4), "mouth": []},
    # 3/4 the other way (three turn-around frames, each its own template)
    "l1": {"cell": (2, 8), "ymax": 96, "hc": (58, 64), "angles": [], "solo": True,
           "gem": (46, 54, 4.4, 6.2), "eyes_out": [(37, 68, 6, 3), (63, 67.5, 8.5, 3.2)],
           "tuft_over": [((84, 56), +1, 1.0)], "tuft_under": [((30, 58), -1, 0.9)],
           "brows": [((42, 65.5), (31.5, 62.5), 2.8), ((55, 65.5), (72, 61.5), 3.3)],
           "eyes": [((32, 69), (41, 69.6)), ((57, 69.4), (70, 68.4))],
           "mo": ((45, 83.5), (31, 87.5), (66, 88.5), 5.8), "mouth": [(38, 92), (46, 91), (55, 92)]},
    "l2": {"cell": (2, 9), "ymax": 84, "hc": (60, 54), "angles": [], "solo": True,
           "gem": (50, 41, 4.2, 6.0), "eyes_out": [(39, 54.5, 6, 3), (67, 58, 8.5, 3.4)],
           "tuft_over": [((86, 50), +1, 1.0)], "tuft_under": [((31, 44), -1, 0.9)],
           "brows": [((44, 51.5), (34, 50), 2.6), ((58, 54), (75, 53.5), 3.2)],
           "eyes": [((35, 55), (43, 56)), ((61, 58), (74, 59.5))],
           "mo": ((47, 69.5), (33, 70.5), (66, 77), 5.6), "mouth": [(42, 78), (50, 78.5), (58, 81)]},
    "l3": {"cell": (2, 10), "ymax": 80, "hc": (66, 48), "angles": [], "solo": True,
           "gem": (55, 36, 4.2, 6.0), "eyes_out": [(41, 50, 5, 2.8), (69, 52, 8.5, 3.4)],
           "tuft_over": [((92, 46), +1, 1.0)], "tuft_under": [((35, 42), -1, 0.9)],
           "brows": [((46, 46.5), (37, 45), 2.4), ((61, 49), (78, 48), 3.2)],
           "eyes": [((38, 50.5), (44, 51)), ((63, 53), (76, 53.5))],
           "mo": ((52, 63.5), (37, 65), (71, 70.5), 5.6), "mouth": [(46, 72), (54, 72.5), (62, 74.5)]},
    # back of the head
    "b": {"cell": (5, 0), "ymax": 80, "hc": (64, 54), "angles": FULL, "back": True},
}


EYE_RX, EYE_RY, EYE_DROP, EYE_IN = 2.8, 3.9, 2.9, 1.2
# frames where the sheet's other characters shut their eyes: stunned, hurt, the happy wave and petting
CLOSED_EYES = {(0, 9), (2, 0), (2, 1), (2, 2), (2, 3), (9, 8), (9, 9), (9, 10)} | {(14, c) for c in range(8)}


EYE_STYLE = "wedge"                   # the user's pick (round 3 A, brow-cut glare); dot | whites | painted | glare | deepset | wedge | stare | shadow

EYE_HOOK = None                       # fn(res, key, place, clip): paints borrowed eyes into a frame
PORTRAIT_EYE_HOOK = None              # fn(res): the same for the portrait


def draw_eye(p, a, b, nose_x, style, s=1.0, sq=1.0):
    """One open eye on the lid segment a-b (template units; s = 4 for the portrait). Level along a-b."""
    w = math.hypot(b[0] - a[0], b[1] - a[1])
    ux, uy = (b[0] - a[0]) / w, (b[1] - a[1]) / w
    k = min(1.0, w / (11.0 * s))                          # the far eye of a 3/4 head is narrower
    inn = 1 if nose_x > (a[0] + b[0]) / 2 else -1         # which way the nose is
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    P = lambda u, v: (mx + (u * ux - v * sq * uy) * s, my + (u * uy + v * sq * ux) * s)   # sq < 1: head tipped back
    if style == "wedge" and k < 0.9:
        mx, my = P(inn * (1 - k) * 2.6, 0)                # the far eye: in from the head's outline
    def ell(u, v, ru, rv, col, al=255, lo=0.0, hi=1.0):
        pts = [P(u + ru * math.cos(2 * math.pi * (lo + (hi - lo) * i / 40)), v + rv * math.sin(2 * math.pi * (lo + (hi - lo) * i / 40)))
               for i in range(41)]
        p.poly(pts, col, al)
    def arc(u, v, ru, rv, t0, t1, col, wd, al=255):
        p.line([P(u + ru * math.cos(math.pi * (t0 + (t1 - t0) * i / 16)), v + rv * math.sin(math.pi * (t0 + (t1 - t0) * i / 16)))
                for i in range(17)], col, wd * s, al)
    INK, WHITE, SHADE = "#140a08", "#f3ebdc", "#b9a48c"
    if style == "dot":
        rx, ry = EYE_RX * (0.55 + 0.45 * k), EYE_RY * (0.80 + 0.20 * k)
        u0, v0 = EYE_IN * inn * k, EYE_DROP
        ell(u0, v0 + 0.5, rx + 0.75, ry + 0.6, "#7a4526", 120)
        ell(u0, v0, rx, ry, INK)
        ell(u0 - rx * 0.30, v0 - ry * 0.30, rx * 0.42, ry * 0.30, "#ffffff")
    elif style == "whites":
        # round-almond white, small dark iris, heavy upper lid, thin lower lid
        ru, rv, v0 = 4.6 * (0.62 + 0.38 * k), 3.0, 2.6
        ell(0, v0 + 0.4, ru + 0.9, rv + 0.9, "#7a4526", 130)
        ell(0, v0, ru, rv, WHITE)
        ell(0, v0 - 0.9, ru * 0.96, rv * 0.62, SHADE, 150, 0.5, 1.0)            # the lid's shadow on the white
        iu = 0.8 * inn * k
        ell(iu, v0 - 0.1, 2.05 * (0.8 + 0.2 * k), 2.3, "#4a2612")
        ell(iu, v0 - 0.1, 1.15, 1.35, INK)
        ell(iu - 0.75, v0 - 1.0, 0.62, 0.55, "#ffffff")
        arc(0, v0, ru, rv, 1.0, 2.0, INK, 1.25)
        arc(0, v0, ru, rv, 0.12, 0.88, "#6a3a22", 0.6, 220)
    elif style == "painted":
        # the big Spelunky pupil, but painted: iris rim light, two glints, lash line and a lid crease
        ru, rv, v0 = 3.5 * (0.6 + 0.4 * k), 4.6, 3.1
        u0 = 0.9 * inn * k
        ell(u0, v0 + 0.6, ru + 1.0, rv + 0.8, "#7a4526", 130)
        ell(u0, v0, ru, rv, INK)
        ell(u0, v0 + 0.9, ru * 0.74, rv * 0.66, "#6b3819")
        ell(u0, v0 + 0.2, ru * 0.60, rv * 0.60, INK)
        ell(u0 + 0.1, v0 + 2.6, ru * 0.42, rv * 0.20, "#b06a34", 220)
        ell(u0 - ru * 0.34, v0 - rv * 0.36, ru * 0.40, rv * 0.26, "#ffffff")
        ell(u0 + ru * 0.38, v0 + rv * 0.10, ru * 0.16, rv * 0.11, "#ffffff", 220)
        arc(u0, v0 + 0.3, ru + 1.6, rv + 1.0, 0.18, 0.82, "#8a5234", 0.55, 190)
    elif style == "glare":
        # a dome under a flat, heavy lid: white below, the iris half tucked under the lid
        hw, top, dep = 5.0 * (0.62 + 0.38 * k), 1.0, 4.3
        dome = [P(-hw, top)] + [P(hw * math.cos(math.pi * i / 20), top + dep * math.sin(math.pi * i / 20)) for i in range(20, -1, -1)]
        grow = [P(-hw - 0.8, top - 0.3)] + [P((hw + 0.8) * math.cos(math.pi * i / 20), top + (dep + 0.9) * math.sin(math.pi * i / 20))
                                              for i in range(20, -1, -1)]
        p.poly(grow, "#6a3a22", 150)
        p.poly(dome, WHITE)
        p.poly([P(-hw, top), P(hw, top), P(hw * 0.92, top + 1.3), P(-hw * 0.92, top + 1.3)], SHADE, 150)
        iu = 0.9 * inn * k
        ell(iu, top + 1.5, 2.3 * (0.8 + 0.2 * k), 2.5, "#3c1e0e", 255, 0.0, 0.5)
        ell(iu, top + 1.5, 2.3 * (0.8 + 0.2 * k), 1.5, "#3c1e0e", 255, 0.5, 1.0)
        ell(iu, top + 1.6, 1.2, 1.4, INK)
        ell(iu - 0.8, top + 1.1, 0.62, 0.5, "#ffffff")
        p.line([P(-hw - 0.9, top + 0.3), P(-hw * 0.5, top - 0.25), P(hw * 0.5, top - 0.25), P(hw + 0.9, top + 0.3)], INK, 1.5 * s)
    elif style == "deepset":
        # eyes glinting out of a dark socket under the brow: small bright whites, pinpoint pupils
        ru, rv, v0 = 3.9 * (0.62 + 0.38 * k), 2.3, 2.3
        ell(0, v0 + 0.3, ru + 2.6, rv + 2.3, "#4a2412", 95)
        ell(0, v0, ru + 1.5, rv + 1.4, "#2c140a", 185)
        ell(0, v0, ru, rv, "#fbf6ea")
        iu = 0.7 * inn * k
        ell(iu, v0, 1.35, 1.6, INK)
        ell(iu - 0.5, v0 - 0.6, 0.42, 0.42, "#ffffff")
        arc(0, v0, ru + 0.3, rv + 0.3, 1.0, 2.0, INK, 1.1)

    elif style in ("wedge", "shadow", "stare"):
        # round 3, from the real face: a wide eye whose top is cut by the slanting brow (the lower lid
        # stays level), white showing beside and under a small amber iris that looks up from under the
        # brow, a dark lash line and a heavy shadow below
        AMBER, AMBER_D = "#c98a22", "#5a300c"
        small = s < 2                                         # sprite scale: sit lower so the white clears the brow, darker iris
        if small:
            mx, my = P(0, 0.9 if sq >= 1 else -0.9)
            AMBER, AMBER_D = "#8a5214", "#2a1206"
        hw = 4.9 * (0.60 + 0.40 * k)
        if style == "stare":
            ru, rv, v0 = hw * 0.94, 3.8, 2.7
            shape = [P(ru * math.cos(2 * math.pi * i / 40), v0 + rv * math.sin(2 * math.pi * i / 40)) for i in range(40)]
            top = [P(ru * math.cos(math.pi * (1 + i / 16)), v0 + rv * math.sin(math.pi * (1 + i / 16))) for i in range(17)]
            low = [P((ru + 0.9) * math.cos(math.pi * (0.08 + 0.84 * i / 16)), v0 + 0.5 + (rv + 0.9) * math.sin(math.pi * (0.08 + 0.84 * i / 16)))
                   for i in range(17)]
            iu, iv, ir = 0.5 * inn * k, v0 - 0.2, 1.55
        else:
            ci, co, ot = (inn * hw, 2.3), (-inn * hw, 1.3), (-inn * hw * 0.62, -1.5)   # inner corner, outer corner, outer top
            bot = [(co[0] + (ci[0] - co[0]) * t, co[1] + (ci[1] - co[1]) * t + (3.3 if small else 2.9) * math.sin(math.pi * t) ** 0.8)
                   for t in (i / 16 for i in range(17))]
            shape = [P(*ci), P(*ot)] + [P(*q) for q in bot]
            top = [P(ci[0] + inn * 0.6, ci[1] + 0.25), P(*ot), P(co[0] - inn * 0.2, co[1] + 0.2)]
            low = [P(u, v + 1.0) for u, v in bot[1:-1]]
            iu, iv, ir = 1.1 * inn * k, 2.55, 1.95 * (0.85 + 0.15 * k)
        p.line(low, "#4a2212", 1.9 * s, 120 if style != "shadow" else 215)
        if style == "shadow":
            p.line(shape + shape[:1], "#2c140a", 2.6 * s, 200)
        p.poly(shape, WHITE if style != "shadow" else "#dccdb6")
        p.line(top, SHADE, 1.9 * s, 150)
        ell(iu, iv, ir, ir * 1.08, AMBER_D)
        ell(iu, iv + 0.15, ir * 0.78, ir * 0.84, AMBER if style != "shadow" else "#e8a52c")
        ell(iu, iv, ir * (0.58 if small else 0.42), ir * (0.64 if small else 0.48), INK)
        ell(iu - ir * 0.42, iv - ir * 0.42, 0.5, 0.45, "#ffffff")
        p.line(top, INK, 1.2 * s)

def template_layers(name, sheet, closed=False):
    """Painted layers of one template: (under tufts, over tufts, face hair, cut-out mask), PIL RGBA / L images."""
    T = TEMPLATES[name]
    under_, over_, face = (Paint(CELL, TPL_PAD, TSS) for _ in range(3))
    cut = Paint(CELL, TPL_PAD, TSS)
    if T.get("back"):
        for root, side in (((34, 50), -1), ((94, 50), +1)):
            paint_strands(under_, tuft_strands(root, side, 1.0), rim=2.2)
        # hair round the back of the head, ear to ear: one mass with a broken upper edge and
        # strand lines. It is laid over with the head's own shading (see restyle_frame).
        top = [(29, 62), (34, 59), (39, 63), (45, 61), (50, 65), (57, 63), (64, 67), (71, 63), (77, 66), (83, 61),
               (89, 64), (94, 59), (99, 62)]
        mass = top + [(100, 72), (91, 82), (64, 87), (37, 82), (28, 72)]
        face.poly(mass, HAIR[2])
        for i in range(21):
            u = i / 20
            x0 = 31 + u * 66
            x1 = 64 + (x0 - 64) * 0.74
            y0 = 60 + (1 - (2 * u - 1) ** 2) * 6
            face.line([(x0, y0), ((x0 + x1) / 2 + (u - 0.5) * 2, 73), (x1, 87)], HAIR[1] if i % 2 else HAIR[3], 0.95, a=150)
        face.line(top, HAIR[0], 1.3, a=230)
        face.line([(x, y + 1.2) for x, y in top], HAIR[1], 0.9, a=170)
        return under_.im, over_.im, face.im, cut.im
    for root, side, k in T["tuft_under"]:
        paint_strands(under_, tuft_strands(root, side, k), rim=2.2)
    for root, side, k in T["tuft_over"]:
        paint_strands(over_, tuft_strands(root, side, k), rim=2.2)
    # eyes first, so the brows overlap their tops: open eyes are the sheet's usual dark oval
    # pupil with a white glint; closed ones (hurt, stunned, happy frames) are a short lid line
    nose_x = T["mo"][0][0]
    for a, b in T["eyes"]:
        if EYE_STYLE == "donor":                         # eyes come from EYE_HOOK (borrowed from an original sheet)
            continue
        if closed:
            face.line([a, b], "#1c0f0a", 1.55)
            face.line([(a[0] + 1.0, a[1] + 1.25), (b[0] - 1.0, b[1] + 1.25)], "#8a5234", 0.7, a=150)
            continue
        draw_eye(face, a, b, nose_x, EYE_STYLE, sq=T.get("eye_sq", 1.0))
    if EYE_STYLE in ("wedge", "shadow", "stare") and len(T["brows"]) == 2:
        (i0, o0, _), (i1, o1, _) = T["brows"]                    # the frown: two furrows up from the nose bridge
        for (ix, iy), (ox, oy), t in ((i0, o0, 0.30), (i1, o1, 0.30)):
            jx, jy = ix + (i1[0] + i0[0] - 2 * ix) * t, iy + (i1[1] + i0[1] - 2 * iy) * t
            face.line([(jx, jy + 0.5), (jx + (ix - ox) * 0.02, jy - 2.4), (jx - (ix - ox) * 0.05, jy - 5.2)], "#7a4022", 0.75, a=200)
    for inner, outer, w in T["brows"]:
        paint_strands(face, brow_strands(inner, outer, w), rim=0.9, sep=0.5, lo=0.15, hi=1.0)
    if T["mouth"]:
        face.line(T["mouth"], "#3a1c10", 1.25)
    cx, cy = T["mo"][0]
    paint_strands(face, moustache_strands(*T["mo"]), rim=1.0, sep=0.55, lo=0.18, hi=1.0)
    face.line([(cx, cy - T["mo"][3] * 0.45), (cx, cy + T["mo"][3] * 0.35)], HAIR_SEP, 0.7)
    gx, gy, grx, gry = T["gem"]
    cut.ellipse(gx, gy, grx, gry, "#ffffff")
    for ex, ey, erx, ery in T["eyes_out"]:
        cut.ellipse(ex, ey, erx, ery, "#ffffff")
    return under_.im, over_.im, face.im, cut.im


def place_layer(im, hc, angle, sx, sy, ss=TSS, pad=TPL_PAD):
    """Rotate a template-space layer about the head centre, shift it, crop the cell, downsample.
    Returns float RGBA (0..255), colour un-premultiplied."""
    cx, cy = (hc[0] + pad) * ss, (hc[1] + pad) * ss
    rot = im.rotate(angle, resample=Image.BICUBIC, center=(cx, cy), translate=(sx * ss, sy * ss))
    rot = rot.crop((pad * ss, pad * ss, (pad + CELL) * ss, (pad + CELL) * ss))
    a = np.asarray(rot).astype(np.float32)
    al = a[..., 3:4] / 255.0
    pm = (a[..., :3] * al).reshape(CELL, ss, CELL, ss, 3).mean((1, 3))
    am = al.reshape(CELL, ss, CELL, ss, 1).mean((1, 3))
    col = pm / np.maximum(am, 1e-6)
    return np.dstack([col, am * 255.0])


# ----------------------------------------------------------------------------
# Head placement: masked template matching over shifts and rotations
# ----------------------------------------------------------------------------
N = 256


def feat(cellarr):
    a = cellarr[..., 3].astype(np.float32) / 255.0
    lum = (cellarr[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)) / 255.0
    return a, lum * a


W_A, W_L = 1.0, 2.5


class Matcher:
    def __init__(self, sheet):
        self.tpl = {}
        self.bank = {}
        for name, T in TEMPLATES.items():
            if T.get("solo"):
                continue
            src = cell(sheet, *T["cell"])
            a, l = feat(src)
            yy = np.mgrid[0:CELL, 0:CELL][0]
            head = (src[..., 3] > 128) & (yy < T["ymax"])
            # the mask also covers a ring of empty space above / beside the head, so the outline anchors the fit
            m = (shift_or(head, 4) & (yy < T["ymax"] - 3)) | head
            self.tpl[name] = tuple(Image.fromarray(x.astype(np.float32), "F") for x in (m, a * m, l * m)) + (T["hc"],)

    def rotated(self, name, ang):
        key = (name, ang)
        if key not in self.bank:
            m, a, l, hc = self.tpl[name]
            r = [np.asarray(x.rotate(ang, resample=Image.BILINEAR, center=hc)) for x in (m, a, l)]
            fm, fa, fl = (np.conj(np.fft.rfft2(x, (N, N))) for x in r)
            const = W_A * float((r[1] ** 2 / np.maximum(r[0], 1e-3)).sum()) + W_L * float((r[2] ** 2 / np.maximum(r[0], 1e-3)).sum())
            self.bank[key] = (fm, fa, fl, const, float(r[0].sum()))
        return self.bank[key]

    def cost(self, frame_f, name, ang):
        f2, fa, fl = frame_f
        cm, ca, cl, const, area = self.rotated(name, ang)
        c = np.fft.irfft2(cm * f2 - 2.0 * (W_A * ca * fa + W_L * cl * fl), (N, N))
        c = (c + const) / area
        # shifts within +-60 px
        c[61:N - 60, :] = 1e9
        c[:, 61:N - 60] = 1e9
        i = int(np.argmin(c))
        sy, sx = divmod(i, N)
        if sy > N // 2:
            sy -= N
        if sx > N // 2:
            sx -= N
        return float(c.flat[i]), sx, sy

    def match(self, src):
        a, l = feat(src)
        frame_f = (np.fft.rfft2(W_A * a * a + W_L * l * l, (N, N)), np.fft.rfft2(a, (N, N)), np.fft.rfft2(l, (N, N)))
        best = None
        per = {}
        for name, T in TEMPLATES.items():
            if T.get("solo"):
                continue
            for ang in T["angles"]:
                c, sx, sy = self.cost(frame_f, name, ang)
                if name not in per or c < per[name][0]:
                    per[name] = (c, ang, sx, sy)
        for name, (c, ang, sx, sy) in per.items():
            for d in (-4, -3, -2, -1, 1, 2, 3, 4):
                c2, sx2, sy2 = self.cost(frame_f, name, ang + d)
                if c2 < per[name][0]:
                    per[name] = (c2, ang + d, sx2, sy2)
            if best is None or per[name][0] < best[1]:
                best = (name,) + per[name]
        return {"tpl": best[0], "cost": round(best[1], 5), "angle": best[2], "sx": best[3], "sy": best[4],
                "per": {n: [round(v[0], 5), v[1], v[2], v[3]] for n, v in per.items()}}


# Hand corrections, keyed by "row,col". Any of: tpl, angle, sx, sy (placement);
# no_face / no_over / no_under (drop a layer); hand = True finds a hand in front
# of the face automatically; occl = polygons (frame pixels) to keep hair off by hand;
# skin = polygons that are never cloth;
# belt = offset in px for the sash / hakama line.
OVERRIDES = {
    "2,7": {"tpl": "l1", "angle": 0, "sx": -1, "sy": 2},
    "2,8": {"tpl": "l1"}, "2,9": {"tpl": "l2", "belt": -6}, "2,10": {"tpl": "l3", "belt": -6},
    "0,10": {"hand": True}, "0,12": {"hand": True},
    # skin = polygons that are never cloth (a raised arm that passes at waist distance)
    "14,4": {"skin": [[(84, 54), (114, 54), (114, 96), (84, 96)]]},
    "11,0": {"tpl": "q"},
    # a hand in front of the face: find it (where the frame differs from the template) and keep the hair off it
    "1,5": {"hand": True}, "1,6": {"hand": True}, "3,2": {"hand": True}, "3,3": {"hand": True},
    "11,5": {"hand": True}, "11,6": {"hand": True},
}


# ----------------------------------------------------------------------------
# Recolour
# ----------------------------------------------------------------------------
def inpaint(rgbf, mask, iters=160):
    """Fill mask (0..1) from its surroundings by diffusion. In place."""
    m = mask > 0.25
    if not m.any():
        return
    ys, xs = np.nonzero(m)
    y0, y1 = max(0, ys.min() - 2), min(rgbf.shape[0], ys.max() + 3)
    x0, x1 = max(0, xs.min() - 2), min(rgbf.shape[1], xs.max() + 3)
    sub = rgbf[y0:y1, x0:x1].copy()
    mm = m[y0:y1, x0:x1]
    ring = shift_or(mm, 2) & ~mm
    sub[mm] = sub[ring].mean(0) if ring.any() else sub.mean((0, 1))
    for _ in range(iters):
        p = np.pad(sub, ((1, 1), (1, 1), (0, 0)), mode="edge")
        avg = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 4.0
        sub[mm] = avg[mm]
    w = np.clip(mask[y0:y1, x0:x1] * 1.6, 0, 1)[..., None]
    rgbf[y0:y1, x0:x1] = rgbf[y0:y1, x0:x1] * (1 - w) + sub * w


def cloth_weight(s, v, op, not_head, d, r0):
    """Soft weight of the waist cloth. In the source the cloth is the same gold,
    only paler (saturation ~0.6 against ~0.77 for the body); the body's own
    highlights are pale too but brighter. Small specks are dropped and the
    cloth's darker fold strokes follow it, so a stroke is one material."""
    cand = sstep(s, 0.715, 0.64) * sstep(v, 0.33, 0.45) * sstep(v, 0.935, 0.90)
    hard = (cand > 0.5) & op & (not_head > 0.5)
    clean = shift_or(erode(hard, 1), 1) & hard
    keep = np.zeros_like(clean)
    for pts in components(clean):
        if len(pts) >= 14:
            keep[pts[:, 0], pts[:, 1]] = True
    # The cloth's fold shadows have the body's own saturation, so the pale pixels are
    # only seeds: the cloth is the lit area they sit in, walled by line art, at waist distance.
    lit = op & (v > 0.42) & (not_head > 0.5) & (d > r0 - 1.5) & (d < r0 + 14.0)
    area = np.zeros_like(keep)
    for pts in components(lit):
        if keep[pts[:, 0], pts[:, 1]].sum() >= 10:
            area[pts[:, 0], pts[:, 1]] = True
    area |= shift_or(area, 1) & op & (v <= 0.42)       # its fold lines and edge go with it
    w = np.maximum(cand * shift_or(keep, 2), area.astype(np.float32))
    return w * not_head


def recolour_body(src, hc_frame, head_mask, belt=0.0, skin_polys=None):
    h, s, v = to_hsv(src)
    op = src[..., 3] > 8
    out = ramp(v, SKIN, 0.22, 1.0)
    yy, xx = np.mgrid[0:src.shape[0], 0:src.shape[1]].astype(np.float32)
    d = np.sqrt((xx - hc_frame[0]) ** 2 + (yy - hc_frame[1]) ** 2)
    r0 = 42.6 + belt
    not_head = 1.0 - np.clip(head_mask, 0, 1)
    if skin_polys:
        not_head = not_head * (1.0 - poly_mask(skin_polys))
    w = cloth_weight(s, v, op, not_head, d, r0)
    w_sash = w * sstep(d, r0 - 0.8, r0 + 0.8) * sstep(d, r0 + 5.4, r0 + 4.0)
    w_hak = w * sstep(d, r0 + 4.0, r0 + 5.4)
    out = out + (ramp(v, SASH, 0.22, 0.90) - out) * w_sash[..., None]
    out = out + (ramp(v, HAKAMA, 0.22, 0.90) - out) * w_hak[..., None]
    return out, v


def poly_mask(pts_list):
    c = Canvas((CELL, CELL))
    for pts in pts_list:
        c.poly(pts, (255, 255, 255))
    return c.arr()[..., 3] / 255.0


def restyle_frame(src, key, place, layers, mask_img, tpl_lum=None):
    """One character frame. place = {tpl, angle, sx, sy}; layers = painted template layers."""
    ov = OVERRIDES.get(key, {})
    T = TEMPLATES[place["tpl"]]
    ang, sx, sy = place["angle"], place["sx"], place["sy"]
    hc = T["hc"]
    r_, c_ = (int(t) for t in key.split(","))
    lay_set = layers[place["tpl"] + ("#closed" if (r_, c_) in CLOSED_EYES else "")]
    und, ovr, face, cut = (place_layer(im, hc, ang, sx, sy) for im in lay_set)
    hm = place_layer(mask_img[place["tpl"]], hc, ang, sx, sy)[..., 3] / 255.0
    body_hc = (hc[0] + sx, hc[1] + sy)
    out, v = recolour_body(src, body_hc, np.clip(box_blur(hm, 1) * 3, 0, 1), ov.get("belt", 0.0), ov.get("skin"))
    opf = src[..., 3].astype(np.float32) / 255.0
    cutm = cut[..., 3] / 255.0 * opf
    occ = 1.0 - poly_mask(ov["occl"]) if ov.get("occl") else np.ones(src.shape[:2], np.float32)
    if tpl_lum is not None and ov.get("hand"):
        tl = place_layer(tpl_lum[place["tpl"]], hc, ang, sx, sy)
        lum = (src[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32))
        diff = box_blur(np.abs(lum - tl[..., 0]) / 255.0, 1) * (hm > 0.9) * (tl[..., 3] > 250)
        hard = diff > 0.17
        occm = np.zeros_like(hard)
        for pts in components(hard):
            if len(pts) >= 45:
                occm[pts[:, 0], pts[:, 1]] = True
        occ = occ * (1.0 - np.clip(box_blur(shift_or(occm, 2).astype(np.float32), 1) * 1.5, 0, 1))
    cutm = cutm * occ
    if not ov.get("keep_face"):
        inpaint(out, cutm)
    res = np.dstack([out, src[..., 3].astype(np.float32)])
    if EYE_HOOK and not T.get("back") and not ov.get("no_face"):
        EYE_HOOK(res, key, place, opf * occ)              # under the face hair, so the brows overlap the eyes
    if not ov.get("no_face"):
        if T.get("back"):
            over(res, face, clip=opf * occ * sstep(v, 0.10, 0.30), shade=np.clip(v / 0.88, 0.30, 1.06))
        else:
            over(res, face, clip=opf * occ * sstep(v, 0.10, 0.30))
    if not ov.get("no_over"):
        lay = ovr.copy()
        lay[..., 3] *= occ
        over(res, lay)
        res[..., 3] = np.maximum(res[..., 3], lay[..., 3])
    if not ov.get("no_under"):
        under(res, und)
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Turkey row and items
# ----------------------------------------------------------------------------
def nose_anchor(src):
    """The turkey keeps Au's nose: the only orange-tinted blob. Returns its centre or None."""
    h, s, v = to_hsv(src)
    m = (src[..., 3] > 128) & (h > 30) & (h < 45.5) & (s > 0.6) & (v > 0.55)
    best = None
    for pts in components(m):
        if best is None or len(pts) > len(best):
            best = pts
    if best is None or len(best) < 6:
        return None
    return float(best[:, 1].mean()), float(best[:, 0].mean())


TURKEY_PLAIN = {6, 7, 8, 9}             # rolling frames: the face is on its side, no hair is painted


def restyle_turkey(src, key):
    h, s, v = to_hsv(src)
    out = ramp(v, FEATHER, 0.22, 0.98)
    res = np.dstack([out, src[..., 3].astype(np.float32)])
    col = int(key.split(",")[1])
    nose = nose_anchor(src)
    if nose is not None and col not in TURKEY_PLAIN:
        nx, ny = nose
        opf = src[..., 3].astype(np.float32) / 255.0
        face = Paint(CELL, 0, TSS)      # the moustache only: tufts on the round turkey head read as stuck-on horns
        paint_strands(face, moustache_strands((nx + 0.5, ny + 6.0), (nx - 10.5, ny + 10.5), (nx + 10, ny + 9.5), 4.6),
                      rim=1.0, sep=0.55, lo=0.18, hi=1.0)
        dn = lambda p: place_layer(p.im, (0, 0), 0, 0, 0, pad=0)
        over(res, dn(face), clip=opf)
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


def restyle_item(src, kind):
    h, s, v = to_hsv(src)
    gold = hue_band(h, 34, 66, 5) * sstep(s, 0.18, 0.32)
    base = src[..., :3].astype(np.float32)
    col = {"bag": ramp(v, HAKAMA, 0.22, 0.95), "balloon": ramp(v, SASH, 0.22, 0.98),
           "block": ramp(v, WOOD, 0.20, 0.98)}[kind]
    out = base + (col - base) * gold[..., None]
    return np.clip(np.rint(np.dstack([out, src[..., 3].astype(np.float32)])), 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Portrait
# ----------------------------------------------------------------------------
PSS = 3


def pdown(p):
    """Portrait paint canvas -> float RGBA at portrait resolution (rows cover y = -P_OY .. 512 + P_OY)."""
    a = np.asarray(p.im).astype(np.float32)
    n = 512 + 2 * P_OY
    al = a[..., 3:4] / 255.0
    pm = (a[..., :3] * al).reshape(n, PSS, n, PSS, 3).mean((1, 3))
    am = al.reshape(n, PSS, n, PSS, 1).mean((1, 3))
    return np.dstack([pm / np.maximum(am, 1e-6), am * 255.0])[:, P_OY:P_OY + 512]


def pmask(fn):
    p = Paint(512, P_OY, PSS)
    fn(p)
    return pdown(p)[..., 3] / 255.0


PORTRAIT_LIDS = [((199, 100), (247, 102)), ((283, 102), (321, 100))]
PORTRAIT_EYES = [(223, 113, 11.0, 15.0), (302, 112, 9.0, 14.0)]


def restyle_portrait(src):
    """The portrait, hand-placed. All coordinates: x = 0..512, y = 0 at the top of sheet row 2."""
    h, s, v = to_hsv(src)
    shape = src.shape
    op = src[..., 3] > 8
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
    yy -= P_OY
    W = "#ffffff"
    out = ramp(v, SKIN, 0.20, 1.0)
    legs = pmask(lambda p: p.poly([(163, 316), (288, 334), (292, 420), (286, 472), (226, 474), (220, 440), (206, 474),
                                   (132, 474), (150, 392), (160, 350)], W))
    belt = pmask(lambda p: p.poly([(160, 311), (290, 330), (290, 353), (160, 345)], W))
    out = out + (ramp(v, HAKAMA, 0.20, 1.0) - out) * legs[..., None]
    out = out + (ramp(v, SASH, 0.20, 1.0) - out) * belt[..., None]
    hem = pmask(lambda p: p.line([(132, 473), (206, 473)], W, 3.5) or p.line([(226, 473), (286, 471)], W, 3.5))
    out = out * (1 - 0.55 * hem[..., None])
    alpha = src[..., 3].astype(np.float32)

    # sparkles: white four-point stars painted on the gold. Inside the figure they are
    # filled from the skin around them; where they stick out past the outline they go.
    star = op & (s < 0.25) & (v > 0.80)                            # the white core; gold highlights stay above s 0.3
    star |= shift_or(star, 5) & op & (s < 0.52) & (v > 0.85)       # the glow right around a star
    zones = np.zeros(shape[:2], bool)
    for cx, cy, r in ((290, 8, 30), (338, 116, 32), (265, 250, 26), (390, 283, 30)):
        zones |= ((xx - cx) ** 2 + (yy - cy) ** 2) < r * r
    star &= zones
    # the figure without the stars' thin rays: opening the silhouette drops anything narrower than ~10 px
    closed = shift_or(erode(src[..., 3] > 128, 5), 5)
    kill = np.zeros(shape[:2], bool)
    fill = np.zeros(shape[:2], np.float32)
    for cx, cy, r in ((290, 8, 30), (338, 116, 32), (265, 250, 26), (390, 283, 30)):
        zone = ((xx - cx) ** 2 + (yy - cy) ** 2) < r * r
        st = shift_or(star & zone, 3) & zone & op
        kill |= zone & op & ~shift_or(closed, 2)
        fill = np.maximum(fill, (st & closed).astype(np.float32))
    inpaint(out, box_blur(fill, 1), iters=400)
    alpha[kill] = 0

    # forehead gem, closed-eye arcs and the smile go, too (open eyes are painted further down)
    def cuts(p):
        p.ellipse(267, 38, 21, 28, W)
        p.ellipse(213, 92, 40, 13, W)
        p.ellipse(303, 92, 27, 12, W)
        p.line([(192, 132), (206, 147), (232, 156), (262, 160), (296, 157), (316, 140)], W, 15)
    inpaint(out, pmask(cuts), iters=900)
    res = np.dstack([out, alpha])

    und, ovr = Paint(512, P_OY, PSS), Paint(512, P_OY, PSS)
    R = [((320, 110), (346, 116), (362, 106), 18), ((322, 96), (356, 96), (386, 70), 24), ((320, 76), (370, 70), (392, 2), 32)]
    paint_strands(und, R, rim=7.5, sep=2.2, fibres=6)
    L = [((130, 120), (100, 126), (76, 112), 20), ((126, 104), (84, 104), (50, 72), 27), ((128, 80), (72, 72), (50, -8), 36)]
    paint_strands(ovr, L, rim=7.5, sep=2.2, fibres=6)
    # eyes: the sheet's usual tall dark ovals with a glint, tucked under the brows (painted first)
    if EYE_STYLE == "donor":
        pass
    elif EYE_STYLE == "dot":
        for ex, ey, rx, ry in PORTRAIT_EYES:
            ovr.ellipse(ex, ey + 2.5, rx + 3.5, ry + 3.0, "#8a4f2c", a=110)
            ovr.ellipse(ex, ey, rx, ry, "#140a08")
            ovr.ellipse(ex + rx * 0.10, ey + ry * 0.42, rx * 0.62, ry * 0.40, "#3a2114", a=170)
            ovr.ellipse(ex - rx * 0.30, ey - ry * 0.28, rx * 0.40, ry * 0.30, "#ffffff")
    else:
        for a_, b_ in PORTRAIT_LIDS:
            draw_eye(ovr, a_, b_, 272, EYE_STYLE, s=4.0)
    if EYE_STYLE in ("wedge", "shadow", "stare"):
        ovr.line([(263, 104), (262, 92), (264, 80)], "#7a4022", 3.0, a=200)
        ovr.line([(272, 104), (273, 92), (271, 80)], "#7a4022", 3.0, a=200)
    # brows: several overlapping strands flaring outwards
    BL = [((256, 101), (214, 84), (182, 78), 20), ((252, 95), (216, 72), (172, 64), 19), ((238, 86), (206, 64), (166, 50), 14)]
    BR = [((278, 101), (304, 88), (330, 84), 17), ((280, 95), (306, 76), (338, 70), 16), ((290, 87), (314, 70), (344, 56), 12)]
    paint_strands(ovr, BL + BR, rim=3.2, sep=1.6, lo=0.12, hi=1.0, fibres=3)
    # moustache
    M = [((276, 152), (232, 162), (198, 188), 20), ((276, 144), (228, 142), (184, 176), 26), ((276, 138), (240, 130), (206, 150), 16),
         ((268, 152), (300, 162), (322, 180), 17), ((268, 144), (304, 142), (332, 168), 22), ((268, 138), (296, 130), (318, 146), 14)]
    paint_strands(ovr, M, rim=3.4, sep=1.6, lo=0.15, hi=1.0, fibres=4)
    ovr.line([(272, 136), (272, 158)], HAIR_SEP, 2.2)
    ovr.line([(240, 192), (262, 186), (290, 191)], "#3a1c10", 4.5)
    ovr.line([(250, 201), (264, 199), (280, 201)], "#b0754e", 3.0, a=160)
    if PORTRAIT_EYE_HOOK:
        PORTRAIT_EYE_HOOK(res)
    lo, lu = pdown(ovr), pdown(und)
    over(res, lo)
    res[..., 3] = np.maximum(res[..., 3], lo[..., 3])
    under(res, lu)
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Build
# ----------------------------------------------------------------------------
PLACE_CACHE = Path(__file__).with_name("head_placements.json")


def character_cells(sheet):
    out = []
    for r in range(16):
        for c in range(16):
            if (r, c) in UNTOUCHED or (r, c) in WHIP_CELLS or (r, c) in ITEMS or in_portrait(r, c) or r == TURKEY_ROW:
                continue
            if (cell(sheet, r, c)[..., 3] > 128).sum() > 300:      # a few cells hold only stray specks
                out.append((r, c))
    return out


def placements(sheet, cells, refresh=False):
    cache = {}
    if PLACE_CACHE.exists() and not refresh:
        cache = json.loads(PLACE_CACHE.read_text())
    todo = [rc for rc in cells if f"{rc[0]},{rc[1]}" not in cache]
    if todo:
        t0 = time.time()
        print(f"matching heads on {len(todo)} frames", flush=True)
        mt = Matcher(sheet)
        for i, (r, c) in enumerate(todo, 1):
            cache[f"{r},{c}"] = mt.match(cell(sheet, r, c))
            if i % 10 == 0 or i == len(todo):
                print(f"  match {i}/{len(todo)}  {time.time() - t0:.1f}s  ({(time.time() - t0) / i:.2f}s/frame)", flush=True)
        PLACE_CACHE.write_text(json.dumps(cache, indent=0, sort_keys=True))
        print(f"  wrote {PLACE_CACHE}", flush=True)
    return cache


def build_sheet(sheet, refresh=False):
    t0 = time.time()
    out = sheet.copy()
    cells = character_cells(sheet)
    place = placements(sheet, cells, refresh)
    t1 = time.time()
    layers, masks, lums = {}, {}, {}
    for name, T in TEMPLATES.items():
        layers[name] = template_layers(name, sheet)
        layers[name + "#closed"] = layers[name] if T.get("back") else template_layers(name, sheet, closed=True)
        src = cell(sheet, *T["cell"])
        yy = np.mgrid[0:CELL, 0:CELL][0]
        head = ((src[..., 3] > 128) & (yy < T["ymax"])).astype(np.uint8) * 255
        big = Image.new("RGBA", ((CELL + 2 * TPL_PAD) * TSS,) * 2, (0, 0, 0, 0))
        hm = Image.fromarray(np.dstack([head] * 4), "RGBA").resize((CELL * TSS, CELL * TSS), Image.BILINEAR)
        big.paste(hm, (TPL_PAD * TSS, TPL_PAD * TSS))
        masks[name] = big
        g = (src[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)).astype(np.uint8)
        gl = Image.fromarray(np.dstack([g, g, g, head]), "RGBA").resize((CELL * TSS, CELL * TSS), Image.BILINEAR)
        big2 = Image.new("RGBA", big.size, (0, 0, 0, 0))
        big2.paste(gl, (TPL_PAD * TSS, TPL_PAD * TSS))
        lums[name] = big2
    print(f"painted {len(layers)} head templates  {time.time() - t1:.1f}s", flush=True)
    t2 = time.time()
    report = {"cost": {}}
    for i, (r, c) in enumerate(cells, 1):
        key = f"{r},{c}"
        p = dict(place[key])
        ovk = OVERRIDES.get(key, {})
        if "tpl" in ovk:                                  # forced template: take that template's own best fit
            c0, a0, x0_, y0_ = p["per"].get(ovk["tpl"], (0, 0, 0, 0))
            p.update({"tpl": ovk["tpl"], "angle": a0, "sx": x0_, "sy": y0_})
        p.update({k: v for k, v in ovk.items() if k in ("angle", "sx", "sy")})
        out[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = restyle_frame(cell(sheet, r, c), key, p, layers, masks, lums)
        report["cost"][key] = (p["tpl"], p["angle"], place[key]["cost"])
        if i % 30 == 0 or i == len(cells):
            print(f"  frames {i}/{len(cells)}  {time.time() - t2:.1f}s", flush=True)
    t3 = time.time()
    for c in range(16):
        out[TURKEY_ROW * CELL:(TURKEY_ROW + 1) * CELL, c * CELL:(c + 1) * CELL] = restyle_turkey(cell(sheet, TURKEY_ROW, c), f"{TURKEY_ROW},{c}")
    for (r, c), kind in ITEMS.items():
        out[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = restyle_item(cell(sheet, r, c), kind)
    x0, y0, x1, y1 = PORTRAIT
    out[y0:y1, x0:x1] = restyle_portrait(sheet[y0:y1, x0:x1])
    print(f"turkey, items, portrait  {time.time() - t3:.1f}s", flush=True)
    t4 = time.time()
    import heihachi_ewgf                                  # the whip attack: uppercut pose + EWGF whip cells
    heihachi_ewgf.apply(out)
    print(f"EWGF attack frames and whip cells  {time.time() - t4:.1f}s", flush=True)
    # empty pixels keep their original colour; untouched cells are byte-identical
    for (r, c) in UNTOUCHED:
        assert (out[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] == cell(sheet, r, c)).all()
    print(f"sheet built  {time.time() - t0:.1f}s", flush=True)
    return out, report, cells


def free_path(p):
    if p.exists():
        raise SystemExit(f"refusing to overwrite existing file: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def contact_sheet(arr, cells, scale=2, bg=BG, labels=True):
    rows = sorted({r for r, _ in cells} | {TURKEY_ROW})
    img = Image.new("RGBA", (16 * CELL * scale, len(rows) * CELL * scale), bg)
    d = ImageDraw.Draw(img)
    for i, r in enumerate(rows):
        for c in range(16):
            if in_portrait(r, c) or (r, c) in UNTOUCHED or (r, c) in WHIP_CELLS:
                continue
            fr = cell(arr, r, c)
            if fr[..., 3].max() <= 8:
                continue
            img.alpha_composite(on_bg(fr, scale, bg), (c * CELL * scale, i * CELL * scale))
            if labels:
                d.text((c * CELL * scale + 3, i * CELL * scale + 2), f"{r},{c}", font=font(12), fill=(150, 155, 170))
    return img


def cmd_build(args):
    sheet = load_sheet("gold")
    out = Path(args.out)
    if out.resolve() == (ORIG / "char_gold.png").resolve():
        raise SystemExit("refusing to write over the original sheet")
    if not args.replace:
        free_path(out)
    styled, report, cells = build_sheet(sheet, args.rematch)
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(styled, "RGBA").save(out)
    print(f"wrote {out}", flush=True)
    worst = sorted(report["cost"].items(), key=lambda kv: -kv[1][2])[:14]
    print("weakest head fits (frame: template, angle, cost): " + "; ".join(f"{k}: {v[0]} {v[1]} {v[2]:.3f}" for k, v in worst), flush=True)
    if args.previews:
        folder = Path(args.previews)
        p = next_free(folder, "heihachi-full-sheet-on-dark")
        on_bg(styled).convert("RGB").save(p)
        print(f"wrote {p}", flush=True)
        x0, y0, x1, y1 = PORTRAIT
        p = next_free(folder, "heihachi-portrait-2x")
        on_bg(styled[y0:y1, x0:x1], 2).convert("RGB").save(p)
        print(f"wrote {p}", flush=True)
        p = next_free(folder, "heihachi-contact-all-frames-2x")
        contact_sheet(styled, cells, 2).convert("RGB").save(p)
        print(f"wrote {p}", flush=True)
        p = next_free(folder, "heihachi-contact-all-frames-1x-dark-and-sand")
        a, b = contact_sheet(styled, cells, 1, labels=False), contact_sheet(styled, cells, 1, (122, 96, 70, 255), labels=False)
        both = Image.new("RGBA", (a.width, a.height + b.height), BG)
        both.alpha_composite(a, (0, 0))
        both.alpha_composite(b, (0, a.height))
        both.convert("RGB").save(p)
        print(f"wrote {p}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write the full restyled sheet")
    b.add_argument("--out", required=True, help="output PNG; must not exist yet unless --replace")
    b.add_argument("--replace", action="store_true", help="allow writing over --out (only a sheet this tool made)")
    b.add_argument("--rematch", action="store_true", help="recompute the head placements instead of using the cache")
    b.add_argument("--previews", help="folder for preview images (free -vN names)")
    b.set_defaults(fn=cmd_build)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
