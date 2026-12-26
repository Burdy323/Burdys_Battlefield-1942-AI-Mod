"""v54d (USER 2026-11-02: everything related to bot behaviour must be applied automatically every time a new round starts, without asking).
Infantry route learning: nav.learn() blocks cells where stuck bots' probes hit objects, nav.save_learned() merges them into
Maps/<Level>/learned_blocks.json at brain stop ('x,z' 1 m cell -> stuck events). Until v54c those cells only reached the walking map when
tools/navlearn.py was run by hand. Now at brain start:
1. cells with >= LEARN_MIN events (tools/navlearn.py rule [D]: one event can be a soldier / vehicle, two = a wall) are blocked in the loaded
   map at once (the same in-memory blocking nav.learn() does mid-round: waypoint line-of-sight checks avoid them; the walking-cost fields of
   this round stay as loaded);
2. if any of them was still open in the file, tools/navlearn_auto.py is started in the background (below-normal priority, no window) to
   rebuild the walking-cost fields with them; the next round loads the baked file."""
import os, sys, json, math, subprocess, time, zlib
from . import navfile   # s8t501 NAVPACK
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
    try: navrules.fence_purge(lvl, log)   # s8t498: once per map, as above
    except Exception as e: log(f"NAVRULES fence purge failed: {e!r}")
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
    try:   # s8t498 FENCES: the borders the geometry closed between open cells
        f_, g_ = navrules.geo_fences(lvl)
        if f_ or nav.fdrop: log(f"FENCES {nav.set_fences(f_, g_)} borders between open cells nobody can cross (geo_walls.json ver 5), {len(nav.fgy)} cells beside them with their ground height")
    except Exception as e: log(f"FENCES failed: {e!r}")
    try:   # s8t510 SWIMFENCE
        n_ = nav.swim_fresh()
        if n_: log(f"SWIMFENCE {n_} bad banks forgotten: learned while swimmers were sent through walls")
    except Exception as e: log(f"SWIMFENCE failed: {e!r}")
    try: from . import climbout; climbout.at_start(nav, lvl, log)   # s8t510 CLIMBOUT (before GEOSHUT: a way out stays open)
    except Exception as e: log(f"CLIMBOUT failed: {e!r}")
    try: from . import geostep; geostep.at_start(nav, lvl, log)   # s8t510 GEOSHUT
    except Exception as e: log(f"GEOSHUT failed: {e!r}")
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
    return {"nav_bld_size": sz, "links": getattr(nav, "links_base", None) or len(getattr(nav, "links", []) or []), "rules": 2}   # s8t474: the map's own links (UNDERWAY passages follow them)

# s8t509 WALLRETRY. FACT [V Maps/*/bld_learned.json]: 2,988 building links and 557 passages were closed for good, every one after failing in just 2 rounds, however far apart - a closed link is never walked again, so nothing could open it (Amiens 298 + 180; one stuck
# comrade in a doorway is enough for a failure). RULE [D] (switch wallretry), counted in rounds of FULL_S or more: an entry with one failure and no second one within RETRY_R rounds is forgotten; a closed one is tried again after RETRY_R rounds, then after twice as
# many each time it fails again (up to 8 x). Old entries start at staggered ages. What the still-watchdog closes is for the round only (it closes every link near a man who stands, whether it failed or not).
RETRY_R, FULL_S = 10, 300.0
try:
    from . import switches as _sw509; RETRY_ON = _sw509.flag("wallretry", True)
except Exception: RETRY_ON = True
LOAD_T = [0.0]
def age_bld(d, fresh, start=True):
    """one round older: d = the file's dict (pblk / link_bad / age), fresh = keys ('p:..' / 'l:..') that failed this round -> (closed ones to try again, single failures forgotten)"""
    G = d.setdefault("age", {}); back = gone = 0
    for t, T in (("p:", d.get("pblk") or {}), ("l:", d.get("link_bad") or {})):
        for k in list(T):
            a = G.get(t + k)
            if a is None: a = G[t + k] = [0 if t + k in fresh else zlib.crc32((t + k).encode()) % RETRY_R, 0]
            if t + k in fresh: a[0] = 0; continue
            a[0] += 1
            if T[k] >= LEARN_MIN:
                if a[0] >= RETRY_R * 2 ** min(3, a[1]): T[k] = LEARN_MIN - 1; a[0] = 0; a[1] += 1; back += 1
            elif a[0] >= RETRY_R: del T[k]; gone += 1; G[t + k] = [0, a[1]] if a[1] else G.pop(t + k) and None
    for k in [k for k, a in G.items() if a is None or (k[2:] not in (d.get("pblk") if k[0] == "p" else d.get("link_bad")) and not a[1])]: del G[k]
    return back, gone
