"""Heihachi rope, variant B: red sash.

Repaints the 14 rope cells of the finished Heihachi sheet (char_gold.png) as
his red obi unrolled: a flat cloth strip with a dark fold line down its
length, the coil as a rolled sash, the hook as a knot, the loose end as a
fringed cloth tip. Burning frames keep the game's ember tip and char the
cloth above it.

Every cell is painted from the vanilla cell's own silhouette (alpha), so
anchors and sizes stay where the game expects them. Only the hook is a new
shape (a knot with one tail), kept inside the hook's old bounding box.

The input sheet is only read. Outputs get fixed names and are never
overwritten: the script stops if a target exists.

Two looks, each on its own code path:
  v1  plain red cloth, centre fold, block knot.
  v2  "premium": gold edge trim with stitches, off-centre fold, satin sheen,
      small gold diamond motif (4 per segment), gold-edged roll, a tied knot
      with a wrap band and two gold-tipped tails, gold-tipped tassel.

  python heihachi_rope_sash.py [--out-dir <folder>] [--tag v2] [--style v1|v2]
  (--style defaults to the tag when the tag is v1 or v2, else v2; a v2 run
  also writes rope-sash-v1-vs-<tag>.png)
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
SHEET = HERE.parent / "Data" / "Textures" / "char_gold.png"
OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-rope")
CELL = 128

# (row, col), 0-based, 128 px cells.
THROWN = (9, 12)                       # coil in flight, hook on top
HOOKS = [(9, 13), (9, 14), (9, 15)]    # hook + segment / + frayed end / + burnt end
SEGMENT = (12, 0)
COILS = [(12, 1), (12, 2), (12, 3), (12, 4)]
END = (12, 5)
BURNING = [(12, 6), (12, 7), (12, 8), (12, 9)]
ROPE_CELLS = [THROWN] + HOOKS + [SEGMENT] + COILS + [END] + BURNING


def rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32)


# Same reds as SASH in heihachi.py (the belt on the body).
S0, S1, S2, S3 = (rgb(h) for h in ("#3a090d", "#84181c", "#bd2c29", "#ea634b"))
LIT = S2
SHADE = S1 * 0.55 + S2 * 0.45
FOLD = S0 * 0.6 + S1 * 0.4
HILITE = S2 * 0.45 + S3 * 0.55
CHAR = rgb("#2a1210")
CHAR_SPOT = rgb("#140706")
BLACK = np.zeros(3, np.float32)


def lerp(a, b, t):
    t = np.asarray(t, np.float32)[..., None]
    return a + (b - a) * t


def sstep(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


_DIST_CACHE = {}


def nearest_outside(mask):
    """Distance from every pixel to the nearest pixel outside mask, and the unit vector pointing inward."""
    key = mask.tobytes()
    if key not in _DIST_CACHE:
        _DIST_CACHE[key] = _nearest_outside(mask)
    return tuple(a.copy() for a in _DIST_CACHE[key])


def _nearest_outside(mask):
    ys, xs = np.nonzero(~mask)
    yy, xx = np.mgrid[0:mask.shape[0], 0:mask.shape[1]]
    d = np.full(mask.shape, 99.0, np.float32)
    nx = np.zeros(mask.shape, np.float32)
    ny = np.zeros(mask.shape, np.float32)
    if len(xs) == 0:
        return d, nx, ny
    iy, ix = np.nonzero(mask)
    for s in range(0, len(ix), 512):
        py, px = iy[s:s + 512], ix[s:s + 512]
        dx = px[:, None] - xs[None, :]
        dy = py[:, None] - ys[None, :]
        q = dx * dx + dy * dy
        k = q.argmin(1)
        r = np.arange(len(k))
        dist = np.sqrt(q[r, k]).astype(np.float32)
        d[py, px] = dist
        nx[py, px] = dx[r, k] / np.maximum(dist, 1e-3)
        ny[py, px] = dy[r, k] / np.maximum(dist, 1e-3)
    d[~mask] = 0
    return d, nx, ny


def maxfilter(a, size):
    im = Image.fromarray(np.clip(a * 8, 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.MaxFilter(size)), np.float32) / 8


# ----------------------------------------------------------------------------
# The cloth shader: silhouette in, sash out
# ----------------------------------------------------------------------------
def paint_cloth(src, mask, alpha, keep_black):
    """src: original cell (HxWx4 uint8). mask: silhouette. alpha: output alpha.
    keep_black: original black line pixels to keep as outline."""
    v = src[..., :3].max(-1).astype(np.float32) / 255
    d, nx, ny = nearest_outside(mask)
    yy, xx = np.mgrid[0:CELL, 0:CELL].astype(np.float32)

    # Rolled part: everything thicker than a strip.
    core = d > 15
    blob = np.zeros_like(mask)
    if core.sum() > 20:
        dc, _, _ = nearest_outside(~core)            # distance to the core, outside it
        blob = mask & (dc <= 16.5)
    strip = mask & ~blob

    # Flat strip: lit half, shaded half, dark fold on the centre line.
    lit = sstep(nx * 0.86 + ny * 0.5, -0.25, 0.25)
    col = lerp(SHADE, LIT, lit)
    col = lerp(col, HILITE, (np.abs(d - 3.5) < 0.75) * lit * 0.8)         # light edge
    col = lerp(col, S1, (np.abs(d - 3.5) < 0.75) * (1 - lit) * 0.6)       # dark edge
    # centre line = where one more step inward no longer gets further from the edge
    ix = np.clip(np.rint(xx + nx * 1.2), 0, CELL - 1).astype(int)
    iy = np.clip(np.rint(yy + ny * 1.2), 0, CELL - 1).astype(int)
    ridge = strip & (d > 5) & (d[iy, ix] <= d + 0.3)
    col = lerp(col, FOLD, ridge * 1.0)
    # Small creases from the edges, every 64 px, so a stack of segments tiles (128 = 2 x 64).
    vert = strip & (np.abs(nx) > 0.92)
    ph = yy - (d - 3) * 0.7
    for side, y0 in ((1, 12), (-1, 44), (1, 40), (-1, 6)):
        long = 9.0 if y0 in (12, 44) else 6.0
        tick = vert & (nx * side > 0) & (d >= 3) & (d <= long) & (np.abs((ph - y0) % 64 - 0.75) < 0.8)
        col = lerp(col, FOLD * 0.5 + S1 * 0.5, tick * 0.9)

    # Rolled sash: a spiral that follows the roll's own outline.
    if blob.any():
        db, _, _ = nearest_outside(blob)
        top = db >= db.max() - 0.6
        cy, cx = yy[top].mean(), xx[top].mean()
        th = np.arctan2(yy - cy, xx - cx) - math.radians(140)   # outer end of the spiral at lower left
        pitch = 7.0
        r0 = np.hypot(xx - cx, yy - cy)
        u = r0 / np.maximum(r0 + db, 1e-3)                      # 0 at the centre, 1 on the roll's rim
        turns = max(2.0, round((db.max() - 2.0) / pitch))
        s = (1 - u) * turns + th / (2 * math.pi) - 0.3
        f = s - np.floor(s)
        band = np.clip((f - 0.28) / 0.72, 0, 1)
        rc = lerp(S2 * 0.8 + S3 * 0.2, S1, band ** 0.8)
        r = np.hypot(xx - cx, yy - cy) + 1e-3
        side_l = ((xx - cx) * -0.7 + (yy - cy) * -0.7) / r
        rc = lerp(rc, HILITE, np.clip(side_l, 0, 1) * 0.35 * (1 - band))
        rc = lerp(rc, S0, np.clip(-side_l, 0, 1) * 0.30)
        rc = lerp(rc, S0, (f < 0.28) * 1.0)
        rc = lerp(rc, S0 * 0.6, db > db.max() - 2.2)
        col = np.where(blob[..., None], rc, col)

    outline = mask & ((d <= 2.01) | keep_black)
    soft = mask & ~outline & (d <= 3.01)
    col = lerp(col, BLACK, soft * 0.18)
    col = np.where(outline[..., None], BLACK, col)
    out = np.zeros((CELL, CELL, 4), np.float32)
    out[..., :3] = col
    out[..., 3] = alpha
    out[~mask] = 0
    return out, dict(d=d, v=v, strip=strip, blob=blob)


def cell_inputs(src):
    a = src[..., 3]
    mask = a > 0
    v = src[..., :3].max(-1)
    return mask, a.astype(np.float32), mask & (v < 26)


# ----------------------------------------------------------------------------
# Ends
# ----------------------------------------------------------------------------
def fringe(out, info, src):
    """Cloth tip: a hem line, then loose threads in the flared part."""
    mask = src[..., 3] > 0
    ys, xs = np.nonzero(mask)
    yb = ys.max()
    widths = np.array([(mask[y].sum()) for y in range(CELL)])
    body = np.median(widths[max(yb - 60, 0):yb - 20])
    flare = [y for y in range(yb - 20, yb + 1) if widths[y] > body + 1.5]
    y0 = (min(flare) if flare else yb - 10) - 1
    inner = mask & (info["d"] > 2.01)
    yy, xx = np.mgrid[0:CELL, 0:CELL]
    xc = int(round(xs[ys < y0].mean()))
    hem = inner & (yy >= y0 - 2) & (yy < y0)
    out[..., :3] = np.where(hem[..., None], FOLD, out[..., :3])
    lite = inner & (yy == y0 - 3)
    out[..., :3] = lerp(out[..., :3], HILITE, lite * 0.5)
    below = inner & (yy >= y0)
    base = lerp(S2, S1, np.clip((xx - xc + 10) / 22, 0, 1))
    thread = ((xx - xc) % 4) == 1
    out[..., :3] = np.where(below[..., None], np.where(thread[..., None], S0, base), out[..., :3])
    return out


def burn(out, info, src):
    """Char the cloth towards the tip; keep the game's ember pixels when the frame has them."""
    mask = src[..., 3] > 0
    r, g, b = (src[..., i].astype(np.float32) for i in range(3))
    yb = np.nonzero(mask)[0].max()
    yy = np.mgrid[0:CELL, 0:CELL][0].astype(np.float32)
    ember = mask & (r > 190) & (g < r * 0.80) & (b < 110)
    has_ember = ember.sum() > 15
    y_keep = yb - 13 if has_ember else yb + 1
    span = 36.0 if has_ember else 40.0
    f = np.clip((yy - (y_keep - span)) / span, 0, 1) ** 1.25 * 0.88
    inner = mask & (info["d"] > 2.01)
    spots = inner & (info["v"] < 0.30) & (yy > y_keep - span)
    col = lerp(out[..., :3], CHAR, f * inner)
    col = np.where(spots[..., None], CHAR_SPOT, col)
    out[..., :3] = col
    if has_ember:
        keep = mask & (yy >= y_keep)
        orig = src[..., :3].astype(np.float32)
        olive = keep & (g > r * 0.8) & (r < 200) & (r > 30)       # yellow soot -> dark cloth soot
        vv = orig.max(-1) / 255
        orig = np.where(olive[..., None], lerp(CHAR_SPOT, S1 * 0.8, np.clip(vv * 1.6, 0, 1)), orig)
        out[..., :3] = np.where(keep[..., None], orig, out[..., :3])
        out[..., 3] = np.where(keep, src[..., 3], out[..., 3])
    return out


