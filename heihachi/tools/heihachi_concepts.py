"""Heihachi - concept round 1 for a Spelunky 2 character-sheet reskin.

A fan reskin: a stern old karate master, bald on top, two swept-up grey hair
tufts, thick grey brows and moustache. Everything is drawn by this script from
the game's own sheets (per-pixel recolour + small painted shapes); no outside
art is used.

Concept tool only. It reads the original sheets, never changes them, never
overwrites a file and does NOT write a Data/Textures pack file.

How it works (same rules as cool_valerie.py / armor_king_concepts.py)
  * Recolour is a per-pixel function of the source colour, through ramps that
    run to black, so the original shading and line art survive.
  * Where one source colour must become two materials (Au is one gold), soft
    region polygons pick the ramp; they are placed from the head anchor (top
    of the silhouette) and their edges sit on line art.
  * Tufts, brows, moustache: small supersampled shapes placed from the same
    anchor. The near tuft is drawn over the head, the far one under it.

Commands
  python heihachi_concepts.py boards            all concept boards
  python heihachi_concepts.py boards --only a   one concept (a, b or c)
"""
from __future__ import annotations

import argparse
import math
import time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ORIG = Path(r"C:/Program Files (x86)/Steam/steamapps/common/Spelunky 2/Mods/Packs"
            r"/.db/Original/Data/Textures")
OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-concepts-round1")
CELL = 128
BG = (46, 46, 58, 255)
PORTRAIT = (12 * CELL, 2 * CELL, 16 * CELL, 6 * CELL)
SS = 6                                    # supersampling for painted shapes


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


# ----------------------------------------------------------------------------
# Palettes
# ----------------------------------------------------------------------------
SKIN = ("#44220f", "#874f32", "#b97d55", "#dba67c", "#f1c9a0")     # tanned
HAKAMA = ("#0a0b12", "#1a1e30", "#2f3654", "#4f5a86")              # dark indigo
GI = ("#4f5565", "#a2a9b8", "#e2e6ec", "#ffffff")                  # off-white cloth
BLACKBELT = ("#050507", "#15161c", "#2b2d38", "#474a5a")
SASH = ("#3c0a0e", "#8a1a1e", "#c2302c", "#ef6a50")                # dark red sash
FEATHER = ("#3a3f4c", "#868d9c", "#c9ced6", "#f4f6f8")             # grey-white (hair, turkey)
HAIR_FILL, HAIR_SHADE, HAIR_LIGHT, HAIR_LINE = "#a9afba", "#6f7685", "#e4e8ee", "#0c0c10"

CONCEPTS = {
    "a": {"title": "A - Iron Fist Master", "base": "gold",
          "blurb": "Au base. Gold becomes tanned skin: bald head, bare chest, dark hakama, red sash, bare feet. Tufts, brows, moustache painted."},
    "b": {"title": "B - Karate Gi", "base": "gold",
          "blurb": "Au base. Same head; sleeveless off-white gi top, black belt, white trousers, bare feet."},
    "c": {"title": "C - Old Grinning Demon", "base": "blue",
          "blurb": "Manfred base. His own grey hair with the crown cut bald, eye patch recoloured to skin, grey moustache over his grin, dark gi."},
}


# ----------------------------------------------------------------------------
# Painted hair
# ----------------------------------------------------------------------------
def paint_tuft(c, pts, k, streaks=()):
    """One swept-up hair tuft: black outline, grey fill, a few shade/light strokes."""
    c.line(pts + pts[:1], HAIR_LINE, 4.0 * k)
    c.poly(pts, HAIR_LINE)
    c.poly(pts, HAIR_FILL)
    for a, b, col, w in streaks:
        c.line([a, b], col, w * k)


