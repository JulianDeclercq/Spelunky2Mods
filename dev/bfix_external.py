"""External test of the kind B fix (same logic as the Playlunky online_level_start_freeze watchdog).

Reads the update clock and the online queues every 5 ms. When the level-start barrier is active
(accum - now > 0.5 s) and every counted slot has the ready token among its last 4 entries, it writes
accum = now - 1/60 (the only write). Logs every barrier and what happened.
Usage: python dev/bfix_external.py [minutes]
"""
import ctypes, ctypes.wintypes as wt, struct, sys, time

MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 60
RVA_ACCUM, RVA_QPC_BASE, RVA_QPC_DIV = 0x22E1E730, 0x22DEECB8, 0x22DEECC0
RVA_ONLINE_BYTE, RVA_ONLINE = 0x22E0CD85, 0x22E0CD98
SLOTS = [0x568, 0x580, 0x598, 0x5B0]
FT = 1 / 60

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class PE(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("u", wt.DWORD), ("pid", wt.DWORD), ("h", ctypes.c_void_p), ("m", wt.DWORD),
                ("t", wt.DWORD), ("pp", wt.DWORD), ("pc", ctypes.c_long), ("f", wt.DWORD), ("exe", ctypes.c_wchar * 260)]


class ME(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("a", wt.DWORD), ("pid", wt.DWORD), ("b", wt.DWORD), ("c", wt.DWORD),
                ("base", ctypes.c_void_p), ("size", wt.DWORD), ("h", wt.HMODULE), ("name", ctypes.c_wchar * 256),
                ("path", ctypes.c_wchar * 260)]


def find(snapflags, pid, cls, first, nxt, test):
    s = k32.CreateToolhelp32Snapshot(snapflags, pid); e = cls(); e.dwSize = ctypes.sizeof(e)
    ok = first(s, ctypes.byref(e))
    while ok:
        if test(e): k32.CloseHandle(s); return e
        ok = nxt(s, ctypes.byref(e))
    k32.CloseHandle(s)


p = find(0x2, 0, PE, k32.Process32FirstW, k32.Process32NextW, lambda e: e.exe.lower() == "spel2.exe")
if not p: sys.exit("Spel2.exe not running")
m = find(0x18, p.pid, ME, k32.Module32FirstW, k32.Module32NextW, lambda e: e.name.lower() == "spel2.exe")
base = m.base
k32.OpenProcess.restype = wt.HANDLE
h = k32.OpenProcess(0x0010 | 0x0020 | 0x0008 | 0x0400, False, p.pid)  # VM_READ | VM_WRITE | VM_OPERATION | QUERY
buf = ctypes.create_string_buffer(64); got = ctypes.c_size_t(); qpc = ctypes.c_int64()


def rd(a, n): return buf.raw[:n] if k32.ReadProcessMemory(h, ctypes.c_void_p(a), buf, n, ctypes.byref(got)) else None
def u64(a): b = rd(a, 8); return struct.unpack("<Q", b)[0] if b else 0
def i64(a): b = rd(a, 8); return struct.unpack("<q", b)[0] if b else 0
def f64(a): b = rd(a, 8); return struct.unpack("<d", b)[0] if b else 0.0


div_i = i64(base + RVA_QPC_DIV)
DIV = float(div_i) if 0 < div_i < 10**9 else f64(base + RVA_QPC_DIV)


def now_s():
    k32.QueryPerformanceCounter(ctypes.byref(qpc)); return (qpc.value - i64(base + RVA_QPC_BASE)) / DIV / 1e6


def log(msg): print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


log(f"bfix running, pid={p.pid} base={hex(base)} div={DIV}")
t0, barrier, released, waited, last_alive = time.time(), None, 0, 0, time.time()
while time.time() - t0 < MINUTES * 60:
    time.sleep(0.005)
    if not (rd(base + RVA_ONLINE_BYTE, 1) or b"\0")[0]: continue
    online = u64(base + RVA_ONLINE)
    if not online: continue
    accum, now = f64(base + RVA_ACCUM), now_s()
    ahead = accum - now
    if ahead <= 0.5:
        if barrier and not barrier.get("done"):
            waited += 1; log(f"barrier ended by the game after {time.time() - barrier['t']:.2f}s (last seen: {barrier['why']})")
        barrier = None
        if time.time() - last_alive > 60: last_alive = time.time(); log(f"alive: {released} released, {waited} ended by game")
        continue
    if barrier is None: barrier = {"t": time.time(), "why": "?"}; log(f"barrier start, ahead={ahead:.2f}s")
    if barrier.get("done"): continue
    ctr = struct.unpack("<I", rd(online + 0x5C8, 4))[0]
    tokens = {(ctr & 0x1F) + 0x10, ((ctr - 1) & 0x1F) + 0x11}
    flags = (rd(online + 0x538, 1) or b"\0")[0]
    counted = [i for i in range(4) if flags >> i & 1] or [0]
    ok, why = True, []
    for i in counted:
        b, e = u64(online + SLOTS[i]), u64(online + SLOTS[i] + 8)
        n = min(8, e - b) if b and e > b else 0
        tail = rd(e - n, n) if n else b""
        pairs = [tail[j:j + 2] for j in range(len(tail) - 2, -1, -2)]
        hit = any(q[0] == 0 and q[1] in tokens for q in pairs)
        why.append(f"slot{i}={tail.hex() or '-'}{'+' if hit else ''}")
        ok &= hit
    barrier["why"] = f"ctr={ctr} tokens={[hex(t) for t in tokens]} " + " ".join(why)
    if ok and time.time() - barrier["t"] > 0.05:
        if pairs and pairs[0][0] == 0 and pairs[0][1] == (ctr & 0x1F) + 0x10:
            continue  # the game's own check matches: it releases this one itself, leave it alone
        now = now_s()
        k32.WriteProcessMemory(h, ctypes.c_void_p(base + RVA_ACCUM), struct.pack("<d", now - FT), 8, ctypes.byref(got))
        released += 1; barrier["done"] = True
        log(f"RELEASED kind B {ahead:.2f}s early ({barrier['why']})")
log(f"done: {released} released, {waited} ended by game")
