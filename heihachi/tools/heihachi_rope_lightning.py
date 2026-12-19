"""Heihachi - rope variant C: Lightning rope.

Repaints Au's 14 rope cells on the character sheet as a braided electric cord
in the EWGF whip palette: a hot pink strand and a blue strand twisted round
each other (reads as a rope, not as a zigzag hazard), dark rim, soft blue glow.
Coil = spark ball, hook = spark burst at the tip, burning end = fizzling tip.

Reads heihachi/Data/Textures/char_gold.png and never changes it. Output goes to
C:/Users/julian/Pictures/Spelunky2Mods/heihachi-rope/ and is never overwritten
(bump --version for a new round).

Rope cells (0-based row, col; 128 px cells):
  row 9  col 12      thrown coil
  row 9  col 13      hook, rope runs off the bottom edge
  row 9  col 14      hook with frayed end
  row 9  col 15      hook with burnt end
  row 12 col 0       plain segment (tiles vertically)
  row 12 col 1-4     coil unrolling
  row 12 col 5       segment with frayed end
  row 12 col 6-9     burning end, four lengths

  python heihachi_rope_lightning.py [--version v1]
"""
from __future__ import annotations

import argparse
import math
import random
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
SHEET = HERE.parent / "Data" / "Textures" / "char_gold.png"
OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-rope")
CELL = 128
PAD = 24                                  # paint past the cell so glow and phase tile
SS = 4
ROPE_X = 63.5                             # centre of the vanilla rope (x 53..74)
PERIOD = 32.0                             # twist length; 128 / 32 = 4 twists per tile
AMP = 5.6
THICK = 1.28                              # strand width factor: the cord is about as wide as the vanilla rope

# Same palette as heihachi_ewgf.py
PAL = {'blue_d': (30, 26, 130), 'blue_m': (50, 48, 196), 'blue_b': (70, 80, 226), 'blue_l': (124, 136, 255),
       'violet': (112, 62, 167), 'violet_b': (165, 92, 225), 'magenta': (233, 121, 184), 'pink': (244, 170, 202),
       'hot': (255, 237, 232), 'gold': (254, 198, 117), 'spark': (255, 244, 214), 'ink': (12, 9, 40)}
DEAD = (58, 48, 92)                       # a strand that has lost its charge

ROPE_CELLS = [(9, 12), (9, 13), (9, 14), (9, 15)] + [(12, c) for c in range(10)]


def mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    """One supersampled padded cell: a glow layer (blurred) under a paint layer."""

    def __init__(self):
        n = (CELL + 2 * PAD) * SS
        self.glow = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        self.im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        self.dg = ImageDraw.Draw(self.glow)
        self.d = ImageDraw.Draw(self.im)

    @staticmethod
    def _p(x, y):
        return ((x + PAD) * SS, (y + PAD) * SS)

    def dot(self, x, y, r, col, a=255, glow=False):
        d = self.dg if glow else self.d
        px, py = self._p(x, y)
        r *= SS
        d.ellipse([px - r, py - r, px + r, py + r], fill=tuple(col) + (a,))

    def seg(self, p0, p1, w, col, a=255, glow=False):
        d = self.dg if glow else self.d
        d.line([self._p(*p0), self._p(*p1)], fill=tuple(col) + (a,), width=max(1, int(round(w * SS))))

    def line(self, pts, w, col, a=255, glow=False, caps=True):
        for i in range(len(pts) - 1):
            self.seg(pts[i], pts[i + 1], w, col, a, glow)
        rng = range(len(pts)) if caps else range(1, len(pts) - 1)
        for i in rng:
            self.dot(pts[i][0], pts[i][1], w / 2, col, a, glow)

    def result(self):
        out = self.glow.filter(ImageFilter.GaussianBlur(SS * 2.2))
        out.alpha_composite(self.im)
        a = np.asarray(out).astype(np.float32)
        n = CELL + 2 * PAD
        al = a[..., 3:4] / 255.0
        pm = (a[..., :3] * al).reshape(n, SS, n, SS, 3).mean((1, 3))
        am = al.reshape(n, SS, n, SS, 1).mean((1, 3))
        col = pm / np.maximum(am, 1e-6)
        full = np.clip(np.rint(np.dstack([col, am * 255.0])), 0, 255).astype(np.uint8)
        cell = full[PAD:PAD + CELL, PAD:PAD + CELL].copy()
        cell[cell[..., 3] < 6] = 0
        return cell


