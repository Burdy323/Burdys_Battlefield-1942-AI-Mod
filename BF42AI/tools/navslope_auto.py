"""v58o: background job started by brainlib/navauto.py (slope) when the level's walking file has no slope layer of the current version
(tools/navslope.py SLOPE_VER): patches every nav_<level>*.bin of the level folder (also the kept <name>_prelearn.bin originals that
tools/navlearn_auto.py bakes from), in place, below-normal priority. Waits for a running water / learn job of the same level first (they
rewrite the same files). Lock file navslope_auto.lock; log Maps/<level>/navslope_auto.log.
v59y: also started at the same brain start as the water job (waits for its lock, then checks every file has the water layer).
usage: python navslope_auto.py <level data dir> <level archive> [<patch archive> ...]"""
import sys, os, glob, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
import navslope
import navio   # s8t501: walking maps, packed or not
lvl, arcs = sys.argv[1], sys.argv[2:]
lock = os.path.join(lvl, "navslope_auto.lock"); logp = os.path.join(lvl, "navslope_auto.log")
OTHER = ("navwater_auto.lock", "navlearn_auto.lock"); WAIT_MAX_S = 900; FRESH_S = 1800
def log(s):
    with open(logp, "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
def busy(names):
    return [n for n in names if os.path.exists(os.path.join(lvl, n)) and time.time() - os.path.getmtime(os.path.join(lvl, n)) < FRESH_S]
# v59y: sleep BEFORE taking the lock - navwater_auto.py skips when this lock exists, and the brain now starts both jobs at the same start on a
# map with neither layer (Stalingrad / Tobruk); the water job takes its lock within ~1 s
time.sleep(10)   # the learn / water jobs are started by the brain just before this one; give them time to take their locks
if busy(("navslope_auto.lock",)): log("another slope job is running - skipped"); sys.exit(0)
open(lock, "w").write(str(os.getpid()))
try:
    t0 = time.time()
    while busy(OTHER) and time.time() - t0 < WAIT_MAX_S: time.sleep(5)
    if busy(OTHER): log(f"still busy after {WAIT_MAX_S} s: {busy(OTHER)} - skipped (next brain start retries)"); sys.exit(0)
    import json as _j, struct as _s   # v59y: the slope layer needs the deep-water layer (wet cells stay closed) - else the next brain start retries
    _main = [f for f in glob.glob(os.path.join(lvl, "nav_*.bin")) if os.path.basename(f).lower() != "nav_bld.bin"]
    for f in _main:
        with navio.opened(f) as fh: n_ = _s.unpack("<I", fh.read(4))[0]; m_ = _j.loads(fh.read(n_))
        if (m_.get("water_ver") or 0) < 2: log(f"{os.path.basename(f)} has no deep-water layer yet - skipped (next brain start retries)"); sys.exit(0)
    lw = sl = None
    for f in sorted(glob.glob(os.path.join(lvl, "nav_*.bin"))):
        if os.path.basename(f).lower() == "nav_bld.bin": continue
        t1 = time.time(); nop, lw, sl = navslope.patch(f, arcs, lw, sl)
        log(f"{os.path.basename(f)}: {nop} steep cells opened ({lw.get('maxslope') or navslope.MAXSLOPE_DEFAULT:g}-{navslope.OPEN_MAX_DEG:g} deg), fields rebuilt in {time.time() - t1:.0f} s")
except Exception as e: log(f"slope patch failed: {e!r}")
finally:
    try: os.remove(lock)
    except OSError: pass
