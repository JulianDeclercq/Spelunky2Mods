"""Armor King - concept round 1 for a Spelunky 2 character-sheet reskin.

A fan reskin: a black jaguar-masked wrestler. Everything is drawn by this
script from the game's own sheets (per-pixel recolour + small painted shapes);
no outside art is used.

Concept tool only. It reads the original sheets, never changes them, never
overwrites a file and does NOT write a Data/Textures pack file.

How it works (same rules as cool_valerie.py)
  * Recolour is a per-pixel function of the source colour: brightness goes
    through a ramp that runs to black, so the original fade of every material
    into the line art survives. Class membership is soft (0..1), not yes/no.
  * Where one source colour must become two materials (Dirk's helmet and his
    cloth mask are the same grey), a soft region polygon picks the ramp. The
    polygons are placed from an anchor found in the frame (Dirk: the yellow
    crest; Nekka: the skull) and their edges sit on line art.
  * Ears, nose, fangs, spots, scarf: small supersampled shapes, placed from
    the same anchor. Ears go *under* the sprite, so the silhouette only grows
    by the ears.

Commands
  python armor_king_concepts.py boards            all concept boards
  python armor_king_concepts.py boards --only a   one concept (a, b or c)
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
OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/armor-king-concepts-round1")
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
FUR = ("#09090c", "#18191f", "#2d2f3a", "#4b4e5e")        # black fur, cold highlight
GOLD = ("#6e3f06", "#c98a12", "#f2c236", "#ffe98a")       # muzzle / spots
CREAM = ("#7b5a2a", "#d9b56c", "#f3dfa6", "#fff6da")
SKIN = ("#6a3c2c", "#b97c58", "#e3ac84", "#f6d2ae")
VIOLET = ("#110d1b", "#2a2140", "#4c3f74", "#7c6cae")     # dark top
TIGHTS = ("#0a0a0f", "#1b1c26", "#34364a", "#565a78")
RED = ("#3c060e", "#8f1420", "#d42a30", "#ff7a62")        # scarf / cape
EYE_DARK = ("#0d0b10", "#1d181f", "#30272c", "#44383a")   # fur around the eyes
IVORY = ("#6b6250", "#b9b096", "#e9e3cf", "#fffdf2")

CONCEPTS = {
    "a": {"title": "A - Night Jaguar", "base": "gray",
          "blurb": "Dirk base. His helmet IS the mask: black fur, gold muzzle + studs-as-spots, red eyes, dark violet gear. No cape."},
    "b": {"title": "B - Bare-Chest Luchador", "base": "gray",
          "blurb": "Dirk base. Gold eye patch + cream muzzle, bare chest and arms, black tights, red cape behind the body."},
    "c": {"title": "C - Jaguar Pelt", "base": "olive",
          "blurb": "Nekka base. Her beast skull becomes a black jaguar head with ivory fangs and gold eyes; bare muscle, black singlet, red scarf-tail."},
}


# ----------------------------------------------------------------------------
# Dirk (char_gray) - concepts A and B
# ----------------------------------------------------------------------------
CREST_REF = (75.5, 38.5)        # crest centroid in the idle frame; templates use idle coords


def find_crest(src, k=1):
    """Centroid of the yellow helmet crest: the topmost big yellow blob."""
    h, s, v = to_hsv(src)
    yel = (src[..., 3] > 8) & (h > 40) & (h < 72) & (s > 0.30) & (v > 0.45)
    best = None
    for pts in components(yel):
        if len(pts) < 12 * k * k:
            continue
        cy, cx = pts[:, 0].mean(), pts[:, 1].mean()
        if best is None or cy < best[1]:
            best = (cx, cy, len(pts))
    return best


def dirk_classes(src, portrait=False):
    h, s, v = to_hsv(src)
    lim = 0.24 if portrait else 0.18
    neutral = sstep(s, lim, lim - 0.10)
    # painted portrait: the armour carries a faint violet tint, still "grey"
    if portrait:
        neutral = np.maximum(neutral, hue_band(h, 200, 300) * sstep(s, 0.45, 0.30))
    yellow = hue_band(h, 42, 72) * sstep(s, 0.14, 0.30)
    skin = hue_band(h, 8, 40) * sstep(s, lim - 0.10, lim) * (1 - yellow)
    red = hue_band(h, 318, 6) * sstep(s, lim - 0.10, lim)
    neutral = neutral * (1 - np.maximum(yellow, np.maximum(skin, red)))
    return {"h": h, "s": s, "v": v, "neutral": neutral, "yellow": yellow, "skin": skin, "red": red}


def dirk_head_geometry(pose, dx, dy, k, shape):
    """Soft regions + paint positions, in frame pixels. Templates are in idle-frame
    coordinates (k = 1) and shifted by the anchor offset; the portrait has its own."""
    g = {}
    if pose == "front":
        g["head"] = ell_region(shape, 64 + dx, 57 + dy, 41, 37.5)
        g["muzzle"] = region(shape, off([(49.5, 54), (49.5, 80), (54, 87), (62, 91.5), (74, 94), (88, 92.5),
                                         (92.5, 85), (92.5, 54)], dx, dy))
        g["ears"] = [(42.5 + dx, 25.5 + dy, 6.3, 8.6, -32), (90 + dx, 25 + dy, 6.3, 8.6, 32)]
        g["nose"] = (73.5 + dx, 67.5 + dy, 1.0)
        g["spots"] = [(43 + dx, 31 + dy), (53 + dx, 26.5 + dy), (59.5 + dx, 33 + dy), (94 + dx, 30.5 + dy),
                      (39 + dx, 58 + dy), (37.5 + dx, 70 + dy), (43 + dx, 80 + dy)]
    elif pose == "back":
        g["head"] = ell_region(shape, 64 + dx, 55 + dy, 43, 39)
        g["muzzle"] = np.zeros(shape[:2], np.float32)
        g["ears"] = [(40 + dx, 23.5 + dy, 6.3, 8.6, -32), (88 + dx, 23.5 + dy, 6.3, 8.6, 32)]
        g["nose"] = None
        g["spots"] = [(46 + dx, 26 + dy), (64 + dx, 24 + dy), (82 + dx, 26 + dy),
                      (44 + dx, 56 + dy), (60 + dx, 64 + dy), (78 + dx, 58 + dy), (88 + dx, 68 + dy),
                      (50 + dx, 74 + dy), (70 + dx, 78 + dy), (38 + dx, 68 + dy)]
    elif pose == "turkey":
        g["head"] = np.ones(shape[:2], np.float32)
        g["muzzle"] = np.zeros(shape[:2], np.float32)
        g["ears"] = [(38 + dx, 24 + dy, 6.3, 8.6, -34), (83 + dx, 21.5 + dy, 6.3, 8.6, 20)]
        g["nose"] = None
        g["spots"] = [(40 + dx, 31 + dy), (52 + dx, 27 + dy)]
    return g


def paint_ears(shape, ears, k, inner, fur_mid="#23242f", fur_hi="#3d4056"):
    c = Canvas(shape)
    for cx, cy, rx, ry, rot in ears:
        c.ellipse(cx, cy, rx + 2.3 * k, ry + 2.3 * k, "#000000", rot)          # outline
    for cx, cy, rx, ry, rot in ears:
        c.ellipse(cx, cy, rx, ry, fur_mid, rot)
        sx = -1 if rot < 0 else 1
        c.ellipse(cx - sx * 1.2 * k, cy - 1.5 * k, rx * 0.72, ry * 0.78, fur_hi, rot)
        c.ellipse(cx + sx * 0.6 * k, cy + 1.2 * k, rx * 0.50, ry * 0.62, inner, rot)
        c.ellipse(cx + sx * 0.9 * k, cy + 2.4 * k, rx * 0.26, ry * 0.40, "#3a1c08", rot)
    return c.arr()


def paint_muzzle(shape, nose, k, fang=True):
    """Nose, mouth split, two fangs, whisker dots. nose = (x, y, facing scale)."""
    x, y, _ = nose
    c = Canvas(shape)
    c.poly([(x - 5.2 * k, y - 2.6 * k), (x + 5.2 * k, y - 2.6 * k), (x + 3.2 * k, y + 1.2 * k),
            (x, y + 3.4 * k), (x - 3.2 * k, y + 1.2 * k)], "#07060a")
    c.ellipse(x - 1.6 * k, y - 1.5 * k, 1.5 * k, 0.7 * k, "#4a4852")                 # nose glint
    c.line([(x, y + 3 * k), (x, y + 7.5 * k)], "#1a0f06", 1.3 * k)
    c.line([(x, y + 7.5 * k), (x - 4 * k, y + 10.5 * k), (x - 10 * k, y + 11 * k), (x - 15 * k, y + 8.5 * k)],
           "#1a0f06", 1.5 * k)
    c.line([(x, y + 7.5 * k), (x + 4 * k, y + 10.5 * k), (x + 9 * k, y + 11 * k), (x + 13 * k, y + 8.5 * k)],
           "#1a0f06", 1.5 * k)
    if fang:
        for fx in (-8.5, 7.5):
            c.poly([(x + (fx - 2.3) * k, y + 10.3 * k), (x + (fx + 2.3) * k, y + 10.3 * k),
                    (x + fx * k, y + 16 * k)], "#1a0f06")
            c.poly([(x + (fx - 1.5) * k, y + 10.6 * k), (x + (fx + 1.5) * k, y + 10.6 * k),
                    (x + fx * k, y + 14.4 * k)], "#fff8e4")
    for wx, wy in ((-11, 4.5), (-14.5, 6.5), (-10.5, 7.8), (9.5, 4.5), (12.5, 6.5)):
        c.ellipse(x + wx * k, y + wy * k, 0.75 * k, 0.75 * k, "#3a2006", a=210)
    return c.arr()


def paint_spots(shape, spots, k, col="#e2a622", ring=False):
    c = Canvas(shape)
    for i, (x, y) in enumerate(spots):
        r = (1.5 + 0.35 * ((i * 7) % 3)) * k
        if ring:
            c.ellipse(x, y, r * 1.5, r * 1.25, col, rot=(i * 37) % 180)
            c.ellipse(x + 0.2 * k, y + 0.1 * k, r * 0.7, r * 0.55, "#000000", rot=(i * 37) % 180, a=0)
        else:
            c.ellipse(x, y, r, r * 0.85, col, rot=(i * 37) % 180)
    return c.arr()


def restyle_dirk(src, concept, pose, portrait=False):
    """One Dirk frame (or the portrait) -> Armor King. Returns RGBA uint8."""
    cls = dirk_classes(src, portrait)
    v = cls["v"]
    shape = src.shape
    base = src[..., :3].astype(np.float32)
    luma = (base @ np.array([0.299, 0.587, 0.114], np.float32)) / 255.0
    opf = (src[..., 3] / 255.0).astype(np.float32)
    k = 4.0 if portrait else 1.0

    # ---- geometry -----------------------------------------------------
    if portrait:
        g = {}
        g["head"] = region(shape, [(182, 70), (215, 22), (262, 2), (330, 0), (392, 16), (432, 60), (446, 120),
                                   (436, 196), (410, 246), (366, 272), (312, 281), (262, 268), (218, 236),
                                   (192, 190), (182, 130)])
        g["muzzle"] = region(shape, [(243, 178), (243, 222), (252, 247), (276, 268), (312, 279), (352, 273),
                                     (384, 257), (397, 238), (399, 196), (372, 182), (300, 196)])
        g["ears"] = [(212, 50, 22, 29, -36), (414, 52, 22, 29, 34)]
        g["nose"] = (357, 216, 1.0)
        g["spots"] = [(262, 62), (300, 34), (348, 26), (392, 52), (236, 104), (316, 76), (420, 96), (270, 104),
                      (206, 150), (214, 196), (232, 228), (200, 112)]
        crest = (0, 0)
        dx = dy = 0.0
    else:
        crest = find_crest(src)
        if pose == "back" or crest is None:
            # no crest: anchor on the silhouette (top of the head, centre of its top rows)
            ys, xs = np.nonzero(src[..., 3] > 128)
            top = ys.min()
            cxs = xs[ys < top + 30].mean()
            dx, dy = cxs - 64.0, top - 17.0
        elif pose == "turkey":
            dx, dy = crest[0] - 84.0, crest[1] - 38.0
        else:
            dx, dy = crest[0] - CREST_REF[0], crest[1] - CREST_REF[1]
        g = dirk_head_geometry("front" if pose in ("crouch", "icon") else pose, dx, dy, 1.0, shape)
        if pose == "icon":
            g["head"] = np.ones(shape[:2], np.float32)
    head, muz = g["head"], g["muzzle"] * g["head"]

    # ---- ramps ---------------------------------------------------------
    b = concept == "b"
    if portrait:
        fur = ramp(v, FUR + ("#b47a14", "#ffd94a", "#fff3b0"), 0.10, 1.0)
        fur_dark = ramp(v, FUR, 0.10, 0.62)
        fur_gold = ramp(v, ("#8a5a0e", "#f0b92e", "#fff0a8"), 0.58, 0.92)
        rivet = sstep(v, 0.58, 0.66) * sstep(cls["s"], 0.13, 0.07)
        fur = fur_dark + (fur_gold - fur_dark) * rivet[..., None]
        muzzle_gold = ramp(v, CREAM if b else GOLD, 0.12, 0.62)
        suit_lo, suit_hi = 0.10, 0.66
    else:
        # helmet greys run 0.27-0.55; the rivets are the only thing above 0.6 -> gold spots
        fur_dark = ramp(v, FUR, 0.20, 0.57)
        fur_gold = ramp(v, ("#8a5a0e", "#f0b92e", "#fff0a8"), 0.58, 0.95)
        fur = fur_dark + (fur_gold - fur_dark) * sstep(v, 0.58, 0.66)[..., None]
        muzzle_gold = ramp(v, CREAM if b else GOLD, 0.20, 0.57)
        suit_lo, suit_hi = 0.20, 0.62

    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
    if not b:
        suit = ramp(v, VIOLET, suit_lo, suit_hi)
    else:
        # bare chest above the belt line, black tights below
        if portrait:
            # painted portrait: the armoured sleeves become bare arms, the shirt a bare torso
            torso = region(shape, [(168, 250), (196, 226), (238, 214), (262, 262), (300, 282), (338, 288),
                                   (352, 366), (300, 380), (238, 352), (214, 300)])
            arms = np.maximum(region(shape, [(60, 250), (120, 180), (190, 170), (236, 214), (170, 262), (130, 280)]),
                              region(shape, [(290, 262), (350, 250), (440, 240), (460, 280), (430, 330), (380, 330),
                                             (300, 300)]))
            up = np.maximum(torso * sstep(v, 0.30, 0.24), arms)
            skin_ramp = np.where((v < 0.27)[..., None] & (torso > 0.5)[..., None],
                                 ramp(np.clip(v * 2.6, 0, 1), SKIN, 0.10, 0.62), ramp(v, SKIN, 0.16, 0.70))
        else:
            split = dirk_belt_y(src, cls, pose, dy)
            up = sstep(yy, split + 1.0, split - 1.0)
            skin_ramp = ramp(v, SKIN, suit_lo, suit_hi - 0.04)
        tights = ramp(v, TIGHTS, suit_lo, suit_hi)
        suit = tights + (skin_ramp - tights) * up[..., None]
        if pose == "back" and not portrait:
            cape = region(shape, off([(45, 82), (83, 82), (88, 96), (91, 107), (37, 107), (40, 96)], dx, dy))
            suit = suit + (ramp(v, RED, suit_lo, suit_hi) - suit) * cape[..., None]
    if pose == "turkey":
        # the turkey's body: gold jaguar coat; the helmet above the brim: black fur
        brim = sstep(yy, crest[1] + 11.5, crest[1] + 9.5) if crest else np.zeros_like(v)
        coat = ramp(v, GOLD, 0.20, 0.62)
        grey = coat + (fur - coat) * brim[..., None]
    else:
        grey = suit + (fur - suit) * head[..., None]
        grey = grey + (muzzle_gold - grey) * muz[..., None]

    # skin inside the head = the eye opening
    if b:
        eye_skin = ramp(luma, GOLD, 0.16, 0.86)
    else:
        eye_skin = ramp(luma, EYE_DARK, 0.16, 0.86)
    skin_col = base + (eye_skin - base) * head[..., None]
    # eyes: push the pink iris to a hot red
    red_col = base * np.array([1.12, 0.45, 0.40], np.float32)
    red_col = base + (red_col - base) * head[..., None]
    # crest and buttons: a deeper gold
    yel_col = base * np.array([1.0, 0.86, 0.42], np.float32) + np.array([8, 0, 0], np.float32)
    if b and not portrait and pose != "turkey":
        # bare chest: the two shirt buttons go
        nob = ramp(np.clip(v * 0.62, 0, 1), SKIN, suit_lo, suit_hi - 0.04)
        yel_col = yel_col + (nob - yel_col) * (1 - head)[..., None]

    out = base.copy()
    for w, col in ((cls["neutral"], grey), (cls["skin"], skin_col), (cls["red"], red_col), (cls["yellow"], yel_col)):
        out = out + (col - base) * w[..., None]
    res = np.dstack([out, src[..., 3].astype(np.float32)])

    # ---- painted details ----------------------------------------------
    shade = np.clip(v / (0.50 if not portrait else 0.45), 0.25, 1.25)
    if pose != "turkey":
        fur_zone = cls["neutral"] * head * (1 - muz) * sstep(v, 0.22, 0.34) * (1 - sstep(v, 0.56, 0.62))
        over(res, paint_spots(shape, g["spots"], k, ring=portrait), clip=fur_zone * 0.92, shade=shade)
    else:
        body_zone = cls["neutral"] * (1 - brim) * sstep(v, 0.25, 0.36)
        rosettes = [(40 + dx, 62 + dy), (30 + dx, 78 + dy), (48 + dx, 84 + dy), (62 + dx, 96 + dy), (36 + dx, 96 + dy),
                    (78 + dx, 92 + dy), (56 + dx, 70 + dy), (94 + dx, 84 + dy), (50 + dx, 106 + dy), (24 + dx, 92 + dy)]
        over(res, paint_spots(shape, rosettes, 1.6, col="#2a1604"), clip=body_zone * 0.85)
        over(res, paint_spots(shape, g["spots"], k), clip=cls["neutral"] * brim * sstep(v, 0.22, 0.34), shade=shade)
    if g["nose"] is not None:
        over(res, paint_muzzle(shape, g["nose"], k), clip=opf * np.clip(muz * 1.5, 0, 1))
    if b and pose in ("front", "back") and not portrait:
        under(res, paint_cape_sprite(shape, dx, dy + (0 if pose == "front" else -4)))
    if b and portrait:
        under(res, paint_cape_portrait(shape))
    under(res, paint_ears(shape, g["ears"], k, inner="#c98a12" if not b else "#e9c877"))
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


def dirk_belt_y(src, cls, pose, dy):
    """Row where chest ends and tights begin: just above the two yellow buttons."""
    yel = (cls["yellow"] > 0.6) & (src[..., 3] > 8)
    rows = [pts[:, 0].mean() for pts in components(yel) if 3 <= len(pts) < 40 and pts[:, 0].mean() > 80 + dy]
    if rows:
        return max(rows) + 5.5
    return 105.5 + dy


def paint_cape_sprite(shape, dx, dy):
    """Red cape hanging behind the body (drawn UNDER the sprite: it only shows
    beside the body and between the limbs, and widens the silhouette a little)."""
    c = Canvas(shape)
    pts = off([(47, 89), (81, 89), (92, 101), (97, 113), (93, 118.5), (82, 115.5), (72, 119), (60, 116),
               (48, 119), (38, 115.5), (31, 118), (30, 112), (36, 100)], dx, dy)
    c.line(pts + pts[:1], "#000000", 4.6)
    c.poly(pts, "#8f1420")
    c.poly(off([(40, 99), (47, 92), (52, 116), (44, 113), (35, 114)], dx, dy), "#c9222a")
    c.poly(off([(84, 96), (90, 102), (94, 113), (86, 113)], dx, dy), "#c9222a")
    c.line(off([(60, 100), (61, 115)], dx, dy), "#5e0a12", 1.4)
    c.line(off([(72, 100), (72, 117)], dx, dy), "#5e0a12", 1.4)
    return c.arr()


def paint_cape_portrait(shape):
    """Cape billowing behind the figure (drawn under it)."""
    c = Canvas(shape)
    pts = [(236, 214), (176, 262), (128, 318), (96, 392), (112, 452), (150, 436), (178, 470), (222, 440),
           (262, 462), (330, 430), (372, 380), (400, 300), (372, 250), (300, 240)]
    c.line(pts + pts[:1], "#14020a", 9)
    c.poly(pts, "#8f1420")
    c.poly([(176, 262), (128, 318), (96, 392), (112, 452), (150, 436), (150, 360), (186, 300), (226, 250)], "#c9222a")
    c.line([(190, 280), (150, 340), (126, 400), (124, 440)], "#ff6a58", 5)
    c.line([(170, 330), (158, 400), (176, 462)], "#5e0a12", 5)
    c.line([(214, 380), (222, 436)], "#5e0a12", 5)
    return c.arr()


# ----------------------------------------------------------------------------
# Nekka (char_olive) - concept C
# ----------------------------------------------------------------------------
def restyle_nekka(src, pose, portrait=False):
    icon = pose == "icon"
    if pose in ("crouch", "icon"):
        pose = "front"
    h, s, v = to_hsv(src)
    shape = src.shape
    base = src[..., :3].astype(np.float32)
    op = src[..., 3] > 8
    opf = (src[..., 3] / 255.0).astype(np.float32)
    k = 4 if portrait else 1

    if portrait:
        yy0, xx0 = np.mgrid[0:shape[0], 0:shape[1]]
        skull_zone = ((xx0 > 88) & (xx0 < 345) & (yy0 > 15) & (yy0 < 290)).astype(np.float32)
        s_lim = 0.36 + 0.10 * skull_zone
        bone = hue_band(h, 16, 62, 8) * sstep(s, s_lim + 0.05, s_lim - 0.05) * sstep(v, 0.22, 0.34)
        bone = np.maximum(bone, sstep(s, 0.12, 0.05) * sstep(v, 0.30, 0.45))      # white eye glow etc.
    else:
        bone = sstep(s, 0.16, 0.06)
    green = hue_band(h, 46 if portrait else 58, 125, 6 if portrait else 8) * sstep(s, 0.12, 0.24)
    maroon = hue_band(h, 318, 8, 8) * sstep(s, 0.25, 0.40) * sstep(v, 0.62, 0.50)
    bone = bone * (1 - np.maximum(green, maroon))

    # the skull as a solid shape: anchor, teeth, eye sockets
    solid = op & (bone > 0.5) & (v > (0.30 if portrait else 0.36))
    if pose == "turkey":
        solid &= True
    r_open = 3 * k
    thick = shift_or(erode(solid, r_open), r_open) & solid
    thin = solid & ~thick                                    # teeth, jaw struts
    # keep only thin bits on the lower half of the skull (teeth), not brow ridges
    ys, xs = np.nonzero(solid)
    if len(ys):
        sk_top, sk_bot = ys.min(), ys.max()
        sk_cx, sk_cy = xs.mean(), ys.mean()
    else:
        sk_top = sk_bot = 0
        sk_cx = sk_cy = 64 * k
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]].astype(np.float32)
    teeth = np.zeros(shape[:2], np.float32)          # set below, once the eye sockets are known

    if portrait:
        fur = ramp(v, FUR, 0.20, 1.0)
        ivory = ramp(v, IVORY, 0.25, 0.98)
        lining = ramp(v, FUR[:3], 0.10, 0.55)
        red = ramp(v, RED, 0.20, 0.92)
        tights = ramp(v, TIGHTS, 0.25, 0.80)
    else:
        fur = ramp(v, FUR, 0.30, 1.0)
        ivory = ramp(v, IVORY, 0.30, 1.0)
        lining = ramp(v, FUR[:3], 0.14, 0.45)
        red = ramp(v, RED, 0.25, 0.88)
        tights = ramp(v, TIGHTS, 0.25, 0.72)

    # eye sockets + nose hole: the holes inside the skull
    holes = fill_holes(shift_or(solid, 1 if not portrait else 5)) & ~solid & op & (v < 0.35)
    comps = []
    for c in components(holes):
        if len(c) < 10 * k * k:
            continue
        one = np.zeros(shape[:2], bool)
        one[c[:, 0], c[:, 1]] = True
        rim = shift_or(one, 2 * k) & ~one
        if (rim & solid).sum() >= 0.55 * rim.sum():      # a socket is walled by bone, a gap in the hair is not
            comps.append(c)
    comps.sort(key=lambda c: c[:, 0].mean())
    eyes, nose = [], None
    if pose in ("front", "turkey") and comps:
        top_y = comps[0][:, 0].mean()
        for c in comps:
            if c[:, 0].mean() < top_y + 6 * k and len(eyes) < 2:
                eyes.append(c)
            elif nose is None and c[:, 0].mean() < sk_cy + 8 * k:
                nose = c

    if eyes:
        # everything of the skull below the upper jaw line stays bone: teeth, fangs, jaw
        jaw = np.mean([e[:, 0].mean() for e in eyes]) + (14.5 if not portrait else 13.5) * k
        teeth = sstep(yy, jaw - 1.0 * k, jaw + 1.0 * k)
    # gold muzzle: the bone around the nose hole
    muz = np.zeros(shape[:2], np.float32)
    if nose is not None:
        ny, nx = nose[:, 0].mean(), nose[:, 1].mean()
        d = np.sqrt(((xx - nx) / 1.25) ** 2 + (yy - ny - 2 * k) ** 2)
        muz = sstep(d, 11.5 * k, 8.0 * k)
        gold = ramp(v, GOLD, 0.30 if not portrait else 0.22, 1.0)
        fur = fur + (gold - fur) * muz[..., None]
    bone_col = fur + (ivory - fur) * teeth[..., None]

    # green: scarf-tail on the head, singlet + wristbands on the body
    head_bot = sk_bot
    for comp in components(op & (maroon > 0.5) & (v > 0.15)):
        if len(comp) >= 40:
            head_bot = max(head_bot, comp[:, 0].max())
    if portrait:
        body = region(shape, [(150, 262), (236, 250), (300, 262), (420, 200), (512, 190), (512, 512), (120, 512),
                              (60, 300), (20, 260), (0, 150), (60, 170), (120, 250)])
        body = body * (1 - region(shape, [(0, 0), (240, 0), (240, 30), (130, 110), (112, 180), (60, 170), (0, 140)]))
    elif pose == "turkey":
        body = np.zeros(shape[:2], np.float32)
    else:
        body = sstep(yy, head_bot + 1.0, head_bot + 3.0) * (0.0 if icon else 1.0)
    green_col = red + (tights - red) * body[..., None]
    if pose == "turkey":
        # turkey body is green too: make it the gold jaguar coat, keep the tail red
        coat = ramp(v, GOLD, 0.25, 0.80)
        tail = sstep(xx, xs.min() + 5.0, xs.min() + 1.0) * sstep(yy, sk_cy + 12, sk_cy + 4)
        green_col = coat + (red - coat) * tail[..., None]

    out = base.copy()
    for w, col in ((bone, bone_col), (green, green_col), (maroon, lining)):
        out = out + (col - base) * w[..., None]
    res = np.dstack([out, src[..., 3].astype(np.float32)])

    # painted: glowing eyes in the sockets, spots, ears
    c = Canvas(shape)
    for e in eyes:
        m = np.zeros(shape[:2], bool)
        m[e[:, 0], e[:, 1]] = True
        ey, ex = e[:, 0].mean(), e[:, 1].mean()
        hw = (e[:, 1].max() - e[:, 1].min() + 1) / 2.0
        hh = (e[:, 0].max() - e[:, 0].min() + 1) / 2.0
        c.ellipse(ex, ey + 0.6 * k, hw * 0.74, hh * 0.56, "#ffcf2a")
        c.ellipse(ex, ey + 0.6 * k, hw * 0.50, hh * 0.36, "#fff2a0")
        c.ellipse(ex + 0.3 * k, ey + 0.6 * k, max(0.8 * k, hw * 0.15), hh * 0.50, "#160804")
    over(res, c.arr(), clip=opf)
    if pose in ("front", "turkey") and len(eyes):
        ey = np.mean([e[:, 0].mean() for e in eyes])
        ex0 = min(e[:, 1].min() for e in eyes)
        ex1 = max(e[:, 1].max() for e in eyes)
        spots = [(ex0 - 2 * k, ey - 8 * k), ((ex0 + ex1) / 2 - 3 * k, ey - 9.5 * k), ((ex0 + ex1) / 2 + 6 * k, ey - 7 * k),
                 (ex1 + 1 * k, ey - 8.5 * k), ((ex0 + ex1) / 2 + 1 * k, ey - 3.0 * k), (ex0 - 7 * k, ey + 2 * k)]
        zone = bone * (1 - muz) * (1 - teeth) * thick * sstep(v, 0.45, 0.6)
        over(res, paint_spots(shape, spots, k, ring=portrait), clip=zone * 0.92,
             shade=np.clip(v / 0.9, 0.3, 1.1))
        et = sk_top + (1.0 if not portrait else 5.0) * k
        ears = [(ex0 - 1 * k, et, 6.5 * k, 8.6 * k, -28), (ex1 + 1 * k, et, 6.5 * k, 8.6 * k, 28)]
        under(res, paint_ears(shape, ears, k, inner="#c98a12"))
    return np.clip(np.rint(res), 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Boards
# ----------------------------------------------------------------------------
# (row, col, label, pose)
SAMPLES = [(0, 0, "idle", "front"), (0, 3, "run", "front"), (5, 1, "back / climb", "back"),
           (1, 1, "crouch", "crouch"), (2, 1, "jump", "front"), (11, 0, "head icon", "icon"),
           (10, 0, "turkey", "turkey"), (10, 6, "turkey 2", "turkey")]


def load_sheet(colour):
    return np.array(Image.open(ORIG / f"char_{colour}.png").convert("RGBA"))


def cell(sheet, r, c):
    return sheet[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL]


def restyle(key, src, pose, portrait=False):
    if key in ("a", "b"):
        return restyle_dirk(src, key, pose, portrait)
    return restyle_nekka(src, pose, portrait)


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
            after.append(restyle(key, src, pose))
            print(f"[{key}] frame {i}/{len(SAMPLES)} {label}  {time.time() - t0:.1f}s", flush=True)
        x0, y0, x1, y1 = PORTRAIT
        t1 = time.time()
        psrc = sheet[y0:y1, x0:x1]
        pdst = restyle(key, psrc, "front", portrait=True)
        print(f"[{key}] portrait {time.time() - t1:.1f}s", flush=True)
        pb, pa = panel(before, psrc), panel(after, pdst)
        afters.append((con, pa))
        pad, head = 24, 100
        img = Image.new("RGBA", (pb.width + pad * 2, head + (pb.height + 56) * 2 + pad), (24, 24, 32, 255))
        d = ImageDraw.Draw(img)
        d.text((pad, 10), "Armor King  " + con["title"], font=font(44), fill=(255, 255, 255))
        d.text((pad, 62), con["blurb"], font=font(24), fill=(190, 195, 210))
        y = head
        for label, pan in ((f"BEFORE (char_{con['base']})", pb), ("AFTER", pa)):
            d.text((pad, y + 6), label, font=font(30), fill=(255, 210, 90))
            img.alpha_composite(pan, (pad, y + 52))
            for i, (_, _, name, _) in enumerate(SAMPLES):
                d.text((pad + (i % 4) * 512 + 10, y + 60 + (i // 4) * 512), name, font=font(20), fill=(150, 155, 170))
            d.text((pad + 2060 - 190, y + 52 + pan.height - 150 - 26), "game scale (1x)", font=font(18), fill=(150, 155, 170))
            y += pan.height + 56
        p = next_free(OUT_DIR, f"armor-king-concept-{key}-{con['title'].split(' - ')[1].lower().replace(' ', '-')}-before-after")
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
        p = next_free(OUT_DIR, "armor-king-concepts-overview-all")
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
