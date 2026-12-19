"""Heihachi rope, variant A: Shimenawa.

Repaints only the rope cells of the Heihachi character sheet (char_gold.png) as a
twisted straw shrine rope: white zigzag shide streamers, red cord bindings, a red
tassel at the bottom end and a dark iron hook. Everything else on the sheet stays
byte-identical. The input sheet is only read; the output goes to a new file and
an existing file is never overwritten.

Rope cells (0-based row, col; 128 px cells):
  row 9  : 12 thrown coil, 13 hook + rope, 14 hook + rope + end, 15 hook + burnt end
  row 12 : 0 segment, 1-4 coil unrolling, 5 bottom end, 6-9 burning end

How it is painted
  - Straight rope, bindings, shide and tassel are drawn from formulas at 4x and
    box-filtered down (soft painted look, 2 px black rim like the rest of the sheet).
    The twist repeats every 16 px, so every cell tiles with every other cell.
  - Bent parts (hook, coils) and the burnt ends keep the game's own shapes and
    shading: their brightness goes through a straw / iron / red colour ramp.
    Flames stay as they are.

Usage
  python heihachi_rope_shimenawa.py [--src <sheet.png>] [--out-dir <folder>] [--tag v1]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "Data" / "Textures" / "char_gold.png"
OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-rope")
CELL = 128
SS = 4            # supersampling
PAD = 16          # padding around the cell while painting (cell px)
CX = 64.0         # rope axis (vanilla rope covers x 53..74)
HALF = 11.0       # rope half width, rim included
PITCH = 16.0      # twist period; 128 / 8, so cells tile
SLOPE = 0.9       # twist seams: y rises this much per x

ROPE_CELLS = [(9, 12), (9, 13), (9, 14), (9, 15)] + [(12, c) for c in range(10)]


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def make_ramp(stops):
    xs = np.array([s[0] for s in stops], np.float32)
    cs = np.array([hexrgb(s[1]) for s in stops], np.float32)
    return xs, cs


STRAW = make_ramp([(0, "#000000"), (0.22, "#2a1c0e"), (0.40, "#5c4222"), (0.62, "#a5854a"),
                   (0.85, "#d9c07c"), (1.0, "#ecdb9c"), (1.10, "#f8eec0")])
IRON = make_ramp([(0, "#000000"), (0.40, "#1b1e25"), (0.66, "#3b404b"), (0.90, "#5a606e"),
                  (1.0, "#727988"), (1.12, "#b4bac8")])
RED = make_ramp([(0, "#000000"), (0.40, "#4a0b0e"), (0.66, "#8c1517"), (1.0, "#cf2a20"),
                 (1.10, "#f25a3e")])
PAPER = make_ramp([(0, "#000000"), (0.5, "#8085a0"), (0.8, "#c6cada"), (1.0, "#f7f4ec"),
                   (1.1, "#ffffff")])


def ramp(b, r):
    xs, cs = r
    b = np.clip(b, xs[0], xs[-1])
    return np.stack([np.interp(b, xs, cs[:, i]) for i in range(3)], -1)


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


# ----------------------------------------------------------------------------
# Painting canvas (supersampled, padded)
# ----------------------------------------------------------------------------
N = (CELL + 2 * PAD) * SS
_c = (np.arange(N, dtype=np.float32) + 0.5) / SS - PAD
X, Y = np.meshgrid(_c, _c)


def erode(mask, px):
    """Erode a boolean mask by a disc of `px` cell pixels."""
    k = int(round(px * SS))
    out = mask.copy()
    for dy in range(-k, k + 1):
        w = int((k * k - dy * dy) ** 0.5)
        for dx in {-w, w} if abs(dy) not in (0, k) else range(-w, w + 1):
            out &= np.roll(np.roll(mask, dy, 0), dx, 1)
    # the set above only tests the disc's rim and its axes; fill the rest for thin shapes
    for dy in range(-k, k + 1, 2):
        w = int((k * k - dy * dy) ** 0.5)
        for dx in range(-w, w + 1, 2):
            out &= np.roll(np.roll(mask, dy, 0), dx, 1)
    return out


class Canvas:
    def __init__(self):
        self.rgb = np.zeros((N, N, 3), np.float32)
        self.a = np.zeros((N, N), np.float32)

    def put(self, outer, inner, colour):
        """Black where `outer`, `colour` where `inner`."""
        self.rgb[outer] = 0
        self.a[outer] = 1
        self.rgb[inner] = colour[inner]

    def shape(self, outer, colour, rim=2.0, clip=None):
        inner = erode(outer, rim)
        if clip is not None:
            outer, inner = outer & clip, inner & clip
        self.put(outer, inner, colour)

    def down(self):
        """Box filter to cell size: (128,128,4) float, straight alpha, 0..255 colour."""
        a = self.a.reshape(CELL + 2 * PAD, SS, CELL + 2 * PAD, SS).mean((1, 3))
        p = (self.rgb * self.a[..., None]).reshape(CELL + 2 * PAD, SS, CELL + 2 * PAD, SS, 3).mean((1, 3))
        rgb = p / np.maximum(a, 1e-6)[..., None]
        out = np.dstack([rgb, a * 255.0])
        return out[PAD:PAD + CELL, PAD:PAD + CELL]


def side_shade(x):
    """Light from the left, like the game's rope: right third in shadow, thin dark left rim."""
    xn = (x - CX) / HALF
    return 1.0 - 0.30 * smooth(0.15, 0.50, xn) - 0.10 * smooth(-0.62, -0.85, xn)


