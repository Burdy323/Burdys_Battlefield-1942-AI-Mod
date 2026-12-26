"""v55 (USER 2026-11-02: map data generated automatically for every new map / mod, no hand step). At brain start, after brainlib/level.py found
the level: is Maps/<key>/ complete and built from the archives that are installed now? If not, tools/mapbuild.py is started in the
background - detached from the brain and the game (it keeps running when the round or the game ends), below-normal priority, no window - and
this round the bots stay with the game's own AI (the brain does not take them without a walking map).
  FAST data (walking map, vehicle map, vehicles, guns, map facts) = needed to run the brain; SLOW data (building interiors, cover spots,
  through-building links) = the brain runs without them (nav3d falls back to its own-ray mode) while they are built.
  Maps built by hand before v55 (Tobruk, Stalingrad: no build.json) count as complete.
numpy / scipy (the map tools need them; the PC's Python has neither [V 2026-11-02 site-packages: pip only]) are installed by the builder into
BF42AI/pylib with 'python -m pip install --target' (the user's own Python installation is not changed)."""
import os, sys, json, time, subprocess
FAST_FILES = ("vnav.bin", "vehicles.json")   # + nav_<key>.bin
SLOW_FILES = ("nav_bld.bin", "spots.bin")
MAPGEN_VER = 3            # fallback only - v59b: the real value is read from tools/mapbuild.py (mapgen_ver)
def mapgen_ver(here):
    """v59b FIX (s8t2 FACT: Midway build.json stayed gen 3 after tools/mapbuild.py went to MAPGEN_VER 4 - this file kept its own copy '3', so
    'old_gen' was False and the new naval step never ran on maps built before): the generator version straight from tools/mapbuild.py"""
    try:
        import re as _re
        m = _re.search(r"^MAPGEN_VER\s*=\s*(\d+)", open(os.path.join(here, "tools", "mapbuild.py"), encoding="utf-8").read(), _re.M)
        return int(m.group(1)) if m else MAPGEN_VER
    except (OSError, ValueError): return MAPGEN_VER
LOCK_STALE_S = 3 * 3600   # [D] a build lock older than this is a dead build
FAST_STEPS = ("buildnav3", "navwater", "vnavgen", "vehmap")   # s8t340: tools/mapbuild.py fast_done
try:
    from . import switches as _sw40
    FASTREDO_ON = _sw40.flag("fastredo", True)   # switch fastredo (s8t340)
except Exception: FASTREDO_ON = True

def status(here, key, cur=None):
    d = os.path.join(here, "Maps", key); lk = key.lower()
    fast = os.path.exists(os.path.join(d, f"nav_{lk}.bin")) and all(os.path.exists(os.path.join(d, f)) for f in FAST_FILES)
    slow = all(os.path.exists(os.path.join(d, f)) for f in SLOW_FILES)
    try: bj = json.load(open(os.path.join(d, "build.json")))
    except (OSError, ValueError): bj = None
    stale = False
    if bj is not None and cur and cur.get("archives"):
        sys.path.insert(0, os.path.join(here, "tools")); import gamefs
        # v59z229 / s8t329 (USER 2026-12-02: 'FH Iwo Jima is not starting despite the build being done'. FACT [V bf42brain.log 13:55:50-13:56:11 +
        # Maps/FH_Iwo_Jima/build.json + levels_index.json]: the build records the archives of the whole mod chain - FH's Iwo_Jima.rfa AND the base
        # game's Iwo_Jima.rfa (same file name, 13521885 / 12278717 bytes) + Iwo_Jima_000 / _003 - while the brain passes only FH's; the old test took
        # every recorded source with a passed NAME (both Iwo_Jima.rfa) and wanted the same set -> 'stale True' at every launch, a rebuild that had
        # nothing to do (0 s), 20 s wait, native AI. Of all built maps only FH_Iwo_Jima has such a name clash): stale = an archive the brain passes
        # (name, size, time) is not among the recorded sources - a changed or new archive is still caught
        # s8t345 (switch sigsize): name (any case) + size, and the date, a whole time-zone shift of it, or the crc32 the build recorded (gamefs.sig_covered)
        arcs_ = gamefs.sig_files(cur["archives"])   # s8t370 SIG FILTER: a bot set-up only / sigignore archive is not 'new'
        now = gamefs.sig(arcs_); stale = not gamefs.sig_covered(now, bj.get("sources", []), arcs_, bj.get("sources_crc"))   # v55b: sets (older lists held each archive twice)
    if bj is not None:
        fast = fast and bool(bj.get("fast_done")); slow = slow and bool(bj.get("slow_done"))
    old_gen = bj is not None and int(bj.get("gen") or 1) < mapgen_ver(here)
    # s8t340 final review: a newer generator's redo of a FAST step (GEN 23: vnavgen) is lost when the 'all' run that saved the new gen ended before
    # that step - fast_done stays True with the step not done, old_gen False, so nothing would start it again. Such a build counts as old_gen (stage
    # ALL in the background; the data stays usable this round). The fast steps are tools/mapbuild.py's fast_done list. Switch fastredo.
    if bj is not None and not old_gen and bj.get("fast_done") and FASTREDO_ON and not all(((bj.get("steps") or {}).get(n_) or {}).get("ok") for n_ in FAST_STEPS): old_gen = True
    # s8t456 VDBBASE (tools/mapbuild.py naval_steps): the first map of a new mod was built with the base game's vehicles and the mod's own file is there now -> those steps again, in the background
    if bj is not None and bj.get("vdb_base") and os.path.exists(os.path.join(here, f"vehicles_{bj.get('mod')}.json")): old_gen = True
    return {"fast": fast and not stale, "slow": slow and not stale, "stale": stale, "old_gen": old_gen, "built_by": "mapbuild" if bj is not None else ("hand" if fast else None),
            "error": (bj or {}).get("error"), "naval_missing": bj is not None and "navalgen" not in (bj.get("steps") or {})}

