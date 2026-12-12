"""Heihachi - EWGF whip, concept round 3: drawn from the user's own frame captures.

Reference (looked at, never copied): the game-frame rows of
  Pictures/tekken-fashion-hub/heihachi-ewgf-game-vs-ours-side-2026-12-10.jpg
The board shows crops of those frames next to our cells for comparison; no
reference pixel goes into a whip cell. Every cell is drawn by this script.

What the move looks like there, and how it maps to the six whip cells
(row 12, cols 10-15):
  col 10  charge      - a sharp horizontal blue-white lens-flare streak at the fist   (game 025-027)
  col 11  start       - the flare lingers, a low blue swoosh starts, first orange crackle (029-030)
  col 12  sweep       - the blue arc sweeps forward and up, white rays at the fist     (031-033)
  col 13  full arc    - THICK deep royal-blue crescent, pink-white hot edge, wrapped in
                        orange-gold lightning, red embers at the top                   (034-037)
  col 14  thinning    - the upper arc thins, orange lightning remnants, red spark shower (039-041)
  col 15  fade        - a thin blue trail with a hot orange tip, drifting embers, small orange ring (042-045)

Palette: medians sampled from the reference frames per hue class (see PAL).

Concept tool only: boards and GIFs go to the Pictures folder under free -vN
names; the pack file is not touched.

Commands
  python heihachi_ewgf_concepts_r3.py board [--out-dir <folder>]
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
from heihachi_ewgf_concepts import BG, CELL, SAND, WHIP_COLS, WHIP_ROW, Layers, font, jag, next_free, on_bg, smooth, strip

OUT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/heihachi-ewgf-concepts-round3")
REF = Path(r"C:/Users/julian/Pictures/tekken-fashion-hub/heihachi-ewgf-game-vs-ours-side-2026-12-10.jpg")
REF_FRAMES = (27, 30, 32, 35, 39, 43)          # game frame shown next to each cell
LABELS3 = ("charge flare", "start", "sweep", "full arc", "thinning", "fade")
# Mock-up only: where the whip cell sits relative to the player's cell (px at 1x). Not measured in game.
MOCK_DX, MOCK_DY = 78, 20

# Sampled from the reference (median per hue class, dark / mid / bright), then named.
PAL = {
    "blue_d": (30, 26, 130), "blue_m": (50, 48, 196), "blue_b": (70, 80, 226), "blue_l": (124, 136, 255),
    "violet": (112, 62, 167), "violet_b": (165, 92, 225),
    "magenta": (233, 121, 184), "pink": (244, 170, 202), "hot": (255, 237, 232),
    "red_d": (116, 25, 28), "red": (227, 79, 59),
    "orange_d": (131, 63, 40), "orange": (235, 125, 76), "gold": (254, 198, 117), "spark": (255, 244, 214),
    "flare": (74, 116, 172), "flare_l": (174, 203, 232), "white": (255, 255, 255),
    "ink": (12, 9, 40),
}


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


def embers(L, rng, cx, cy, rx, ry, n, drift=0.0):
    """Red-orange ember flecks: little diamonds, a few with a hot centre."""
    for _ in range(n):
        x = cx + rng.uniform(-rx, rx)
        y = cy + rng.uniform(-ry, ry) - drift * rng.random()
        s = rng.uniform(0.9, 2.2)
        d = [(x, y - s), (x + s * 0.8, y), (x, y + s), (x - s * 0.8, y)]
        L.poly(0, circle(x, y, s * 2.0, 8), PAL["red"], a=90)
        L.poly(1, [(px + (px - x) * 0.45, py + (py - y) * 0.45) for px, py in d], PAL["red_d"])
        L.poly(2, d, PAL["red"])
        if s > 1.5:
            L.poly(3, [(x + (px - x) * 0.5, y + (py - y) * 0.5) for px, py in d], PAL["gold"] if rng.random() < 0.5 else PAL["orange"])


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


def arc(L, pts, wmax, a=255, hot=1.0, rim=True, streaks=True):
    """The uppercut trail: a thick royal-blue crescent with a magenta-to-white hot edge
    on its leading (outer) side and lighter motion streaks inside."""
    path = smooth(pts, 8)
    n = len(path)
    prof = []
    for i in range(n):
        t = i / (n - 1)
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


def ring(L, cx, cy, r):
    c = circle(cx, cy, r, 22)
    L.line(0, c + c[:1], PAL["red"], 2.6, a=110)
    L.line(1, c + c[:1], PAL["red_d"], 2.0)
    L.line(2, c + c[:1], PAL["orange"], 1.3)
    L.line(3, c[2:9], PAL["gold"], 0.7)


# The full crescent: starts low behind the fist, sweeps along the ground, then up to above head height.
FULL = [(8, 94), (32, 98), (60, 95), (84, 84), (98, 65), (100, 44), (93, 26), (80, 12)]


def draw_frame(i):
    rng = random.Random(f"r3-{i}")
    L = Layers()
    if i == 0:
        flare(L, 60, 64, 44)
        for x, y in ((30, 52), (88, 74), (76, 50)):
            L.poly(2, circle(x, y, 1.3, 8), PAL["flare_l"])
            L.poly(3, circle(x, y, 0.7, 8), PAL["white"])
    elif i == 1:
        arc(L, [(10, 92), (30, 97), (52, 96), (72, 90)], 4.5, hot=0.7)
        flare(L, 52, 64, 30, 0.8)
        lightning(L, [(40, 78), (52, 66), (66, 74), (78, 60)], rng, 1.4, 3.6, 2)
        lightning(L, [(58, 86), (70, 80), (84, 86)], rng, 1.2, 3.0, 1)
        for x, y in ((64, 58), (72, 68), (58, 72)):
            L.poly(2, circle(x, y, 1.5, 8), PAL["violet_b"])
            L.poly(3, circle(x, y, 0.8, 8), PAL["hot"])
    elif i == 2:
        p = arc(L, FULL[:5] + [(100, 52)], 11.0)
        flare(L, 48, 66, 20, 0.55)
        rays(L, 98, 46, 30, rng)
        lightning(L, [(22, 101), (48, 106), (74, 100), (97, 82), (109, 60)], rng, 1.9, 3.4, 3)
        lightning(L, [(50, 72), (66, 60), (80, 70), (90, 50)], rng, 1.5, 3.6, 2)
        embers(L, rng, 106, 30, 14, 12, 5)
    elif i == 3:
        arc(L, FULL, 14.5)
        lightning(L, [(14, 102), (40, 107), (68, 103), (93, 89), (108, 66), (110, 42), (102, 22), (86, 5)], rng, 2.1, 3.0, 4, depth=3)
        lightning(L, [(30, 86), (50, 80), (64, 66), (80, 72), (86, 52), (74, 38), (84, 24)], rng, 1.7, 3.8, 3)
        lightning(L, [(58, 60), (44, 52), (54, 40), (46, 30)], rng, 1.3, 3.0, 1)
        embers(L, rng, 104, 14, 20, 12, 14)
        embers(L, rng, 80, 4, 10, 4, 4)
    elif i == 4:
        arc(L, FULL[3:], 9.5, a=240)
        arc(L, FULL[:4], 3.0, a=120, hot=0.0, rim=False, streaks=False)
        lightning(L, [(46, 64), (64, 58), (56, 76), (74, 82)], rng, 1.4, 2.6, 1)
        lightning(L, [(94, 84), (108, 64), (108, 40), (100, 22)], rng, 1.7, 3.0, 2)
        embers(L, rng, 100, 16, 24, 16, 16, drift=6)
        embers(L, rng, 74, 20, 14, 10, 5)
    else:
        path = arc(L, FULL[4:], 5.0, a=180, hot=0.6, rim=False, streaks=False)
        tx, ty = FULL[-1]
        L.poly(0, circle(tx, ty, 6, 12), PAL["red"], a=140)                 # hot orange tip
        L.poly(1, circle(tx, ty, 3.4, 12), PAL["red_d"])
        L.poly(2, circle(tx, ty, 2.6, 12), PAL["orange"])
        L.poly(3, circle(tx - 0.4, ty - 0.4, 1.3, 10), PAL["gold"])
        ring(L, 42, 86, 6.5)
        embers(L, rng, 96, 22, 26, 20, 14, drift=10)
        embers(L, rng, 70, 40, 20, 16, 6, drift=6)
    return L.result()


# ----------------------------------------------------------------------------
# Board
# ----------------------------------------------------------------------------
def ref_frame(n):
    """One game frame from the user's capture sheet (for the side-by-side only)."""
    im = Image.open(REF)
    w = im.width / 11
    if n <= 34:
        i, y0, y1 = n - 24, 44, 380
    else:
        i, y0, y1 = n - 35, 812, 1150
    return im.crop((int(i * w), y0, int((i + 1) * w), y1)).convert("RGBA")


