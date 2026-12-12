"""Heihachi - EWGF whip, concept round 1.

Idea: Heihachi's whip becomes an "electric wind god fist": the six whip cells
of the character sheet (row 12, columns 10-15) are redrawn as lightning.
Everything is drawn by this script; no outside art is used.

Concept tool only: it reads the pack sheet for the mock-ups, writes boards and
GIFs to the Pictures folder (free -vN names) and never touches the pack file
or the character frames.

The whip cells, as the game uses them (order from the sheet; timing and
offsets are NOT verified in game yet, see the report):
  col 10  coiled whip   - wind-up, shown behind the player
  col 11  swoosh 1      - the swing comes over
  col 12  swoosh 2
  col 13  crescent      - the swing in front
  col 14  extended 1    - whip straight out in front (handle left, tip right)
  col 15  extended 2

Commands
  python heihachi_ewgf_concepts.py boards [--only a|b|c] [--out-dir <folder>]
"""
from __future__ import annotations

import argparse
import math
import random
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ORIG = Path(r"C:/Program Files (x86)/Steam/steamapps/common/Spelunky 2/Mods/Packs"
            r"/.db/Original/Data/Textures/char_gold.png")
PACK = Path(__file__).resolve().parents[1] / "Data" / "Textures" / "char_gold.png"
OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-ewgf-concepts-round1")
CELL = 128
SS = 6
BG = (46, 46, 58, 255)
SAND = (122, 96, 70, 255)
WHIP_ROW, WHIP_COLS = 12, (10, 11, 12, 13, 14, 15)
LABELS = ("wind-up", "swing 1", "swing 2", "crescent", "extended 1", "extended 2")
# Mock-up only: where the whip cell sits relative to the player's cell (px at 1x). Not measured in game.
MOCK_DX, MOCK_DY = 92, 22

RIM = (22, 14, 64)            # dark indigo rim, so the bolt also reads on sand
GLOW = (106, 84, 255)         # violet glow
BODY = (64, 164, 255)         # electric blue
CORE = (255, 255, 255)
PALE = (190, 232, 255)

CONCEPTS = {
    "a": {"title": "A - Thunder Fist", "blurb": "A blue-white fist rides the bolt: spark ball on the wind-up, rising arc, crescent, then the fist punches out."},
    "b": {"title": "B - Wind God Arc", "blurb": "No fist: cyan-white wind ribbons with violet edges and sparks, close to the original swoosh shapes."},
    "c": {"title": "C - Raw Lightning", "blurb": "Only forked bolts, white core and violet glow, with a burst at the tip. Thinnest and most electric."},
}


# ----------------------------------------------------------------------------
# Drawing
# ----------------------------------------------------------------------------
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


def bolt(L, pts, rng, w=2.4, amp=5.0, forks=2, glow=True, depth=3):
    """A lightning bolt along pts, with a few forks peeling off."""
    path = jag(list(pts), rng, amp, depth)
    if glow:
        L.line(0, path, GLOW, w * 3.4, a=150)
    L.line(1, path, RIM, w * 1.9)
    L.line(2, path, BODY, w * 1.25)
    L.line(3, path, CORE, w * 0.55)
    for _ in range(forks):
        i = rng.randrange(2, max(3, len(path) - 3))
        x0, y0 = path[i]
        x1, y1 = path[min(i + 2, len(path) - 1)]
        ang = math.atan2(y1 - y0, x1 - x0) + rng.choice((-1, 1)) * rng.uniform(0.5, 1.0)
        ln = rng.uniform(9, 17)
        fp = jag([(x0, y0), (x0 + math.cos(ang) * ln, y0 + math.sin(ang) * ln)], rng, amp * 0.5, 2)
        if glow:
            L.line(0, fp, GLOW, w * 2.2, a=120)
        L.line(1, fp, RIM, w * 1.3)
        L.line(2, fp, BODY, w * 0.8)
        L.line(3, fp, CORE, w * 0.32)


