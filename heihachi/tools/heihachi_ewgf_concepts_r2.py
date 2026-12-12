"""Heihachi - EWGF whip, concept round 2.

Round 1 drew long horizontal lightning whips; that was wrong. The move is a
short-range rising uppercut: the fist leads, and the payoff is a sharp flash at
the fist (white core, jagged blue-white lightning radiating out, crackle round
the forearm, a brief wind streak along the rising arc).

The six whip cells (row 12, cols 10-15) become:
  col 10  wind-up crackle
  col 11  rising fist, streak 1
  col 12  rising fist, streak 2
  col 13  impact flash starts at the fist
  col 14  impact flash at full size
  col 15  lingering sparks

Everything is drawn by this script. Concept tool only: boards and GIFs go to
the Pictures folder under free -vN names; the pack file is not touched.
(Drawing helpers are shared with heihachi_ewgf_concepts.py, round 1.)

Commands
  python heihachi_ewgf_concepts_r2.py boards [--only a|b] [--out-dir <folder>]
"""
from __future__ import annotations

import argparse
import math
import random
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import heihachi_ewgf_concepts as r1
from heihachi_ewgf_concepts import (BG, BODY, CELL, CORE, GLOW, LABELS, PALE, RIM, SAND, WHIP_COLS, WHIP_ROW, Layers,
                                    bolt, font, jag, mock, next_free, on_bg, ribbon, smooth, sparks, strip)

OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-ewgf-concepts-round2")
LABELS2 = ("wind-up crackle", "rising fist 1", "rising fist 2", "impact starts", "impact flash", "lingering sparks")
SKIN_D, SKIN_M, SKIN_L = (125, 74, 46), (212, 156, 114), (241, 204, 166)
INK = (10, 8, 14)

CONCEPTS = {
    "a": {"title": "A - Rising Thunder", "skin": False,
          "blurb": "True uppercut: a blue-white afterimage fist climbs steeply and the flash bursts above head height. Most like the move; the flash sits higher than the old whip."},
    "b": {"title": "B - Point-Blank Flash", "skin": True,
          "blurb": "Heihachi's own fist and forearm drive up and forward; the flash bursts at chest height where the whip used to reach, so it lines up with the hitbox."},
}
# fist path per variant: (x, y, angle in degrees, size) for cols 11, 12, 13, 14; and the flash centre / radius for 13, 14, 15
PATHS = {
    "a": {"fist": [(50, 92, -50, 9.0), (68, 68, -64, 9.6), (80, 46, -76, 10.0), (82, 44, -78, 10.0)],
          "flash": [(84, 30, 17), (84, 30, 31), (84, 34, 27)],
          "arc": [(14, 118), (24, 114), (36, 106), (48, 94), (58, 80)]},
    "b": {"fist": [(40, 86, -32, 9.0), (62, 72, -30, 9.6), (82, 60, -22, 10.0), (85, 58, -20, 10.0)],
          "flash": [(98, 52, 17), (98, 52, 30), (98, 54, 26)],
          "arc": [(2, 106), (10, 103), (22, 98), (36, 90), (50, 82)]},
}


def rot(pts, cx, cy, ang):
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]


