"""v55: background wrapper started by brainlib/mapauto.py - lock file, numpy / scipy into BF42AI/pylib when missing (pip --target, the
user's Python installation untouched), then tools/mapbuild.py. Log: Maps/<key>/build.log.
usage: python mapbuild_run.py <game root> <running mod> <level> <key> <fast|slow|all>
s8t340 (USER 2026-12-04 'Yes fix the notes you'd change and apply them for every map's vehicles/emplacements'). FACTS [V Maps/bf1918_broodseinde build.log +
build.json]: every Broodseinde build ended 'mapbuild ... finished rc 3221225786' (0xC000013A, a console closed / Ctrl+C) - 01:44:39, 02:08:33, 02:20:58,
23:33:27, each at the end of a game session (the brain's last save 23:33:54) - while this wrapper lived on to log it; worldnav (Foy: 1002 s) never finished,
so the map never got its building map, vclear, geo_walls or traps.json. This wrapper is started DETACHED (no console); a console program it starts without
flags gets a NEW console window of its own - mapbuild.py did, and closing that window (or the end of its console) killed the build [U which of the two].
NOW: the children are started with CREATE_NO_WINDOW (a console without a window, as mapbuild.py starts its steps) - the build goes on in the background."""
import sys, os, time, subprocess
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"): os.environ.setdefault(_k, "1")   # s8t498 ONEBLAS (facts at the top of bf42brain.py): every step inherits it
TOOLS = os.path.dirname(os.path.abspath(__file__)); HERE = os.path.dirname(TOOLS); PYLIB = os.path.join(HERE, "pylib")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # s8t340
BEAT_MAX_S = 16 * 3600   # [D] s8t340 buildbeat: the lock is renewed this long at most (a slow build may wait up to 8 h for an earlier worldnav, then run its own)
root, mod, level, key, stage = sys.argv[1:6]
out = os.path.join(HERE, "Maps", key); os.makedirs(out, exist_ok=True)
logp = os.path.join(out, "build.log"); lock = os.path.join(out, "build.lock")
def log(s):
    with open(logp, "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
def deps_ok():
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import numpy, scipy.sparse.csgraph, scipy.ndimage; print(numpy.__version__, __import__('scipy').__version__)", PYLIB],
                       capture_output=True, text=True, creationflags=NOWIN)
    return r.returncode == 0, (r.stdout or r.stderr).strip()[-300:]
if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 3 * 3600: log("another build holds build.lock - exit"); sys.exit(0)
open(lock, "w").write(f"{os.getpid()} {time.time():.0f}")
try:
    ok, info = deps_ok()
    if not ok:
        log(f"numpy / scipy not available ({info}) - installing into {PYLIB} (pip --target, needs the internet once)")
        t0 = time.time()
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--target", PYLIB, "--upgrade", "numpy", "scipy"],
                           capture_output=True, text=True, creationflags=NOWIN)
        log(f"pip rc {r.returncode} in {time.time() - t0:.0f} s: {(r.stdout + r.stderr).strip()[-600:]}")
        ok, info = deps_ok()
    if not ok and os.path.normcase(os.path.dirname(os.path.abspath(sys.executable))) == os.path.normcase(os.path.join(HERE, "python")):   # s8t448: the bundled Python has no pip
        log("BF42AI\\python (the Python that comes with BF42AI) has no pip, and pylib should already fit it: files of BF42AI\\pylib are missing or damaged - copy the BF42AI folder from the download again")
    if not ok: log(f"numpy / scipy still missing ({info}) - map data cannot be built; the bots keep the game's own AI on this map"); sys.exit(2)
    log(f"numpy / scipy ready ({info})")
    # s8t340 LOCK HEARTBEAT (FACT [V Broodseinde worldnav.log]: worldnav alone takes ~3.5 h on that map, the lock was written once and counts as a dead
    # build after 3 h (here and brainlib/mapauto LOCK_STALE_S) - a round started then would launch a second build into the same work folder): the lock's
    # time is renewed every minute while mapbuild.py runs (a dead wrapper's lock still goes stale after 3 h). Switch buildbeat.
    try:
        sys.path.insert(0, HERE); from brainlib import switches as _sw40; beat_ = _sw40.flag("buildbeat", True)
    except Exception: beat_ = True
    t0 = time.time(); p_ = subprocess.Popen([sys.executable, os.path.join(TOOLS, "mapbuild.py"), root, mod, level, key, stage], creationflags=NOWIN)   # s8t340: no window
    while True:
        try: r = p_.wait(timeout=60.0 if beat_ else None); break
        except subprocess.TimeoutExpired:
            if time.time() - t0 > BEAT_MAX_S: continue   # final review: a hung build does not hold the map for ever (the lock goes stale 3 h later)
            try: os.utime(lock, None)
            except OSError: pass
    log(f"mapbuild {stage} finished rc {r} in {time.time() - t0:.0f} s")
finally:
    try: os.remove(lock)
    except OSError: pass
