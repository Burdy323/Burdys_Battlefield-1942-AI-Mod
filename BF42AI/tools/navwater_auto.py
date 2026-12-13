"""v57: background job started by brainlib/navauto.py when the level's walking files have no deep-water layer yet (tools/navwater.py):
patches the kept original <name>_prelearn.bin (tools/navlearn_auto.py bakes learned cells from it) and every nav_<level>*.bin of the level
folder, in place, below-normal priority. Lock file navwater_auto.lock; log Maps/<level>/navwater_auto.log.
usage: python navwater_auto.py <level data dir> <level archive> [<patch archive> ...]"""
import sys, os, glob, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
import navwater
lvl, arcs = sys.argv[1], sys.argv[2:]
lock = os.path.join(lvl, "navwater_auto.lock"); logp = os.path.join(lvl, "navwater_auto.log")
def log(s):
    with open(logp, "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 1800: log("another water job is running - skipped"); sys.exit(0)
for _o in ("navlearn_auto.lock", "navslope_auto.lock"):   # v58r audit: jobs that rewrite the same files -> next brain start retries
    _p = os.path.join(lvl, _o)
    if os.path.exists(_p) and time.time() - os.path.getmtime(_p) < 1800: log(f"{_o} present - skipped"); sys.exit(0)
open(lock, "w").write(str(os.getpid()))
try:
    for f in sorted(glob.glob(os.path.join(lvl, "nav_*.bin"))):
        if os.path.basename(f).lower() == "nav_bld.bin": continue
        t0 = time.time(); n = navwater.patch(f, arcs); log(f"{os.path.basename(f)}: {n} deep-water cells, fields rebuilt in {time.time() - t0:.0f} s")
except Exception as e: log(f"water patch failed: {e!r}")
finally:
    try: os.remove(lock)
    except OSError: pass