# ----------------------------------------------------------------------------
# Paths
# ----------------------------------------------------------------------------
def smooth(pts, n=10):
    """Catmull-Rom through the control points."""
    p = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
        for k in range(n):
            t = k / n
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t * t
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t ** 3) for j in (0, 1)))
    out.append(tuple(pts[-1]))
    return out


def resample(pts, step=1.0):
    """Points every `step` px along the polyline, with tangent and arc length."""
    out, acc, s = [], 0.0, 0.0
    for i in range(len(pts) - 1):
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        ln = math.hypot(x1 - x0, y1 - y0)
        if ln < 1e-6:
            continue
        tx, ty = (x1 - x0) / ln, (y1 - y0) / ln
        while acc <= ln:
            out.append((x0 + tx * acc, y0 + ty * acc, tx, ty, s + acc))
            acc += step
        acc -= ln
        s += ln
    return out


def jag(p0, p1, rng, amp, depth=2):
    pts = [p0, p1]
    for _ in range(depth):
        nxt = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            ln = math.hypot(dx, dy) or 1
            o = rng.uniform(-amp, amp)
            nxt += [((a[0] + b[0]) / 2 - dy / ln * o, (a[1] + b[1]) / 2 + dx / ln * o), b]
        pts, amp = nxt, amp * 0.55
    return pts


# ----------------------------------------------------------------------------
# The cord: two strands twisted round each other
# ----------------------------------------------------------------------------
def cord(cv, pts, s_end, life=None, taper_start=0.0, taper_end=0.0, scale=1.0):
    scale *= THICK
    """Draw the braided cord along pts.

    s_end is the twist phase position of the last point: for a rope that leaves
    through the bottom edge pass its y there, so every cell agrees on the phase.
    life(d) with d = distance to the end gives charge 1..0 (dim and thin at 0).
    """
    P = resample(pts)
    if len(P) < 3:
        return
    total = P[-1][4]
    A, B = [], []                          # (x, y, life, front?) per strand
    centre = []
    for x, y, tx, ty, s in P:
        d_end = total - s
        lf = 1.0 if life is None else max(0.0, min(1.0, life(d_end)))
        th = 2 * math.pi * (s - total + s_end) / PERIOD
        k = 1.0
        if taper_start:
            k = min(k, 0.25 + 0.75 * min(1.0, s / taper_start))
        if taper_end:
            k = min(k, 0.25 + 0.75 * min(1.0, d_end / taper_end))
        off = AMP * scale / THICK * math.sin(th) * k * (0.55 + 0.45 * lf)
        nx, ny = -ty, tx
        front = math.cos(th) > 0
        A.append((x + nx * off, y + ny * off, lf, front, k))
        B.append((x - nx * off, y - ny * off, lf, not front, k))
        centre.append((x, y, lf, k))

    def wk(lf, k):
        return scale * (0.6 + 0.4 * lf) * (0.7 + 0.3 * k)

    # glow and the dark spine between the strands
    for i in range(len(centre) - 1):
        (x0, y0, lf, k), (x1, y1, _, _) = centre[i], centre[i + 1]
        if lf > 0.05:
            cv.seg((x0, y0), (x1, y1), 17 * wk(lf, k), PAL["blue_b"], int(150 * lf), glow=True)
            cv.seg((x0, y0), (x1, y1), 9 * wk(lf, k), PAL["violet_b"], int(120 * lf), glow=True)
    for i in range(len(centre) - 1):
        (x0, y0, lf, k), (x1, y1, _, _) = centre[i], centre[i + 1]
        cv.seg((x0, y0), (x1, y1), 9.5 * wk(lf, k), PAL["ink"])
        cv.dot(x0, y0, 4.75 * wk(lf, k), PAL["ink"])
    for i in range(len(centre) - 1):
        (x0, y0, lf, k), (x1, y1, _, _) = centre[i], centre[i + 1]
        cv.seg((x0, y0), (x1, y1), 5.5 * wk(lf, k), mix(DEAD, PAL["blue_d"], lf))

    ramps = {  # rim, body, core, hot centre
        "A": (PAL["ink"], PAL["violet_b"], PAL["pink"], PAL["hot"]),
        "B": (PAL["ink"], PAL["blue_m"], PAL["blue_l"], (206, 214, 255)),
    }

    def strand(S, name, front):
        rim, body, core, hot = ramps[name]
        if not front:                      # the half that passes behind is darker
            body, core, hot = mix(body, PAL["blue_d"], 0.45), mix(core, PAL["blue_d"], 0.40), mix(hot, PAL["blue_m"], 0.55)
        idx = [i for i in range(len(S) - 1) if S[i][3] == front]
        for w, base, caps in ((8.6, rim, False), (5.6, body, True), (3.0, core, True), (1.7, hot, True)):
            for i in idx:
                x0, y0, lf, _, k = S[i]
                x1, y1 = S[i + 1][0], S[i + 1][1]
                col = base if base is rim else mix(DEAD if base is body else mix(DEAD, (120, 104, 150), 0.6), base, lf)
                ww = w * wk(lf, k)
                if base is hot and lf < 0.6:
                    continue
                cv.seg((x0, y0), (x1, y1), ww, col)
                edge = (i - 1 not in idx) or (i + 1 not in idx)
                if caps or not edge:
                    cv.dot(x0, y0, ww / 2, col)

    for front in (False, True):
        strand(B, "B", front)
        strand(A, "A", front)