def circle(cx, cy, r, n=14):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def arm(L, cx, cy, ang, s, skin, rng, crackle=True):
    """A clenched fist with a forearm behind it, punching along `ang` (fist centre at cx, cy)."""
    fore = [(-3.3 * s, -0.50 * s), (-0.7 * s, -0.66 * s), (-0.7 * s, 0.66 * s), (-3.3 * s, 0.46 * s)]
    block = [(-0.95 * s, -0.86 * s), (0.50 * s, -0.92 * s), (0.62 * s, 0.88 * s), (-0.95 * s, 0.80 * s)]
    knuck = [circle(0.60 * s, (-0.62 + k * 0.42) * s, 0.30 * s) for k in range(4)]
    thumb = [(-0.55 * s, 0.50 * s), (0.30 * s, 0.56 * s), (0.42 * s, 0.98 * s), (-0.40 * s, 1.02 * s)]
    parts = [fore, block, thumb] + knuck
    rim_col = INK if skin else RIM
    fill = SKIN_M if skin else PALE
    if not skin:
        L.poly(0, rot(circle(0, 0, 1.7 * s), cx, cy, ang), GLOW, a=80)
    for p in parts:                                      # rim
        pp = rot(p, cx, cy, ang)
        L.poly(1, pp, rim_col)
        L.line(1, pp + pp[:1], rim_col, 2.4 if skin else 2.0)
    for p in parts:
        L.poly(2, rot(p, cx, cy, ang), fill)
    # shading: light on the top of the fist and knuckles, finger gaps, darker underside of the forearm
    hi = SKIN_L if skin else CORE
    lo = SKIN_D if skin else BODY
    L.poly(3, rot([(-0.8 * s, -0.74 * s), (0.42 * s, -0.80 * s), (0.42 * s, -0.42 * s), (-0.8 * s, -0.38 * s)], cx, cy, ang), hi)
    for k in range(4):
        L.poly(3, rot(circle(0.66 * s, (-0.66 + k * 0.42) * s, 0.15 * s, 8), cx, cy, ang), hi)
    for k in range(3):
        y = (-0.41 + k * 0.42) * s
        L.line(3, rot([(-0.30 * s, y), (0.74 * s, y)], cx, cy, ang), lo if not skin else SKIN_D, 0.75)
    L.poly(3, rot([(-3.2 * s, 0.10 * s), (-0.8 * s, 0.22 * s), (-0.8 * s, 0.56 * s), (-3.2 * s, 0.38 * s)], cx, cy, ang), lo)
    L.line(3, rot([(-0.45 * s, 0.56 * s), (0.30 * s, 0.60 * s)], cx, cy, ang), lo, 0.8)
    if crackle:                                          # lightning wrapping the forearm
        for k in range(3):
            x = (-2.8 + k * 0.85) * s
            p = rot([(x - 0.3 * s, -1.0 * s), (x + 0.25 * s, -0.2 * s), (x - 0.2 * s, 0.3 * s), (x + 0.35 * s, 1.05 * s)], cx, cy, ang)
            p = jag(p, rng, 1.1, 1)
            L.line(1, p, RIM, 1.9)
            L.line(3, p, BODY, 1.2)
            L.line(3, p, CORE, 0.55)


def wrist(x, y, ang, s):
    return rot([(-2.6 * s, 0.0)], x, y, ang)[0]


def streak(L, arc, upto, end, a=150):
    """The wind streak / afterimage along the rising arc: the first `upto` arc points, then on to
    `end` (the wrist), so it always trails behind the fist."""
    path = smooth(list(arc[:upto]) + [end])
    n = len(path)
    w = [0.5 + 3.6 * (i / (n - 1)) ** 1.3 for i in range(n)]
    L.poly(0, ribbon(path, [x + 2.2 for x in w]), GLOW, a=70)
    L.poly(2, ribbon(path, w), BODY, a=a)
    L.poly(3, ribbon(path, [x * 0.5 for x in w]), PALE, a=a)
    # two thin speed lines beside it
    for off, al in ((4.5, 150), (-4.0, 120)):
        side = ribbon(path, [off] * n)[:n]
        seg = side[n // 3: n - 2]
        L.line(3, seg, PALE, 0.8, a=al)


def flash(L, cx, cy, r, rng, power=1.0, bolts=6):
    """The impact: white core, sharp star spikes, jagged bolts radiating out, a thin shock ring."""
    L.poly(0, circle(cx, cy, r * 1.05, 24), GLOW, a=int(90 * power))
    L.poly(0, circle(cx, cy, r * 0.62, 24), BODY, a=int(110 * power))
    # shock ring (thin, see-through)
    ring = circle(cx, cy, r * 0.86, 28)
    L.line(2, ring + ring[:1], PALE, 0.9, a=int(150 * power))
    # jagged bolts
    base = rng.uniform(0, 6.28)
    for i in range(bolts):
        a = base + 2 * math.pi * i / bolts + rng.uniform(-0.25, 0.25)
        ln = r * rng.uniform(0.9, 1.3)
        p0 = (cx + math.cos(a) * r * 0.2, cy + math.sin(a) * r * 0.2)
        p1 = (cx + math.cos(a) * ln, cy + math.sin(a) * ln)
        bolt(L, [p0, ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2), p1], rng, 1.5 * power + 0.5, r * 0.16, 1, glow=False, depth=2)
    # star spikes: long thin triangles, uneven
    n = 10
    for i in range(n):
        a = base + 0.3 + 2 * math.pi * i / n + rng.uniform(-0.12, 0.12)
        ln = r * (1.05 if i % 2 == 0 else 0.62) * rng.uniform(0.85, 1.1)
        wd = r * 0.13
        tip = (cx + math.cos(a) * ln, cy + math.sin(a) * ln)
        b0 = (cx + math.cos(a + 1.57) * wd, cy + math.sin(a + 1.57) * wd)
        b1 = (cx + math.cos(a - 1.57) * wd, cy + math.sin(a - 1.57) * wd)
        L.line(1, [b0, tip, b1], RIM, 1.3)
        L.poly(2, [b0, tip, b1], PALE)
        L.poly(3, [((b0[0] + cx) / 2, (b0[1] + cy) / 2), ((tip[0] * 0.7 + cx * 0.3), (tip[1] * 0.7 + cy * 0.3)),
                   ((b1[0] + cx) / 2, (b1[1] + cy) / 2)], CORE)
    L.poly(1, circle(cx, cy, r * 0.40, 20), RIM)
    L.poly(2, circle(cx, cy, r * 0.36, 20), PALE)
    L.poly(3, circle(cx, cy, r * 0.29, 20), CORE)


