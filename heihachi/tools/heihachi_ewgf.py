"""Heihachi's whip as an EWGF (electric wind god fist): flash on the fist plus the whip cells.

Called by heihachi.py at the end of the sheet build. Everything is drawn here;
the look (palette, crescent, orange lightning, embers) is the approved concept
round 3, which was drawn from the user's own frame captures of the move.

Measured in game (Overlunky, 2026-12-12, character Au):
  * The whip attack plays character frames 64-69 (row 4, cols 0-5), 3 game frames each.
  * ITEM_WHIP shows sheet frames 202-207 (row 12, cols 10-15), one per character frame,
    3 game frames each (the last one 4).
  * The whip is drawn 1.0 x 1.0 tiles, the player 1.25 x 1.25, so a whip cell pixel is
    0.8 of a character cell pixel. Both are centred on their entity.
  * Whip position relative to the player, in tiles (x forward, y up):
      cols 10-12: (-0.52, +0.32)   behind and above
      col  13:    (+0.45, +0.05)   in front
      cols 14-15: (+0.62, -0.30)   in front, low (its lower part is under the floor)

All art below is written in "player space": pixel coordinates of the character
cell (128 px), facing right. Each whip cell is a window into that space; what
falls outside the window cannot be shown (see WINDOWS).
"""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

CELL = 128
SS = 6
TILE = CELL / 1.25                       # 102.4 character-cell px per tile
WHIP_SCALE = 0.8                         # one whip-cell px = 0.8 character-cell px
WHIP_ROW, WHIP_COLS = 12, (10, 11, 12, 13, 14, 15)
ATTACK_ROW, ATTACK_COLS = 4, (0, 1, 2, 3, 4, 5)
WHIP_OFFSET = {10: (-0.52, 0.32), 11: (-0.52, 0.32), 12: (-0.52, 0.32), 13: (0.45, 0.05), 14: (0.62, -0.30), 15: (0.62, -0.30)}
GROUND_Y = 118                           # the feet stand here in the character cell

PAL = {'blue_d': (30, 26, 130), 'blue_m': (50, 48, 196), 'blue_b': (70, 80, 226), 'blue_l': (124, 136, 255), 'violet': (112, 62, 167), 'violet_b': (165, 92, 225), 'magenta': (233, 121, 184), 'pink': (244, 170, 202), 'hot': (255, 237, 232), 'red_d': (116, 25, 28), 'red': (227, 79, 59), 'orange_d': (131, 63, 40), 'orange': (235, 125, 76), 'gold': (254, 198, 117), 'spark': (255, 244, 214), 'flare': (74, 116, 172), 'flare_l': (174, 203, 232), 'white': (255, 255, 255), 'ink': (12, 9, 40)}


def window(col):
    """Centre of a whip cell in player space, and the player-space box it covers."""
    dx, dy = WHIP_OFFSET[col]
    cx, cy = CELL / 2 + dx * TILE, CELL / 2 - dy * TILE
    half = CELL / 2 * WHIP_SCALE
    return cx, cy, (cx - half, cy - half, cx + half, cy + half)