def crackle(cv, x, y, ang, ln, rng, a=235):
    """A small soft side arc: thin, short, so the rope does not read as a hazard."""
    p = jag((x, y), (x + math.cos(ang) * ln, y + math.sin(ang) * ln), rng, ln * 0.22, 2)
    cv.line(p, 3.0, PAL["violet_b"], 120, glow=True)
    cv.line(p, 2.4, PAL["ink"], 200)
    cv.line(p, 1.3, PAL["pink"], a)
    cv.line(p[:3], 0.7, PAL["hot"], a)


def segment_crackles(cv, y0=-PAD, y1=CELL + PAD):
    """The same two side arcs on every tile, well inside the tile so they never cross a seam."""
    for (y, side, seed) in ((27.0, 1, 3), (91.0, -1, 8)):
        if y0 + 6 < y < y1 - 6:
            rng = random.Random(seed)
            crackle(cv, ROPE_X + side * 6.5, y, (0.0 if side > 0 else math.pi) - side * 0.75, 6.5, rng)


def fray(cv, x, y, rng, dead=False):
    """Loose end: the strands split into three short forks."""
    for ang, ln, name in ((math.pi / 2 - 0.7, 11.5, "pink"), (math.pi / 2 + 0.1, 13.5, "blue_l"), (math.pi / 2 + 0.8, 11.0, "violet_b")):
        p = jag((x, y - 1), (x + math.cos(ang) * ln, y - 1 + math.sin(ang) * ln), rng, 2.0, 2)
        col = mix(DEAD, (120, 104, 150), 0.6) if dead else PAL[name]
        if not dead:
            cv.line(p, 4.5, PAL["blue_b"], 130, glow=True)
        cv.line(p, 4.8, PAL["ink"])
        cv.line(p, 2.6, col)
        if not dead:
            cv.line(p[:3], 1.0, PAL["hot"])