def draw_frame(key, i):
    rng = random.Random(f"r2{key}{i}")
    P = PATHS[key]
    skin = CONCEPTS[key]["skin"]
    L = Layers()
    if i == 0:
        # wind-up: a tight knot of crackle, no long arms
        cx, cy = 64, 66
        L.poly(0, circle(cx, cy, 15, 20), GLOW, a=90)
        for k in range(6):
            a = 2 * math.pi * k / 6 + 0.5
            r0, r1_ = 4, rng.uniform(15, 24)
            bolt(L, [(cx + math.cos(a) * r0, cy + math.sin(a) * r0), (cx + math.cos(a + 0.5) * (r0 + r1_) / 2, cy + math.sin(a + 0.5) * (r0 + r1_) / 2),
                     (cx + math.cos(a) * r1_, cy + math.sin(a) * r1_)], rng, 1.3, 2.6, 1, glow=False, depth=2)
        L.poly(1, circle(cx, cy, 6.4, 16), RIM)
        L.poly(2, circle(cx, cy, 5.4, 16), PALE)
        L.poly(3, circle(cx, cy, 3.6, 16), CORE)
        sparks(L, rng, cx, cy, 26, 3)
    elif i in (1, 2):
        x, y, ang, s = P["fist"][i - 1]
        streak(L, P["arc"], 1 + i, wrist(x, y, ang, s))
        arm(L, x, y, ang, s, skin, rng)
        sparks(L, rng, x, y, 16, 2)
    elif i == 3:
        x, y, ang, s = P["fist"][2]
        fx, fy, fr = P["flash"][0]
        streak(L, P["arc"], 4, wrist(x, y, ang, s), a=120)
        arm(L, x, y, ang, s, skin, rng)
        flash(L, fx, fy, fr, rng, 1.0, bolts=5)
    elif i == 4:
        x, y, ang, s = P["fist"][3]
        fx, fy, fr = P["flash"][1]
        streak(L, P["arc"], 4, wrist(x, y, ang, s), a=70)
        arm(L, x, y, ang, s, skin, rng, crackle=True)
        flash(L, fx, fy, fr, rng, 1.0, bolts=7)
    else:
        fx, fy, fr = P["flash"][2]
        # what is left: a fading ring, broken bolt ends and sparks
        ring = circle(fx, fy, fr * 0.95, 28)
        for k in range(0, 28, 4):
            L.line(2, ring[k:k + 3], PALE, 0.9, a=150)
        for k in range(5):
            a = rng.uniform(0, 6.28)
            p0 = (fx + math.cos(a) * fr * 0.55, fy + math.sin(a) * fr * 0.55)
            p1 = (fx + math.cos(a) * fr * 1.15, fy + math.sin(a) * fr * 1.15)
            bolt(L, [p0, p1], rng, 1.1, 2.4, 1, glow=False, depth=2)
        sparks(L, rng, fx, fy, fr * 1.05, 7)
    return L.result()