def tuft_shapes(side, ox, oy, k):
    """Tuft polygon + strokes. side = -1 (left of the head) or +1 (right).
    Local coords: (0, 0) = where the tuft roots on the temple, y up is negative."""
    P = [(8, 15), (1, 17), (-3, 12), (-9, 11), (-6, 6), (-14, 3), (-9, -1), (-17, -7), (-10, -8),
         (-16, -19), (-6, -14), (-4, -19), (2, -9), (8, 0)]
    pts = [(ox + side * -x * k * -1 if False else ox + (x * k if side < 0 else -x * k), oy + y * k) for x, y in P]
    f = (lambda x, y: (ox + (x * k if side < 0 else -x * k), oy + y * k))
    streaks = [(f(5, 11), f(-11, 3), HAIR_SHADE, 1.2), (f(5, 5), f(-13, -6), HAIR_SHADE, 1.2),
               (f(4, -1), f(-12, -16), HAIR_SHADE, 1.1), (f(3, 8), f(-6, 3), HAIR_LIGHT, 1.0),
               (f(3, 1), f(-8, -7), HAIR_LIGHT, 1.0), (f(3, -5), f(-3, -14), HAIR_LIGHT, 0.9)]
    return pts, streaks


def paint_brow(c, a, b, t, k):
    """Thick angled eyebrow from a (outer) to b (inner): dark rim, grey body, light top."""
    c.line([a, b], HAIR_LINE, t + 1.6 * k)
    c.line([a, b], HAIR_FILL, t)
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy) or 1.0
    ox, oy = dy / n * t * 0.22, -dx / n * t * 0.22
    if oy > 0:
        ox, oy = -ox, -oy
    c.line([(a[0] + ox, a[1] + oy), ((a[0] + b[0]) / 2 + ox, (a[1] + b[1]) / 2 + oy)], HAIR_LIGHT, t * 0.30)


def paint_moustache(c, cx, cy, left, right, t, k):
    """Two drooping lobes from under the nose out to the tips left / right."""
    for tip in (left, right):
        mx, my = (cx + tip[0]) / 2, (cy + tip[1]) / 2 - t * 0.10
        pts = [(cx, cy - t * 0.55), (mx, my - t * 0.60), (tip[0], tip[1] - t * 0.20), (tip[0], tip[1] + t * 0.42),
               (mx, my + t * 0.62), (cx, cy + t * 0.48)]
        c.line(pts + pts[:1], HAIR_LINE, 1.7 * k)
        c.poly(pts, HAIR_LINE)
        c.poly(pts, HAIR_FILL)
        c.line([(cx, cy - t * 0.22), (mx, my - t * 0.25), (tip[0], tip[1])], HAIR_LIGHT, t * 0.26)
        c.line([(cx, cy + t * 0.30), (mx, my + t * 0.38)], HAIR_SHADE, t * 0.20)
    c.line([(cx, cy - t * 0.5), (cx, cy + t * 0.45)], HAIR_SHADE, 0.9 * k)


# ----------------------------------------------------------------------------
# Au (char_gold) - concepts A and B
# ----------------------------------------------------------------------------
AU_REF = {}


def head_anchor(src):
    """Top of the silhouette and the centre of its top rows."""
    ys, xs = np.nonzero(src[..., 3] > 128)
    top = ys.min()
    return xs[ys < top + 30].mean(), float(top)


