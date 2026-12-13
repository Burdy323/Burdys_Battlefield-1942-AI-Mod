"""v54d (USER 2026-11-02: everything related to bot behaviour must be applied automatically every time a new round starts, without asking).
Infantry route learning: nav.learn() blocks cells where stuck bots' probes hit objects, nav.save_learned() merges them into
Maps/<Level>/learned_blocks.json at brain stop ('x,z' 1 m cell -> stuck events). Until v54c those cells only reached the walking map when
tools/navlearn.py was run by hand. Now at brain start:
1. cells with >= LEARN_MIN events (tools/navlearn.py rule [D]: one event can be a soldier / vehicle, two = a wall) are blocked in the loaded
   map at once (the same in-memory blocking nav.learn() does mid-round: waypoint line-of-sight checks avoid them; the walking-cost fields of
   this round stay as loaded);
2. if any of them was still open in the file, tools/navlearn_auto.py is started in the background (below-normal priority, no window) to
   rebuild the walking-cost fields with them; the next round loads the baked file."""
import os, sys, json, subprocess, time
LEARN_MIN = 2
START_REGRID_MIN = 200   # [D] s8t342: opened cells with no point field route that make bf42brain rebuild every field at start (rule in apply_and_bake)

HUMAN_WALK_MIN = 1   # [D] v59z56: one ground-level walk by a player is enough (the body was there)
def _human_walk(lvl):
    try: return json.load(open(os.path.join(lvl, "human_walk.json"))).get("cells", {})
    except (OSError, ValueError): return {}
def _human_jumps(lvl):
    try: return json.load(open(os.path.join(lvl, "human_jumps.json"))).get("cells", {})
    except (OSError, ValueError): return {}
def _survey_cells(lvl):
    try: return json.load(open(os.path.join(lvl, "strip_survey.json"))).get("cells", {})
    except (OSError, ValueError): return {}