# ----------------------------------------------------------------------------
# Knot (replaces the hook)
# ----------------------------------------------------------------------------
SSN = 8


def _layer(draw_fn):
    im = Image.new("L", (CELL * SSN, CELL * SSN), 0)
    draw_fn(ImageDraw.Draw(im), lambda pts: [(x * SSN, y * SSN) for x, y in pts])
    return im


def _stamp(canvas, shape, colour, outline_px=2.0):
    """Paste a shape with a black rim onto the supersampled canvas; returns the shape mask."""
    k = int(outline_px * SSN) * 2 + 1
    rim = shape.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.GaussianBlur(SSN * 0.45)).point(lambda p: 255 if p > 110 else 0)
    canvas.paste((0, 0, 0, 255), (0, 0), rim)
    canvas.paste(tuple(int(c) for c in colour) + (255,), (0, 0), shape)
    return shape


def _tint(canvas, shape, inside, colour):
    m = Image.composite(shape, Image.new("L", shape.size, 0), inside)
    canvas.paste(tuple(int(c) for c in colour) + (255,), (0, 0), m)


def knot_layer(cx, cy, scale=1.0, tail=True):
    """A tied knot centred on (cx, cy) with one loose tail to the lower left. Returns HxWx4 float."""
    canvas = Image.new("RGBA", (CELL * SSN, CELL * SSN), (0, 0, 0, 0))
    P = lambda x, y: (cx + x * scale, cy + y * scale)
    if tail:
        t = _layer(lambda d, s: d.polygon(s([P(-6, -4), P(4, 5), P(-25, 26), P(-30, 25), P(-28, 21), P(-33, 19), P(-32, 14)]), fill=255))
        _stamp(canvas, t, SHADE)
        _tint(canvas, t, _layer(lambda d, s: d.polygon(s([P(-6, -4), P(-1, 0.5), P(-29.5, 22), P(-33, 19), P(-32, 14)]), fill=255)), LIT)
        _tint(canvas, t, _layer(lambda d, s: d.line(s([P(-3, 0.5), P(-29, 21)]), fill=255, width=int(1.6 * SSN))), FOLD)
    body = _layer(lambda d, s: d.rounded_rectangle(s([P(-14, -12), P(14, 11)]), radius=8 * scale * SSN, fill=255))
    _stamp(canvas, body, LIT)
    # shaded lower right, light upper left
    _tint(canvas, body, _layer(lambda d, s: d.polygon(s([P(16, -6), P(16, 14), P(-10, 14), P(2, 7), P(9, 0)]), fill=255)), SHADE)
    _tint(canvas, body, _layer(lambda d, s: d.arc(s([P(-11, -9), P(9, 9)]), 180, 262, fill=255, width=int(1.7 * SSN))), HILITE)
    # the wrap: two folds crossing the knot
    _tint(canvas, body, _layer(lambda d, s: d.line(s([P(-15, -1), P(-4, -5), P(6, -13)]), fill=255, width=int(2.0 * SSN), joint="curve")), FOLD)
    _tint(canvas, body, _layer(lambda d, s: d.line(s([P(-9, 12), P(4, 4), P(15, -3)]), fill=255, width=int(2.0 * SSN), joint="curve")), FOLD)
    small = canvas.convert("RGBa").resize((CELL, CELL), Image.BOX).convert("RGBA")
    return np.asarray(small, np.float32)


