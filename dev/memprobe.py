"""Read-only memory probe for the online level-start freeze (ReadProcessMemory, no writes, no injection).

Samples every 20 ms and writes a CSV of the update clock (accum vs now) and the online sync state,
so one freeze + focus blip shows what holds the update gate and what releases it.
Addresses are RVAs from static analysis of the current Spel2.exe (see Documents/Spelunky2Mods-re).
"""
import csv, ctypes, ctypes.wintypes as wt, struct, sys, time

OUT = sys.argv[1] if len(sys.argv) > 1 else "memprobe.csv"
MINUTES = float(sys.argv[2]) if len(sys.argv) > 2 else 20

RVA_ACCUM, RVA_QPC_BASE, RVA_QPC_DIV = 0x22E1E730, 0x22DEECB8, 0x22DEECC0
RVA_DEACT, RVA_ONLINE = 0x22E1E883, 0x22E0CD98
RVA_WORKER_A, RVA_WORKER_B = 0x22E0D000, 0x22E0D100
VECTORS = {"loc": 0x550, "p0": 0x568, "p1": 0x580, "p2": 0x598, "p3": 0x5B0}

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("th32ModuleID", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("GlblcntUsage", wt.DWORD), ("ProccntUsage", wt.DWORD), ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", wt.DWORD), ("hModule", wt.HMODULE), ("szModule", ctypes.c_wchar * 256),
                ("szExePath", ctypes.c_wchar * 260)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def find_pid(name="Spel2.exe"):
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    e = PROCESSENTRY32W(); e.dwSize = ctypes.sizeof(e)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        if e.szExeFile.lower() == name.lower():
            k32.CloseHandle(snap); return e.th32ProcessID
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return None


def module_base(pid, name="Spel2.exe"):
    snap = k32.CreateToolhelp32Snapshot(0x8 | 0x10, pid)
    m = MODULEENTRY32W(); m.dwSize = ctypes.sizeof(m)
    ok = k32.Module32FirstW(snap, ctypes.byref(m))
    while ok:
        if m.szModule.lower() == name.lower():
            k32.CloseHandle(snap); return m.modBaseAddr
        ok = k32.Module32NextW(snap, ctypes.byref(m))
    k32.CloseHandle(snap)
    return None


pid = find_pid()
if not pid:
    sys.exit("Spel2.exe not running")
base = module_base(pid)
k32.OpenProcess.restype = wt.HANDLE
h = k32.OpenProcess(0x0010 | 0x0400, False, pid)  # PROCESS_VM_READ | PROCESS_QUERY_INFORMATION (read-only)
buf = ctypes.create_string_buffer(64)
got = ctypes.c_size_t()


def rd(addr, n):
    if not k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, n, ctypes.byref(got)):
        return None
    return buf.raw[:n]


def u64(a): b = rd(a, 8); return struct.unpack("<Q", b)[0] if b else None
def i64(a): b = rd(a, 8); return struct.unpack("<q", b)[0] if b else None
def f64(a): b = rd(a, 8); return struct.unpack("<d", b)[0] if b else None
def u32(a): b = rd(a, 4); return struct.unpack("<I", b)[0] if b else None
def u8(a): b = rd(a, 1); return b[0] if b else None


qpc = ctypes.c_int64()
# The game's clock: now = (QPC - base) / div / 1e6. Detect whether div is stored as int64 or double.
div_i, div_f = i64(base + RVA_QPC_DIV), f64(base + RVA_QPC_DIV)
DIV = float(div_i) if div_i and 0 < div_i < 10**9 else div_f
print(f"pid={pid} base={hex(base)} qpc_base={i64(base + RVA_QPC_BASE)} div(int)={div_i} div(dbl)={div_f} -> using {DIV}", flush=True)


def now_s():
    k32.QueryPerformanceCounter(ctypes.byref(qpc))
    return (qpc.value - i64(base + RVA_QPC_BASE)) / DIV / 1e6


def last2(vec_addr):
    begin, end = u64(vec_addr), u64(vec_addr + 8)
    if not begin or not end or end - begin < 2 or end - begin > 1 << 24:
        return "-", 0 if not begin or not end else (end - begin)
    b = rd(end - 2, 2)
    return (f"{b[0]:02x}{b[1]:02x}" if b else "?"), end - begin


cols = ["t", "accum", "now", "ahead_ms", "deact", "online_ctr", "online_flags", "online_state", "worker_a", "worker_b"]
cols += [f"{k}_{x}" for k in VECTORS for x in ("last2", "len")]
t0, n, f = time.time(), 0, open(OUT, "w", newline="")
w = csv.writer(f); w.writerow(cols)
last_print = 0
while time.time() - t0 < MINUTES * 60:
    accum, now = f64(base + RVA_ACCUM), now_s()
    online = u64(base + RVA_ONLINE)
    row = [f"{time.time() - t0:.3f}", f"{accum:.4f}", f"{now:.4f}", f"{(accum - now) * 1000:.1f}", u8(base + RVA_DEACT)]
    if online:
        row += [u32(online + 0x5C8), (rd(online + 0x538, 8) or b"").hex(), u32(online + 0x60C)]
    else:
        row += ["", "", ""]
    row += [u32(base + RVA_WORKER_A), u32(base + RVA_WORKER_B)]
    for off in VECTORS.values():
        row += list(last2(online + off)) if online else ["", ""]
    w.writerow(row); n += 1
    if time.time() - last_print > 10:
        last_print = time.time(); f.flush()
        print(f"[{time.strftime('%H:%M:%S')}] {n} samples, ahead_ms={row[3]}, deact={row[4]}, ctr={row[5]}", flush=True)
    time.sleep(0.02)
f.close()
print(f"done, {n} samples -> {OUT}", flush=True)