def flare(cv, x, y, rng, r=4.6, rays=5, ray_len=9.0, gold=3):
    """Hot spark: star rays round a white-pink core, dark rim like the vanilla flame tip."""
    cv.dot(x, y, r * 2.6, PAL["magenta"], 170, glow=True)
    cv.dot(x, y, r * 1.6, PAL["blue_l"], 150, glow=True)
    a0 = rng.uniform(0, math.tau)
    tips = []
    for i in range(rays):
        ang = a0 + i * math.tau / rays + rng.uniform(-0.25, 0.25)
        ln = ray_len * rng.uniform(0.7, 1.1)
        tips.append(jag((x, y), (x + math.cos(ang) * ln, y + math.sin(ang) * ln), rng, 1.2, 1))
    for p in tips:
        cv.line(p, 3.0, PAL["ink"])
    cv.dot(x, y, r + 1.4, PAL["ink"])
    for p in tips:
        cv.line(p, 1.5, PAL["pink"])
        cv.line(p[:2], 0.8, PAL["hot"])
    cv.dot(x, y, r, PAL["magenta"])
    cv.dot(x, y, r * 0.74, PAL["pink"])
    cv.dot(x - 0.4, y - 0.4, r * 0.46, PAL["hot"])
    for _ in range(gold):
        ang, d = rng.uniform(0, math.tau), rng.uniform(r + 5, r + 10)
        gx, gy = x + math.cos(ang) * d, y + math.sin(ang) * d
        cv.dot(gx, gy, 2.2, PAL["magenta"], 150, glow=True)
        cv.dot(gx, gy, 1.0, PAL["gold"])
        cv.dot(gx, gy, 0.5, PAL["spark"])


def orb(cv, cx, cy, R, rng, rot=0.0):
    """The coil: a spark ball, two glowing arms wound round a hot centre."""
    cv.dot(cx, cy, R + 4, PAL["blue_b"], 170, glow=True)
    cv.dot(cx, cy, R * 0.7, PAL["violet_b"], 150, glow=True)
    # short arcs leaving the ball (under the body)
    for i in range(5):
        ang = rot * 0.7 + 0.5 + i * math.tau / 5 + rng.uniform(-0.3, 0.3)
        crackle(cv, cx + math.cos(ang) * (R - 2), cy + math.sin(ang) * (R - 2), ang + rng.uniform(-0.5, 0.5), rng.uniform(5, 8), rng)
    cv.dot(cx, cy, R, PAL["ink"])
    cv.dot(cx, cy, R - 2.2, PAL["blue_d"])
    cv.dot(cx - R * 0.10, cy - R * 0.12, R - 5.5, mix(PAL["blue_d"], PAL["blue_m"], 0.55))
    turns = 2.1
    for name, ph, w in (("B", math.pi, 4.6), ("A", 0.0, 5.0)):
        pts = []
        for i in range(90):
            t = i / 89
            r = 2.0 + (R - 6.5) * t
            ang = rot + ph + turns * math.tau * t
            pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
        body, core, hot = ((PAL["violet_b"], PAL["pink"], PAL["hot"]) if name == "A"
                           else (PAL["blue_m"], PAL["blue_l"], (206, 214, 255)))
        cv.line(pts, w + 2.6, PAL["ink"])
        for i in range(len(pts) - 1):
            t = i / 89
            k = 0.55 + 0.45 * t            # arms get darker towards the middle, like the vanilla coil
            cv.seg(pts[i], pts[i + 1], w, mix(PAL["blue_d"], body, k))
            cv.dot(*pts[i], w / 2, mix(PAL["blue_d"], body, k))
        for i in range(len(pts) - 1):
            t = i / 89
            k = 0.45 + 0.55 * t
            cv.seg(pts[i], pts[i + 1], w * 0.5, mix(PAL["blue_m"], core, k))
        cv.line(pts[55:], w * 0.2, hot)
    cv.dot(cx, cy, 5.2, PAL["ink"])
    cv.dot(cx, cy, 4.0, PAL["magenta"])
    cv.dot(cx, cy, 2.9, PAL["pink"])
    cv.dot(cx - 0.3, cy - 0.3, 1.8, PAL["hot"])


# ----------------------------------------------------------------------------
# Cells
# ----------------------------------------------------------------------------
HOOK = [(30.0, 30.0), (32.0, 19.0), (43.0, 11.5), (55.0, 12.0), (62.0, 20.0), (ROPE_X, 32.0), (ROPE_X, 46.0)]


def vertical(y0, y1):
    return [(ROPE_X, float(y0)), (ROPE_X, float(y1))]


def hook_path(y_end):
    return smooth(HOOK, 12) + [(ROPE_X, float(y_end))]


def hook_burst(cv, rng):
    flare(cv, HOOK[0][0] - 0.5, HOOK[0][1] + 1.0, rng, r=4.6, rays=7, ray_len=13.0, gold=2)


