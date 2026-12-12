"""Cool Valerie - scriptable reskin of Spelunky 2's char_iris.png (Valerie Crump).

Art-only tool. It never touches the original sheet and never overwrites a file.

How it works
  1. Every opaque pixel is put in a colour class by HSV: hair (dark red),
     pink (glasses + shirt), purple (headphones + overalls + turkey/bag/balloon).
  2. Each class is gradient-mapped (dark / mid / light stops) per concept, so
     the original shading survives.
  3. Glasses are found per frame: a pink blob that encloses holes (the lenses).
     The concept then draws shades / a visor / tinted lenses on that spot.
     Back-facing frames have no pink ring, so nothing is drawn there.
  4. Edges are left to the source: the recolour is per pixel, so the original
     anti-aliasing (each material fading into the black line art) carries
     over unchanged. See EDGE_BLEND. Alpha is never changed.

Commands
  python cool_valerie.py concepts            before/after boards for every concept
  python cool_valerie.py apply <concept> --out <file.png>   full 2048x2048 sheet
  python cool_valerie.py debug               class + glasses detection maps
"""
from __future__ import annotations

import argparse
import colorsys
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SRC = Path(r"C:/Program Files (x86)/Steam/steamapps/common/Spelunky 2/Mods/Packs"
           r"/.db/Original/Data/Textures/char_iris.png")
CONCEPT_DIR = Path(r"C:/Users/julian/Pictures/Spelunky2Mods/cool-valerie-concepts-round1")
CELL = 128
GRID = 16
BG = (46, 46, 58, 255)
# The recolour is a pure per-pixel function of the source colour, because that
# is how the original art is built: every material fades into the black line
# art at constant hue and saturation (only brightness drops), so a pixel's own
# brightness already says how much of it is material and how much is outline.
# Mapping brightness through a ramp that runs to black keeps that edge exactly.
# On sprite frames, assign_strokes first decides which material each dark or
# saturated red stroke pixel belongs to, so a stroke is never split in two.
#
# EDGE_BLEND adds neighbourhood unmixing on top (see soft_recolour). 0 = off,
# which matches the original's crispness; above 0 looks smudgy in game.
# Override per run with --edge-blend.
EDGE_BLEND = 0.0
# Where pink meets skin directly, the art has ~1 px of in-between hue. A pink
# pixel is recoloured in full up to PURE_PINK_HUE degrees and not at all at
# SKIN_HUE, linearly in between, so those pixels stay in-between.
PURE_PINK_HUE = -3.0      # 357 degrees
SKIN_HUE = 23.0

# Portrait block (pixels): columns 12-15, rows 2-5. Treated as one big frame.
PORTRAIT = (12 * CELL, 2 * CELL, 16 * CELL, 6 * CELL)
# Cells that must stay exactly as they are (rope, whip, rope-top puff, chicks).
UNTOUCHED = {(9, c) for c in range(12, 16)} | {(r, c) for r in (12, 13) for c in range(16)}
# Turkey-form frames: the lenses show the purple face, not skin.
TURKEY = {(10, c) for c in range(16)} | {(11, 10)}
# Per-frame hand fixes, keyed by (row, col). "glasses_boxes" = boxes (x0, y0, x1, y1)
# in frame pixels, end-exclusive: every pink pixel inside is glasses, every pink
# pixel outside is shirt. Used where an arm crosses the face and the sleeve
# merges with the glasses, or where the glasses are seen from below.
OVERRIDES = {
    (3, 2): {"glasses_boxes": [(44, 46, 88, 70)]},                         # eye-wipe 1
    (3, 3): {"glasses_boxes": [(52, 48, 96, 70)]},                         # eye-wipe 2
    (1, 5): {"glasses_boxes": [(74, 86, 100, 108)]},                       # crouch, fist over face
    (1, 6): {"glasses_boxes": [(58, 86, 100, 99), (84, 99, 100, 108)]},    # crouch, fist over face
    (11, 6): {"glasses_boxes": [(46, 45, 90, 68)]},                        # arm across face
    (11, 7): {"glasses_boxes": [(50, 46, 92, 70)]},                        # arm across face
    (8, 3): {"glasses_boxes": [(30, 32, 88, 54)]},                         # looking up
    (8, 11): {"glasses_boxes": [(30, 32, 88, 54)]},                        # looking up
}
# Portrait hand fix, in portrait pixels (origin = PORTRAIT top-left): the tuft of
# hair that shows between the headband and the right ear cup.
PORTRAIT_HAIR_BOXES = [(383, 92, 408, 124)]
# Ghost icon (sepia) is never matched by the colour classes, listed for clarity.
UNTOUCHED |= {(11, 2)}