def sparks(L, rng, cx, cy, r, n):
    """Small four-point stars scattered around a point."""
    for _ in range(n):
        a = rng.uniform(0, 2 * math.pi)
        d = rng.uniform(r * 0.5, r)
        x, y = cx + math.cos(a) * d, cy + math.sin(a) * d
        s = rng.uniform(1.6, 3.2)
        for dx, dy in ((s, 0), (0, s)):
            L.line(1, [(x - dx, y - dy), (x + dx, y + dy)], RIM, 1.9)
        for dx, dy in ((s, 0), (0, s)):
            L.line(3, [(x - dx, y - dy), (x + dx, y + dy)], CORE, 0.9)


def ribbon(path, widths):
    """Polygon of a ribbon along path with a half-width per point."""
    left, right = [], []
    for i, (x, y) in enumerate(path):
        x0, y0 = path[max(0, i - 1)]
        x1, y1 = path[min(len(path) - 1, i + 1)]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        left.append((x + nx * widths[i], y + ny * widths[i]))
        right.append((x - nx * widths[i], y - ny * widths[i]))
    return left + right[::-1]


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


def wind(L, pts, w0, w1, a=255):
    """A wind ribbon: violet rim, blue body, pale core, tapering from w0 to w1."""
    path = smooth(pts)
    n = len(path)
    prof = [w0 + (w1 - w0) * (i / (n - 1)) for i in range(n)]
    bulge = [p * (0.35 + 0.65 * math.sin(math.pi * min(1.0, i / (n - 1) * 1.15)) ** 0.7) for i, p in enumerate(prof)]
    L.poly(0, ribbon(path, [b + 3.0 for b in bulge]), GLOW, a=130)
    L.poly(1, ribbon(path, [b + 1.5 for b in bulge]), RIM, a=a)
    L.poly(2, ribbon(path, bulge), BODY, a=a)
    L.poly(3, ribbon(path, [b * 0.62 for b in bulge]), PALE, a=a)
    L.poly(3, ribbon(path, [b * 0.28 for b in bulge]), CORE, a=a)


def fist(L, cx, cy, s):
    """A cartoon fist punching to the right: dark rim, pale blue fill, white knuckles."""
    def shapes(layer, grow, col):
        L.poly(layer, [(cx - 0.95 * s - grow, cy - 0.78 * s - grow), (cx + 0.55 * s + grow, cy - 0.82 * s - grow),
                       (cx + 0.62 * s + grow, cy + 0.80 * s + grow), (cx - 0.95 * s - grow, cy + 0.72 * s + grow)], col)
        for k in range(4):
            ky = cy - 0.60 * s + k * 0.40 * s
            L.ellipse(layer, cx + 0.62 * s, ky, 0.30 * s + grow, 0.24 * s + grow, col)
        L.ellipse(layer, cx - 0.10 * s, cy + 0.72 * s, 0.50 * s + grow, 0.26 * s + grow, col)      # thumb
    L.ellipse(0, cx, cy, 1.6 * s, 1.45 * s, GLOW, a=85)
    shapes(1, 1.5, RIM)
    shapes(2, 0.0, PALE)
    for k in range(4):
        ky = cy - 0.60 * s + k * 0.40 * s
        L.ellipse(3, cx + 0.66 * s, ky - 0.03 * s, 0.17 * s, 0.13 * s, CORE)
    for k in range(3):
        ky = cy - 0.40 * s + k * 0.40 * s
        L.line(3, [(cx - 0.55 * s, ky), (cx + 0.42 * s, ky)], BODY, 0.8)
    L.line(3, [(cx - 0.5 * s, cy + 0.66 * s), (cx + 0.25 * s, cy + 0.70 * s)], BODY, 0.8)
    L.line(3, [(cx - 0.80 * s, cy - 0.62 * s), (cx + 0.30 * s, cy - 0.66 * s)], CORE, 1.1)