def apply_and_bake(nav, here, log=print):
    """v59z72: the cells the evidence opens / closes (brainlib/navrules.py - one rule with the bake) applied to the loaded map; a background bake
    when the file differs. nav.soft = the opened cells a stuck bot may close again (move.py learn_soft)."""
    from . import navrules
    lvl = os.path.dirname(nav.path)
    try: navrules.deck_purge(lvl, log)   # v59z91: once per deck file, before the evidence is read (the bake reads the same files)
    except Exception as e: log(f"NAVRULES deck purge failed: {e!r}")
    try:   # v59z199: small static objects -> obstacles.json (built once per map from the level archives), read by navrules.evidence
        from .hazards import ensure_obstacles
        ensure_obstacles(here, os.path.basename(lvl), log)
    except Exception as e: log(f"OBSTACLES build failed: {e!r}")
    ev = navrules.evidence(lvl); sig = [nav.x0, nav.z0, nav.w, nav.h]
    nl_ = set()   # v59z199: a static room's doorway / inside is never learned shut mid-round (nav.learn)
    for key in ev.get("obst_open") or {}:
        try: x_, z_ = (int(v) for v in key.split(","))
        except ValueError: continue
        if 0 <= x_ - nav.x0 < nav.w and 0 <= z_ - nav.z0 < nav.h: nl_.add((z_ - nav.z0) * nav.w + x_ - nav.x0)
    nav.no_learn = nl_
    base = navrules.base_grid(nav.path, sig, nav.grid)
    want, nav.soft, cnt = navrules.plan(base, nav.x0, nav.z0, nav.w, nav.h, ev, LEARN_MIN)
    new = [k for k, v in want.items() if v and not nav.grid[k]]; opened = [k for k, v in want.items() if not v and nav.grid[k]]
    # s8t342 START REGRID: opened cells no point field of the file reaches (GEO OPEN: a whole base the game's map left blocked - the fields stayed as
    # loaded until the background bake, a round later) -> nav.start_open_nf; bf42brain rebuilds every field from the live grid after clean_start when
    # there are START_REGRID_MIN or more (switch startregrid)
    try:
        fl_ = list(nav.field.values()) if isinstance(nav.field, dict) else []
        nav.start_open_nf = sum(1 for k in opened if all(f_[k] == 65535 for f_ in fl_)) if fl_ else 0
    except Exception: nav.start_open_nf = 0
    if new or opened:
        if not isinstance(nav.grid, bytearray): nav.grid = bytearray(nav.grid)
        for k in new: nav.grid[k] = 1
        for k in opened: nav.grid[k] = 0
        for a_ in ("_pen", "_mask", "_moves"): nav.__dict__.pop(a_, None)   # rebuilt from the changed grid on first use
    if cnt: log("NAVRULES cells by evidence: " + ", ".join(f"{k} {v}" for k, v in sorted(cnt.items())) + f" | soft (a stuck bot closes them) {len(nav.soft)}")
    if opened: log(f"NAVRULES start: {len(opened)} cells opened on the loaded map (walked + rays clear / jump cells / ground by geometry), {nav.start_open_nf} of them reached by no point field of the file")
    started = False
    if new or opened:
        try:
            fl = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            p_ = subprocess.Popen([sys.executable, os.path.join(here, "tools", "navlearn_auto.py"), lvl, str(LEARN_MIN)], cwd=here, creationflags=fl,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            BAKE[:] = [p_, time.time(), lvl]   # s8t369: bake_poll writes its completion line
            started = True
        except Exception as e: log(f"NAVLEARN background bake not started: {e!r}")
    log(f"NAVLEARN start: {len(new)} cells newly blocked this round (learned blocks / openings taken back)"
        + ("; background bake of the walking fields started for the next round" if started else "; the walking file already has them"))
    return len(new), started

# s8t369 (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACT [V bf42brain.log]: 'NAVLEARN start: ... background bake ... started' and no line after it -
# whether the bake finished, failed or was skipped (another bake / slope / water job running) was only in Maps/<level>/navlearn_auto.log. RULE [D]:
# the main loop polls the bake process (bake_poll, at most once per BAKE_POLL_S); when it has ended: one 'NAVLEARN background bake finished' line with
# the exit code, the time it took and the last line of navlearn_auto.log. Logging only (no behaviour changes).
BAKE = []   # [Popen, start time, level folder] of this brain's bake, emptied once reported
BAKE_POLL_S = 5.0
_BAKE_T = [0.0]
def bake_poll(log=print):
    if not BAKE: return None
    t = time.time()
    if t - _BAKE_T[0] < BAKE_POLL_S: return None
    _BAKE_T[0] = t
    p_, t0, lvl = BAKE
    rc = p_.poll()
    if rc is None: return None
    last = ""
    try:
        with open(os.path.join(lvl, "navlearn_auto.log")) as f_: q_ = [s.strip() for s in f_.readlines()[-3:] if s.strip()]
        last = q_[-1] if q_ else ""
    except OSError: last = "(no navlearn_auto.log)"
    except Exception as e_: last = f"(navlearn_auto.log unreadable: {e_!r})"   # s8t369 review: any read error (bad bytes) still empties BAKE
    BAKE[:] = []
    log(f"NAVLEARN background bake finished: exit code {rc} after {t - t0:.0f} s - {last}" + (" (the next round loads the baked walking file)" if rc == 0 else ""))
    return rc

# ---- v54d: building routes (nav3d precomputed-graph links that stalled bots, per team -> geometry, so shared) and through-building 2D links
# (bf42brain NAV.link_bad: links a bot failed / looped in) were learned for one round only. Maps/<Level>/bld_learned.json: 'u,w' node pair /
# link index -> rounds in which it was blocked; >= LEARN_MIN rounds = blocked from the start of every later round. The file is tied to the
# size of nav_bld.bin / the link count of the walking file (a rebuilt map starts a fresh file).
def _bld_path(nav): return os.path.join(os.path.dirname(nav.path), "bld_learned.json")

def _sig(nav3d, nav):
    p = os.path.join(os.path.dirname(nav.path), "nav_bld.bin")
    try: sz = os.path.getsize(p) if getattr(nav3d, "pg", None) is not None else None
    except OSError: sz = None
    # v59z91 'rules' 2: lessons learned under the fixed 8 s segment timeout are dropped once on every map (s8t162 Market Garden: 56,212 links
    # blocked for good after 30 rounds, 54,402 of them on the Arnhem bridge deck - bots under way on 50 m segments 'timed out')
    return {"nav_bld_size": sz, "links": len(getattr(nav, "links", []) or []), "rules": 2}

SIG0 = []   # v59z221: the map files' signature this brain loaded - a map built again while the round runs (its learned data carried over by
#   tools/bldcarry.py) is not written over with the old graph's numbers at the round's end
def load_bld(nav3d, nav, log=print):
    SIG0[:] = [_sig(nav3d, nav)]
    try: d = json.load(open(_bld_path(nav)))
    except (OSError, ValueError): return 0, 0
    if d.get("sig") != _sig(nav3d, nav): log("NAVLEARN building routes: map files / learning rules changed since bld_learned.json - not applied (a fresh file is written at the round end)"); return 0, 0
    np_ = nl_ = 0
    for key, ev in (d.get("pblk") or {}).items():
        if ev >= LEARN_MIN:
            u, w = (int(v) for v in key.split(","))
            for t in (1, 2): nav3d.pblk.setdefault(t, set()).add((u, w))
            PRIOR_P.add((u, w)); np_ += 1
    for key, ev in (d.get("link_bad") or {}).items():
        if ev >= LEARN_MIN: nav.link_bad.add(int(key)); PRIOR_L.add(int(key)); nl_ += 1
    log(f"NAVLEARN start: {np_} building-route links and {nl_} through-building links blocked from earlier rounds")
    return np_, nl_

PRIOR_P, PRIOR_L = set(), set()   # entries applied at start (not counted again at the end of the round)

def save_bld(nav3d, nav, prior_p=PRIOR_P, prior_l=PRIOR_L):
    """count every link blocked THIS round once (links only carried over from earlier rounds are not counted again)"""
    fp = _bld_path(nav); sig = _sig(nav3d, nav)
    if SIG0 and SIG0[0] != sig: return fp, 0   # v59z221: built again during the round
    try: d = json.load(open(fp))
    except (OSError, ValueError): d = {}
    if d.get("sig") != sig: d = {}
    d["sig"] = sig; d["note"] = "v54d learned building links: 'u,w' / link index -> rounds blocked; >= 2 = blocked at start"
    P = d.setdefault("pblk", {}); L = d.setdefault("link_bad", {})
    cur_p = set().union(*[s for s in nav3d.pblk.values()]) if getattr(nav3d, "pblk", None) else set()
    rd_ = getattr(nav3d, "__dict__", {}).get("pblk_round") or {}   # s8t369 review N3RISE FIX (switch n3drisefix, empty when off): rise / men blocks are this round's only
    if rd_: cur_p = cur_p - set().union(*rd_.values())
    for u, w in cur_p - set(prior_p): k = f"{u},{w}"; P[k] = P.get(k, 0) + 1
    keep_ = set(nav.__dict__.get("keep_links") or ())   # v59z199: links through a breakable door (brainlib/breach.py) fail while it stands - never learned bad
    for li in set(getattr(nav, "link_bad", ())) - set(prior_l) - keep_: k = str(li); L[k] = L.get(k, 0) + 1
    json.dump(d, open(fp, "w"), indent=0); return fp, len(cur_p - set(prior_p))


# ---- v57: deep water in the walking map (tools/navwater.py) - patched in the background when the loaded file has no water layer
def water(nav, here, cur, log=print):
    import struct
    try:
        with open(nav.path, "rb") as fh: n = struct.unpack("<I", fh.read(4))[0]; meta = json.loads(fh.read(n))
    except (OSError, ValueError): return False
    wv_ = meta.get("water_ver") or 0
    # s8t366 review: a level with no map build (build.json - FACT [V review]: Stalingrad, Tobruk) never gets MAPGEN 28: version 3 (WADE COST) is
    # patched here too while switch wadecost is on; levels with a build get it from the build (no race with tools/mapbuild.py)
    try:
        from . import switches as _sw66a; wade_ = _sw66a.flag("wadecost", True)
    except Exception: wade_ = True
    if wv_ >= 2 and not (wade_ and wv_ < 3 and not os.path.exists(os.path.join(os.path.dirname(nav.path), "build.json"))): return False   # v58d: version 2 adds the 'deep' mask (tools/navwater.py WATER_VER)
    arcs = (cur or {}).get("archives") or []
    if not arcs: log("NAVWATER no level archives known - deep water stays out of the walking map"); return False
    try:
        fl = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([sys.executable, os.path.join(here, "tools", "navwater_auto.py"), os.path.dirname(nav.path)] + list(arcs), cwd=here, creationflags=fl,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e: log(f"NAVWATER background patch not started {e!r}"); return False
    if wv_ >= 2: log("NAVWATER the walking map has no wading cost yet (s8t366, no map build here) - patching it in the background (from the next round)"); return True
    log("NAVWATER the walking map has no deep-water layer yet - patching it in the background (swim routes from the next round)"); return True


# ---- v58o: steep ground in the walking map (tools/navslope.py) - patched in the background when the loaded file has no slope layer of the
# current version. s7t37 climb test: bots walk 36-38 deg at full speed; the game's infantry map blocks everything above its maxSlope (Cassino 30).
SLOPE_VER = 5   # = tools/navslope.py SLOPE_VER (v59y: enclosed flat areas keep the ring; v59w: no touching ring + links in metric fields; v59v: 40 deg + unreached flat ground behind walkable slopes; v58r: connected cells only)

def slope(nav, here, cur, log=print, water_started=False):
    import struct
    try:
        with open(nav.path, "rb") as fh: n = struct.unpack("<I", fh.read(4))[0]; meta = json.loads(fh.read(n))
    except (OSError, ValueError): return False
    si = meta.get("slope_info") or {}
    if (meta.get("slope_ver") or 0) >= SLOPE_VER:
        log(f"NAVSLOPE walking map has the slope layer v{meta.get('slope_ver')}: {si.get('cells')} cells open ({si.get('maxslope')}-{si.get('open_max_deg')} deg; {si.get('flat_opened', 0)} of them flat ground the game never reached)"); return False
    if (meta.get("water_ver") or 0) < 2 and not water_started: log("NAVSLOPE waits for the deep-water layer (next round)"); return False   # v59y: same start as the water job
    arcs = (cur or {}).get("archives") or []
    if not arcs: log("NAVSLOPE no level archives known - steep ground stays closed"); return False
    try:
        fl = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([sys.executable, os.path.join(here, "tools", "navslope_auto.py"), os.path.dirname(nav.path)] + list(arcs), cwd=here, creationflags=fl,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e: log(f"NAVSLOPE background patch not started {e!r}"); return False
    log("NAVSLOPE the walking map has no slope layer yet - patching it in the background (steep routes from the next round)"); return True