def rope(cv, y0=-99.0, y1=999.0):
    v = ((Y - SLOPE * (X - CX)) / PITCH) % 1.0
    # scalloped silhouette: each strand bulges a little past the vanilla edge
    vl = ((Y - SLOPE * (-HALF)) / PITCH) % 1.0
    vr = ((Y - SLOPE * (HALF)) / PITCH) % 1.0
    bl = 1.25 * np.sin(np.pi * vl) ** 0.7 - 0.35
    br = 1.25 * np.sin(np.pi * vr) ** 0.7 - 0.35
    outer = (X > CX - HALF - bl) & (X < CX + HALF + br)
    seam = smooth(0.01, 0.24, v) * (1 - smooth(0.95, 1.0, v))
    strand = (0.30 + 0.70 * seam) * (1.09 - 0.30 * smooth(0.38, 1.0, v))
    fibre = 1 - 0.09 * np.exp(-((v - 0.46) / 0.04) ** 2) - 0.09 * np.exp(-((v - 0.72) / 0.04) ** 2)
    # short straw flecks so the strands are not perfectly even
    fleck = 1 - 0.06 * (np.sin(X * 2.9 + Y * 1.3) * np.sin(X * 0.7 - Y * 2.3) > 0.55)
    col = ramp(side_shade(X) * strand * fibre * fleck, STRAW)
    cv.shape(outer, col, 2.0, clip=(Y >= y0) & (Y < y1))


def binding(cv, yb):
    """Red cord wrapped twice round the rope; outer box yb .. yb+10, sagging in the middle."""
    hw = HALF + 1.6
    sag = 1.6 * (1 - ((X - CX) / hw) ** 2)
    t = Y - yb - sag
    # rounded ends
    endr = np.clip((np.abs(X - CX) - (hw - 3)) / 3, 0, 1)
    inset = 2.2 * endr ** 2
    outer = (np.abs(X - CX) < hw) & (t > inset) & (t < 10 - inset)
    q = np.clip((t - 2) / 6, 0, 1)                    # 0..1 across the two cords
    cord = (q * 2) % 1.0
    b = side_shade(X) * (1.08 - 0.30 * smooth(0.25, 1.0, cord)) * (1 - 0.45 * np.exp(-((q - 0.5) / 0.07) ** 2))
    cv.shape(outer, ramp(b, RED), 2.0)


def shide(cv, x0, y0, side, panels=4, ph=8.5, amp=4.5, hw=5.6):
    """White zigzag paper streamer hanging from y0; side -1 = left, +1 = right."""
    t = (Y - y0) / ph
    k = np.floor(t)
    f = t - k
    zig = np.where(k % 2 == 0, f, 1 - f) * amp
    cx = x0 + side * zig
    outer = (np.abs(X - cx) < hw) & (t >= 0) & (t < panels)
    b = np.where(k % 2 == 0, 1.02, 0.84)
    b = b * (1 - 0.22 * np.exp(-((f - 0.03) / 0.07) ** 2) * (k > 0))     # fold lines
    b = b - 0.10 * smooth(1.0, 4.0, (X - cx) * 1.0)                      # far edge a bit darker
    cv.shape(outer, ramp(b, PAPER), 1.6)