def restyle_au(src, concept, pose, portrait=False, ref=None):
    h, s, v = to_hsv(src)
    shape = src.shape
    base = src[..., :3].astype(np.float32)
    opf = (src[..., 3] / 255.0).astype(np.float32)
    k = 4.0 if portrait else 1.0
    b = concept == "b"
    if portrait:
        dx = dy = 0.0
    else:
        ax, ay = head_anchor(src)
        dx, dy = ax - ref[0], ay - ref[1]

    # ---- recolour: the whole figure is one gold, so the ramp is the skin ----
    skin = ramp(v, SKIN, 0.22, 1.0)
    out = skin
    if pose == "turkey":
        out = ramp(v, FEATHER, 0.22, 0.98)
    elif pose in ("front", "back") or portrait:
        if portrait:
            legs = region(shape, [(163, 316), (288, 334), (292, 420), (286, 472), (226, 474), (220, 440), (206, 474),
                                  (132, 474), (150, 392), (160, 350)])
            belt = region(shape, [(163, 313), (288, 331), (288, 352), (163, 344)])
            torso = region(shape, [(160, 222), (250, 232), (300, 226), (312, 250), (296, 334), (163, 318), (150, 290)])
        else:
            legs = region(shape, off([(52, 99.5), (81, 97.5), (83.5, 113.2), (49.5, 113.2)], dx, dy))
            belt = region(shape, off([(52, 97.2), (81, 95.6), (81, 100.6), (52, 102.2)], dx, dy))
            torso = region(shape, off([(51, 84), (82, 84), (82, 97), (52, 99)], dx, dy))
        lo, hi = (0.22, 1.0)
        if not b:
            out = out + (ramp(v, HAKAMA, lo, hi) - out) * legs[..., None]
            out = out + (ramp(v, SASH, lo, hi) - out) * belt[..., None]
        else:
            out = out + (ramp(v, GI, lo, hi) - out) * np.maximum(legs, torso)[..., None]
            out = out + (ramp(v, BLACKBELT, lo, hi) - out) * belt[..., None]
    res = np.dstack([out, src[..., 3].astype(np.float32)])

    # ---- painted hair ---------------------------------------------------
    c_over, c_under = Canvas(shape), Canvas(shape)
    if portrait:
        c_over.ellipse(267, 38, 17, 23, "#e9bb92")                      # paint out the forehead gem
        c_over.ellipse(262, 32, 9, 12, "#f1c9a0")
        pts, st = tuft_shapes(-1, 112, 100, 3.5)
        paint_tuft(c_over, pts, 3.4, st)
        pts, st = tuft_shapes(+1, 322, 96, 3.5)
        paint_tuft(c_under, pts, 3.4, st)
        paint_brow(c_over, (178, 76), (248, 95), 13, 4)
        paint_brow(c_over, (330, 78), (284, 95), 12, 4)
        c_over.line([(192, 101), (242, 104)], "#1a0d08", 6)
        c_over.line([(288, 104), (322, 101)], "#1a0d08", 6)
        paint_moustache(c_over, 272, 150, (192, 170), (326, 164), 26, 4)
        c_over.line([(238, 186), (262, 181), (290, 185)], "#3a1c10", 5)
    elif pose in ("front", "crouch", "icon"):
        X = lambda x, y: (x + dx, y + dy)
        c_over.ellipse(77.5 + dx, 46 + dy, 3.8, 5.6, "#e6b48c")          # paint out the forehead gem
        c_over.ellipse(76.6 + dx, 44.6 + dy, 2.0, 2.8, "#f1c9a0")
        pts, st = tuft_shapes(-1, 37 + dx, 45 + dy, 1.0)
        paint_tuft(c_over, pts, 1.0, st)
        pts, st = tuft_shapes(+1, 95 + dx, 43 + dy, 1.0)
        paint_tuft(c_under, pts, 1.0, st)
        paint_brow(c_over, X(52, 55.8), X(68.5, 60.5), 3.4, 1)
        paint_brow(c_over, X(93.5, 55.8), X(83, 60.2), 3.1, 1)
        c_over.line([X(55, 62.8), X(67.5, 63.6)], "#1a0d08", 1.7)
        c_over.line([X(84, 63.4), X(92.5, 62.8)], "#1a0d08", 1.7)
        paint_moustache(c_over, 77.5 + dx, 75.6 + dy, X(56, 80.5), X(92.5, 79), 6.6, 1)
        c_over.line([X(69, 84.2), X(76, 83), X(84, 84)], "#3a1c10", 1.3)
    elif pose == "back":
        X = lambda x, y: (x + dx, y + dy)
        band = [X(29, 60), X(35, 54), X(41, 61), X(47, 57), X(53, 63), X(59, 59), X(64, 64), X(70, 59), X(76, 63),
                X(82, 57), X(88, 61), X(94, 54), X(100, 60), X(98, 70), X(88, 79), X(64, 84), X(40, 79), X(31, 70)]
        cb = Canvas(shape)
        cb.poly(band, HAIR_FILL)
        for i in range(9):
            x = 36 + i * 7
            cb.line([X(x, 64 + abs(i - 4) * 0.4), X(x + (i - 4) * 0.5, 80 - abs(i - 4) * 1.2)],
                    HAIR_SHADE if i % 2 else HAIR_LIGHT, 1.1)
        cb.line([X(29, 60), X(35, 54), X(41, 61), X(47, 57), X(53, 63), X(59, 59), X(64, 64), X(70, 59), X(76, 63),
                 X(82, 57), X(88, 61), X(94, 54), X(100, 60)], HAIR_LINE, 1.3)
        over(res, cb.arr(), clip=opf * sstep(v, 0.20, 0.42), shade=np.clip(v / 0.86, 0.45, 1.08))
        for side, ox in ((-1, 33), (+1, 97)):
            pts, st = tuft_shapes(side, ox + dx, 47 + dy, 1.0)
            paint_tuft(c_under, pts, 1.0, st)
    elif pose == "turkey":
        pts, st = tuft_shapes(-1, 30 + dx, 42 + dy, 1.0)
        paint_tuft(c_over, pts, 1.0, st)
        pts, st = tuft_shapes(+1, 90 + dx, 36 + dy, 1.0)
        paint_tuft(c_under, pts, 1.0, st)
    lay = c_over.arr()
    over(res, lay)
    res[..., 3] = np.maximum(res[..., 3], lay[..., 3])
    under(res, c_under.arr())
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Manfred (char_blue) - concept C
# ----------------------------------------------------------------------------
def restyle_manfred(src, pose, portrait=False, ref=None):
    h, s, v = to_hsv(src)
    shape = src.shape
    base = src[..., :3].astype(np.float32)
    opf = (src[..., 3] / 255.0).astype(np.float32)
    k = 4.0 if portrait else 1.0
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
    if portrait:
        dx = dy = 0.0
    else:
        ax, ay = head_anchor(src)
        dx, dy = ax - ref[0], ay - ref[1]

    lim = 0.20 if portrait else 0.14
    neutral = sstep(s, lim, lim - 0.08)
    blue = hue_band(h, 196, 245, 8) * sstep(s, lim, lim + 0.14)
    skinw = hue_band(h, 2, 40, 6) * sstep(s, lim - 0.02, lim + 0.10)
    neutral = neutral * (1 - np.maximum(blue, skinw))

    if portrait:
        head = sstep(yy, 262, 252) * (1 - region(shape, [(120, 240), (236, 246), (236, 300), (120, 300)]))
        hair = ramp(v, FEATHER, 0.10, 0.56)
        skin = ramp(v, SKIN, 0.12, 0.70)
        patch = ramp(v, SKIN[1:], 0.14, 0.92)
        gi = ramp(v, HAKAMA, 0.12, 0.90)
        keep = region(shape, [(214, 248), (126, 252), (118, 288), (150, 300), (150, 384), (232, 388), (264, 330),
                              (252, 280)])                     # the bomb stays a bomb
        neutral = neutral * (1 - keep)
    else:
        chin = 90.0 + dy
        head = sstep(yy, chin + 1.5, chin - 1.5)
        if pose in ("crouch", "icon"):
            head = np.ones(shape[:2], np.float32) * (1.0 if pose == "icon" else 1.0)
            if pose == "crouch":
                head = sstep(xx, 44 + dx, 50 + dx)       # the arms lie to the left of the head
        hair = ramp(v, FEATHER, 0.10, 0.50)
        skin = ramp(v, SKIN, 0.14, 0.66)
        patch = ramp(v, SKIN[1:], 0.20, 0.95)
        gi = ramp(v, HAKAMA, 0.16, 0.92)
    if pose == "turkey":
        blue_col = ramp(v, FEATHER, 0.20, 0.92)
    else:
        blue_col = gi + (patch - gi) * head[..., None]
    out = base.copy()
    for w, col in ((neutral, hair), (skinw, skin), (blue, blue_col)):
        out = out + (col - base) * w[..., None]
    res = np.dstack([out, src[..., 3].astype(np.float32)])

    # ---- bald crown: cut the top spikes, paint a skin dome over the hair ----
    if pose != "turkey":
        if portrait:
            cx, cy, rx, ry, x0, x1 = 266.0, 150.0, 84.0, 92.0, 196.0, 330.0
        elif pose == "back":
            cx, cy, rx, ry, x0, x1 = 64.0 + dx, 50.0 + dy, 27.0, 27.0, 40.0 + dx, 88.0 + dx
        else:
            cx, cy, rx, ry, x0, x1 = 67.0 + dx, 49.0 + dy, 24.0, 26.0, 46.0 + dx, 89.0 + dx
        ow = 2.6 * k
        side = sstep(xx, x0 - 2 * k, x0 + 2 * k) * sstep(xx, x1 + 2 * k, x1 - 2 * k)
        upper = sstep(yy, cy - ry * 0.30, cy - ry * 0.55)
        outer = ell_region(shape, cx, cy, rx + ow, ry + ow)
        inner = ell_region(shape, cx, cy, rx, ry)
        cut = (1 - outer) * side * sstep(yy, cy - ry * 0.2, cy - ry * 0.5)
        res[..., 3] *= (1 - cut)
        hairish = np.clip(neutral * 1.4, 0, 1) * opf
        ring = (outer - inner) * side * upper * hairish
        res[..., :3] = res[..., :3] * (1 - ring[..., None]) + np.array([6, 5, 6], np.float32) * ring[..., None]
        # skin dome with a soft highlight, only where there was hair
        d = np.sqrt(((xx - (cx - rx * 0.25)) / rx) ** 2 + ((yy - (cy - ry * 0.55)) / ry) ** 2)
        tone = ramp(np.clip(0.60 - d * 0.22, 0.30, 0.62), SKIN, 0.14, 0.66)
        dome = inner * side * upper * hairish
        res[..., :3] = res[..., :3] * (1 - dome[..., None]) + tone * dome[..., None]

    # ---- painted hair -------------------------------------------------------
    c = Canvas(shape)
    if portrait:
        paint_brow(c, (206, 100), (270, 114), 17, 4)
        paint_brow(c, (344, 108), (298, 124), 13, 4)
        paint_moustache(c, 300, 193, (226, 212), (348, 204), 22, 4)
    elif pose in ("front", "crouch", "icon"):
        X = lambda x, y: (x + dx, y + dy)
        paint_brow(c, X(50, 43.5), X(71, 47.0), 4.2, 1)
        paint_brow(c, X(93, 50), X(83.5, 52.5), 3.2, 1)
        paint_moustache(c, 78 + dx, 70.6 + dy, X(61.5, 75.5), X(92.5, 74), 5.6, 1)
    over(res, c.arr(), clip=opf)
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Boards
# ----------------------------------------------------------------------------
# (row, col, label, pose)
SAMPLES = [(0, 0, "idle", "front"), (0, 3, "run", "front"), (5, 1, "back / climb", "back"),
           (1, 1, "crouch", "crouch"), (2, 1, "jump", "front"), (11, 0, "head icon", "icon"),
           (10, 0, "turkey", "turkey"), (10, 6, "turkey 2", "turkey")]