class Layers:
    """Four stacked supersampled layers: glow, rim, body, core."""

    def __init__(self):
        n = CELL * SS
        self.ims = [Image.new("RGBA", (n, n), (0, 0, 0, 0)) for _ in range(4)]
        self.d = [ImageDraw.Draw(im) for im in self.ims]

    def line(self, layer, pts, col, w, a=255):
        if len(pts) < 2:
            return
        p = [(x * SS, y * SS) for x, y in pts]
        self.d[layer].line(p, fill=tuple(col) + (a,), width=max(1, int(round(w * SS))), joint="curve")
        r = w * SS / 2
        for x, y in (p[0], p[-1]):
            self.d[layer].ellipse([x - r, y - r, x + r, y + r], fill=tuple(col) + (a,))

    def poly(self, layer, pts, col, a=255):
        self.d[layer].polygon([(x * SS, y * SS) for x, y in pts], fill=tuple(col) + (a,))

    def ellipse(self, layer, cx, cy, rx, ry, col, a=255):
        self.d[layer].ellipse([(cx - rx) * SS, (cy - ry) * SS, (cx + rx) * SS, (cy + ry) * SS], fill=tuple(col) + (a,))

    def result(self):
        """Flatten: soft glow, then rim, body, core. Returns RGBA uint8 128x128."""
        n = CELL * SS
        out = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        glow = self.ims[0].filter(ImageFilter.GaussianBlur(SS * 1.6))
        out.alpha_composite(glow)
        for im in self.ims[1:]:
            out.alpha_composite(im)
        a = np.asarray(out).astype(np.float32)
        al = a[..., 3:4] / 255.0
        pm = (a[..., :3] * al).reshape(CELL, SS, CELL, SS, 3).mean((1, 3))
        am = al.reshape(CELL, SS, CELL, SS, 1).mean((1, 3))
        col = pm / np.maximum(am, 1e-6)
        return np.clip(np.rint(np.dstack([col, am * 255.0])), 0, 255).astype(np.uint8)


def jag(pts, rng, amp, depth=3):
    """Midpoint displacement along a polyline: a jagged lightning path."""
    for _ in range(depth):
        out = [pts[0]]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            dx, dy = x1 - x0, y1 - y0
            ln = math.hypot(dx, dy) or 1.0
            o = rng.uniform(-amp, amp)
            out.append(((x0 + x1) / 2 - dy / ln * o, (y0 + y1) / 2 + dx / ln * o))
            out.append((x1, y1))
        pts = out
        amp *= 0.55
    return pts


def smooth(pts, n=6):
    """Catmull-Rom through the points."""
    out = []
    P = [pts[0]] + list(pts) + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(n):
            t = k / n
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t * t
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t ** 3) for j in (0, 1)))
    out.append(pts[-1])
    return out


def circle(cx, cy, r, n=14):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def band(path, inner, outer):
    """Polygon along path; +normal (outer) is the convex side for a path that runs
    left-to-right along the bottom and then up the right side."""
    a, b = [], []
    for i, (x, y) in enumerate(path):
        x0, y0 = path[max(0, i - 1)]
        x1, y1 = path[min(len(path) - 1, i + 1)]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        a.append((x + nx * outer[i], y + ny * outer[i]))
        b.append((x - nx * inner[i], y - ny * inner[i]))
    return a + b[::-1]


def offset(path, d):
    return band(path, [0] * len(path), d)[:len(path)]


def lightning(L, pts, rng, w=1.6, amp=3.5, forks=1, depth=2, glow=True):
    """Orange-gold lightning: dark red rim, orange body, pale gold core."""
    path = jag(list(pts), rng, amp, depth)
    if glow:
        L.line(0, path, PAL["red"], w * 3.0, a=110)
    L.line(1, path, PAL["red_d"], w * 1.9)
    L.line(2, path, PAL["orange"], w * 1.25)
    L.line(3, path, PAL["gold"], w * 0.70)
    L.line(3, path, PAL["spark"], w * 0.32)
    for _ in range(forks):
        i = rng.randrange(1, max(2, len(path) - 2))
        x0, y0 = path[i]
        x1, y1 = path[min(i + 1, len(path) - 1)]
        ang = math.atan2(y1 - y0, x1 - x0) + rng.choice((-1, 1)) * rng.uniform(0.6, 1.1)
        ln = rng.uniform(6, 12)
        fp = jag([(x0, y0), (x0 + math.cos(ang) * ln, y0 + math.sin(ang) * ln)], rng, amp * 0.5, 1)
        L.line(1, fp, PAL["red_d"], w * 1.3)
        L.line(2, fp, PAL["orange"], w * 0.85)
        L.line(3, fp, PAL["gold"], w * 0.4)