def hook(cv):
    """Dark iron hook: a shaft out of the rope, bent over to the left into a claw point.
    Stays inside the outline of the game's bent rope top (x 18..75, y 3..41)."""
    pts = [(CX, 42.0, 9.6), (CX, 30.0, 9.6)]
    for i in range(1, 25):
        th = np.pi * i / 24
        rad = 9.6 if th < np.pi * 0.45 else 9.6 - 3.4 * ((th - np.pi * 0.45) / (np.pi * 0.55)) ** 1.2
        pts.append((46 + 18 * np.cos(th), 30 - 18 * np.sin(th), rad))
    for i in range(1, 13):
        f = i / 12
        pts.append((28 + 3.0 * f ** 1.5, 30 + 12.5 * f, 6.2 * (1 - f) ** 0.8 + 0.9))
    # resample densely so the union of discs is smooth
    g = np.full(X.shape, 1e9, np.float32)
    for (xa, ya, ra), (xb, yb, rb) in zip(pts[:-1], pts[1:]):
        for f in np.linspace(0, 1, 5)[:-1]:
            g = np.minimum(g, np.hypot(X - (xa + (xb - xa) * f), Y - (ya + (yb - ya) * f)) - (ra + (rb - ra) * f))
    outer = g < 0
    k = int(1.5 * SS)
    lit = np.clip(np.roll(np.roll(g, k, 0), k, 1) - g, -2.5, 2.5)      # > 0 on faces turned up-left
    b = 0.74 + 0.12 * lit + 0.22 * np.exp(-((g + 4.2) / 1.0) ** 2) * (lit > 0.9)
    b = b - 0.10 * smooth(-3.5, -2.0, g) * (lit < 0)
    cv.shape(outer, ramp(b, IRON), 2.0)


def tassel(cv, yt, ybot=122.6):
    """Red tassel: a knot at yt and a flaring skirt of threads down to ybot."""
    ys = yt + 6
    g = np.clip((Y - ys) / (ybot - ys), 0, 1)
    hw = 10.6 + 4.2 * g ** 0.8
    xn = (X - CX) / hw
    scal = 1.8 * np.abs(np.sin(xn * np.pi * 2.5))
    outer = (np.abs(xn) < 1) & (Y >= ys) & (Y < ybot - scal)
    th = (xn * 3.5) % 1.0
    line = 1 - 0.42 * np.exp(-((th - 0.5) / 0.10) ** 2) * smooth(0.05, 0.3, g)
    b = (1.04 - 0.30 * smooth(0.05, 0.6, xn) - 0.08 * smooth(-0.6, -0.95, xn)) * line * (1.0 - 0.12 * g)
    cv.shape(outer, ramp(b, RED), 2.0)
    binding(cv, yt)


# ----------------------------------------------------------------------------
# Game-shape parts: brightness of the original through a colour ramp
# ----------------------------------------------------------------------------
def recolour(cell, iron=None, red=None):
    """cell: (128,128,4) uint8 of the gold rope. Returns float RGBA with a straw ramp;
    boolean masks `iron` / `red` pick the other ramps (soft 3 px cross-fade)."""
    v = cell[..., :3].max(-1).astype(np.float32) / 255.0 / 0.925
    out = ramp(v, STRAW)
    for mask, r in ((iron, IRON), (red, RED)):
        if mask is not None:
            w = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).resize(
                (CELL * 2, CELL * 2), Image.BILINEAR).resize((CELL, CELL), Image.BOX), np.float32) / 255.0
            w = w[..., None]
            out = out * (1 - w) + ramp(v, r) * w
    return np.dstack([out, cell[..., 3].astype(np.float32)])


def over(top, base):
    ta = top[..., 3:4] / 255.0
    ba = base[..., 3:4] / 255.0
    a = ta + ba * (1 - ta)
    rgb = (top[..., :3] * ta + base[..., :3] * ba * (1 - ta)) / np.maximum(a, 1e-6)
    return np.dstack([rgb, a * 255.0])


def lerp(a, b, t):
    """Blend two straight-alpha RGBA images by weight t (HxWx1 or scalar)."""
    aa, ba = a[..., 3:4] * (1 - t), b[..., 3:4] * t
    al = aa + ba
    rgb = (a[..., :3] * aa + b[..., :3] * ba) / np.maximum(al, 1e-6)
    return np.dstack([rgb, al])