def restyle(key, sheet, src, pose, portrait=False):
    ref = head_anchor(cell(sheet, 0, 0))
    if key in ("a", "b"):
        return restyle_au(src, key, pose, portrait, ref)
    return restyle_manfred(src, pose, portrait, ref)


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


def panel(frames, port):
    """4x2 sprites at 4x (nearest) + portrait at 2x (nearest) + a game-scale strip."""
    s = 4
    pan = Image.new("RGBA", (4 * CELL * s + 1024, 2 * CELL * s + 150), BG)
    for i, fr in enumerate(frames):
        pan.alpha_composite(on_bg(fr, s), ((i % 4) * CELL * s, (i // 4) * CELL * s))
    pan.alpha_composite(on_bg(port, 2), (4 * CELL * s, 0))
    # game scale: 1x on the cave-ish dark and on a light sand tone
    y = 2 * CELL * s + 12
    for j, bg in enumerate(((46, 46, 58, 255), (122, 96, 70, 255))):
        x = 10 + j * 1030
        for i, fr in enumerate(frames):
            pan.alpha_composite(on_bg(fr, 1, bg), (x + i * CELL, y))
    return pan


def cmd_boards(args):
    t_all = time.time()
    keys = [args.only] if args.only else list(CONCEPTS)
    sheets = {}
    afters = []
    for key in keys:
        con = CONCEPTS[key]
        t0 = time.time()
        if con["base"] not in sheets:
            sheets[con["base"]] = load_sheet(con["base"])
        sheet = sheets[con["base"]]
        before, after = [], []
        for i, (r, c, label, pose) in enumerate(SAMPLES, 1):
            src = cell(sheet, r, c)
            before.append(src)
            after.append(restyle(key, sheet, src, pose))
            print(f"[{key}] frame {i}/{len(SAMPLES)} {label}  {time.time() - t0:.1f}s", flush=True)
        x0, y0, x1, y1 = PORTRAIT
        t1 = time.time()
        psrc = sheet[y0:y1, x0:x1]
        pdst = restyle(key, sheet, psrc, "front", portrait=True)
        print(f"[{key}] portrait {time.time() - t1:.1f}s", flush=True)
        pb, pa = panel(before, psrc), panel(after, pdst)
        afters.append((con, pa))
        pad, head = 24, 100
        img = Image.new("RGBA", (pb.width + pad * 2, head + (pb.height + 56) * 2 + pad), (24, 24, 32, 255))
        d = ImageDraw.Draw(img)
        d.text((pad, 10), "Heihachi  " + con["title"], font=font(44), fill=(255, 255, 255))
        d.text((pad, 62), con["blurb"], font=font(24), fill=(190, 195, 210))
        y = head
        for label, pan in ((f"BEFORE (char_{con['base']})", pb), ("AFTER", pa)):
            d.text((pad, y + 6), label, font=font(30), fill=(255, 210, 90))
            img.alpha_composite(pan, (pad, y + 52))
            for i, (_, _, name, _) in enumerate(SAMPLES):
                d.text((pad + (i % 4) * 512 + 10, y + 60 + (i // 4) * 512), name, font=font(20), fill=(150, 155, 170))
            d.text((pad + 2060 - 190, y + 52 + pan.height - 150 - 26), "game scale (1x)", font=font(18), fill=(150, 155, 170))
            y += pan.height + 56
        p = next_free(OUT_DIR, f"heihachi-concept-{key}-{con['title'].split(' - ')[1].lower().replace(' ', '-')}-before-after")
        img.convert("RGB").save(p)
        print(f"[{key}] wrote {p}  ({time.time() - t0:.1f}s)", flush=True)
    if len(afters) > 1:
        pad = 24
        hgt = sum(a.height + 76 for _, a in afters) + pad
        ov = Image.new("RGBA", (afters[0][1].width + pad * 2, hgt), (24, 24, 32, 255))
        d = ImageDraw.Draw(ov)
        y = 8
        for con, a in afters:
            d.text((pad, y + 2), con["title"], font=font(36), fill=(255, 255, 255))
            d.text((pad + 520, y + 14), con["blurb"], font=font(21), fill=(190, 195, 210))
            ov.alpha_composite(a, (pad, y + 62))
            y += a.height + 76
        p = next_free(OUT_DIR, "heihachi-concepts-overview-all")
        ov.convert("RGB").save(p)
        print(f"wrote {p}", flush=True)
    print(f"total {time.time() - t_all:.1f}s", flush=True)


def main():
    global OUT_DIR
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("boards", help="write before/after concept boards")
    b.add_argument("--only", choices=list(CONCEPTS))
    b.add_argument("--out-dir", help=f"folder for the boards (default {OUT_DIR}); files get a free -vN name")
    b.set_defaults(fn=cmd_boards)
    args = ap.parse_args()
    if args.out_dir:
        OUT_DIR = Path(args.out_dir)
    args.fn(args)


if __name__ == "__main__":
    main()