def flare(L, cx, cy, ln, power=1.0):
    """The charge: a sharp horizontal lens-flare streak, blue glow, white core."""
    L.poly(0, [(cx + math.cos(t) * ln * 0.62, cy + math.sin(t) * ln * 0.20) for t in np.linspace(0, 6.283, 24)],
           PAL["blue_b"], a=int(150 * power))
    L.poly(0, circle(cx, cy, ln * 0.26, 18), PAL["flare_l"], a=int(150 * power))
    dia = lambda hw, hh: [(cx - hw, cy), (cx, cy - hh), (cx + hw, cy), (cx, cy + hh)]
    L.poly(1, dia(ln + 1.4, 2.6), PAL["blue_m"])
    L.poly(2, dia(ln, 1.7), PAL["flare_l"])
    L.poly(3, dia(ln * 0.86, 0.9), PAL["white"])
    L.poly(2, dia(ln * 0.42, 3.4), PAL["flare_l"])
    L.poly(3, dia(ln * 0.34, 2.3), PAL["white"])
    L.poly(2, dia(1.6, ln * 0.20), PAL["flare_l"])                       # short vertical spike
    L.poly(3, dia(0.8, ln * 0.15), PAL["white"])
    L.poly(1, circle(cx, cy, 5.2 * power + 1, 16), PAL["blue_m"])
    L.poly(2, circle(cx, cy, 4.6 * power + 1, 16), PAL["flare_l"])
    L.poly(3, circle(cx, cy, 3.4 * power + 0.6, 16), PAL["white"])


def arc(L, pts, wmax, a=255, hot=1.0, rim=True, streaks=True, rise=False):
    """The uppercut trail: a thick royal-blue crescent with a magenta-to-white hot edge
    on its leading (outer) side and lighter motion streaks inside."""
    path = smooth(pts, 8)
    n = len(path)
    prof = []
    for i in range(n):
        t = i / (n - 1)
        if rise:                                                           # thin tail, thickest just before the head
            prof.append(wmax * (0.07 + 0.93 * t ** 1.25) * min(1.0, (1.0 - t) / 0.11 + 0.05) ** 0.6)
        else:
            prof.append(wmax * (0.10 + 0.90 * math.sin(math.pi * min(1.0, t * 1.08) ** 0.85) ** 0.8))
    inner = [p * 1.25 for p in prof]                                       # the body lies on the inside of the path
    outer = [p * 0.35 for p in prof]
    L.poly(0, band(path, [p + 5 for p in inner], [p + 4 for p in outer]), PAL["blue_b"], a=int(150 * a / 255))
    if rim:
        L.poly(1, band(path, [p + 1.4 for p in inner], [p + 1.4 for p in outer]), PAL["ink"], a=a)
    L.poly(2, band(path, inner, outer), PAL["blue_m"], a=a)
    L.poly(2, band(path, [p * 0.96 for p in inner], [-p * 0.62 for p in inner]), PAL["blue_d"], a=int(a * 0.8))    # deep inner edge
    L.poly(2, band(path, [p * 0.30 for p in inner], outer), PAL["blue_b"], a=a)                          # brighter towards the hot edge
    if streaks:                                                            # motion streaks along the sweep
        for k, (f, col) in enumerate(((0.55, "blue_l"), (0.34, "blue_l"), (0.78, "blue_b"))):
            seg = offset(path, [-p * f for p in inner])
            i0, i1 = int(n * (0.10 + 0.08 * k)), int(n * (0.86 - 0.10 * k))
            L.line(3, seg[i0:i1], PAL[col], max(0.8, wmax * 0.085), a=int(a * 0.85))
    if hot > 0:                                                            # hot leading edge: violet, magenta, pink, white
        i0, i1 = int(n * 0.06), int(n * 0.97)
        e = offset(path, [p * 0.10 for p in prof])
        L.line(3, e[i0:i1], PAL["violet_b"], wmax * 0.36 * hot, a=a)
        L.line(3, e[i0 + 2:i1 - 1], PAL["magenta"], wmax * 0.25 * hot, a=a)
        L.line(3, e[i0 + 4:i1 - 2], PAL["pink"], wmax * 0.15 * hot, a=a)
        L.line(3, e[i0 + 7:i1 - 4], PAL["hot"], wmax * 0.07 * hot, a=a)
    return path