# ----------------------------------------------------------------------------
# Concepts
# ----------------------------------------------------------------------------
def rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# Ramp = (dark, mid, light). None = leave that class as it is.
CONCEPTS = {
    "a-midnight-rocker": {
        "title": "A - Midnight Rocker",
        "blurb": "red hair stays - black wayfarer shades, black leather jacket, steel-blue denim",
        "hair": None,
        "pink": ("#0b0b10", "#2a2b33", "#7d828f"),      # leather: charcoal, cold highlight
        "purple": ("#141c30", "#2f4a78", "#8fb4e0"),    # denim + headphones
        "glasses": {"style": "shades",
                    "frame": ("#050507", "#15161b", "#3c3f4a"),
                    "lens_top": "#07080c", "lens_bottom": "#23283a", "glint": "#dfe8ff"},
    },
    "b-neon-synthwave": {
        "title": "B - Neon Synthwave",
        "blurb": "electric-cyan hair, hot-magenta top, midnight-violet gear, glowing one-piece visor",
        "hair": ("#04283a", "#0aa6c9", "#8ff6ff"),
        "pink": ("#5a0550", "#ff2fb4", "#ffb6ec"),
        "purple": ("#07061a", "#1d1758", "#6f5af0"),
        "glasses": {"style": "visor",
                    "frame": ("#09061c", "#1a1240", "#4b3aa0"),
                    "visor_left": "#22f3ff", "visor_right": "#ff3fd0", "glint": "#ffffff"},
    },
    "c-bleach-and-gold": {
        "title": "C - Bleach & Gold",
        "blurb": "platinum-blonde hair, gold frames with amber tinted lenses, white tee, black gear",
        "hair": ("#7a6238", "#ead9a4", "#fffbe6"),
        "pink": ("#7f8792", "#e9edf2", "#ffffff"),
        "purple": ("#0c0c10", "#2b2c35", "#8a8d9c"),
        # Sprite frames only: (ramp, driver, lo, hi, toe).
        # Shirt: the art shades pink by saturation, not brightness (light
        # 240,110,130 against shadow 204,81,85), so the ramp follows luminance
        # and the fold shadows keep their depth on white.
        # Fold strokes inside a sleeve (luminance 0.25-0.35 against 0.60) stay a
        # little softer than proportional: on white they read harder than on pink.
        # toe > 1 keeps dark line-art pixels dark now that the fill is light.
        "sprite": {
            "hair": (("#7a6238", "#ead9a4", "#fffbe6"), "v", 0.22, 0.62, 2.2),
            "pink": (("#5f6676", "#b0b8c7", "#f8fafc"), "luma", 0.20, 0.59, 2.0),
        },
        "glasses": {"style": "tint",
                    # The pink frames are clearly darker than the skin; the gold
                    # must be too, or the glasses read as a blur at game size.
                    # frame_luma = source luminance mapped to (dark, light) stop.
                    "frame": ("#4d2a02", "#cc8e0a", "#ffe680"), "frame_luma": (0.18, 0.72),
                    "tint": "#ffb347", "tint_strength": 0.38, "glint": "#fffbe8"},
    },
}