# ----------------------------------------------------------------------------
# v2: brocade sash with gold trim
# ----------------------------------------------------------------------------
G0, G1, G2, G3 = (rgb(h) for h in ("#5e3a10", "#a8741f", "#dcaa44", "#f6dc8c"))
SHADE2 = S1 * 0.68 + S2 * 0.32
FOLD_D = 9.5            # the fold sits this far in from the right/bottom edge


def paint_cloth_v2(src, mask, alpha, keep_black):
    v = src[..., :3].max(-1).astype(np.float32) / 255
    # measure from the solid silhouette: faint anti-alias pixels would make the trim wobble
    d, nx, ny = nearest_outside(mask & (alpha >= 128))
    yy, xx = np.mgrid[0:CELL, 0:CELL].astype(np.float32)

    core = d > 15
    blob = np.zeros_like(mask)
    if core.sum() > 20:
        dc, _, _ = nearest_outside(~core)
        blob = mask & (dc <= 16.5)
    strip = mask & ~blob

    side = nx * 0.86 + ny * 0.5                      # > 0: nearest edge is the left/top one
    right = side < 0
    fold = strip & right & (np.abs(d - FOLD_D) <= 0.75)
    shade = right & (d < FOLD_D - 0.75)
    col = np.where(shade[..., None], SHADE2, LIT)
    # the lit panel rounds off a little towards the fold
    col = lerp(col, S1 * 0.3 + S2 * 0.7, (~right | (d > FOLD_D + 0.75)) * sstep(np.where(right, 99, d), 8.5, 11.5) * 0.6)

    # satin sheen: two soft diagonal streaks per 64 px
    ph = (yy + xx * 0.9) % 64
    g = np.exp(-((ph - 22) / 4.5) ** 2) * 0.42 + np.exp(-((ph - 50) / 3.0) ** 2) * 0.2
    col = lerp(col, S3, g * np.where(shade, 0.55, 1.0))

    # woven diamonds on the lit panel, every 32 px
    vert = strip & (np.abs(nx) > 0.92)
    m = np.abs(d - 8.5) + np.abs(((yy + 16) % 32) - 15.5)
    panel = vert & ~right & (d >= 6)
    col = lerp(col, G1, (panel & (m == 3)) * 0.62)
    col = lerp(col, G2, (panel & (m == 1)) * 0.7)

    col = lerp(col, FOLD, fold * 1.0)

    # gold trim on both edges, a stitch every 4 px, a dark seam inside it
    trim = strip & (d > 2.01) & (d <= 4.01)
    stitch = ((yy + xx) % 4) == 0
    gold = np.where(right[..., None], np.where(stitch[..., None], G0, G1), np.where(stitch[..., None], G1, G2))
    gold = lerp(gold, G3, (~right & ~stitch & (d <= 3.01)) * 0.35 * (g > 0.15))
    col = np.where(trim[..., None], gold, col)
    seam = strip & (d > 4.01) & (d <= 5.01)
    col = lerp(col, FOLD, seam * 0.6)

    # rolled sash: red layers, each with its gold edge showing
    if blob.any():
        db, _, _ = nearest_outside(blob)
        top = db >= db.max() - 0.6
        cy, cx = yy[top].mean(), xx[top].mean()
        th = np.arctan2(yy - cy, xx - cx) - math.radians(140)
        pitch = 7.0
        r0 = np.hypot(xx - cx, yy - cy)
        u = r0 / np.maximum(r0 + db, 1e-3)
        turns = max(2.0, round((db.max() - 2.0) / pitch))
        s = (1 - u) * turns + th / (2 * math.pi) - 0.3
        f = s - np.floor(s)
        band = np.clip((f - 0.46) / 0.54, 0, 1)
        rc = lerp(S2 * 0.85 + S3 * 0.15, S1, band ** 0.8)
        side_l = ((xx - cx) * -0.7 + (yy - cy) * -0.7) / (r0 + 1e-3)
        rc = lerp(rc, HILITE, np.clip(side_l, 0, 1) * 0.35 * (1 - band))
        rc = lerp(rc, S0, np.clip(-side_l, 0, 1) * 0.30)
        edge = lerp(G1, G2, np.clip(side_l * 0.5 + 0.5, 0, 1))
        edge = lerp(edge, G0, ((np.rint(s * 16 + th * 3) % 4) == 0) * 0.5)
        rc = np.where(((f >= 0.25) & (f < 0.46))[..., None], edge, rc)
        rc = lerp(rc, S0, (f < 0.25) * 1.0)
        rc = lerp(rc, S0 * 0.6, db > db.max() - 2.2)
        col = np.where(blob[..., None], rc, col)

    # straight runs get a ruler-straight rim; the original's wobbly inner black only stays on curves and the roll
    outline = mask & ((d <= 2.01) | (keep_black & ~vert & (blob | (d <= 3.01))))
    col = np.where(outline[..., None], BLACK, col)
    out = np.zeros((CELL, CELL, 4), np.float32)
    out[..., :3] = col
    out[..., 3] = alpha
    out[~mask] = 0
    return out, dict(d=d, v=v, strip=strip, blob=blob)