def burst(L, cx, cy, r, rng, rays=7):
    L.ellipse(0, cx, cy, r * 1.4, r * 1.4, GLOW, a=95)
    for i in range(rays):
        a = 2 * math.pi * i / rays + rng.uniform(-0.2, 0.2)
        ln = r * rng.uniform(0.8, 1.35)
        tip = (cx + math.cos(a) * ln, cy + math.sin(a) * ln)
        b0 = (cx + math.cos(a + 1.5) * r * 0.22, cy + math.sin(a + 1.5) * r * 0.22)
        b1 = (cx + math.cos(a - 1.5) * r * 0.22, cy + math.sin(a - 1.5) * r * 0.22)
        L.line(1, [b0, tip, b1], RIM, 1.6)
        L.poly(2, [b0, tip, b1], BODY)
    L.ellipse(1, cx, cy, r * 0.52, r * 0.52, RIM)
    L.ellipse(2, cx, cy, r * 0.42, r * 0.42, PALE)
    L.ellipse(3, cx, cy, r * 0.26, r * 0.26, CORE)


# Centre lines of the six cells, following the original whip shapes (handle / player side on the left).
ARC1 = [(30, 84), (22, 76), (26, 64), (44, 52), (74, 45), (104, 44), (120, 48)]
ARC2 = [(22, 72), (40, 62), (70, 54), (100, 50), (122, 48)]
CRES = [(16, 54), (40, 44), (64, 46), (82, 58), (90, 76), (80, 94), (54, 106)]
EXT1 = [(4, 60), (112, 56)]
EXT2 = [(4, 64), (120, 62)]


def draw_frame(key, i):
    rng = random.Random(f"{key}{i}")
    L = Layers()
    if key == "a":
        if i == 0:
            burst(L, 64, 62, 15, rng, rays=8)
            for k in range(5):
                a = 2 * math.pi * k / 5 + 0.4
                bolt(L, [(64 + math.cos(a) * 12, 62 + math.sin(a) * 12), (64 + math.cos(a) * 44, 62 + math.sin(a) * 40)], rng, 1.5, 4, 1)
        elif i == 1:
            bolt(L, ARC1, rng, 2.6, 3.2, 2, depth=2)
            fist(L, 112, 47, 8)
        elif i == 2:
            bolt(L, ARC2, rng, 3.0, 3.6, 3, depth=2)
            fist(L, 112, 49, 10)
        elif i == 3:
            wind(L, CRES, 3, 12)
            bolt(L, CRES[1:], rng, 1.6, 3.0, 2, glow=False, depth=2)
            fist(L, 80, 66, 11)
        elif i == 4:
            bolt(L, [(4, 60), (40, 58), (84, 57)], rng, 3.0, 4.0, 3, depth=2)
            fist(L, 100, 56, 13)
            sparks(L, rng, 100, 56, 22, 4)
        else:
            bolt(L, [(4, 64), (50, 63), (94, 63)], rng, 2.2, 3.4, 2, depth=2)
            fist(L, 108, 62, 11)
            sparks(L, rng, 104, 62, 20, 3)
    elif key == "b":
        if i == 0:
            wind(L, [(44, 86), (30, 66), (44, 40), (72, 34), (92, 52), (86, 76), (64, 84)], 2, 7)
            sparks(L, rng, 64, 60, 30, 5)
        elif i == 1:
            wind(L, ARC1, 5, 9)
            sparks(L, rng, 96, 46, 18, 3)
        elif i == 2:
            wind(L, ARC2, 6, 11)
            bolt(L, ARC2, rng, 1.3, 3.0, 2, glow=False, depth=2)
        elif i == 3:
            wind(L, CRES, 3, 15)
            bolt(L, CRES, rng, 1.4, 3.0, 2, glow=False, depth=2)
            sparks(L, rng, 84, 74, 16, 3)
        elif i == 4:
            wind(L, [(4, 60), (40, 58), (80, 57), (116, 56)], 3, 10)
            bolt(L, EXT1, rng, 1.4, 3.6, 3, glow=False)
            sparks(L, rng, 110, 56, 14, 3)
        else:
            wind(L, [(4, 64), (44, 63), (84, 62), (122, 62)], 2, 7)
            bolt(L, EXT2, rng, 1.2, 3.0, 2, glow=False)
            sparks(L, rng, 116, 62, 12, 2)
    else:
        if i == 0:
            for k in range(4):
                a = 2 * math.pi * k / 4 + 0.7
                bolt(L, [(64, 62), (64 + math.cos(a) * 40, 62 + math.sin(a) * 38)], rng, 1.7, 5, 1)
            burst(L, 64, 62, 8, rng, rays=6)
        elif i == 1:
            bolt(L, ARC1, rng, 2.4, 4.2, 3, depth=2)
        elif i == 2:
            bolt(L, ARC2, rng, 2.8, 5.0, 4, depth=2)
        elif i == 3:
            bolt(L, CRES, rng, 3.0, 4.6, 4, depth=2)
            bolt(L, [(22, 62), (46, 56), (66, 62), (74, 78), (62, 94)], rng, 1.5, 3.4, 1, depth=2)
        elif i == 4:
            bolt(L, EXT1, rng, 3.2, 6.0, 4)
            burst(L, 110, 56, 9, rng, rays=7)
        else:
            bolt(L, EXT2, rng, 2.4, 5.0, 3)
            burst(L, 118, 62, 7, rng, rays=6)
    return L.result()