# ----------------------------------------------------------------------------
# Colour classes
# ----------------------------------------------------------------------------
def to_hsv(a: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """RGB uint8 array (..., 3) -> h (degrees), s, v as float arrays."""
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


def classify(a: np.ndarray, portrait: bool = False) -> dict[str, np.ndarray]:
    """Boolean masks per colour class for an RGBA array."""
    h, s, v = to_hsv(a)
    op = a[..., 3] > 8
    lit = v > 0.13                       # below this it is outline; leave alone
    red = (h >= 338) | (h <= 9)
    purple = op & lit & (h >= 236) & (h <= 312) & (s > 0.10)
    if portrait:
        # Painted art: wider ranges. Hair is the dark, saturated red; the shirt's
        # shadows are less saturated. Opening drops the thin dark-red contour lines.
        hair = op & (v > 0.08) & ((h >= 345) | (h <= 12)) & (s >= 0.70) & (v < 0.46)
        hair = shift_or(erode(hair, 2), 2) & hair
        hair = fill_holes(hair) & op                      # highlights painted inside the hair
        reddish = op & ((h >= 335) | (h <= 14)) & (s > 0.5) & (v > 0.05) & (v < 0.5)
        hair |= shift_or(hair, 3) & reddish               # dark strokes on the hair's edge
        pink = op & lit & ((h >= 335) | (h <= 6)) & (s > 0.30) & (s < 0.72) & (v >= 0.20) & ~hair
        soft = op & lit & ((h >= 328) | (h <= 8)) & (s > 0.15) & (v > 0.2) & ~hair
        pink |= shift_or(pink, 2) & soft                  # anti-aliased sleeve edges
        purple = op & lit & (h >= 232) & (h <= 333) & (s > 0.12)   # incl. the purple rim light
        for x0, y0, x1, y1 in PORTRAIT_HAIR_BOXES:                 # hair the colour test misses
            box = np.zeros_like(op)
            box[y0:y1, x0:x1] = True
            hair |= box & op & ((h >= 335) | (h <= 30)) & (s > 0.3) & (v > 0.05)
            pink &= ~hair
    else:
        hair = op & lit & red & (s > 0.70) & (v < 0.72)
        pink = op & lit & ((h >= 318) | (h <= 4)) & (s > 0.20) & (s <= 0.70)
    purple &= ~hair & ~pink
    # Saturated red / pink that fits no class yet: dark anti-aliased edges and
    # shading strokes. restyle_region hands these to whichever class they touch.
    loose = op & (v > 0.06) & ((h >= 325) | (h <= 12)) & (s > 0.45) & ~hair & ~pink & ~purple
    return {"hair": hair, "pink": pink, "purple": purple, "loose": loose, "h": h, "s": s, "v": v}


def ramp_map(a: np.ndarray, mask: np.ndarray, v: np.ndarray, ramp, v_lo: float, v_hi: float) -> None:
    """Gradient-map the masked pixels by their brightness, in place."""
    if ramp is None or not mask.any():
        return
    stops = np.array([rgb(c) for c in ramp], dtype=np.float32)
    vv = v[mask]
    t = np.clip((vv - v_lo) / (v_hi - v_lo), 0, 1)[:, None]
    lo = stops[0] + (stops[1] - stops[0]) * np.clip(t * 2, 0, 1)
    col = lo + (stops[2] - stops[1]) * np.clip(t * 2 - 1, 0, 1)
    col *= np.clip(vv / v_lo, 0, 1)[:, None]          # keep the fade into the outline
    a[..., :3][mask] = np.clip(col, 0, 255).astype(np.uint8)


# Brightness range of each class in the source art: (darkest shade, highlight).
V_RANGE = {"hair": (0.22, 0.62), "pink": (0.45, 1.0), "purple": (0.25, 0.80)}
V_RANGE_PORTRAIT = {"hair": (0.12, 0.42), "pink": (0.22, 0.92), "purple": (0.18, 0.72)}


# ----------------------------------------------------------------------------
# Small binary-image helpers (no scipy needed)
# ----------------------------------------------------------------------------
def components(mask: np.ndarray) -> list[np.ndarray]:
    """8-connected components, as a list of (N, 2) arrays of (y, x)."""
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


def shift_or(mask: np.ndarray, r: int = 1) -> np.ndarray:
    """Dilate by a (2r+1) square."""
    p = np.pad(mask, r)
    out = np.zeros_like(mask)
    n = mask.shape
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out |= p[dy:dy + n[0], dx:dx + n[1]]
    return out


def erode(mask: np.ndarray, r: int = 1) -> np.ndarray:
    return ~shift_or(~mask, r)


def fill_holes(mask: np.ndarray) -> np.ndarray:
    """Mask plus everything it encloses (4-connected flood from the border)."""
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


def find_glasses(cls: dict, alpha: np.ndarray, portrait: bool = False, turkey: bool = False,
                 override: dict | None = None):
    """Return (frame_mask, lens_mask, body_pink_mask) for one frame.

    Glasses = a pink blob that encloses holes (the lenses). The shirt is pink
    too, but it is a solid blob. frame/lens are None when no glasses show.
    """
    pink = cls["pink"]
    if pink.sum() < 6:
        return None, None, pink
    if override and override.get("glasses_boxes"):
        zone = np.zeros_like(pink)
        for x0, y0, x1, y1 in override["glasses_boxes"]:
            zone[y0:y1, x0:x1] = True
        frame = pink & zone
        lens = (fill_holes(frame) | erode(fill_holes(shift_or(frame, 1)), 1)) & ~frame & zone & (alpha > 8)
        keep = np.zeros_like(pink)
        for hp in components(lens):
            if len(hp) >= 6:
                keep[hp[:, 0], hp[:, 1]] = True
        return frame, keep, pink & ~frame
    if turkey:
        # No shirt in turkey form: every pink pixel is the glasses. Taking them
        # all keeps the 16 frames consistent even where a ring is half hidden.
        lens = fill_holes(shift_or(pink, 1)) & ~shift_or(pink, 1)
        lens = (shift_or(lens, 1) | (fill_holes(pink) & ~pink)) & ~pink & (alpha > 8)
        return pink.copy(), lens, np.zeros_like(pink)
    close_r = 3 if portrait else 2
    min_hole = 150 if portrait else 4
    near = 16 if portrait else 8       # the ring is up to 5-6 px thick above the lens
    min_comp = 400 if portrait else 6
    op = alpha > 8
    found = []                                            # (comp, hole mask, hole size)
    body = np.zeros_like(pink)
    for pts in components(pink):
        comp = np.zeros_like(pink)
        comp[pts[:, 0], pts[:, 1]] = True
        if len(pts) < min_comp:
            if not portrait:
                body |= comp          # portrait: small pink bits are mouth / nose, leave them
            continue
        holes = fill_holes(comp) & ~comp
        barrier = shift_or(comp, close_r)                 # bridge small gaps in the ring
        if portrait:
            barrier |= cls["hair"]                        # a fringe hangs over one lens
        holes |= erode(fill_holes(barrier), close_r) & ~comp & ~cls["hair"]
        holes &= op
        for hp in components(holes):
            if len(hp) < min_hole:
                continue
            hy, hx = hp[:, 0], hp[:, 1]
            # A lens shows skin / eye: not purple, not hair, not solid outline.
            n_bad = cls["hair"][hy, hx].sum()
            if not turkey:                                # the turkey's lenses show its purple face
                n_bad += cls["purple"][hy, hx].sum()
            n_dark = (cls["v"][hy, hx] < 0.2).sum()
            if n_bad > 0.35 * len(hp) or n_dark > 0.6 * len(hp):
                continue
            # The hole's rim must be mostly this pink blob (not hair around a forehead).
            one = np.zeros_like(pink)
            one[hy, hx] = True
            rim = shift_or(one, 2) & ~one
            if (rim & comp).sum() < 0.55 * rim.sum():
                continue
            found.append((comp, one, len(hp)))
        body |= comp
    if not found:
        return None, None, body
    # Drop specks: a real lens is never much smaller than the biggest one.
    biggest = max(n for _, _, n in found)
    frame = np.zeros_like(pink)
    lens = np.zeros_like(pink)
    owner = np.zeros_like(pink)
    for comp, one, n in found:
        if n >= 0.3 * biggest:
            lens |= one
            owner |= comp
            frame |= comp & shift_or(one, near)           # only the ring, not a sleeve touching it
    if portrait:
        # Bridge and hinges: glasses-blob pink close to either lens's bounding box.
        for hp in components(lens):
            y0, y1, x0, x1 = hp[:, 0].min(), hp[:, 0].max(), hp[:, 1].min(), hp[:, 1].max()
            zone = np.zeros_like(pink)
            zone[max(0, y0 - 6):y1 + 7, max(0, x0 - 22):x1 + 23] = True
            frame |= owner & zone
    else:
        # Bridge and temple arms: pink at lens height, a little either side of
        # the lenses, that belongs to the glasses blob or is a small loose bit.
        ys, xs = np.nonzero(lens)
        zone = np.zeros_like(pink)
        zone[max(0, ys.min() - 7):ys.max() + 8, max(0, xs.min() - 11):xs.max() + 12] = True
        frame |= owner & zone
        for pts in components(pink & ~owner):
            if len(pts) < 60 and zone[pts[:, 0], pts[:, 1]].all():
                frame[pts[:, 0], pts[:, 1]] = True
    return frame, lens, body & ~frame


# ----------------------------------------------------------------------------
# Glasses styles
# ----------------------------------------------------------------------------
def lerp(c0, c1, t):
    return np.asarray(c0, np.float32) + (np.asarray(c1, np.float32) - np.asarray(c0, np.float32)) * t


def put(a: np.ndarray, mask: np.ndarray, col: np.ndarray, strength=1.0) -> None:
    cur = a[..., :3][mask].astype(np.float32)
    a[..., :3][mask] = np.clip(cur + (col - cur) * strength, 0, 255).astype(np.uint8)


def box_sum(arr: np.ndarray, r: int) -> np.ndarray:
    """Sum over a (2r+1) square window; works on HxW or HxWxC float arrays."""
    pad = [(r, r), (r, r)] + [(0, 0)] * (arr.ndim - 2)
    p = np.pad(arr, pad)
    hgt, wid = arr.shape[:2]
    out = np.zeros_like(arr, dtype=np.float32)
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            out += p[dy:dy + hgt, dx:dx + wid]
    return out


def ramp_colors(v: np.ndarray, ramp, v_lo: float, v_hi: float, toe: float = 1.0) -> np.ndarray:
    """Gradient-map every pixel by its brightness. Returns HxWx3 float.

    Below v_lo the colour fades to black. toe > 1 bends that fade so the dark
    line-art pixels stay dark when the material itself becomes light.
    """
    stops = np.array([rgb(c) for c in ramp], dtype=np.float32)
    t = np.clip((v - v_lo) / (v_hi - v_lo), 0, 1)[..., None]
    col = stops[0] + (stops[1] - stops[0]) * np.clip(t * 2, 0, 1)
    col = col + (stops[2] - stops[1]) * np.clip(t * 2 - 1, 0, 1)
    return col * (np.clip(v / v_lo, 0, 1) ** toe)[..., None]   # keep the fade into the outline


def soft_recolour(src: np.ndarray, layers, lens=None, lens_fn=None, bw: int = 1,
                  strength: float | None = None) -> np.ndarray:
    """Recolour with anti-aliased edges. Returns HxWx3 float.

    layers = [(mask, recoloured HxWx3 float), ...]. Inside a mask the pixel
    takes its recoloured value. In the 1-2 px band along a mask's edge the
    original art holds blends of two materials, so a hard mask gives jagged
    edges. There each pixel is unmixed against its surroundings: with C the
    local colour of the material and B the local colour next to it,
    coverage = how far the pixel sits from B towards C, and the pixel is moved
    by coverage x (how much C changed) + (1 - coverage) x (how much B changed).
    A pixel that was 40 % glasses and 60 % skin ends up 40 % gold and 60 % skin.
    """
    base = src[..., :3].astype(np.float32)
    op = src[..., 3] > 8
    hard = base.copy()
    owned = np.zeros(op.shape, bool)
    for mask, rec in layers:
        hard[mask] = rec[mask]
        owned |= mask
    if lens is not None and lens.any():
        hard[lens] = lens_fn(hard)[lens]                   # the lens tints what is behind it
    delta_all = hard - base
    out = hard.copy()
    strength = EDGE_BLEND if strength is None else strength
    if strength <= 0:
        return np.clip(out, 0, 255)
    lit = (base @ np.array([0.299, 0.587, 0.114], np.float32)) > 0.16 * 255   # never touch outline / line art
    win = bw + 2
    hgt, wid = op.shape
    pad_base = np.pad(base, ((win, win), (win, win), (0, 0)))
    pad_delta = np.pad(delta_all, ((win, win), (win, win), (0, 0)))
    for mask, rec in layers:
        if not mask.any():
            continue
        grown = shift_or(mask, bw)
        inner = mask & ~erode(mask, bw) & lit
        outer = grown & ~mask & op & ~owned & lit          # edge pixels no material owns
        band = inner | outer
        if not band.any():
            continue
        # C: the material's colour nearby, trusting pixels deep inside it most.
        wc = (mask * box_sum(mask.astype(np.float32), 1) ** 3).astype(np.float32)
        n_c = np.maximum(box_sum(wc, win), 1e-6)[..., None]
        c_col = box_sum(base * wc[..., None], win) / n_c
        d_c = box_sum((rec - base) * wc[..., None], win) / n_c
        # B: try every nearby pixel outside the material and keep the one that
        # explains this pixel best as a blend  pixel = cover*C + (1-cover)*B.
        pad_ok = np.pad(op & ~grown, win)
        best = np.full((hgt, wid), 1e9, np.float32)
        cover = np.where(mask, 1.0, 0.0).astype(np.float32)
        d_b = np.zeros_like(base)
        for dy in range(2 * win + 1):
            for dx in range(2 * win + 1):
                ok = pad_ok[dy:dy + hgt, dx:dx + wid] & band
                if not ok.any():
                    continue
                b_col = pad_base[dy:dy + hgt, dx:dx + wid]
                diff = c_col - b_col
                den = (diff * diff).sum(-1)
                cov = np.clip(((base - b_col) * diff).sum(-1) / np.maximum(den, 1e-6), 0, 1)
                res = np.sqrt(((base - b_col - cov[..., None] * diff) ** 2).sum(-1))
                res = np.where(ok & (den > 24.0 ** 2), res, 1e9)
                better = res < best
                best = np.where(better, res, best)
                cover = np.where(better, cov, cover)
                d_b = np.where(better[..., None], pad_delta[dy:dy + hgt, dx:dx + wid], d_b)
        # Only trust the blend where it really fits. Line art and highlights are
        # a third colour: they keep the plain treatment.
        conf = np.clip(1.0 - (best - 8.0) / 24.0, 0, 1)[..., None]
        cov3 = cover[..., None]
        moved = base + cov3 * d_c + (1 - cov3) * d_b
        blend = conf * moved + (1 - conf) * hard
        out[inner] = (hard + strength * (blend - hard))[inner]
        # Neighbours get half as much: colour spreading outwards is what reads as blur.
        out[outer] += (0.5 * strength * conf * np.minimum(cov3, 0.9) * d_c)[outer]
    return np.clip(out, 0, 255)


def glint(img: np.ndarray, lens: np.ndarray, colour, strength=0.85) -> None:
    """A short diagonal highlight in the upper-left of every lens, anti-aliased.

    img is HxWx3 float, changed in place.
    """
    col = np.asarray(rgb(colour), np.float32)
    inside = erode(lens, 1)
    for pts in components(lens):
        ys, xs = pts[:, 0], pts[:, 1]
        hgt, wid = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
        if hgt < 4 or wid < 4:
            continue
        fx, fy = (xs - xs.min() + 0.5) / wid, (ys - ys.min() + 0.5) / hgt
        u = fx + fy                                       # 0 top-left .. 2 bottom-right
        t = fx - fy                                       # position along the streak
        px = 1.0 / wid + 1.0 / hgt                        # one pixel, in u units
        half = max(0.045, 0.75 * px)                      # about 1.5 px wide on a sprite
        band = np.clip((half - np.abs(u - 0.62)) / px + 0.5, 0, 1)
        taper = np.clip((0.42 - np.abs(t)) / 0.18, 0, 1)  # fades out at both ends
        under = img[ys, xs] @ np.array([0.299, 0.587, 0.114], np.float32) / 255.0
        keep_lines = np.clip((under - 0.45) / 0.25, 0, 1)   # never wash out pupil / eyelid lines
        w = band * taper * np.where(inside[ys, xs], 1.0, 0.45) * strength * keep_lines
        img[ys, xs] += (col - img[ys, xs]) * w[:, None]


def draw_visor(a: np.ndarray, src: np.ndarray, frame, lens, g: dict, portrait: bool) -> None:
    """Concept B: one band, every row filled from its leftmost to rightmost glasses pixel."""
    ys, xs = np.nonzero(frame | lens)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    ty = np.clip((yy - y0) / max(1, y1 - y0), 0, 1)[..., None]
    tx = np.clip((xx - x0) / max(1, x1 - x0), 0, 1)[..., None]
    both = frame | lens
    visor = np.zeros_like(both)
    for y in range(y0, y1 + 1):
        row = np.nonzero(both[y])[0]
        if len(row):
            visor[y, row.min():row.max() + 1] = True
    visor &= src[..., 3] > 8
    rim = visor & ~erode(visor, 2 if portrait else 1)
    glass = visor & ~rim
    col = lerp(rgb(g["visor_left"]), rgb(g["visor_right"]), tx)
    col = col * (1.0 - 0.28 * ty) + 255 * 0.22 * (1 - ty) ** 3      # bright top edge
    put(a, glass, np.clip(col, 0, 255)[glass])
    put(a, rim, np.asarray(rgb(g["frame"][1]), np.float32))
    img = a[..., :3].astype(np.float32)
    glint(img, glass, g["glint"], 0.75)
    a[..., :3] = np.clip(img, 0, 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# Apply
# ----------------------------------------------------------------------------
def assign_strokes(cls: dict, op: np.ndarray, frame, lens, body_pink):
    """Give every red-family stroke pixel of a sprite frame to one material.

    The art shades pink with a warmer, more saturated red and draws its line
    art in dark red, so a per-pixel colour test splits one stroke between
    "hair", "shirt" and "nothing". Instead: start from the pixels that are
    certainly shirt or certainly hair and grow outwards over the ambiguous
    dark/saturated reds, so a whole stroke follows the material it belongs to.
    Returns (hair, body_pink, frame, grown) masks.
    """
    h, s, v = cls["h"], cls["s"], cls["v"]
    taken = np.zeros_like(op) if frame is None else (frame | lens)
    family = op & ((h >= 325) | (h <= 20)) & (s > 0.45) & (v > 0.04) & ~taken & ~cls["purple"]
    hair_seed = op & ((h >= 353) | (h <= 4)) & (s >= 0.76) & (s <= 0.92) & (v >= 0.24) & (v < 0.72) & ~taken
    keep = np.zeros_like(op)
    for comp in components(hair_seed):
        if len(comp) >= 10:
            keep[comp[:, 0], comp[:, 1]] = True
    hair_seed = keep
    doubt = family & ((s > 0.66) | (v <= 0.5)) & ~hair_seed
    doubt &= (v < 0.72) | cls["pink"] | cls["hair"]
    pink = body_pink & ~doubt
    hair = hair_seed.copy()
    fr = None if frame is None else frame.copy()
    left = doubt.copy()
    for i in range(6):
        if fr is not None and i < 2:
            add = left & shift_or(fr, 1) & (s > 0.6) & (v < 0.6)
            fr |= add
            left &= ~add
        add = left & shift_or(pink, 1)
        pink |= add
        left &= ~add
        add = left & shift_or(hair, 1)
        hair |= add
        left &= ~add
    pink |= left & body_pink                # out of reach of any seed: keep the colour test's answer
    hair |= left & cls["hair"] & ~pink
    for comp in components(pink):           # a lone pale pixel is a blend, not shirt
        if len(comp) <= 2 and (s[comp[:, 0], comp[:, 1]] < 0.45).all():
            pink[comp[:, 0], comp[:, 1]] = False
    return hair, pink, fr, doubt & ~left


HAIR_RGB = (98.0, 17.0, 17.0)       # the hair's main shade in the source art (v 0.38, s 0.83)
HAIR_S, SKIN_S, SKIN_V = 0.80, 0.40, 0.95


def hair_skin_blend(cls: dict, base, hair, rec, ramp, lo, hi, toe, op, other):
    """Where hair meets skin with no line between, the art has 1-2 px of mix.

    Those pixels are warmer and less saturated than hair. Their saturation
    says how much is skin; only the hair share of the pixel is recoloured, so
    the new hair fades into the skin the way the red hair did.
    Returns (hair mask incl. the blend pixels, recoloured layer).
    """
    h, s, v = cls["h"], cls["s"], cls["v"]
    hue = np.where(h > 180, h - 360, h)
    warm = (hue >= 3) & (hue <= 26)
    skin = np.where(warm, np.clip((HAIR_S - s) / (HAIR_S - SKIN_S), 0, 1), 0.0)
    near = shift_or(hair, 1) & op & ~hair & ~other & warm & (s > SKIN_S) & (v > 0.25) & (v < 0.9)
    mask = hair | near
    new = ramp_colors(np.full((1, 1), 0.38, np.float32), ramp, lo, hi, toe)[0, 0]
    expect = (1 - skin) * 0.38 + skin * SKIN_V
    k = ((1 - skin) * np.clip(v / expect, 0, 1))[..., None]
    mixed = base + k * (new - np.asarray(HAIR_RGB, np.float32))
    return mask, np.where((skin > 0)[..., None], mixed, rec)


def restyle_region(src: np.ndarray, concept: dict, portrait: bool = False, turkey: bool = False,
                   override: dict | None = None):
    """Return (restyled RGBA array, info dict) for one frame or the portrait."""
    cls = classify(src, portrait)
    frame, lens, body_pink = find_glasses(cls, src[..., 3], portrait, turkey, override)
    ranges = V_RANGE_PORTRAIT if portrait else V_RANGE
    v = cls["v"]
    purple = cls["purple"]
    if frame is not None and portrait:
        # Magenta reflections painted on the frames read as "purple": keep them frame.
        inside = fill_holes(frame | lens) & purple & shift_or(frame, 3)
        frame = frame | inside
        purple = purple & ~inside
    # Grow shirt and hair over the unclassified red edge pixels that touch them.
    # Never grow the glasses: the pink nose sits right against them.
    taken = np.zeros_like(body_pink) if frame is None else (frame | lens)
    loose = cls["loose"] & ~taken
    hair = cls["hair"].copy()
    for _ in range(4 if portrait else 2):
        add_h = loose & shift_or(hair, 1) & (v < 0.6)
        hair |= add_h
        loose &= ~add_h
        add_p = loose & shift_or(body_pink, 1)
        body_pink = body_pink | add_p
        loose &= ~add_p
    if not portrait:
        hair, body_pink, frame, strokes = assign_strokes(cls, src[..., 3] > 8, frame, lens, body_pink)
    else:
        strokes = np.zeros_like(hair)
    cls["hair"] = hair

    base = src[..., :3].astype(np.float32)
    if portrait:
        purity = 1.0                    # painted art: the shirt's own hue runs past 0 degrees
    else:
        hue = np.where(cls["h"] > 180, cls["h"] - 360, cls["h"])
        purity = np.clip((SKIN_HUE - hue) / (SKIN_HUE - PURE_PINK_HUE), 0, 1)
        # Dark saturated stroke pixels are shadow or line art, not a blend with skin.
        purity = np.where(strokes | (cls["s"] > 0.6), 1.0, purity)[..., None]

    def pink_part(rec):                 # in-between pink/skin pixels stay in-between
        return base + purity * (rec - base)

    if portrait:
        shirt_part = pink_part
    else:
        # A pale pixel with a pink hue is not shirt: it is skin mixing with the
        # overalls or the outline next to a hand. The shirt itself sits at s 0.5.
        share = purity * np.clip((cls["s"] - 0.27) / (0.42 - 0.27), 0, 1)[..., None]

        def shirt_part(rec):
            return base + share * (rec - base)

    layers = []
    luma = (base @ np.array([0.299, 0.587, 0.114], np.float32)) / 255.0
    sprite = {} if portrait else concept.get("sprite", {})
    for mask, key in ((hair, "hair"), (body_pink, "pink"), (purple, "purple")):
        if concept[key] is not None and mask.any():
            if key in sprite:           # (ramp, driver, lo, hi, toe) tuned for the small sprites
                ramp, driver, lo, hi, toe = sprite[key]
                rec = ramp_colors(luma if driver == "luma" else v, ramp, lo, hi, toe)
                if key == "hair":
                    mask, rec = hair_skin_blend(cls, base, mask, rec, ramp, lo, hi, toe,
                                                src[..., 3] > 8, body_pink | purple | taken)
            else:
                rec = ramp_colors(v, concept[key], *ranges[key])
            layers.append((mask, shirt_part(rec) if key == "pink" else rec))
    g = concept["glasses"]
    lens_fn = None
    soft_glasses = frame is not None and g["style"] in ("shades", "tint")
    if soft_glasses:
        if "frame_luma" in g:
            layers.append((frame, pink_part(ramp_colors(luma, g["frame"], *g["frame_luma"]))))
        else:
            layers.append((frame, pink_part(ramp_colors(v, g["frame"], *ranges["pink"]))))
        ys = np.nonzero(frame | lens)[0]
        yy = np.mgrid[0:src.shape[0], 0:src.shape[1]][0]
        ty = np.clip((yy - ys.min()) / max(1, ys.max() - ys.min()), 0, 1)[..., None]
        if g["style"] == "shades":
            def lens_fn(img):
                return lerp(rgb(g["lens_top"]), rgb(g["lens_bottom"]), ty) + img * 0
        else:
            def lens_fn(img):
                k = g["tint_strength"]
                col = img * (1 - k) + img * np.asarray(rgb(g["tint"]), np.float32) / 255.0 * k
                return col * (0.92 + 0.08 * ty)                         # a touch darker at the top
    out = soft_recolour(src, layers, lens if soft_glasses else None, lens_fn, bw=1)
    if soft_glasses:
        glint(out, lens, g["glint"], 0.8 if g["style"] == "shades" else 0.7)
    a = src.copy()
    a[..., :3] = np.rint(out).astype(np.uint8)
    a[..., :3][src[..., 3] == 0] = src[..., :3][src[..., 3] == 0]       # leave empty pixels as they were
    if frame is not None and g["style"] == "visor":
        draw_visor(a, src, frame, lens, g, portrait)
    info = {"glasses": frame is not None, "pink": int(cls["pink"].sum()),
            "hair": int(cls["hair"].sum()), "cls": cls, "frame": frame, "lens": lens}
    return a, info


def in_portrait(r: int, c: int) -> bool:
    return PORTRAIT[0] <= c * CELL < PORTRAIT[2] and PORTRAIT[1] <= r * CELL < PORTRAIT[3]


def apply_sheet(sheet: np.ndarray, concept: dict, progress: bool = True):
    """Restyle the whole 2048x2048 sheet. Returns (array, report)."""
    out = sheet.copy()
    report = {"no_glasses": [], "glasses": 0, "frames": 0}
    t0 = time.time()
    cells = [(r, c) for r in range(GRID) for c in range(GRID)
             if (r, c) not in UNTOUCHED and not in_portrait(r, c)]
    for i, (r, c) in enumerate(cells, 1):
        y, x = r * CELL, c * CELL
        cell = sheet[y:y + CELL, x:x + CELL]
        if cell[..., 3].max() > 8:
            res, info = restyle_region(cell, concept, turkey=(r, c) in TURKEY,
                                       override=OVERRIDES.get((r, c)))
            out[y:y + CELL, x:x + CELL] = res
            report["frames"] += 1
            if info["glasses"]:
                report["glasses"] += 1
            elif info["pink"] > 6:
                report["no_glasses"].append((r, c))
        if progress and (i % 40 == 0 or i == len(cells)):
            print(f"  frames {i}/{len(cells)}  with glasses {report['glasses']}  "
                  f"no glasses {len(report['no_glasses'])}  {time.time() - t0:.1f}s", flush=True)
    t1 = time.time()
    x0, y0, x1, y1 = PORTRAIT
    res, info = restyle_region(sheet[y0:y1, x0:x1], concept, portrait=True)
    out[y0:y1, x0:x1] = res
    report["portrait_glasses"] = info["glasses"]
    if progress:
        print(f"  portrait done (glasses found: {info['glasses']})  {time.time() - t1:.1f}s", flush=True)
    return out, report


# ----------------------------------------------------------------------------
# Output helpers
# ----------------------------------------------------------------------------
def free_path(p: Path) -> Path:
    """Never overwrite: fail loudly if the name is taken."""
    if p.exists():
        raise SystemExit(f"refusing to overwrite existing file: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def next_free(folder: Path, stem: str, ext: str = ".png") -> Path:
    n = 1
    while (folder / f"{stem}-v{n}{ext}").exists():
        n += 1
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{stem}-v{n}{ext}"


def font(size: int):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default()


def on_bg(arr: np.ndarray, scale: int = 1) -> Image.Image:
    im = Image.fromarray(arr, "RGBA")
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.NEAREST)
    bg = Image.new("RGBA", im.size, BG)
    bg.alpha_composite(im)
    return bg


# Representative frames: (row, col, label)
SAMPLES = [(0, 0, "idle"), (0, 2, "run"), (5, 1, "back / climb"), (1, 1, "crouch"),
           (2, 1, "jump"), (3, 6, "stunned"), (10, 0, "turkey"), (11, 0, "icon")]


def board(sheet: np.ndarray, styled: np.ndarray) -> tuple[Image.Image, Image.Image]:
    """Before and after panels: 4x2 sprites at 4x + the portrait at 2x."""
    panels = []
    for arr in (sheet, styled):
        s = 4
        pan = Image.new("RGBA", (4 * CELL * s + 1024, 2 * CELL * s), BG)
        for i, (r, c, _) in enumerate(SAMPLES):
            cell = arr[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL]
            pan.alpha_composite(on_bg(cell, s), ((i % 4) * CELL * s, (i // 4) * CELL * s))
        x0, y0, x1, y1 = PORTRAIT
        pan.alpha_composite(on_bg(arr[y0:y1, x0:x1], 2), (4 * CELL * s, 0))
        panels.append(pan)
    return panels[0], panels[1]


def cmd_concepts(args) -> None:
    global CONCEPT_DIR
    if args.out_dir:
        CONCEPT_DIR = Path(args.out_dir)
    t_start = time.time()
    sheet = np.array(Image.open(SRC).convert("RGBA"))
    afters = []
    for key, concept in CONCEPTS.items():
        print(f"[{key}] applying to whole sheet", flush=True)
        t0 = time.time()
        styled, report = apply_sheet(sheet, concept)
        print(f"[{key}] apply {time.time() - t0:.1f}s", flush=True)
        before, after = board(sheet, styled)
        afters.append((concept, after))
        pad, head = 24, 96
        w = before.width + pad * 2
        img = Image.new("RGBA", (w, head + (before.height + 56) * 2 + pad), (24, 24, 32, 255))
        d = ImageDraw.Draw(img)
        d.text((pad, 14), concept["title"], font=font(44), fill=(255, 255, 255))
        d.text((pad + 620, 30), concept["blurb"], font=font(26), fill=(190, 195, 210))
        y = head
        for label, pan in (("BEFORE", before), ("AFTER", after)):
            d.text((pad, y + 6), label, font=font(30), fill=(255, 210, 90))
            img.alpha_composite(pan, (pad, y + 52))
            for i, (_, _, name) in enumerate(SAMPLES):
                d.text((pad + (i % 4) * 512 + 10, y + 60 + (i // 4) * 512), name,
                       font=font(20), fill=(150, 155, 170))
            y += pan.height + 56
        p = next_free(CONCEPT_DIR, f"cool-valerie-concept-{key}-before-after")
        img.convert("RGB").save(p)
        print(f"[{key}] wrote {p}", flush=True)
        p2 = next_free(CONCEPT_DIR, f"cool-valerie-concept-{key}-full-sheet-preview")
        on_bg(styled).convert("RGB").save(p2)
        print(f"[{key}] wrote {p2}", flush=True)
        print(f"[{key}] frames {report['frames']}, glasses drawn on {report['glasses']}, "
              f"no glasses drawn (expect only back-facing frames, rows 5-7): {report['no_glasses']}", flush=True)
    # One overview with all three "after" panels stacked.
    pad = 24
    h = sum(a.height + 70 for _, a in afters) + pad
    over = Image.new("RGBA", (afters[0][1].width + pad * 2, h), (24, 24, 32, 255))
    d = ImageDraw.Draw(over)
    y = 10
    for concept, after in afters:
        d.text((pad, y + 6), concept["title"], font=font(36), fill=(255, 255, 255))
        d.text((pad + 520, y + 16), concept["blurb"], font=font(24), fill=(190, 195, 210))
        over.alpha_composite(after, (pad, y + 60))
        y += after.height + 70
    p = next_free(CONCEPT_DIR, "cool-valerie-concepts-overview-all-three")
    over.convert("RGB").save(p)
    print(f"wrote {p}", flush=True)
    print(f"total {time.time() - t_start:.1f}s", flush=True)


def cmd_apply(args) -> None:
    if args.concept not in CONCEPTS:
        raise SystemExit(f"unknown concept {args.concept!r}; pick one of {', '.join(CONCEPTS)}")
    global EDGE_BLEND
    if args.edge_blend is not None:
        EDGE_BLEND = min(1.0, max(0.0, args.edge_blend))
    out = Path(args.out)
    if args.replace:
        if out.resolve() == SRC.resolve():
            raise SystemExit("refusing to write over the original sheet")
        out.parent.mkdir(parents=True, exist_ok=True)
    else:
        out = free_path(out)
    t0 = time.time()
    sheet = np.array(Image.open(SRC).convert("RGBA"))
    print(f"applying {args.concept} to {SRC.name}", flush=True)
    styled, report = apply_sheet(sheet, CONCEPTS[args.concept])
    Image.fromarray(styled, "RGBA").save(out)
    print(f"wrote {out}  ({time.time() - t0:.1f}s)", flush=True)
    print(f"frames {report['frames']}, glasses drawn on {report['glasses']}", flush=True)
    print(f"no glasses drawn (row, col; expect only the back-facing frames in rows 5-7): {report['no_glasses']}", flush=True)


def cmd_debug(args) -> None:
    """Class map (hair red, pink green, purple blue) and glasses map (frame yellow, lens cyan)."""
    t0 = time.time()
    sheet = np.array(Image.open(SRC).convert("RGBA"))
    dbg = np.zeros_like(sheet)
    dbg[..., 3] = 255
    dbg[..., :3] = (sheet[..., :3] * 0.25).astype(np.uint8) * (sheet[..., 3:4] > 8)
    regions = [(r * CELL, c * CELL, CELL, CELL, False, (r, c) in TURKEY) for r in range(GRID) for c in range(GRID)
               if (r, c) not in UNTOUCHED and not in_portrait(r, c)]
    regions.append((PORTRAIT[1], PORTRAIT[0], PORTRAIT[3] - PORTRAIT[1], PORTRAIT[2] - PORTRAIT[0], True, False))
    for i, (y, x, hh, ww, port, turk) in enumerate(regions, 1):
        cell = sheet[y:y + hh, x:x + ww]
        if cell[..., 3].max() <= 8:
            continue
        cls = classify(cell, port)
        frame, lens, body = find_glasses(cls, cell[..., 3], port, turk, OVERRIDES.get((y // CELL, x // CELL)) if not port else None)
        view = dbg[y:y + hh, x:x + ww]
        view[cls["hair"]] = (200, 40, 40, 255)
        view[cls["pink"]] = (120, 120, 120, 255)      # pink that is left alone
        view[body] = (40, 190, 60, 255)
        view[cls["purple"]] = (50, 80, 220, 255)
        if frame is not None:
            view[frame] = (255, 230, 0, 255)
            view[lens] = (0, 255, 255, 255)
        if i % 60 == 0:
            print(f"  debug {i}/{len(regions)}  {time.time() - t0:.1f}s", flush=True)
    out = free_path(Path(args.out))
    Image.fromarray(dbg, "RGBA").convert("RGB").save(out)
    print(f"wrote {out}  ({time.time() - t0:.1f}s)", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("concepts", help="write before/after boards for all concepts")
    c.add_argument("--out-dir", help=f"folder for the boards (default {CONCEPT_DIR}); files get a free -vN name")
    c.set_defaults(fn=cmd_concepts)
    a = sub.add_parser("apply", help="write one restyled full sheet")
    a.add_argument("concept")
    a.add_argument("--out", required=True, help="output PNG; must not exist yet")
    a.add_argument("--edge-blend", type=float, default=None,
                   help=f"edge softness, 0 = hard .. 1 = fully smooth (default {EDGE_BLEND})")
    a.add_argument("--replace", action="store_true",
                   help="allow writing over --out (only for a sheet this tool made; back it up first)")
    a.set_defaults(fn=cmd_apply)
    g = sub.add_parser("debug", help="write the detection map")
    g.add_argument("--out", required=True)
    g.set_defaults(fn=cmd_debug)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
