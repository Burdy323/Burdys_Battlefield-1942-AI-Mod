"""s8t441 (USER 2026-12-14 'is there any way to make this quicker?'): how many processes a map build step may use at once, and the pool itself.
FACT [V this PC]: worldnav 971-2444 s and spotgen 3350 s ran on 1 of 16 processor cores. RULE [D]: all cores but two while no game runs, a quarter of
them (at least 2) while one does - the steps run at below-normal priority, children inherit that. BF_WORKERS=<n> overrides (1 = no extra process).
s8t512 SMALLPC. FACT [V player's logs 2026-12-27, BattleGroup42, 8 threads, Wine; the clocks of build log and DLLCOST lines laid side by side]: the first round on a map runs while the map is
built; 58 - 104 frames a second, 19 - 21 while worldnav and 30 while spotgen worked with 2 extra processes. RULE [D]: under SMALL_CORES processors one process while a game runs"""
import os, sys
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"): os.environ.setdefault(_k, "1")   # s8t498 ONEBLAS (facts at the top of bf42brain.py): a helper reserves 17 MB instead of 499 MB
GAMES = ("bf1942.exe", "bf1942_w32ded.exe", "bf1942_r.exe")
SMALL_CORES = 12
def game_runs():
    if os.name != "nt": return False
    try:
        import subprocess
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=20).stdout.lower()
        return any('"' + g + '"' in r for g in GAMES)
    except Exception: return True
def free_mb():
    """free memory [MB] (None: unknown); s8t498: at most what Windows can still hand out without a bigger page file (a nearly full drive C)"""
    if os.name != "nt": return None
    try:
        import ctypes
        class M(ctypes.Structure): _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("total", "free", "ptotal", "pfree", "vtotal", "vfree", "x")]
        m = M(); m.n = ctypes.sizeof(M); return min(m.free, m.pfree) / 1048576 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None
    except Exception: return None
def count(jobs=99):
    v = os.environ.get("BF_WORKERS")
    if v and v.isdigit(): return max(1, min(int(v), jobs))
    c = os.cpu_count() or 1; n = (1 if c < SMALL_CORES else c // 4) if game_runs() else c - 2; f = free_mb()
    if f is not None: n = min(n, max(1, int((f - 1500) // 350)))   # [D] a worker takes 100-350 MB; 1.5 GB stay free
    return max(1, min(n, 14, jobs))
def run(fn, jobs, n, init=None, args=()):
    """fn(job) for every job on n processes -> results in the order of the jobs (biggest jobs should come first in time: give them sorted).
    A worker that dies (out of memory, killed) ends the pool, not the step: the rest is done here, one at a time (multiprocessing.Pool would start dead workers again for ever)"""
    import collections, itertools
    jobs = iter(jobs); left = collections.deque()
    if n > 1:
        try:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            from concurrent.futures.process import BrokenProcessPool
            ex = ProcessPoolExecutor(n, mp_context=mp.get_context("spawn"), initializer=init, initargs=args)
            try:
                while True:
                    for j in itertools.islice(jobs, 3 * n - len(left)): left.append((j, ex.submit(fn, j)))
                    if not left: return
                    r = left[0][1].result(); left.popleft(); yield r
            finally: ex.shutdown(wait=False, cancel_futures=True)
        except (BrokenProcessPool, OSError, MemoryError) as e: print(f"extra processes given up ({e!r}) - one at a time", flush=True)
    if init: init(*args)
    for j in itertools.chain([q[0] for q in left], jobs): yield fn(j)