def running(here, key):
    lp = os.path.join(here, "Maps", key, "build.lock")
    try: return time.time() - os.path.getmtime(lp) < LOCK_STALE_S
    except OSError: return False

def start(here, cur, stage, log=print):
    """launch tools/mapbuild_run.py (deps + mapbuild) detached; -> True if started"""
    key = cur["key"]
    if running(here, key): log(f"MAPAUTO {key}: a build is already running (Maps/{key}/build.lock)"); return False
    os.makedirs(os.path.join(here, "Maps", key), exist_ok=True)
    args = [sys.executable, os.path.join(here, "tools", "mapbuild_run.py"), os.path.dirname(here), cur["mod"], cur["level"], key, stage]
    fl = 0
    if os.name == "nt": fl = 0x00000008 | 0x00000200 | 0x00004000   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | BELOW_NORMAL_PRIORITY_CLASS
    try:
        subprocess.Popen(args, cwd=here, creationflags=fl, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                         start_new_session=(os.name != "nt"))
    except Exception as e: log(f"MAPAUTO {key}: could not start the map builder {e!r}"); return False
    log(f"MAPAUTO {key}: map builder started ({stage}) - progress in Maps/{key}/build.log"); return True

def ensure(here, cur, log=print):
    """-> True when the brain can run this round on this map"""
    key = cur["key"]; s = status(here, key, cur)
    log(f"MAPAUTO {key}: data fast {s['fast']} slow {s['slow']} stale {s['stale']} ({s['built_by'] or 'none'})" + (f" last error: {s['error']}" if s["error"] else ""))
    if s["fast"] and s["old_gen"]: start(here, cur, "all", log)   # v57: newer generator - redo its steps in the background, the data stays usable
    if s["fast"] and s["slow"]:
        # v59z105: a build that was ended between 'fast done' and the naval step (tools/mapbuild.py naval_steps) left no navalgen result - stage
        # SLOW runs it now in the background (a step that FAILED has a result and is not retried every round)
        if s.get("naval_missing") and not s["old_gen"] and not running(here, key): log(f"MAPAUTO {key}: the naval step never finished - running it now (the old naval.json is used this round)"); start(here, cur, "slow", log)
        return True
    if s["fast"]:
        if s["built_by"] == "mapbuild" or s["built_by"] is None: start(here, cur, "slow", log)   # building interiors come next round
        return True
    if navless(here, cur, s):
        log(f"MAPAUTO {key}: NAVLESS - a level with no control point and no game pathmap has no walking map (buildnav3 needs both); its naval data is "
            "built - the brain plays it without one (decks, planes, ship guns; s8t371)"); return True
    start(here, cur, "all", log)
    return False

# s8t371 NAVLESS (FACT [V Maps/Coral_Sea/build.log 2026-12-08 19:37]: Coral_Sea has no ControlPoints.con and no Pathfinding folder - buildnav3 'no
# ControlPoints.con in any mode folder', vnavgen 'Pathfinding/Tank0Level0Map.raw' not found; navalgen ok (ships hiryu / hornet, deck maps). Every
# launch rebuilt for 200 s and then stepped aside as 'no map data'). RULE [D]: a level the game reports no control point for (CURRENT live == []),
# whose finished, current build failed buildnav3 and made naval.json, is played without a walking map (bf42brain runs with NAV None: decks by the
# naval deck paths, planes, ship guns; no land walking). Switch navless (0 = as before).
try: NAVLESS_ON = _sw40.flag("navless", True)
except Exception: NAVLESS_ON = True

def navless(here, cur, s=None):
    """-> True when this round runs without a walking map (rule NAVLESS)"""
    if not NAVLESS_ON or cur.get("live") != []: return False
    key = cur["key"]; s = s or status(here, key, cur)
    if s["stale"] or s["old_gen"] or running(here, key): return False
    try: st = (json.load(open(os.path.join(here, "Maps", key, "build.json"))).get("steps") or {})
    except (OSError, ValueError): return False
    return (st.get("buildnav3") or {}).get("ok") is False and bool((st.get("navalgen") or {}).get("ok")) and os.path.exists(os.path.join(here, "Maps", key, "naval.json"))