def rays(L, cx, cy, r, rng, n=9, a0=-2.2, a1=0.2):
    """Thin white-violet rays fanning up from the fist."""
    for i in range(n):
        a = a0 + (a1 - a0) * (i + rng.uniform(-0.3, 0.3)) / (n - 1)
        r0, r1_ = r * rng.uniform(0.25, 0.4), r * rng.uniform(0.75, 1.1)
        p0 = (cx + math.cos(a) * r0, cy + math.sin(a) * r0)
        p1 = (cx + math.cos(a) * r1_, cy + math.sin(a) * r1_)
        L.line(2, [p0, p1], PAL["violet_b"], 1.3, a=200)
        L.line(3, [p0, p1], PAL["hot"], 0.6)


class WhipLayers(Layers):
    """Layers for one whip cell that take player-space coordinates and sizes."""

    def __init__(self, col):
        super().__init__()
        cx, cy, _ = window(col)
        self.k = 1.0 / WHIP_SCALE
        self.ox, self.oy = CELL / 2 - cx * self.k, CELL / 2 - cy * self.k

    def _t(self, pts):
        return [(x * self.k + self.ox, y * self.k + self.oy) for x, y in pts]

    def line(self, layer, pts, col, w, a=255):
        super().line(layer, self._t(pts), col, w * self.k, a)

    def poly(self, layer, pts, col, a=255):
        super().poly(layer, self._t(pts), col, a)

    def ellipse(self, layer, cx, cy, rx, ry, col, a=255):
        (x, y), = self._t([(cx, cy)])
        super().ellipse(layer, x, y, rx * self.k, ry * self.k, col, a)


# ---------------------------------------------------------------- the pose
# Where the punching fist is in each attack frame (player space, after the pose
# changes below). Frames 0-2 keep the sheet's own clenched fist at the hip.
# No pixel of the character is cut, moved or repainted: every attack frame is a whole
# frame of the sheet with effects painted over (or, for one swoosh, under) it.
#   * Frames 0-2 are the sheet's own wind-up frames.
#   * Frames 3-4 are the sheet's own raised-hand frames (3,9) and (3,10): the same
#     leaning head as the wind-up, with one hand thrown up beside the head. That is
#     the uppercut, in the sheet's own stub-arm style and with its own outlines.
#   * Frame 5 is the sheet's own follow-through frame (4,5): the fist comes back down.
#
# The six frames follow the reference captures step by step:
#   0 (027) a sharp horizontal flare streak on the hip fist
#   1 (030) a low blue swoosh starts forward, first orange crackle
#   2 (032) the arc rises up the front, with rays
#   3 (035) the full crescent (whip cell) with the fist at its top; the flash peaks here
#   4 (039) the trail thins and lingers (whip cell)
#   5 (043) a last wisp and embers (whip cell)
PUNCH_SRC = {3: ((3, 9), 3), 4: ((3, 10), 2), 5: ((4, 5), 0)}      # source cell, px lifted (whole-cell shift)
FIST = {0: (48, 94), 1: (47, 95), 2: (57, 95), 3: (100, 38), 4: (100, 40), 5: (105, 91)}
SWOOSH = {1: ([(40, 98), (60, 108), (92, 111), (124, 103)], 7.5),
          2: ([(40, 99), (60, 107), (84, 106), (104, 98), (116, 84), (120, 69)], 10.0)}


