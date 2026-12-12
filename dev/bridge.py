"""Talk to the Claude Bridge script running in Overlunky.

  python dev/bridge.py lua "state.theme"          run Lua, print the result
  python dev/bridge.py file "state.screen"        run Lua via the sync probe's files (Playlunky, online)
  python dev/bridge.py shot out.png               screenshot the game window
"""
import ctypes
import ctypes.wintypes as wt
import random
import socket
import sys

HOST, PORT = "127.0.0.1", 39393


def lua(code: str, timeout: float = 3.0) -> str:
    msg_id = str(random.randint(1, 10**9))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(f"{msg_id}\n{code}".encode(), (HOST, PORT))
        while True:
            try:
                data, _ = s.recvfrom(65535)
            except (socket.timeout, ConnectionResetError):
                return "TIMEOUT (is the game running with Claude Bridge enabled and unsafe mode on?)"
            rid, _, body = data.decode(errors="replace").partition("\n")
            if rid == msg_id:
                return body


PROBE_DIR = r"C:\Repositories\Spelunky2Mods\dev\sync_probe"


def lua_file(code: str, timeout: float = 5.0) -> str:
    """Run Lua through the sync probe's cmd.lua / out.txt (works in Playlunky, also online)."""
    import os
    import time

    msg_id = str(random.randint(1, 10**9))
    cmd, out = os.path.join(PROBE_DIR, "cmd.lua"), os.path.join(PROBE_DIR, "out.txt")
    with open(cmd, "w", newline="\n") as f:
        f.write(f"{msg_id}\n{code}")
    end = time.time() + timeout
    while time.time() < end:
        try:
            with open(out) as f:
                rid, _, body = f.read().partition("\n")
            if rid == msg_id:
                return body
        except OSError:
            pass
        time.sleep(0.1)
    return "TIMEOUT (is the game running with ___sync_probe enabled in Playlunky?)"


def shot(path: str) -> str:
    from PIL import ImageGrab

    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    hwnd = user32.FindWindowW(None, "Spelunky 2")
    if not hwnd:
        return "Spelunky 2 window not found"
    rect = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    box = (pt.x, pt.y, pt.x + rect.right, pt.y + rect.bottom)
    img = ImageGrab.grab(bbox=box, all_screens=True)
    img.save(path)
    return f"saved {path} {img.size[0]}x{img.size[1]}"


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    cmd, arg = sys.argv[1], " ".join(sys.argv[2:])
    run = {"lua": lua, "file": lua_file, "shot": shot}.get(cmd)
    print(run(arg) if run else __doc__, flush=True)