def fringe_v2(out, info, src):
    """Tassel: gold hem band, red threads, gold tips."""
    mask = src[..., 3] > 0
    ys, xs = np.nonzero(mask)
    yb = ys.max()
    widths = np.array([(mask[y].sum()) for y in range(CELL)])
    body = np.median(widths[max(yb - 60, 0):yb - 20])
    flare = [y for y in range(yb - 20, yb + 1) if widths[y] > body + 1.5]
    y0 = (min(flare) if flare else yb - 10) - 1
    inner = mask & (info["d"] > 2.01)
    yy, xx = np.mgrid[0:CELL, 0:CELL]
    xc = int(round(xs[ys < y0].mean()))
    c = out[..., :3]
    lit = (xx - xc) < 3

    def put(m, colour):
        c[...] = np.where(m[..., None], colour, c)

    put(inner & (yy == y0 - 5), FOLD)
    put(inner & (yy >= y0 - 4) & (yy < y0 - 1), np.where(lit[..., None], G2, G1))
    put(inner & (yy == y0 - 4) & lit, G3 * 0.5 + G2 * 0.5)
    put(inner & (yy == y0 - 1), G0)
    below = inner & (yy >= y0)
    base = lerp(S2, S1, np.clip((xx - xc + 10) / 22, 0, 1))
    thread = ((xx - xc) % 3) == 1
    put(below, np.where(thread[..., None], S0, base))
    deeper = np.zeros_like(inner)
    deeper[:-3] = inner[3:]
    tips = below & ~deeper & ~thread
    put(tips, np.where(lit[..., None], G2, G1))
    return out


