"""Auto-unstick for Spelunky 2 online sync freezes.

Watches the game through the ___sync_probe mod. When a level load freezes (frame counter not moving while
loading) for 2 s, it takes focus away from the game for 0.1 s, then gives 3 s for the level to start,
and blips again if it's still frozen.
"""
import ctypes, sys, time
sys.path.insert(0, "C:/Repositories/Spelunky2Mods/dev")
import bridge

u = ctypes.windll.user32
FREEZE_SECONDS, BLIP_SECONDS, GRACE_SECONDS, RUN_MINUTES = 3.0, 0.1, 2.0, 60
POLL = 0.25
t0 = time.time()


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')} +{time.time() - t0:6.1f}s] {msg}", flush=True)


def read():
    r = bridge.lua_file("return state.loading, get_frame()", timeout=2)
    if not r.startswith("OK "):
        return None
    return tuple(int(float(x)) for x in r[3:].split("\t"))


USE_FAKE = False  # writing game_has_focus did NOT unfreeze it (3/3 tests, 2026-12-12)
FAKE_FRAMES, FAKE_FALLBACK = 30, 2.0  # rendered frames of fake "no focus", then real blip if still frozen
INSTALL_FAKE = """if fake_cb then clear_callback(fake_cb) end
fake_left, fake_restore = 0, true
fake_cb = set_callback(function()
  if fake_left > 0 then
    fake_left = fake_left - 1
    game_manager.game_props.game_has_focus = fake_left == 0 and fake_restore or false
  end
end, ON.GUIFRAME)
function fake_blip(n) fake_restore = game_manager.game_props.game_has_focus; fake_left = n; game_manager.game_props.game_has_focus = false; return 'fake blip', n, fake_restore end
return 'fake blip installed'"""


def fake_blip():
    """Tell the game it lost focus for a few frames, from inside (no window switch)."""
    return bridge.lua_file(f"return fake_blip({FAKE_FRAMES})", timeout=2)


def blip():
    game, taskbar = u.FindWindowW(None, "Spelunky 2"), u.FindWindowW("Shell_TrayWnd", None)
    u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(taskbar)
    time.sleep(BLIP_SECONDS)
    u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0)
    u.SetForegroundWindow(game)


log("auto-unstick running; installing fake blip: " + bridge.lua_file(INSTALL_FAKE, timeout=3))
frozen_since, last_frame, next_blip, blips, freezes, polls, blips_this_freeze = None, None, 0.0, 0, 0, 0, 0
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
            how = "no action" if blips_this_freeze == 0 else f"{blips_this_freeze} attempt(s)"
            log(f"level running again after {now - frozen_since + POLL:.1f}s frozen, fixed by: {how}")
        frozen_since = None
    else:
        if frozen_since is None:
            frozen_since, next_blip, blips_this_freeze = now, now + FREEZE_SECONDS, 0
            freezes += 1
            log(f"freeze #{freezes} detected")
        if now >= next_blip:
            blips += 1
            if USE_FAKE and blips_this_freeze == 0:
                log(f"frozen {now - frozen_since:.1f}s -> FAKE focus loss (in-game): {fake_blip()}")
                next_blip = time.time() + FAKE_FALLBACK
            else:
                log(f"frozen {now - frozen_since:.1f}s -> real window blip #{blips_this_freeze}")
                blip()
                next_blip = time.time() + GRACE_SECONDS
            blips_this_freeze += 1
    time.sleep(POLL)
log("auto-unstick stopped")