def hop(frame, lift):
    out = np.zeros_like(frame)
    out[..., :3] = frame[..., :3]
    if lift:
        out[:CELL - lift] = frame[lift:]
        out[CELL - lift:, :, 3] = 0
        return out
    return frame.copy()


def over(frame, layer):
    """Composite a float layer (rgb 0-255, alpha 0-1) or uint8 RGBA over a uint8 frame."""
    if layer.dtype == np.uint8:
        layer = np.dstack([layer[..., :3].astype(np.float32), layer[..., 3:4].astype(np.float32) / 255.0])
    f = frame.astype(np.float32)
    fa, la = f[..., 3:4] / 255.0, layer[..., 3:4]
    oa = la + fa * (1 - la)
    rgb = (layer[..., :3] * la + f[..., :3] * fa * (1 - la)) / np.maximum(oa, 1e-6)
    rgb = np.where(oa > 1e-4, rgb, f[..., :3])
    return np.clip(np.rint(np.dstack([rgb, oa * 255.0])), 0, 255).astype(np.uint8)


# The flash is the hero of the move. The whip draws behind the player, so the flash is
# painted into the character frames, over the fist and arm; the part that reaches past
# the character cell is repeated in the whip cell (FLASH_SPILL).
#            centre      radius power bolts seed
FLASH = {3: ((101, 38), 19, 1.00, 4, 32),              # the flash peaks at the impact frame,
         4: ((101, 40), 10, 0.75, 2, 33)}               # then leaves a small afterglow on the hand
FLASH_SPILL = {3: 13}      # attack frame -> whip col that carries the overflow


def burst(L, cx, cy, R, power, bolts, seed):
    """The EWGF flash: pink-violet bloom, blue-white lens streak, star spikes,
    a white-hot core, and orange lightning licking out of it."""
    rng = random.Random(seed)
    p = power
    L.poly(0, circle(cx, cy, R * 1.05, 28), PAL["violet"], a=int(120 * p))
    L.poly(0, circle(cx, cy, R * 0.80, 28), PAL["violet_b"], a=int(150 * p))
    L.poly(0, circle(cx, cy, R * 0.55, 24), PAL["magenta"], a=int(170 * p))
    L.poly(0, [(cx + math.cos(t) * R * 1.7, cy + math.sin(t) * R * 0.34) for t in np.linspace(0, 6.283, 28)],
           PAL["blue_b"], a=int(170 * p))
    for k in range(bolts):                                 # lightning first, so the core sits on its roots
        a = (-2.35, -0.75, 0.55, 2.5, -1.55)[k] + rng.uniform(-0.2, 0.2)
        r1 = R * rng.uniform(1.0, 1.3)
        mid = a + rng.uniform(-0.35, 0.35)
        pts = [(cx + math.cos(a) * R * 0.25, cy + math.sin(a) * R * 0.25),
               (cx + math.cos(mid) * r1 * 0.6, cy + math.sin(mid) * r1 * 0.6),
               (cx + math.cos(a) * r1, cy + math.sin(a) * r1)]
        lightning(L, pts, rng, w=1.2 + R * 0.022, amp=R * 0.13, forks=1, glow=False)
    dia = lambda ang, ln, hw: [(cx - math.cos(ang) * ln, cy - math.sin(ang) * ln), (cx + math.sin(ang) * hw, cy - math.cos(ang) * hw),
                               (cx + math.cos(ang) * ln, cy + math.sin(ang) * ln), (cx - math.sin(ang) * hw, cy + math.cos(ang) * hw)]
    for ang, f in ((0.79, 0.62), (-0.79, 0.62), (1.571, 0.78)):      # star spikes
        L.poly(1, dia(ang, R * f + 1.2, R * 0.10 + 1.0), PAL["violet"])
        L.poly(2, dia(ang, R * f, R * 0.10), PAL["pink"])
        L.poly(3, dia(ang, R * f * 0.8, R * 0.05), PAL["hot"])
    L.poly(1, dia(0.0, R * 1.5 + 1.4, R * 0.13 + 1.2), PAL["blue_m"])          # the lens streak
    L.poly(2, dia(0.0, R * 1.5, R * 0.13), PAL["flare_l"])
    L.poly(3, dia(0.0, R * 1.3, R * 0.07), PAL["white"])
    L.poly(1, circle(cx, cy, R * 0.44 + 1.2, 22), PAL["violet"])               # the core
    L.poly(2, circle(cx, cy, R * 0.44, 22), PAL["pink"])
    L.poly(2, circle(cx, cy, R * 0.36, 22), PAL["hot"])
    L.poly(3, circle(cx, cy, R * 0.29, 22), PAL["white"])


