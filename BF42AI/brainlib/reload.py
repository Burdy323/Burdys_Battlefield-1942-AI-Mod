"""s8t336 MAP DATA BUILT MID-SESSION -> A FRESH BRAIN (USER 2026-12-04 'Yes, look into them' - the Foy stuck spots). FACTS [V bf42brain.log r1-r6 +
Maps/FH_Battle_Of_Foy/build.log; scratchpad t336 analysis336.txt, check:cammo]: the brain started 21:54:47 with 'MAPAUTO ... slow False' (every earlier slow build
had ended rc 3221225786 before spotgen); the slow stage finished DURING round 1 - bldlinks 22:01:49, geowalls 22:03:32, deckrim 22:03:45 - and the process ran all
six rounds (to 00:39) on the data it loaded at 21:54: bld_hotload re-read only the cover spots (the building map was there at start, so the walking map was never
re-read), and nothing re-reads deck_rim.json / geo_walls.json (nav.deck, navrules' rim + geometry walls, lanes / vnav rims are read once at start). So the deck
had no rim walls, every under-deck rule was dead (swim_under_deck = 0, underdeck_walk_start = 0 at every round end), A* ran 34 m off the bridge deck through the
south parapet (105 m round the west end with the rim), and the stone-bridge cells (1030,1020) / (1010,1030) / (1030,1030) collected ~280 stucks from round 2 on;
12 parapet 'jumps' were learned (human_jumps.json) and false swim exits booked. mapauto.ensure says 'building interiors come next round' - but a brain lives for
the whole session. RULE [D]: an auto-launched brain (no time limit) whose map data was not complete when it loaded it - the slow stage not done, or an older
generator's data that a background rebuild was replacing - hands over to a fresh brain process at the next round start once the build is done (not running,
not stale): the old brain stops as at any stop (all learning saved, bots back to the game's AI for the ~30 s the new brain needs), and as its last step starts
the new one with the same interpreter and arguments (the takeover path of v59s). Switch 'slowreload' (0 = as before)."""
import os, sys, subprocess

def snapshot(here, info, status_fn):
    """the map-data state this brain loaded: {'slow', 'old_gen'} (None without a detected level / on error)"""
    if not info: return None
    try: s = status_fn(here, info["key"], info)
    except Exception: return None
    return {"slow": bool(s.get("slow")), "old_gen": bool(s.get("old_gen"))}

def build_ok(here, key):
    """review s8t336: the last 'BUILD <key> stage ... done:' line of Maps/<key>/build.log says 'fast True slow True' (tools/mapbuild.py writes it at the end of
    every build; a build that failed a step or crashed leaves an older line or a False) -> True / False (no log -> False). Review s8t336 [handover0]: only a done
    line written AFTER the latest build start ('BUILD <key>: level ...') counts, and a non-zero 'mapbuild <stage> finished rc N' (tools/mapbuild_run.py) after it
    voids it (a killed / failed rebuild writes no done line, so the older build's line was taken)"""
    try:
        with open(os.path.join(here, "Maps", key, "build.log"), "rb") as f:
            f.seek(0, 2); n = f.tell(); f.seek(max(0, n - 65536)); tail = f.read().decode("utf-8", "replace")
    except OSError: return False
    last = None
    for l in tail.splitlines():
        if f"BUILD {key}: level " in l: last = None
        elif f"BUILD {key} stage " in l and " done:" in l: last = l
        elif "mapbuild " in l and " finished rc " in l and " finished rc 0 " not in l: last = None
    return bool(last) and "fast True slow True" in last

def due(here, info, snap, deadline, status_fn, running_fn, auto=True):
    """-> reason text when a fresh brain should load the map data now, else None. auto: the brain was started by the DLL (argv ['0'])"""
    if not info or snap is None or deadline is not None or not auto: return None   # only an auto-launched brain (argv 0 = until the game closes); sims / tests have a time limit
    if snap["slow"] and not snap["old_gen"]: return None               # it started with complete, current data
    try:
        if running_fn(here, info["key"]): return None                  # a build still writes files - wait for its end
        s = status_fn(here, info["key"], info)
    except Exception: return None
    # review s8t336: the fresh brain needs the FAST data too (mapauto.status computes 'slow' without 'fast'; a rebuild whose fast step failed leaves slow_done
    # True from before, and a fresh brain without fast data leaves the round - and the DLL launches a brain once per game process) - and the build must
    # have ended well (build.log), since mapbuild writes the new generator number at the START of a rebuild
    if not s.get("fast") or not s.get("slow") or s.get("stale") or not build_ok(here, info["key"]): return None
    if not snap["slow"]: return "the slow map data (building map, cover spots, building links, geometry walls, deck rims) was built after this brain loaded the map"
    if snap["old_gen"] and not s.get("old_gen"): return "a newer map-data generator finished rebuilding the map after this brain loaded it"
    return None

def mod_due(here, mod, t_load, deadline, locked_fn, auto=True):
    """s8t456 MODGENBG (rules at brainlib/level.py): mod = the running mod whose data was still being made when this brain loaded it (t_load), else None -> reason text once
    tools/modgen.py has finished it (its record modwork/<mod>/modgen.json is written last), None while it runs or when it failed"""
    if not mod or deadline is not None or not auto: return None
    try:
        if locked_fn(here, mod) or os.path.getmtime(os.path.join(here, "modwork", mod, "modgen.json")) < t_load: return None
    except Exception: return None
    return f"the vehicle, weapon and gun data of the mod {mod} were finished after this brain loaded the map"

def respawn(script, argv, here, log=print):
    """start a fresh brain (same interpreter, script, arguments), detached and windowless -> True when started"""
    args = [sys.executable, os.path.abspath(script)] + list(argv)
    fl = 0
    if os.name == "nt": fl = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP (as mapauto.start; the brain sets its own priority)
    try:
        subprocess.Popen(args, cwd=here, creationflags=fl, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                         start_new_session=(os.name != "nt"))
    except Exception as e:
        log(f"RELOAD could not start the fresh brain {e!r}"); return False
    log(f"RELOAD fresh brain started: {' '.join(args)}"); return True