def cmd_boards(args):
    t0 = time.time()
    out_dir = Path(args.out_dir) if args.out_dir else OUT_DIR
    pack = np.array(Image.open(r1.PACK).convert("RGBA"))
    orig = np.array(Image.open(r1.ORIG).convert("RGBA"))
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
        # 1x is the judge: every cell next to Heihachi on dark and on sand
        ones = Image.new("RGBA", (6 * (CELL + r1.MOCK_DX + 8), 2 * (CELL + 40)), (24, 24, 32, 255))
        for i, f in enumerate(frames):
            for j, bg in enumerate((BG, SAND)):
                ones.alpha_composite(mock(attack if i else idle, f, 1, bg), (i * (CELL + r1.MOCK_DX + 8), j * (CELL + 40)))
        m4 = [mock(attack, frames[k], 4, BG) for k in (2, 4)]
        w = s_after.width + pad * 2
        h = 110 + 36 + s_before.height // 2 + 46 + s_after.height + 54 + ones.height + 54 + m4[0].height + pad
        img = Image.new("RGBA", (w, h), (24, 24, 32, 255))
        d = ImageDraw.Draw(img)
        d.text((pad, 10), "Heihachi EWGF whip, round 2  " + con["title"], font=font(44), fill=(255, 255, 255))
        d.text((pad, 64), con["blurb"], font=font(23), fill=(190, 195, 210))
        y = 110
        d.text((pad, y), "BEFORE (original whip cells, row 12 cols 10-15, 2x)", font=font(24), fill=(255, 210, 90))
        y += 36
        img.alpha_composite(s_before.resize((s_before.width // 2, s_before.height // 2), Image.NEAREST), (pad, y))
        y += s_before.height // 2 + 10
        d.text((pad, y), "AFTER (the six cells in animation order, 4x)", font=font(24), fill=(255, 210, 90))
        y += 36
        img.alpha_composite(s_after, (pad, y))
        for i, lab in enumerate(LABELS2):
            d.text((pad + i * 512 + 10, y + 8), f"col {WHIP_COLS[i]}  {lab}", font=font(20), fill=(150, 155, 170))
        y += s_after.height + 14
        d.text((pad, y), "AT GAME SCALE (1x): each cell next to Heihachi, dark and sand (whip offset is a guess)", font=font(24), fill=(255, 210, 90))
        y += 40
        img.alpha_composite(ones, (pad, y))
        y += ones.height + 14
        d.text((pad, y), "4x: rising fist 2 and the impact flash", font=font(24), fill=(255, 210, 90))
        y += 40
        img.alpha_composite(m4[0], (pad, y))
        img.alpha_composite(m4[1], (pad + m4[0].width + 30, y))
        slug = con["title"].split(" - ")[1].lower().replace(" ", "-")
        p = next_free(out_dir, f"heihachi-ewgf-r2-concept-{key}-{slug}-board")
        img.convert("RGB").save(p)
        print(f"[{key}] wrote {p}", flush=True)
        for scale, tag in ((3, "3x"), (1, "1x")):
            gif = []
            for i, f in enumerate(frames):
                fr = mock(attack if i else idle, f, scale, BG)
                gif.append(fr.convert("P", palette=Image.ADAPTIVE))
            pg = next_free(out_dir, f"heihachi-ewgf-r2-concept-{key}-{slug}-animated-mock-{tag}", ".gif")
            gif[0].save(pg, save_all=True, append_images=gif[1:] + [gif[-1]] + [mock(idle, np.zeros_like(frames[0]), scale, BG).convert("P", palette=Image.ADAPTIVE)] * 4,
                        duration=70, loop=0)
            print(f"[{key}] wrote {pg}", flush=True)
        print(f"[{key}] {time.time() - t1:.1f}s", flush=True)
        rows.append((con, s_after, ones))
    if len(rows) > 1:
        pad = 24
        w = rows[0][1].width + pad * 2
        h = sum(r[1].height + r[2].height + 90 for r in rows) + pad
        ov = Image.new("RGBA", (w, h), (24, 24, 32, 255))
        d = ImageDraw.Draw(ov)
        y = 10
        for con, s, ones in rows:
            d.text((pad, y), con["title"], font=font(36), fill=(255, 255, 255))
            d.text((pad + 440, y + 12), con["blurb"], font=font(20), fill=(190, 195, 210))
            ov.alpha_composite(s, (pad, y + 58))
            ov.alpha_composite(ones, (pad, y + 58 + s.height + 8))
            y += s.height + ones.height + 90
        p = next_free(out_dir, "heihachi-ewgf-r2-concepts-overview-both")
        ov.convert("RGB").save(p)
        print(f"wrote {p}", flush=True)
    print(f"total {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("boards", help="write the round-2 boards and animated mocks")
    b.add_argument("--only", choices=list(CONCEPTS))
    b.add_argument("--out-dir", help=f"folder for the boards (default {OUT_DIR}); files get a free -vN name")
    b.set_defaults(fn=cmd_boards)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