def flash_layer(i):
    """The flash of attack frame i as a character-cell layer."""
    L = Layers()
    (x, y), R, power, bolts, seed = FLASH[i]
    burst(L, x, y, R, power, bolts, seed)
    return L.result()


def flash_spill(i):
    """The same flash drawn in the whip cell, keeping only what lies outside the character cell."""
    col = FLASH_SPILL[i]
    L = WhipLayers(col)
    (x, y), R, power, bolts, seed = FLASH[i]
    burst(L, x, y, R, power, bolts, seed)
    out = L.result()
    cx, cy, _ = window(col)
    u = (np.arange(CELL) + 0.5 - CELL / 2) * WHIP_SCALE + cx           # player-space x of each whip-cell column
    v = (np.arange(CELL) + 0.5 - CELL / 2) * WHIP_SCALE + cy
    inside = (u[None, :] < CELL) & (v[:, None] >= 0) & (v[:, None] < CELL)
    out[inside, 3] = 0
    return out


def attack_frame(sheet_cell, i):
    """Attack frame i (0-5) -> the EWGF frame. `sheet_cell(r, c)` returns a cell of the built sheet."""
    if i < 3:
        frame = sheet_cell(ATTACK_ROW, ATTACK_COLS[i])
        if i == 1:                                         # the low swoosh passes behind his legs
            L = Layers()
            arc(L, SWOOSH[1][0], SWOOSH[1][1], a=235)
            frame = over(L.result(), frame)
        return over(frame, wind_up_layer(i))
    (r, c), lift = PUNCH_SRC[i]
    f = hop(sheet_cell(r, c), lift)
    return over(f, flash_layer(i)) if i in FLASH else f


def wind_up_layer(i):
    """Wind-up frame i (0-2), drawn over the character: the flare streak, then the swoosh starting, then rising."""
    L = Layers()
    rng = random.Random(700 + i)
    fx, fy = FIST[i]
    if i in SWOOSH:
        path, w = SWOOSH[i]
        if i == 2:
            arc(L, path, w, rise=True, a=235)
        if i == 1:
            lightning(L, [(fx + 6, fy - 2), (fx + 20, fy - 10), (fx + 30, fy - 6)], rng, w=1.2, amp=3.0, forks=1, glow=False)
        else:
            rays(L, fx, fy, 24, rng, n=7, a0=-1.5, a1=0.35)
            lightning(L, [(fx + 6, fy - 3), (fx + 24, fy - 14), (fx + 40, fy - 10)], rng, w=1.4, amp=3.6, forks=1, glow=False)
            lightning(L, [(104, 96), (118, 100), (123, 88)], rng, w=1.2, amp=2.6, forks=0, glow=False)
    flare(L, fx, fy, (16, 22, 28)[i], (0.6, 0.8, 0.95)[i])
    return L.result()


# ---------------------------------------------------------------- the whip cells
_r = random.Random(4151)
RISERS = [(_r.uniform(110, 158), _r.uniform(52, 108), _r.uniform(1.0, 2.2)) for _ in range(22)]   # embers, as of the punch frame