# ----------------------------------------------------------------------------
# Boards
# ----------------------------------------------------------------------------
def font(size):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default()


def next_free(folder, stem, ext=".png"):
    n = 1
    while (folder / f"{stem}-v{n}{ext}").exists():
        n += 1
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{stem}-v{n}{ext}"


def on_bg(arr, scale, bg):
    im = Image.fromarray(arr, "RGBA")
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
    out = Image.new("RGBA", im.size, bg)
    out.alpha_composite(im)
    return out


def mock(player, whip, scale, bg):
    """Heihachi with one whip cell next to him (offset is a guess, see MOCK_DX / MOCK_DY)."""
    can = np.zeros((CELL + 40, CELL + MOCK_DX + 8, 4), np.uint8)
    base = Image.fromarray(can, "RGBA")
    base.alpha_composite(Image.fromarray(whip, "RGBA"), (MOCK_DX, MOCK_DY))
    base.alpha_composite(Image.fromarray(player, "RGBA"), (0, 0))
    return on_bg(np.asarray(base), scale, bg)


def strip(frames, scale=4, bg=BG):
    im = Image.new("RGBA", (len(frames) * CELL * scale, CELL * scale), bg)
    for i, f in enumerate(frames):
        im.alpha_composite(on_bg(f, scale, bg), (i * CELL * scale, 0))
    return im