SIG0 = []   # v59z221: the map files' signature this brain loaded - a map built again while the round runs (its learned data carried over by
#   tools/bldcarry.py) is not written over with the old graph's numbers at the round's end
def load_bld(nav3d, nav, log=print):
    SIG0[:] = [_sig(nav3d, nav)]; LOAD_T[0] = time.time()
    try: d = json.load(open(_bld_path(nav)))
    except (OSError, ValueError): return 0, 0
    if d.get("sig") != _sig(nav3d, nav):
        d = rescue_bld(d, _sig(nav3d, nav), nav, log)
        if d is None: log("NAVLEARN building routes: map files / learning rules changed since bld_learned.json - not applied (a fresh file is written at the round end)"); return 0, 0
        try: json.dump(d, open(_bld_path(nav), "w"), indent=0)
        except OSError: pass
    np_ = nl_ = 0
    for key, ev in (d.get("pblk") or {}).items():
        if ev >= LEARN_MIN:
            u, w = (int(v) for v in key.split(","))
            for t in (1, 2): nav3d.pblk.setdefault(t, set()).add((u, w))
            PRIOR_P.add((u, w)); np_ += 1
    for key, ev in (d.get("link_bad") or {}).items():
        if ev >= LEARN_MIN:
            lb_ = getattr(nav, "links_base", None)
            if lb_ is not None and int(key) >= lb_ and (int(key) >= len(nav.links) or list(link_at(nav, int(key))) != list((d.get("link_at") or {}).get(key) or [])): continue   # s8t474 UNDERWAY: a passage under a deck - the same one only
            nav.link_bad.add(int(key)); PRIOR_L.add(int(key)); nl_ += 1
    log(f"NAVLEARN start: {np_} building-route links and {nl_} through-building links blocked from earlier rounds")
    if np_ and hasattr(nav3d, "unseal"):   # s8t459 LEARNSEAL (rules at nav3d.LEARNSEAL_ON): none of them may seal a building
        try:
            nd_ = nav3d.unseal(log=log)
            if nd_: PRIOR_P.difference_update(nav3d.unsealed); log(f"NAVLEARN start: {nd_} of them dropped again - they shut men in (LEARNSEAL)")
        except Exception as e_: log(f"NAVLEARN unseal failed {e_!r}")
    return np_, nl_

LINK_AT_M = 2.0   # [D] s8t441
def link_at(nav, li):
    """s8t441: the two end cells of through-building link li in world coordinates [x1, z1, x2, z2]"""
    l = nav.links[li]; return [nav.x0 + l[0] % nav.w, nav.z0 + l[0] // nav.w, nav.x0 + l[1] % nav.w, nav.z0 + l[1] // nav.w]
def rescue_bld(d, sig, nav, log=print):
    """s8t441 (USER 'learned from so the same mistakes aren't made again'; FACT [V Essen s8t440]: 40 false links dropped -> the link count in the signature changed and
    every learned building route of the map was thrown away): same building map, other link list -> node pairs stay, links are found again by their place"""
    s0 = d.get("sig") or {}
    if s0.get("nav_bld_size") != sig["nav_bld_size"] or s0.get("rules") != sig["rules"] or sig["nav_bld_size"] is None: return None
    at = d.get("link_at") or {}; L = {}; P = {}; old = d.get("link_bad") or {}
    for key, ev in old.items():
        a = at.get(key); best = None
        if not a: continue
        for li in range(len(nav.links)):
            b = link_at(nav, li)
            for c in (b, b[2:] + b[:2]):
                e = max(math.hypot(a[0] - c[0], a[1] - c[1]), math.hypot(a[2] - c[2], a[3] - c[3]))
                if e <= LINK_AT_M and (best is None or e < best[0]): best = (e, li, b)
        if best: L[str(best[1])] = max(ev, L.get(str(best[1]), 0)); P[str(best[1])] = best[2]
    log(f"NAVLEARN building routes: the list of building links changed - {len(d.get('pblk') or {})} learned node pairs kept, {len(L)} of {len(old)} learned links found again")
    return dict(d, sig=sig, link_bad=L, link_at=P)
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
    for u, w in (getattr(nav3d, "unsealed", None) or ()): P.pop(f"{u},{w}", None)   # s8t459 LEARNSEAL: dropped for good
    keep_ = set(nav.__dict__.get("keep_links") or ())   # v59z199: links through a breakable door (brainlib/breach.py) fail while it stands - never learned bad
    sure_ = getattr(nav, "link_sure", None) or ()   # s8t441 SWIMLINK: no man can use it (bf42brain swim_link) - blocked from the next round on
    if RETRY_ON: keep_ |= set(nav.__dict__.get("wd_links") or ()) - set(sure_)   # s8t509: closed by the still-watchdog, not by a failure
    bad_ = {li for li in getattr(nav, "link_bad", ()) if li >= 0}   # s8t510: the closed sides are oneway.py's
    fresh = {f"p:{u},{w}" for u, w in cur_p - set(prior_p)} | {f"l:{li}" for li in bad_ - set(prior_l) - keep_}
    for li in bad_ - set(prior_l) - keep_: k = str(li); L[k] = max(L.get(k, 0) + 1, LEARN_MIN if li in sure_ else 0)
    at_ = d.setdefault("link_at", {})
    for k in L:
        if k not in at_ and int(k) < len(nav.links): at_[k] = link_at(nav, int(k))   # s8t441: the place, for a rebuilt map (rescue_bld)
    if RETRY_ON and time.time() - LOAD_T[0] >= FULL_S: d["retry"] = age_bld(d, fresh)
    json.dump(d, open(fp, "w"), indent=0); return fp, len(cur_p - set(prior_p))


# ---- v57: deep water in the walking map (tools/navwater.py) - patched in the background when the loaded file has no water layer
def water(nav, here, cur, log=print):
    import struct
    try:
        with navfile.opened(nav.path) as fh: n = struct.unpack("<I", fh.read(4))[0]; meta = json.loads(fh.read(n))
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
        with navfile.opened(nav.path) as fh: n = struct.unpack("<I", fh.read(4))[0]; meta = json.loads(fh.read(n))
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