def fizz(end_y, reach=34.0, low=0.0):
    return lambda d: low + (1 - low) * min(1.0, d / reach) ** 0.8


def cell_thrown(rng):
    cv = Canvas()
    cx, cy, R = 62.0, 91.0, 30.0
    tail = smooth([(74.0, 68.0), (69.0, 50.0), (66.0, 32.0), (59.0, 17.0), (47.0, 13.0), (40.0, 17.5)], 12)
    cord(cv, tail[::-1], s_end=0.0, taper_end=14.0, scale=0.82)      # drawn from the tip to the ball
    cord(cv, [(84.0, 107.0), (101.0, 114.0)], s_end=4.0, taper_end=10.0, scale=0.8)
    orb(cv, cx, cy, R, rng, rot=0.6)
    return cv.result()


def cell_hook(rng):
    cv = Canvas()
    cord(cv, hook_path(CELL + PAD), s_end=CELL + PAD, taper_start=10.0)
    segment_crackles(cv, 50, CELL + PAD)
    hook_burst(cv, rng)
    return cv.result()


def cell_hook_frayed(rng):
    cv = Canvas()
    end = 107.0
    cord(cv, hook_path(end), s_end=end, taper_start=10.0, taper_end=9.0)
    fray(cv, ROPE_X, end, rng)
    segment_crackles(cv, 50, end - 8)
    hook_burst(cv, rng)
    return cv.result()


def cell_hook_burnt(rng):
    cv = Canvas()
    end = 107.0
    cord(cv, hook_path(end), s_end=end, taper_start=10.0, taper_end=9.0, life=fizz(end, 40.0))
    fray(cv, ROPE_X, end, rng, dead=True)
    segment_crackles(cv, 50, 70)
    hook_burst(cv, rng)
    return cv.result()


def cell_segment(rng):
    cv = Canvas()
    cord(cv, vertical(-PAD, CELL + PAD), s_end=CELL + PAD)
    segment_crackles(cv)
    return cv.result()


def cell_unroll(i, rng):
    cv = Canvas()
    cx, cy, R = 63.0, (34.0, 50.0, 65.0, 81.0)[i], 25.0
    cord(cv, [(cx - 9.0, cy + 19.0), (cx - 27.0, cy + 33.0)], s_end=6.0, taper_end=9.0, scale=0.8)
    cord(cv, vertical(-PAD, cy - R + 8), s_end=cy - R + 8)
    segment_crackles(cv, -PAD, cy - R - 2)
    orb(cv, cx, cy, R, rng, rot=0.6 + i * 1.3)     # the ball turns as it unrolls
    return cv.result()


def cell_frayed(rng):
    cv = Canvas()
    end = 109.0
    cord(cv, vertical(-PAD, end), s_end=end, taper_end=9.0)
    fray(cv, ROPE_X, end, rng)
    segment_crackles(cv, -PAD, end - 8)
    return cv.result()


def cell_burning(i, rng):
    cv = Canvas()
    end = (112.0, 84.0, 56.0, 30.0)[i]
    cord(cv, vertical(-PAD, end), s_end=end, life=fizz(end, 36.0, 0.12))
    segment_crackles(cv, -PAD, end - 40)
    flare(cv, ROPE_X, end + 1.0, rng, r=4.4, rays=6, ray_len=11.0, gold=3)
    return cv.result()


def build_cells():
    jobs = [((9, 12), lambda: cell_thrown(random.Random(11))),
            ((9, 13), lambda: cell_hook(random.Random(5))),
            ((9, 14), lambda: cell_hook_frayed(random.Random(5))),
            ((9, 15), lambda: cell_hook_burnt(random.Random(5))),
            ((12, 0), lambda: cell_segment(random.Random(1)))]
    jobs += [((12, 1 + i), (lambda i=i: cell_unroll(i, random.Random(20 + i)))) for i in range(4)]
    jobs += [((12, 5), lambda: cell_frayed(random.Random(7)))]
    jobs += [((12, 6 + i), (lambda i=i: cell_burning(i, random.Random(40 + i)))) for i in range(4)]
    cells, t0 = {}, time.time()
    for n, (rc, fn) in enumerate(jobs, 1):
        cells[rc] = fn()
        print(f"  cell {n}/{len(jobs)} row {rc[0]} col {rc[1]}  {time.time() - t0:.1f}s", flush=True)
    return cells