def cmd_boards(args):
    t0 = time.time()
    out_dir = Path(args.out_dir) if args.out_dir else OUT_DIR
    pack = np.array(Image.open(PACK).convert("RGBA"))
    orig = np.array(Image.open(ORIG).convert("RGBA"))
    cut = lambda a, r, c: a[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL]
    idle, attack = cut(pack, 0, 0), cut(pack, 4, 4)
    before = [cut(orig, WHIP_ROW, c) for c in WHIP_COLS]
    keys = [args.only] if args.only else list(CONCEPTS)
    rows = []
    for key in keys:
        t1 = time.time()
        con = CONCEPTS[key]
        frames = [draw_frame(key, i) for i in range(6)]
        pad = 24
        s_after, s_before = strip(frames), strip(before)
        m4 = mock(attack, frames[4], 4, BG)
        m1 = [mock(attack, frames[4], 1, BG), mock(attack, frames[4], 1, SAND), mock(idle, frames[3], 1, BG), mock(idle, frames[3], 1, SAND)]
        w = s_after.width + pad * 2
        h = 110 + 40 + s_before.height // 2 + 50 + s_after.height + 60 + m4.height + pad
        img = Image.new("RGBA", (w, h), (24, 24, 32, 255))
        d = ImageDraw.Draw(img)
        d.text((pad, 10), "Heihachi EWGF whip  " + con["title"], font=font(44), fill=(255, 255, 255))
        d.text((pad, 64), con["blurb"], font=font(24), fill=(190, 195, 210))
        y = 110
        d.text((pad, y), "BEFORE (original whip cells, row 12 cols 10-15, 2x)", font=font(24), fill=(255, 210, 90))
        y += 36
        img.alpha_composite(s_before.resize((s_before.width // 2, s_before.height // 2), Image.NEAREST), (pad, y))
        y += s_before.height // 2 + 10
        d.text((pad, y), "AFTER (the six cells in animation order, 4x)", font=font(24), fill=(255, 210, 90))
        y += 36
        img.alpha_composite(s_after, (pad, y))
        for i, lab in enumerate(LABELS):
            d.text((pad + i * 512 + 10, y + 8), f"col {WHIP_COLS[i]}  {lab}", font=font(20), fill=(150, 155, 170))
        y += s_after.height + 14
        d.text((pad, y), "MOCK: attack frame + extended cell, 4x and 1x on dark / sand; idle + crescent at 1x (whip offset is a guess)",
               font=font(24), fill=(255, 210, 90))
        y += 40
        img.alpha_composite(m4, (pad, y))
        x = pad + m4.width + 30
        for i, m in enumerate(m1):
            img.alpha_composite(m, (x + (i % 2) * (m.width + 16), y + (i // 2) * (m.height + 16)))
        # also the 1x strip on both backgrounds
        x2 = x + 2 * (m1[0].width + 16) + 20
        img.alpha_composite(strip(frames, 1, BG), (x2, y))
        img.alpha_composite(strip(frames, 1, SAND), (x2, y + CELL + 10))
        d.text((x2, y + 2 * CELL + 18), "all six cells at 1x", font=font(18), fill=(150, 155, 170))
        slug = con["title"].split(" - ")[1].lower().replace(" ", "-")
        p = next_free(out_dir, f"heihachi-ewgf-concept-{key}-{slug}-board")
        img.convert("RGB").save(p)
        print(f"[{key}] wrote {p}", flush=True)
        # animated mock: wind-up behind the player, the rest in front
        gif = []
        for i, f in enumerate(frames):
            pl = attack if i >= 1 else idle
            if i == 0:
                can = Image.new("RGBA", (CELL + MOCK_DX + 8, CELL + 40), (0, 0, 0, 0))
                can.alpha_composite(Image.fromarray(f, "RGBA"), (0, 0))
                can.alpha_composite(Image.fromarray(pl, "RGBA"), (0, 0))
                fr = on_bg(np.asarray(can), 3, BG)
            else:
                fr = mock(pl, f, 3, BG)
            gif.append(fr.convert("P", palette=Image.ADAPTIVE))
        pg = next_free(out_dir, f"heihachi-ewgf-concept-{key}-{slug}-animated-mock", ".gif")
        gif[0].save(pg, save_all=True, append_images=gif[1:] + [gif[-1]] * 2, duration=90, loop=0)
        print(f"[{key}] wrote {pg}  ({time.time() - t1:.1f}s)", flush=True)
        rows.append((con, s_after, mock(attack, frames[4], 2, BG), strip(frames, 1, SAND)))
    if len(rows) > 1:
        pad = 24
        h = sum(r[1].height + 80 for r in rows) + pad
        w = rows[0][1].width + rows[0][2].width + pad * 3
        ov = Image.new("RGBA", (w, h), (24, 24, 32, 255))
        d = ImageDraw.Draw(ov)
        y = 10
        for con, s, m, s1 in rows:
            d.text((pad, y), con["title"], font=font(36), fill=(255, 255, 255))
            d.text((pad + 420, y + 12), con["blurb"], font=font(21), fill=(190, 195, 210))
            ov.alpha_composite(s, (pad, y + 60))
            ov.alpha_composite(m, (pad * 2 + s.width, y + 60))
            ov.alpha_composite(s1.crop((0, 0, min(s1.width, m.width), CELL)), (pad * 2 + s.width, y + 60 + m.height + 8))
            y += s.height + 80
        p = next_free(out_dir, "heihachi-ewgf-concepts-overview-all")
        ov.convert("RGB").save(p)
        print(f"wrote {p}", flush=True)
    print(f"total {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("boards", help="write the concept boards and animated mocks")
    b.add_argument("--only", choices=list(CONCEPTS))
    b.add_argument("--out-dir", help=f"folder for the boards (default {OUT_DIR}); files get a free -vN name")
    b.set_defaults(fn=cmd_boards)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