def _poly(pts):
    return _layer(lambda d, s: d.polygon(s(pts), fill=255))


def _tail(canvas, a, b, w0, w1, lit_side=1):
    """A sash end from a to b, widening from w0 to w1, swallow-tail cut, gold tip."""
    ax, ay = a
    bx, by = b
    ln = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / ln, (by - ay) / ln
    px, py = -uy, ux

    def at(t, o):                                   # t along (0..1), o across in units of half width
        hw = (w0 + (w1 - w0) * t) / 2
        return (ax + ux * ln * t + px * hw * o, ay + uy * ln * t + py * hw * o)

    shape = _poly([at(0, -1), at(1, -1), at(0.86, 0), at(1, 1), at(0, 1)])
    _stamp(canvas, shape, SHADE2)
    o0 = -1 if lit_side > 0 else 0.25
    o1 = 0.25 if lit_side > 0 else 1
    _tint(canvas, shape, _poly([at(0, o0), at(1.05, o0), at(1.05, o1), at(0, o1)]), LIT)
    fl = 0.25
    _tint(canvas, shape, _layer(lambda d, s: d.line(s([at(0, fl), at(1, fl)]), fill=255, width=int(1.3 * SSN))), FOLD)
    t_g = 1 - 5.0 / ln
    _tint(canvas, shape, _poly([at(t_g, -1.2), at(1.1, -1.2), at(1.1, 1.2), at(t_g, 1.2)]), G1)
    _tint(canvas, shape, _poly([at(t_g, o0 * 1.2), at(1.1, o0 * 1.2), at(1.1, o1), at(t_g, o1)]), G2)
    t_d = t_g - 1.4 / ln
    _tint(canvas, shape, _poly([at(t_d, -1.2), at(t_g, -1.2), at(t_g, 1.2), at(t_d, 1.2)]), FOLD)