# ----------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------
def cave(w, h, seed=3):
    """Dark cave-like backdrop: brown-grey blocks with a little noise."""
    rng = np.random.default_rng(seed)
    base = np.zeros((h, w, 3), np.float32)
    base[:] = (41, 33, 36)
    blk = rng.normal(0, 5, (h // 64 + 1, w // 64 + 1))
    base += np.kron(blk, np.ones((64, 64)))[:h, :w, None]
    base += np.kron(rng.normal(0, 2.5, (h // 8 + 1, w // 8 + 1)), np.ones((8, 8)))[:h, :w, None]
    out = np.dstack([np.clip(base, 0, 255), np.full((h, w), 255)]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def preview(cells, orig):
    z, m = 3, 24
    order = ROPE_CELLS
    gap = 40
    grid_w, grid_h = 7 * CELL * z, 2 * CELL * z + gap
    mock_h = 8 * CELL
    W = m + grid_w + m + 3 * (CELL + m)
    H = m + mock_h + m
    im = cave(W, H)
    for n, rc in enumerate(order):
        c = Image.fromarray(cells[rc], "RGBA").resize((CELL * z, CELL * z), Image.NEAREST)
        im.alpha_composite(c, (m + (n % 7) * CELL * z, m + (H - 2 * m - grid_h) // 2 + (n // 7) * (CELL * z + gap)))

    def stack(src, last):
        col = Image.new("RGBA", (CELL, mock_h), (0, 0, 0, 0))
        seq = [(9, 13)] + [(12, 0)] * 6 + [last]
        for k, rc in enumerate(seq):
            col.alpha_composite(Image.fromarray(src[rc], "RGBA"), (0, k * CELL))
        return col

    x = m + grid_w + m
    im.alpha_composite(stack(cells, (12, 5)), (x, m))                # new, frayed end
    im.alpha_composite(stack(cells, (12, 6)), (x + CELL + m, m))     # new, burning end
    im.alpha_composite(stack(orig, (12, 5)), (x + 2 * (CELL + m), m))  # vanilla for comparison
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v1")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    args = ap.parse_args()
    out_dir = Path(args.out_dir)
    sheet_out = out_dir / f"char_gold-rope-lightning-{args.version}.png"
    prev_out = out_dir / f"rope-lightning-{args.version}-preview.png"
    for p in (sheet_out, prev_out):
        if p.exists():
            sys.exit(f"refusing to overwrite {p} (pass another --version)")
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    sheet = Image.open(SHEET).convert("RGBA")
    a = np.array(sheet)
    before = a.copy()
    orig = {rc: before[rc[0] * CELL:(rc[0] + 1) * CELL, rc[1] * CELL:(rc[1] + 1) * CELL].copy() for rc in ROPE_CELLS}
    print(f"load {time.time() - t0:.1f}s", flush=True)

    t1 = time.time()
    cells = build_cells()
    print(f"paint {time.time() - t1:.1f}s", flush=True)

    for (r, c), cell in cells.items():
        a[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = cell
    changed = np.any(a != before, axis=-1)
    touched = sorted({(int(y) // CELL, int(x) // CELL) for y, x in zip(*np.nonzero(changed))})
    assert set(touched) <= set(ROPE_CELLS), touched
    seg = cells[(12, 0)].astype(int)
    print(f"segment seam: max channel difference between top and bottom row = {np.abs(seg[0] - seg[-1]).max()}"
          f" (neighbouring rows inside: {np.abs(seg[1] - seg[0]).max()})", flush=True)

    t2 = time.time()
    Image.fromarray(a, "RGBA").save(sheet_out)
    preview(cells, orig).save(prev_out)
    print(f"write {time.time() - t2:.1f}s", flush=True)
    print(f"changed cells (row, col): {touched}")
    print(sheet_out)
    print(prev_out)
    print(f"total {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