def rising_embers(L, pts, up, tail, y_min=0, x_min=0, keep=1.0):
    """Embers that have climbed `up` px since the punch, each with a short tail below it."""
    for k, (x, y, s) in enumerate(pts):
        y = y - up * (0.7 + 0.6 * ((k * 37) % 10) / 10.0)
        x = x + up * 0.12 * (((k * 53) % 7) - 3)
        if y - s < y_min or x < x_min or (keep < 1.0 and (k * 17) % 10 >= keep * 10):
            continue
        L.line(0, [(x, y + tail), (x, y)], PAL["red"], s * 1.3, a=70)
        L.line(2, [(x, y + tail * 0.7), (x, y)], PAL["red_d"], s * 0.5, a=170)
        L.line(2, [(x, y + tail * 0.4), (x, y)], PAL["red"], s * 0.4, a=220)
        d = [(x, y - s), (x + s * 0.8, y), (x, y + s), (x - s * 0.8, y)]
        L.poly(1, [(px + (px - x) * 0.45, py + (py - y) * 0.45) for px, py in d], PAL["red_d"])
        L.poly(2, d, PAL["red"])
        if s > 1.5:
            L.poly(3, [(x + (px - x) * 0.5, y + (py - y) * 0.5) for px, py in d], PAL["gold"] if k % 2 else PAL["orange"])

CRESCENT = [(44, 99), (66, 107), (94, 106), (116, 97), (130, 82), (134, 64), (128, 48), (114, 37)]


def whip_cell(i):
    """Whip cell i (0-5 = sheet cols 10-15), drawn in player space."""
    col = WHIP_COLS[i]
    rng = random.Random(8800 + i)
    L = WhipLayers(col)
    fx, fy = FIST[i]
    if i < 3:                                              # behind and above him: left empty, or it reads as a back swing
        return np.zeros((CELL, CELL, 4), np.uint8)
    elif i == 3:                                           # the whole rise: hip to past the fist, in one cell
        for k, (dx, dy, al) in enumerate(((-13, 9, 70), (-7, 5, 120))):      # afterimages lagging behind and below
            arc(L, [(x + dx, y + dy) for x, y in CRESCENT[:-1]], 9.0 + 2 * k, a=al, hot=0.5, rim=False, streaks=False, rise=True)
        arc(L, CRESCENT, 15.5, rise=True)
        for x, y, ln in ((110, 26, 11), (120, 34, 9), (100, 24, 8), (129, 44, 8)):   # speed lines shooting up off the head
            L.line(2, [(x, y), (x + 1.5, y - ln)], PAL["violet_b"], 1.4, a=210)
            L.line(3, [(x, y - 1), (x + 1.4, y - ln + 1)], PAL["hot"], 0.6)
        lightning(L, [(128, 92), (144, 80), (149, 62), (147, 44)], rng, w=1.7, amp=4.0, forks=2)
        rising_embers(L, RISERS, 0, 6, y_min=14, x_min=112)
    elif i == 4:                                           # only the top of the trail lingers under the fist
        arc(L, [(128, 88), (132, 74), (130, 62), (123, 52)], 7.0, a=215, rim=True, streaks=False, rise=True)
        lightning(L, [(132, 78), (142, 66), (145, 52)], rng, w=1.3, amp=3.2, forks=1)
        rising_embers(L, RISERS, 9, 5, y_min=48)
    else:                                                  # the last wisp, embers still climbing
        wisp = [(131, 72), (131, 62), (126, 53)]
        arc(L, wisp, 3.4, a=150, hot=0.9, rim=False, streaks=False, rise=True)
        rising_embers(L, RISERS, 19, 4, y_min=48, keep=0.6)
    out = L.result()
    if i in FLASH_SPILL:
        out = over(out, flash_spill(i))
    if col >= 14:                                          # nothing may hang under the floor line
        v = int((GROUND_Y - 1 - window(col)[1]) / WHIP_SCALE + CELL / 2)
        out[v:, :, 3] = 0
    return out


