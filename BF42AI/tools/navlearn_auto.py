"""v54d (USER 2026-11-02: everything about bot behaviour must apply automatically at every new round, without asking): bake the infantry's
learned blocked cells (Maps/<Level>/learned_blocks.json, nav.save_learned) into the level's walking files in the background. Started by
brainlib/navauto.py at brain start when cells with >= MIN events are still open in the loaded file. For every nav_<level>*.bin of the level
(not nav_bld / *_prelearn): the first time the original is kept as <name>_prelearn.bin; the bake always starts from that original with ALL
learned cells (tools/navlearn.py rules, threshold 2) and replaces the file atomically (tmp + os.replace) - the running round already holds its
copy in memory, the next round loads the baked one. A lock file stops two bakes at once (stale after 15 min).
usage: python navlearn_auto.py <level dir> [min_events]"""
import sys, os, glob, shutil, time
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
import navlearn
import navio   # s8t501: walking maps, packed or not
lvl = sys.argv[1]; mn = sys.argv[2] if len(sys.argv) > 2 else "2"
lj = os.path.join(lvl, "learned_blocks.json"); lock = os.path.join(lvl, "navlearn_auto.lock"); logp = os.path.join(lvl, "navlearn_auto.log")
def log(s):
    with open(logp, "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
import gamewait, gamefs   # s8t513 BGWAIT: the bake after the game (the brain closes the learned cells of the file it has loaded by itself); one that waits is enough
if gamewait.on() and gamewait.playing():
    _w = gamefs.lock_take(os.path.join(lvl, "navlearn_wait.lock"))
    if _w is None: log("another bake of this level waits for the end of the game - skipped"); sys.exit(0)
    gamewait.hold(log, "navlearn", os.path.join(lvl, "navlearn_wait.txt")); gamewait.turn()
if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 900: log("another bake is running - skipped"); sys.exit(0)
_sl = os.path.join(lvl, "navslope_auto.lock")   # v58o: the slope job rewrites the same files -> bake at the next brain start
if os.path.exists(_sl) and time.time() - os.path.getmtime(_sl) < 1800: log("slope job running - skipped"); sys.exit(0)
_wl = os.path.join(lvl, "navwater_auto.lock")   # v58r audit: the water job rewrites the same files (a bake from the unpatched _prelearn dropped the water layer)
if os.path.exists(_wl) and time.time() - os.path.getmtime(_wl) < 1800: log("water job running - skipped"); sys.exit(0)
open(lock, "w").write(str(os.getpid()))
try:
    for f in sorted(glob.glob(os.path.join(lvl, "nav_*.bin"))):
        b = os.path.basename(f).lower()
        if b == "nav_bld.bin" or b.endswith("_prelearn.bin"): continue
        pre = f[:-4] + "_prelearn.bin"
        import struct, json as _j
        with navio.opened(f) as fh: n_ = struct.unpack("<I", fh.read(4))[0]; meta_ = _j.loads(fh.read(n_))
        if not os.path.exists(pre) or "learned" not in meta_:   # first time, or a fresh (never baked) file was installed since: it is the new original
            shutil.copy2(f, pre); log(f"kept the original as {os.path.basename(pre)}")
        tmp = f + ".tmp"; t0 = time.time()
        sys.argv = ["navlearn.py", pre, lj, tmp, mn]; navlearn.main()
        os.replace(tmp, f); log(f"{os.path.basename(f)} baked from {os.path.basename(pre)} + {os.path.basename(lj)} in {time.time() - t0:.0f} s")
    navio.pack_folder(lvl, log)   # s8t501: the spares an older version left unpacked (this job holds the folder's lock)
except Exception as e: log(f"bake failed: {e!r}")
finally:
    try: os.remove(lock)
    except OSError: pass
