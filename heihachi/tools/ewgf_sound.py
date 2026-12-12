"""Synthesize the original EWGF whip sound for the Heihachi pack (no game audio used).

  python heihachi/tools/ewgf_sound.py          writes heihachi/sounds/ewgf_a.wav, ewgf_b.wav, ewgf_c.wav

Each sound: an electric crackle charge (~0.15 s) into a thunder-crack impact with a low thump and a
crackling tail. Mono, 44.1 kHz, 16-bit. Refuses to overwrite existing files.
"""
import os
import sys
import time
import wave

import numpy as np

SR = 44100
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sounds")


def onepole_lp(x, fc):
    a = np.exp(-2 * np.pi * fc / SR)
    y = np.empty_like(x)
    s = 0.0
    for i, v in enumerate(x):
        s = (1 - a) * v + a * s
        y[i] = s
    return y


def hp(x, fc):
    return x - onepole_lp(x, fc)


def bandpass(x, lo, hi):
    return onepole_lp(onepole_lp(hp(hp(x, lo), lo), hi), hi)


def crackle(rng, n, density, decay_ms=1.5):
    """Sparse random clicks; density(t in 0..1) = clicks per second."""
    t = np.arange(n) / n
    p = density(t) / SR
    hits = rng.random(n) < p
    imp = np.zeros(n)
    imp[hits] = rng.uniform(0.4, 1.0, hits.sum()) * rng.choice([-1, 1], hits.sum())
    # each click rings briefly
    k = np.exp(-np.arange(int(SR * decay_ms / 1000 * 6)) / (SR * decay_ms / 1000))
    return np.convolve(imp, k)[:n]


def make(seed, charge_s, total_s, crack_ms, thump_hz, thump_gain, tail_density, brightness):
    rng = np.random.default_rng(seed)
    n = int(SR * total_s)
    t = np.arange(n) / SR
    c0 = int(SR * charge_s)
    out = np.zeros(n)

    # 1. charge: crackle getting denser + a rising, noisy electric buzz
    cn = c0
    tc = np.arange(cn) / SR
    ramp = (tc / charge_s) ** 1.5
    cr = crackle(rng, cn, lambda u: 300 + 2500 * u ** 2)
    cr = bandpass(cr, 1500, 9000 * brightness)
    f = 90 + 330 * (tc / charge_s) ** 2
    phase = 2 * np.pi * np.cumsum(f) / SR
    buzz = (np.mod(phase / (2 * np.pi), 1.0) * 2 - 1) * (0.6 + 0.4 * rng.standard_normal(cn).clip(-1, 1))
    buzz = bandpass(buzz, 200, 4000)
    out[:cn] += ramp * (0.55 * cr / (np.abs(cr).max() + 1e-9) + 0.25 * buzz / (np.abs(buzz).max() + 1e-9))

    # 2. impact at c0: thunder crack (noise burst) + low thump (falling sine) + a click
    m = n - c0
    ti = np.arange(m) / SR
    noise = rng.standard_normal(m)
    crack = hp(noise, 400) * np.exp(-ti / (crack_ms / 1000))
    crack += 0.5 * bandpass(noise, 2000, 12000 * brightness) * np.exp(-ti / (crack_ms / 2500))
    fth = thump_hz * 2.6 * np.exp(-ti / 0.04) + thump_hz
    thump = np.sin(2 * np.pi * np.cumsum(fth) / SR) * np.exp(-ti / 0.12) * (1 - np.exp(-ti / 0.002))
    click = np.zeros(m)
    click[:60] = np.hanning(120)[60:]

    # 3. tail: crackle thinning out + a low rumble
    tail = crackle(rng, m, lambda u: tail_density * np.exp(-u * 4.5), decay_ms=1.0)
    tail = bandpass(tail, 1200, 10000 * brightness) * np.exp(-ti / 0.18)
    rumble = onepole_lp(onepole_lp(rng.standard_normal(m), 180), 180)
    rumble = rumble / (np.abs(rumble).max() + 1e-9) * np.exp(-ti / 0.15) * (1 - np.exp(-ti / 0.01))

    imp = (0.9 * crack / (np.abs(crack).max() + 1e-9) + thump_gain * thump + 0.5 * click
           + 0.45 * tail / (np.abs(tail).max() + 1e-9) + 0.35 * rumble)
    out[c0:] += imp

    # finish: soft clip, fades, normalize to -1 dBFS
    out = np.tanh(1.6 * out)
    fade = int(SR * 0.06)
    out[-fade:] *= np.linspace(1, 0, fade) ** 2
    out[:64] *= np.linspace(0, 1, 64)
    out *= 10 ** (-1 / 20) / np.abs(out).max()
    return out


VARIANTS = {
    # name: (seed, charge_s, total_s, crack_ms, thump_hz, thump_gain, tail_density, brightness)
    "ewgf_a.wav": (11, 0.15, 0.62, 45, 52, 0.9, 900, 1.0),   # balanced
    "ewgf_b.wav": (23, 0.13, 0.55, 30, 60, 0.7, 1300, 1.2),  # sharper, brighter, busier crackle
    "ewgf_c.wav": (37, 0.16, 0.68, 60, 44, 1.1, 700, 0.85),  # heavier thump, darker
}


def write(path, x):
    data = (x * 32767).astype("<i2").tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    start = time.time()
    for i, (name, args) in enumerate(VARIANTS.items(), 1):
        path = os.path.join(OUT, name)
        if os.path.exists(path):
            print(f"[{i}/{len(VARIANTS)}] skip {name}: exists (not overwriting)", flush=True)
            continue
        t0 = time.time()
        x = make(*args)
        write(path, x)
        print(f"[{i}/{len(VARIANTS)}] {name} {len(x) / SR:.2f}s in {time.time() - t0:.1f}s", flush=True)
    print(f"done in {time.time() - start:.1f}s", flush=True)
    sys.exit(0)