YY, XX = np.mgrid[0:CELL, 0:CELL].astype(np.float32)


def flame_mask(cell):
    r, g, b = (cell[..., i].astype(np.float32) for i in range(3))
    goldish = (g > 0.86 * r) & (b < 0.24 * r) & (r > 50)
    return ~goldish


def paint_cell(rc, cell):
    """Return the new (128,128,4) float cell for sheet cell rc."""
    r, c = rc
    al = cell[..., 3] > 0
    yend = int(np.where(al.any(1))[0].max())
    cv = Canvas()
    empty = np.zeros((CELL, CELL, 4), np.float32)

    if rc == (12, 0):                                   # plain segment
        rope(cv)
        shide(cv, CX - 7.5, 24, -1); binding(cv, 16)
        shide(cv, CX + 7.5, 88, +1); binding(cv, 80)
        return cv.down()

    if rc == (12, 5):                                   # bottom end with tassel
        rope(cv, y1=101)
        shide(cv, CX - 7.5, 24, -1); binding(cv, 16)
        tassel(cv, 96)
        return cv.down()

    if rc in ((9, 13), (9, 14), (9, 15)):               # iron hook on top
        base = empty
        hook(cv)
        if rc == (9, 13):
            rope(cv, y0=35)
            shide(cv, CX - 7.5, 40, -1); binding(cv, 32)
            shide(cv, CX + 7.5, 88, +1); binding(cv, 80)
            return over(cv.down(), base)
        if rc == (9, 14):
            rope(cv, y0=35, y1=101)
            shide(cv, CX - 7.5, 40, -1); binding(cv, 32)
            tassel(cv, 96)
            return over(cv.down(), base)
        rope(cv, y0=35)                                 # (9, 15): burnt end, no flame
        binding(cv, 32)
        top = over(cv.down(), base)
        burnt = recolour(cell)
        t = smooth(yend - 50, yend - 38, YY)[..., None]
        return lerp(top, burnt, t)

    if rc in ((12, 6), (12, 7), (12, 8), (12, 9)):      # burning end
        rope(cv)
        if rc == (12, 6):
            shide(cv, CX - 7.5, 24, -1); binding(cv, 16)
        top = cv.down()
        burnt = recolour(cell)
        keep = flame_mask(cell) & (YY >= yend - 16)     # flames stay as the game drew them
        burnt[keep] = cell[keep].astype(np.float32)
        t = smooth(yend - 50, yend - 38, YY)[..., None]
        return lerp(top, burnt, t)

    if rc in ((12, 1), (12, 2), (12, 3), (12, 4)):      # coil unrolling: red tassel on the loose end
        ys, xs = np.where(al)
        x0 = xs.min()
        y0 = ys[xs < x0 + 4].mean()
        d = np.hypot(XX - x0, YY - y0)
        base = recolour(cell, red=d < 17)
        straight = {3: 30, 4: 48}.get(c)
        if straight:
            base[(YY < straight) & (XX > 48) & (XX < 80)] = 0
            rope(cv, y1=straight + 1)
            top = cv.down()
            return over(top, base)
        return base

    if rc == (9, 12):                                   # thrown coil: iron hook end, red tassel end
        stub = (np.hypot(XX - 62, YY - 89) > 34.5) & (XX > 85) & (YY > 95)
        base = recolour(cell, iron=(YY < 22) & (XX < 66), red=stub)
        collar = (np.abs(YY - 22) < 1.2) & (XX > 40) & (XX < 62)       # dark joint between iron and straw
        base[collar, :3] *= 0.45
        return base

    return empty