def mock(player, whip, scale, bg):
    base = Image.new("RGBA", (CELL + MOCK_DX + 12, CELL + 30), (0, 0, 0, 0))
    base.alpha_composite(Image.fromarray(player, "RGBA"), (0, 4))
    base.alpha_composite(Image.fromarray(whip, "RGBA"), (MOCK_DX, 4 + MOCK_DY))
    return on_bg(np.asarray(base), scale, bg)


def cmd_board(args):
    t0 = time.time()
    out_dir = Path(args.out_dir) if args.out_dir else OUT_DIR
    pack = np.array(Image.open(r1.PACK).convert("RGBA"))
    orig = np.array(Image.open(r1.ORIG).convert("RGBA"))
    cut = lambda a, r, c: a[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL]
    idle, attack = cut(pack, 0, 0), cut(pack, 4, 4)
    frames = [draw_frame(i) for i in range(6)]
    print(f"drew 6 cells  {time.time() - t0:.1f}s", flush=True)
    pad, cw = 24, 512
    refs = [ref_frame(n) for n in REF_FRAMES]
    rh = int(refs[0].height * cw / refs[0].width)
    ones = Image.new("RGBA", (6 * (CELL + MOCK_DX + 12), 2 * (CELL + 30)), (24, 24, 32, 255))
    for i, f in enumerate(frames):
        for j, bg in enumerate((BG, SAND)):
            ones.alpha_composite(mock(attack if i else idle, f, 1, bg), (i * (CELL + MOCK_DX + 12), j * (CELL + 30)))
    m3 = [mock(attack, frames[k], 3, BG) for k in (3, 5)]
    w = 6 * cw + pad * 2
    h = 96 + 40 + rh + 8 + cw + 60 + max(ones.height, m3[0].height) + 40 + pad
    img = Image.new("RGBA", (w, h), (24, 24, 32, 255))
    d = ImageDraw.Draw(img)
    d.text((pad, 10), "Heihachi EWGF whip, round 3: drawn from the frame captures", font=font(42), fill=(255, 255, 255))
    d.text((pad, 60), "Top: game frames from the user's capture (reference only). Below each: our whip cell at 4x. Every cell pixel is drawn by the script.",
           font=font(22), fill=(190, 195, 210))
    y = 96
    for i in range(6):
        x = pad + i * cw
        d.text((x + 6, y + 6), f"reference: game frame {REF_FRAMES[i]:03d}", font=font(20), fill=(255, 210, 90))
        img.alpha_composite(refs[i].resize((cw - 6, rh), Image.LANCZOS), (x, y + 36))
        img.alpha_composite(on_bg(frames[i], 4, BG).crop((0, 0, cw - 6, cw)), (x, y + 36 + rh + 8))
        d.text((x + 8, y + 36 + rh + 14), f"col {WHIP_COLS[i]}  {LABELS3[i]}", font=font(20), fill=(150, 155, 170))
    y += 36 + rh + 8 + cw + 16
    d.text((pad, y), "AT GAME SCALE (1x) next to Heihachi, dark and sand; right: 3x of the full arc and the fade (whip offset is a guess)",
           font=font(22), fill=(255, 210, 90))
    y += 36
    img.alpha_composite(ones, (pad, y))
    x = pad + ones.width + 24
    for m in m3:
        img.alpha_composite(m, (x, y))
        x += m.width + 12
    # palette chips
    px = x
    for k, (name, col) in enumerate(PAL.items()):
        cx_, cy_ = px + (k % 8) * 46, y + 30 + (k // 8) * 46
        d.rectangle([cx_, cy_, cx_ + 40, cy_ + 40], fill=col + (255,))
    d.text((px, y), "palette sampled from the reference", font=font(18), fill=(150, 155, 170))
    p = next_free(out_dir, "heihachi-ewgf-r3-reference-vs-cells-board")
    img.convert("RGB").save(p)
    print(f"wrote {p}", flush=True)
    blank = np.zeros_like(frames[0])
    for scale, tag in ((3, "3x"), (1, "1x")):
        seq = [mock(idle, blank, scale, BG)] * 3 + [mock(attack if i else idle, f, scale, BG) for i, f in enumerate(frames)] \
            + [mock(idle, blank, scale, BG)] * 3
        gif = [s.convert("P", palette=Image.ADAPTIVE, colors=255) for s in seq]
        pg = next_free(out_dir, f"heihachi-ewgf-r3-animated-mock-{tag}", ".gif")
        gif[0].save(pg, save_all=True, append_images=gif[1:], duration=75, loop=0)
        print(f"wrote {pg}", flush=True)
    p = next_free(out_dir, "heihachi-ewgf-r3-cells-strip-4x")
    strip(frames, 4).convert("RGB").save(p)
    print(f"wrote {p}", flush=True)
    print(f"total {time.time() - t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("board", help="write the round-3 board and animated mocks")
    b.add_argument("--out-dir", help=f"folder for the outputs (default {OUT_DIR}); files get a free -vN name")
    b.set_defaults(fn=cmd_board)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