def knot_layer_v2(cx, cy, scale=1.0, tails=True):
    """A tied obi knot: two tails hanging out from under a lump with a wrap band over it."""
    canvas = Image.new("RGBA", (CELL * SSN, CELL * SSN), (0, 0, 0, 0))
    P = lambda x, y: (cx + x * scale, cy + y * scale)
    if tails:
        _tail(canvas, P(8, 2), P(23, 22), 8.5, 11.5, lit_side=1)        # short one, lower right
        _tail(canvas, P(-7, 1), P(-34, 22), 9, 13, lit_side=-1)         # long one, lower left
    body = _layer(lambda d, s: d.rounded_rectangle(s([P(-13, -10.5), P(13, 9.5)]), radius=7.5 * scale * SSN, fill=255))
    _stamp(canvas, body, SHADE2)
    _tint(canvas, body, _poly([P(-14, -12), P(6, -12), P(-2, 0), P(-14, 6)]), LIT)
    _tint(canvas, body, _layer(lambda d, s: d.arc(s([P(-10.5, -8), P(8, 9)]), 185, 255, fill=255, width=int(1.5 * SSN))), HILITE)
    # the wrap: a band over the middle, gold on both edges
    w = 4.6
    band = [P(-w + 2.5, -12), P(w + 2.5, -12), P(w - 1.5, 11), P(-w - 1.5, 11)]
    dark = [P(-w + 0.9, -12), P(w + 4.1, -12), P(w + 0.1, 11), P(-w - 3.1, 11)]
    _tint(canvas, body, _poly(dark), FOLD * 0.8)
    _tint(canvas, body, _poly(band), G2)
    _tint(canvas, body, _poly([P(w + 1.2, -12), P(w + 2.5, -12), P(w - 1.5, 11), P(w - 2.8, 11)]), G1)
    _tint(canvas, body, _poly([P(-w + 4.1, -12), P(w + 0.9, -12), P(w - 3.1, 11), P(-w + 0.1, 11)]), LIT)
    _tint(canvas, body, _poly([P(-w + 4.1, -12), P(-w + 5.6, -12), P(-w + 1.6, 11), P(-w + 0.1, 11)]), HILITE)
    small = canvas.convert("RGBa").resize((CELL, CELL), Image.BOX).convert("RGBA")
    return np.asarray(small, np.float32)


def over(dst, top):
    a = top[..., 3:4] / 255
    out = dst.copy()
    out[..., :3] = top[..., :3] * a + dst[..., :3] * (1 - a)
    out[..., 3] = top[..., 3] + dst[..., 3] * (1 - a[..., 0])
    return out


# ----------------------------------------------------------------------------
# Cells
# ----------------------------------------------------------------------------
STYLE = "v2"


def _cloth(*a):
    return (paint_cloth_v2 if STYLE == "v2" else paint_cloth)(*a)


def _fringe(*a):
    return (fringe_v2 if STYLE == "v2" else fringe)(*a)


def _knot(cx, cy, small=False):
    if STYLE == "v2":
        return knot_layer_v2(cx, cy, scale=0.62, tails=False) if small else knot_layer_v2(cx - 0.5, cy - 1.0)
    return knot_layer(cx, cy, scale=0.62, tail=False) if small else knot_layer(cx, cy)


def do_plain(src):
    mask, alpha, black = cell_inputs(src)
    return _cloth(src, mask, alpha, black)


def do_hook(src):
    """Drop the hook, run the strip straight up, tie a knot on top."""
    mask, alpha, black = cell_inputs(src)
    yy, xx = np.mgrid[0:CELL, 0:CELL]
    row = mask[60]
    x0, x1 = np.nonzero(row)[0][[0, -1]]
    cut = 44
    keep = mask & (yy >= cut) & (xx >= x0) & (xx <= x1)
    rect = (yy >= 14) & (yy < cut) & (xx >= x0) & (xx <= x1)
    m2 = keep | rect
    a2 = np.where(rect, 255.0, alpha) * m2
    # the original's twist lines are not wanted; only keep true black inside the kept part
    out, info = _cloth(src, m2, a2, black & keep & False)
    return out, info, (x0 + x1 + 1) / 2


