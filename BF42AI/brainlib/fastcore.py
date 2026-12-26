"""s8t502 FASTCORE: the brain and its helpers ask Windows not to throttle them.

FACTS [V 2026-12-22, i5-13400F, Windows 11, scratchpad qos.py; another program busy on about 4 cores]: the brain runs below normal priority without a window
(switch brainprio: the game goes first). Windows 11 counts such a process as unimportant and puts it on the slow cores at a low clock: the same piece of
work took 12.8 ms (worst 72-123), and 4.0 ms (worst 6.8) after the process had switched its power throttling off - at the SAME priority. Normal priority alone did not help
(12.0-12.3 ms). In two server rounds the brain fell from 1800 to 640-900 loops a minute, every part of the loop 3 times slower, with nothing wrong in it.
RULE [D]: SetProcessInformation(ProcessPowerThrottling): EXECUTION_SPEED and IGNORE_TIMER_RESOLUTION controlled and off (the second one since Windows 11; without it the first
alone). Priority as before. Background map builds are left alone: they may be slow. Switch fastcore. tests/test_fastcore.py"""
import os
SPEED, TIMER, CLASS = 0x1, 0x4, 4   # PROCESS_POWER_THROTTLING_EXECUTION_SPEED / _IGNORE_TIMER_RESOLUTION, ProcessPowerThrottling


def _k32():
    import ctypes as C
    k = C.WinDLL("kernel32", use_last_error=True); k.GetCurrentProcess.restype = C.c_void_p
    for f in (k.SetProcessInformation, k.GetProcessInformation): f.argtypes = [C.c_void_p, C.c_int, C.c_void_p, C.c_uint]; f.restype = C.c_int
    return C, k


def full_speed():
    """-> the mask Windows took (SPEED | TIMER or SPEED), 0 = refused / not this Windows"""
    if os.name != "nt": return 0
    try:
        C, k = _k32()
        for m in (SPEED | TIMER, SPEED):
            t = (C.c_ulong * 3)(1, m, 0)   # version, ControlMask, StateMask (0 = these throttlings off)
            if k.SetProcessInformation(k.GetCurrentProcess(), CLASS, C.byref(t), C.sizeof(t)): return m
    except Exception: pass   # Windows 7 / 8: no such call
    return 0


def state():
    """-> (ControlMask, StateMask) of this process, None when Windows does not say"""
    if os.name != "nt": return None
    try:
        C, k = _k32(); t = (C.c_ulong * 3)(1, 0, 0)
        return (t[1], t[2]) if k.GetProcessInformation(k.GetCurrentProcess(), CLASS, C.byref(t), C.sizeof(t)) else None
    except Exception: return None