# ----------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------
def to_u8(cellf):
    out = np.clip(np.rint(cellf), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    return out


def cave_bg(w, h, seed=7):
    """Dark cave-like backdrop: brown-grey rock with soft blotches and block joints."""
    rng = np.random.default_rng(seed)
    small = rng.random((h // 24 + 2, w // 24 + 2)).astype(np.float32)
    n = np.asarray(Image.fromarray((small * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), np.float32) / 255
    fine = rng.random((h // 4 + 1, w // 4 + 1)).astype(np.float32)
    f = np.asarray(Image.fromarray((fine * 255).astype(np.uint8)).resize((w, h), Image.NEAREST), np.float32) / 255
    base = np.array([44, 36, 40], np.float32) + (n[..., None] - 0.5) * np.array([26, 20, 18], np.float32) \
        + (f[..., None] - 0.5) * 6
    return Image.fromarray(np.dstack([np.clip(base, 0, 255).astype(np.uint8),
                                      np.full((h, w), 255, np.uint8)]), "RGBA")


def stack(cells, order):
    im = Image.new("RGBA", (CELL, CELL * len(order)))
    for i, rc in enumerate(order):
        im.paste(Image.fromarray(cells[rc], "RGBA"), (0, i * CELL))
    return im


def build_preview(cells):
    Z = 4
    gw, gh = 4 * CELL * Z, 4 * CELL * Z
    mock = [(9, 13)] + [(12, 0)] * 6 + [(12, 5)]
    burn = [(9, 13), (12, 0), (12, 0), (12, 6)]
    coil = [(9, 13), (12, 0), (12, 4)]
    short = [(9, 14)]
    W = gw + 40 + CELL * 2 + 40 + CELL * 3 + 40
    H = max(gh, len(mock) * CELL * 2) + 40
    bg = cave_bg(W, H)
    d = ImageDraw.Draw(bg)
    for i, rc in enumerate(ROPE_CELLS):
        x, y = (i % 4) * CELL * Z + 20, (i // 4) * CELL * Z + 20
        d.rectangle((x, y, x + CELL * Z - 1, y + CELL * Z - 1), outline=(70, 60, 66, 255))
        t = Image.fromarray(cells[rc], "RGBA").resize((CELL * Z, CELL * Z), Image.NEAREST)
        bg.alpha_composite(t, (x, y))
        d.text((x + 5, y + 4), f"row {rc[0]} col {rc[1]}", fill=(200, 190, 170, 255))
    mx = gw + 60
    m = stack(cells, mock)
    bg.alpha_composite(m.resize((m.width * 2, m.height * 2), Image.NEAREST), (mx, 20))
    d.text((mx, 4), "hook + 6 segments + end, 2x", fill=(200, 190, 170, 255))
    sx = mx + CELL * 2 + 40
    bg.alpha_composite(m, (sx, 20))
    d.text((sx, 4), "same, 1x", fill=(200, 190, 170, 255))
    bg.alpha_composite(stack(cells, burn), (sx + CELL, 20))
    bg.alpha_composite(stack(cells, coil), (sx + 2 * CELL, 20))
    bg.alpha_composite(stack(cells, short), (sx + 2 * CELL, 20 + 4 * CELL))
    d.text((sx + CELL, 4), "burning / unrolling, 1x", fill=(200, 190, 170, 255))
    return bg


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, default=SRC)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--tag", default="v1")
    args = ap.parse_args()

    t0 = time.time()
    sheet_path = args.out_dir / f"char_gold-rope-shimenawa-{args.tag}.png"
    prev_path = args.out_dir / f"rope-shimenawa-{args.tag}-preview.png"
    for p in (sheet_path, prev_path):
        if p.exists():
            sys.exit(f"refusing to overwrite {p}; pick another --tag")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    src = Image.open(args.src).convert("RGBA")
    a = np.array(src)
    before = a.copy()
    cells = {}
    for i, rc in enumerate(ROPE_CELLS):
        t1 = time.time()
        r, c = rc
        sl = (slice(r * CELL, (r + 1) * CELL), slice(c * CELL, (c + 1) * CELL))
        cells[rc] = to_u8(paint_cell(rc, before[sl]))
        a[sl] = cells[rc]
        print(f"[{i + 1}/{len(ROPE_CELLS)}] cell row {r} col {c}  {time.time() - t1:.1f}s  "
              f"(elapsed {time.time() - t0:.1f}s)", flush=True)

    # nothing outside the rope cells may change
    mask = np.ones(a.shape[:2], bool)
    for r, c in ROPE_CELLS:
        mask[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = False
    assert np.array_equal(a[mask], before[mask]), "pixels outside the rope cells changed"

    Image.fromarray(a, "RGBA").save(sheet_path)
    build_preview(cells).save(prev_path)
    print(f"sheet   -> {sheet_path}")
    print(f"preview -> {prev_path}")
    print(f"done in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