def build(sheet, style):
    global STYLE
    STYLE = style
    out = sheet.copy()
    t0 = time.time()
    for i, (r, c) in enumerate(ROPE_CELLS):
        src = sheet[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL]
        if (r, c) in HOOKS:
            cell, info, xc = do_hook(src)
            if (r, c) == HOOKS[1]:
                cell = _fringe(cell, info, src)
            if (r, c) == HOOKS[2]:
                cell = burn(cell, info, src)
            cell = over(cell, _knot(xc - 2.5, 18.5))
        else:
            cell, info = do_plain(src)
            if (r, c) == END:
                cell = _fringe(cell, info, src)
            if (r, c) in BURNING:
                cell = burn(cell, info, src)
            if (r, c) == THROWN:
                ys, xs = np.nonzero((src[..., 3] > 0) & (np.mgrid[0:CELL, 0:CELL][0] < 30))
                tip_x = xs.min() + 9.5
                tip_y = ys[xs < xs.min() + 14].mean()
                cell = over(cell, _knot(tip_x, tip_y, small=True))
        cell[cell[..., 3] < 0.5] = 0
        out[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = np.clip(np.rint(cell), 0, 255).astype(np.uint8)
        print(f"  cell {i + 1}/{len(ROPE_CELLS)} (row {r}, col {c}) done, {time.time() - t0:.1f}s", flush=True)
    return out


# ----------------------------------------------------------------------------
# Preview
# ----------------------------------------------------------------------------
def cave(w, h, seed=7):
    rng = np.random.default_rng(seed)
    bg = np.zeros((h, w, 3), np.float32) + rgb("#1d1a22")
    for _ in range(w * h // 9000):                      # dim rock blotches
        x, y = rng.integers(0, w), rng.integers(0, h)
        rw, rh = rng.integers(30, 110), rng.integers(20, 70)
        tone = rgb("#262029") if rng.random() < 0.6 else rgb("#17141b")
        bg[max(y - rh, 0):y + rh, max(x - rw, 0):x + rw] = tone
    im = Image.fromarray(bg.astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)).convert("RGBA")
    return im


def preview(sheet_arr, path, one_x=False):
    sheet = Image.fromarray(sheet_arr)
    Z, ZM, PAD = 3, 2, 16
    cols = 5
    rows = math.ceil(len(ROPE_CELLS) / cols)
    stack = [HOOKS[0]] + [SEGMENT] * 4 + [END]
    burn_stack = [HOOKS[0], SEGMENT, BURNING[0]]
    w = PAD + cols * (CELL * Z + PAD) + 2 * (CELL * ZM + PAD) + (2 * (CELL + PAD) if one_x else 0)
    h = max(PAD * 2 + rows * (CELL * Z + PAD), PAD * 2 + len(stack) * CELL * ZM)
    im = cave(w, h)
    d = ImageDraw.Draw(im)

    def cell(rc):
        r, c = rc
        return sheet.crop((c * CELL, r * CELL, (c + 1) * CELL, (r + 1) * CELL))

    for i, rc in enumerate(ROPE_CELLS):
        x = PAD + (i % cols) * (CELL * Z + PAD)
        y = PAD + (i // cols) * (CELL * Z + PAD)
        d.rectangle([x, y, x + CELL * Z - 1, y + CELL * Z - 1], outline=(70, 62, 80, 255))
        big = cell(rc).resize((CELL * Z, CELL * Z), Image.NEAREST)
        im.alpha_composite(big, (x, y))
        d.text((x + 5, y + 4), f"row {rc[0]} col {rc[1]}", fill=(170, 160, 185, 255))
    for k, st in enumerate((stack, burn_stack)):
        x = PAD + cols * (CELL * Z + PAD) + k * (CELL * ZM + PAD)
        for j, rc in enumerate(st):
            big = cell(rc).resize((CELL * ZM, CELL * ZM), Image.NEAREST)
            im.alpha_composite(big, (x, PAD + j * CELL * ZM))
        d.text((x + 5, 4), "stack: knot + 4 + end" if k == 0 else "stack: burning", fill=(170, 160, 185, 255))
        if one_x:
            x1 = PAD + cols * (CELL * Z + PAD) + 2 * (CELL * ZM + PAD) + k * (CELL + PAD)
            for j, rc in enumerate(st):
                im.alpha_composite(cell(rc), (x1, PAD + j * CELL))
            d.text((x1 + 5, 4), "1x", fill=(170, 160, 185, 255))
    if one_x:                                       # the body sprite next to the 1x rope, for the belt red
        x1 = PAD + cols * (CELL * Z + PAD) + 2 * (CELL * ZM + PAD) + CELL + PAD
        im.alpha_composite(cell((0, 0)), (x1, PAD + 4 * CELL))
        im.alpha_composite(cell(COILS[0]), (x1, PAD + 5 * CELL))
    im.save(path)


def compare(sheets, path):
    """All rope cells at 2x for each version, one band per version, plus 1x stacks."""
    Z, PAD, cols = 2, 12, 7
    rows = math.ceil(len(ROPE_CELLS) / cols)
    step = CELL * Z + PAD
    band_h = rows * step + PAD + 14
    stack = [HOOKS[0]] + [SEGMENT] * 4 + [END]
    w = PAD + cols * step + PAD + len(sheets) * 2 * (CELL + PAD)
    h = max(PAD + len(sheets) * band_h, PAD * 2 + 14 + len(stack) * CELL)
    im = cave(w, h, seed=11)
    d = ImageDraw.Draw(im)
    for b, (name, arr) in enumerate(sheets):
        sh = Image.fromarray(arr)
        cell = lambda rc: sh.crop((rc[1] * CELL, rc[0] * CELL, (rc[1] + 1) * CELL, (rc[0] + 1) * CELL))
        y0 = PAD + b * band_h
        d.text((PAD, y0), name, fill=(230, 220, 240, 255))
        for i, rc in enumerate(ROPE_CELLS):
            big = cell(rc).resize((CELL * Z, CELL * Z), Image.NEAREST)
            cx, cy = PAD + (i % cols) * step, y0 + 14 + (i // cols) * step
            d.rectangle([cx, cy, cx + CELL * Z - 1, cy + CELL * Z - 1], outline=(70, 62, 80, 255))
            im.alpha_composite(big, (cx, cy))
        x = PAD + cols * step + PAD + b * 2 * (CELL + PAD)
        d.text((x + 4, PAD), f"{name}, 1x", fill=(230, 220, 240, 255))
        for j, rc in enumerate(stack):
            im.alpha_composite(cell(rc), (x, PAD + 14 + j * CELL))
        for j, rc in enumerate([HOOKS[1], COILS[1], (0, 0), HOOKS[0], BURNING[1], THROWN]):
            im.alpha_composite(cell(rc), (x + CELL, PAD + 14 + j * CELL))
    im.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--tag", default="v2")
    ap.add_argument("--style", choices=("v1", "v2"))
    args = ap.parse_args()
    style = args.style or (args.tag if args.tag in ("v1", "v2") else "v2")
    out_dir = Path(args.out_dir)
    f_sheet = out_dir / f"char_gold-rope-sash-{args.tag}.png"
    f_prev = out_dir / f"rope-sash-{args.tag}-preview.png"
    f_cmp = out_dir / f"rope-sash-v1-vs-{args.tag}.png"
    targets = (f_sheet, f_prev, f_cmp) if style == "v2" else (f_sheet, f_prev)
    for f in targets:
        if f.exists():
            sys.exit(f"{f} exists already; pick another --tag (nothing written)")
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    sheet = np.array(Image.open(SHEET).convert("RGBA"))
    print(f"loaded {SHEET.name} {sheet.shape[1]}x{sheet.shape[0]}, {time.time() - t0:.1f}s", flush=True)
    t1 = time.time()
    out = build(sheet, style)
    print(f"painted {len(ROPE_CELLS)} cells in {time.time() - t1:.1f}s", flush=True)

    changed = np.zeros(sheet.shape[:2], bool)
    for r, c in ROPE_CELLS:
        changed[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = True
    assert np.array_equal(out[~changed], sheet[~changed]), "pixels outside the rope cells changed"

    t2 = time.time()
    Image.fromarray(out).save(f_sheet)
    preview(out, f_prev, one_x=style == "v2")
    if style == "v2":
        t3 = time.time()
        print("painting v1 again for the comparison sheet", flush=True)
        compare([("v1", build(sheet, "v1")), (args.tag, out)], f_cmp)
        print(f"wrote {f_cmp}, {time.time() - t3:.1f}s", flush=True)
    print(f"wrote {f_sheet}\nwrote {f_prev}\nsave {time.time() - t2:.1f}s, total {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
