"""Talk to the Claude Bridge script running in Overlunky.

  python dev/bridge.py lua "state.theme"          run Lua, print the result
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
    print(lua(arg) if cmd == "lua" else shot(arg) if cmd == "shot" else __doc__, flush=True)
