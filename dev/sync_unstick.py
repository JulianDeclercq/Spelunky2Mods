"""Auto-unstick for Spelunky 2 online sync freezes.

Watches the game through the ___sync_probe mod. When a level load freezes (frame counter not moving while
loading) for 2 s, it takes focus away from the game for 0.1 s, then gives 3 s for the level to start,
and blips again if it's still frozen.
"""
import ctypes, sys, time
sys.path.insert(0, "C:/Repositories/Spelunky2Mods/dev")
import bridge

u = ctypes.windll.user32
FREEZE_SECONDS, BLIP_SECONDS, GRACE_SECONDS, RUN_MINUTES = 1.0, 0.1, 2.0, 60
POLL = 0.25
t0 = time.time()


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')} +{time.time() - t0:6.1f}s] {msg}", flush=True)


def read():
    r = bridge.lua_file("return state.loading, get_frame()", timeout=2)
    if not r.startswith("OK "):
        return None
    return tuple(int(float(x)) for x in r[3:].split("\t"))


def blip():
    game, taskbar = u.FindWindowW(None, "Spelunky 2"), u.FindWindowW("Shell_TrayWnd", None)
    u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(taskbar)
    time.sleep(BLIP_SECONDS)
    u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(game)


log("auto-unstick running")
frozen_since, last_frame, next_blip, blips, freezes, polls = None, None, 0.0, 0, 0, 0
while time.time() - t0 < RUN_MINUTES * 60:
    s = read()
    polls += 1
    if polls % 120 == 0:
        log(f"alive, {freezes} freezes, {blips} blips, state={s}")
    if s is None:
        time.sleep(POLL); continue
    loading, frame = s
    frozen = loading != 0 and frame == last_frame
    last_frame = frame
    now = time.time()
    if not frozen:
        if frozen_since:
            log(f"level running again after {now - frozen_since + POLL:.1f}s frozen ({blips} blips so far)")
        frozen_since = None
    else:
        if frozen_since is None:
            frozen_since, next_blip = now, now + FREEZE_SECONDS
            freezes += 1
            log(f"freeze #{freezes} detected")
        if now >= next_blip:
            blips += 1
            log(f"frozen {now - frozen_since:.1f}s -> blip #{blips}")
            blip()
            next_blip = time.time() + GRACE_SECONDS
    time.sleep(POLL)
log("auto-unstick stopped")
