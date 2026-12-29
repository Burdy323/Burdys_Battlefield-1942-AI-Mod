"""s8t513 BGWAIT: heavy background jobs (stage SLOW of a map build, the bake of learned cells) wait while the player is in the game - on a small PC or under Wine.
FACTS [player's measurements 2026-12-28, BattleGroup42, 4 cores / 8 threads, Wine]: a round beside the slow build 41-57 frames a second, with only those jobs frozen 92-120; a lower priority did not
help (Wine ignores the priority class). After the player's own patch, rewritten: only where it is needed, not for a dedicated server (it would never end), and never for ever.
RULES [D]: (1) under SMALL_CORES processors or under Wine; (2) before every slow step, and before every further job of a step on several processes (tools/workers.run); (3) at most MAX_WAIT_S in all per
map, then the build goes on beside the game with one process - someone who never leaves the PC on after playing gets the map's slow part too; (4) one heavy job at a time.
Switch bgwait (0 = beside the game as before); BF_NOWAIT=1 = no waiting (maps built in advance)."""
import os, sys, time
TOOLS = os.path.dirname(os.path.abspath(__file__)); HERE = os.path.dirname(TOOLS)
if TOOLS not in sys.path: sys.path.insert(0, TOOLS)
import workers
POLL_S, MAX_WAIT_S = 10.0, 2 * 3600.0
CLIENT = ("bf1942.exe", "bf1942_r.exe")
def wine():
    try: import ctypes; return hasattr(ctypes.windll.ntdll, "wine_get_version")
    except Exception: return False
def on():
    if os.name != "nt" or os.environ.get("BF_NOWAIT") or not ((os.cpu_count() or 1) < workers.SMALL_CORES or wine()): return False
    try:
        if HERE not in sys.path: sys.path.insert(0, HERE)
        from brainlib import switches; return switches.flag("bgwait", True)
    except Exception: return True
def playing():
    """the game (not a dedicated server) runs; False when Windows does not say"""
    p = workers.programs(); return p is not None and any(c in p for c in CLIENT)
def _waited(note):
    try: return float(open(note).read())
    except (OSError, ValueError): return 0.0
def hold(log, what, note):
    """wait until the player has left the game; note = a file with the seconds waited so far for this map"""
    if not on() or not playing(): return
    w = _waited(note)
    if w >= MAX_WAIT_S: return
    log(f"BGWAIT {what}: waits until the game is closed ({w / 60:.0f} of at most {MAX_WAIT_S / 60:.0f} min waited so far)"); t0 = t1 = time.time()
    while playing() and w + t1 - t0 < MAX_WAIT_S:
        time.sleep(POLL_S); t1 = time.time()
        try:
            with open(note, "w") as f: f.write(f"{w + t1 - t0:.0f}")
        except OSError: pass
    if what == "navlearn" and not playing():
        try: os.remove(note)   # (every bake has its own time to wait)
        except OSError: pass
    log(f"BGWAIT {what}: goes on after {t1 - t0:.0f} s" + ("" if w + t1 - t0 < MAX_WAIT_S else " beside the game (waited long enough)"))
_H = []
def turn():
    """one heavy job at a time: the file's lock ends with the process that holds it"""
    if not on() or _H: return
    import gamefs
    d = os.path.join(HERE, "mapwork"); os.makedirs(d, exist_ok=True); f = gamefs.lock_take(os.path.join(d, "heavy.lock"), 4 * 3600.0)
    if f is not None: _H.append(f)