def apply(sheet):
    """Rewrite the six attack frames and the six whip cells of a built Heihachi sheet, in place."""
    src = sheet.copy()                                     # frames are taken from the sheet as built, before any is rewritten
    cell = lambda r, c: src[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL].copy()
    for i, c in enumerate(ATTACK_COLS):
        y, x = ATTACK_ROW * CELL, c * CELL
        sheet[y:y + CELL, x:x + CELL] = attack_frame(cell, i)
    for i, c in enumerate(WHIP_COLS):
        y, x = WHIP_ROW * CELL, c * CELL
        new = whip_cell(i)
        old = sheet[y:y + CELL, x:x + CELL]
        new[..., :3] = np.where(new[..., 3:4] > 0, new[..., :3], old[..., :3])
        sheet[y:y + CELL, x:x + CELL] = new
    return sheet


# ---------------------------------------------------------------- previews
def simulate(sheet, i, zoom=4, bg=(58, 50, 46), box=(-46, -26, 186, 150), guides=False):
    """Frame i as the game draws it: whip cell at 0.8 scale behind the character cell."""
    x0, y0, x1, y1 = box
    W, H = int((x1 - x0) * zoom), int((y1 - y0) * zoom)
    im = Image.new("RGBA", (W, H), bg + (255,))
    d = ImageDraw.Draw(im)
    d.rectangle([0, (GROUND_Y - y0) * zoom, W, H], fill=(38, 32, 30, 255))
    col = WHIP_COLS[i]
    _, _, (wx0, wy0, wx1, wy1) = window(col)
    wc = Image.fromarray(sheet[WHIP_ROW * CELL:(WHIP_ROW + 1) * CELL, col * CELL:(col + 1) * CELL], "RGBA")
    size = int(round((wx1 - wx0) * zoom))
    im.alpha_composite(wc.resize((size, size), Image.LANCZOS), (int(round((wx0 - x0) * zoom)), int(round((wy0 - y0) * zoom))))
    pc = Image.fromarray(sheet[ATTACK_ROW * CELL:(ATTACK_ROW + 1) * CELL, ATTACK_COLS[i] * CELL:(ATTACK_COLS[i] + 1) * CELL], "RGBA")
    im.alpha_composite(pc.resize((CELL * zoom, CELL * zoom), Image.LANCZOS if zoom < 3 else Image.NEAREST), (int(-x0 * zoom), int(-y0 * zoom)))
    if guides:
        d.rectangle([(wx0 - x0) * zoom, (wy0 - y0) * zoom, (wx1 - x0) * zoom, (wy1 - y0) * zoom], outline=(255, 255, 0, 255))
        d.rectangle([-x0 * zoom, -y0 * zoom, (CELL - x0) * zoom, (CELL - y0) * zoom], outline=(0, 255, 255, 255))
    return im


def strip(sheet, zoom=4, guides=False):
    fr = [simulate(sheet, i, zoom, guides=guides) for i in range(6)]
    out = Image.new("RGBA", (sum(f.width for f in fr) + 4 * 5, fr[0].height), (20, 18, 18, 255))
    x = 0
    for f in fr:
        out.alpha_composite(f, (x, 0))
        x += f.width + 4
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Preview the EWGF attack on a built Heihachi sheet (does not write the sheet).")
    ap.add_argument("--sheet", required=True, help="a built Heihachi sheet without the EWGF")
    ap.add_argument("--out", required=True, help="preview PNG; must not exist yet")
    ap.add_argument("--zoom", type=int, default=3)
    ap.add_argument("--guides", action="store_true")
    ap.add_argument("--replace", action="store_true")
    a = ap.parse_args()
    import os
    if os.path.exists(a.out) and not a.replace:
        raise SystemExit(f"refusing to overwrite existing file: {a.out}")
    s = np.array(Image.open(a.sheet).convert("RGBA"))
    apply(s)
    strip(s, a.zoom, a.guides).convert("RGB").save(a.out)
    print("wrote", a.out)
