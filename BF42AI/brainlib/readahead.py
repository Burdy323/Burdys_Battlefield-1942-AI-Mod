"""s8t442 READAHEAD (switch faststart): the files the brain's start needs are read ahead by a thread of their own
USER 2026-12-14: 'The AI needs about 15-35 s after a map loads before it takes over the bots. That can probably be shortened.' FACTS [V tools/sim startprof + cold reads on the user's hard disk]: what is not
in the Windows file cache yet costs, one file after the other: compiled modules 1.6-2.3 s (111 files), the map's files 0.6-1.2 s, the json tables 0.4-1.1 s, numpy + scipy more; in the cache all of it
takes 0.1 s. RULE [D]: while the brain waits for the game's first packets and works out its tables, this thread reads them in, in the order they are needed. It only reads (nothing is kept here);
every error is ignored - the brain then reads the file itself as before."""
import glob, os, sys, threading, time
BLOCK = 1 << 20
def _read(files, stop=None):
    n = 0
    for p in files:
        if stop is not None and stop[0]: break
        try:
            with open(p, "rb", buffering=0) as f:
                while True:
                    b = f.read(BLOCK)
                    if not b: break
                    n += len(b)
        except OSError: pass
    return n
def _start(files, log, what):
    def run():
        t = time.time()
        try: L = files(); n = _read(L); done.append(f"READAHEAD {what}: {len(L)} files, {n / 1e6:.0f} MB in {time.time() - t:.1f} s")
        except Exception: pass
    done = []; threading.Thread(target=run, daemon=True).start(); return done
def program(here, log=None):
    """the brain's own compiled modules, then the tables beside bf42brain.py -> list that gets the log line when done"""
    tag = sys.implementation.cache_tag
    return _start(lambda: sorted(glob.glob(os.path.join(here, "brainlib", "__pycache__", f"*.{tag}.pyc")), key=os.path.getsize, reverse=True) + [p for p in glob.glob(os.path.join(here, "*.json")) if os.path.getsize(p) < 8e6], log, "program")
def level(here, lvl, log=None):
    """the map's files (Maps/<level>): the walking map first, then the rest, big ones first; not the spare copies"""
    def files():
        d = os.path.join(here, "Maps", lvl); L = [os.path.join(d, f) for f in os.listdir(d) if not f.endswith((".bak", ".tmp", ".log")) and "prelearn" not in f and "nolinks" not in f and f != "fields_clean.bin"]   # (that one only fits when nothing changed since the last round)
        return sorted((p for p in L if os.path.isfile(p)), key=lambda p: (not os.path.basename(p).startswith("nav_"), -os.path.getsize(p)))
    return _start(files, log, f"map {lvl}")
