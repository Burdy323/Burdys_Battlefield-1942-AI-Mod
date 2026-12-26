"""v55 (USER 2026-11-02: seamless on every map of every mod combination - no hand-set level). Which level and mod are running, found at brain
start instead of n3dpre.txt:
- MOD: the game's command line (DLL v102x puts GetCommandLineA in the brain's environment as BF42_GAMECMD) '+game <mod>' [U spelling the
  game uses after a mod switch - parsed case-insensitively]; none -> unknown, every mod's levels are candidates.
- LEVEL: the live control points (cps.py chain, EXE FACTS: [0x97D764] mgr, CP pointers in [mgr+0x108, mgr+0x10C), position at CP+0xA4;
  'cplist matched all 5 CPs to ControlPoints.con within 0.1 m') against every level's <mode>/ControlPoints.con in the game folder
  (Mods/*/Archives/bf1942/levels, base + patches, tools/gamefs.py; index cached in levels_index.json, rebuilt per changed archive).
  A level matches when every live CP has a file CP within MATCH_M (2D) and the counts are equal; several matches -> the running mod's chain
  first, then the base game.
- KEY (Maps/<key>/ folder): the level name when its archives come from Mods/bf1942 (keeps Maps/Tobruk, Maps/Stalingrad), else
  '<ModFolder>_<Level>'."""
import os, sys, json, re, struct, time
INDEX_VER = 2          # v59z88: 2 = control points read with 'beginrem' ... 'endrem' blocks removed (tools/gamefs.strip_blockrem)
LIVE_N = 0             # v59z88: control points the game reported at the last detect() (bf42brain: > 0 with no match = no fallback level)
MATCH_M = 3.0          # [D] live CP vs ControlPoints.con distance (the file matched within 0.1 m on Stalingrad)
MGR_PTR = 0x97D764
CURRENT = {}           # filled by detect(): key, level, mod, chain, archives (read by supplyauto / hazards / mapauto)

def _tools(here):
    t = os.path.join(here, "tools")
    if t not in sys.path: sys.path.insert(0, t)
    import gamefs
    return gamefs

def game_mod(cmd):
    m = re.search(r"\+game\s+\"?([^\s\"]+)", cmd or "", re.I)
    return m.group(1) if m else None

def _cp_positions(text):
    out, cur = [], None
    for line in text.decode("latin1", "replace").splitlines():
        p = line.split()
        if len(p) >= 2 and p[0].lower() == "object.create": cur = p[1]
        elif len(p) >= 2 and p[0].lower() == "object.absoluteposition" and cur:
            try: x, y, z = (float(v) for v in p[1].split("/")[:3]); out.append([round(x, 2), round(z, 2)])
            except ValueError: pass
            cur = None
    return out

ON_SLOW = None; INDEX_SLOW_S = 5.0   # s8t456 STARTWAIT (brainlib/startwait.py): called once when the levels take longer than this to read (the first start with a mod reads all of them)

def index(here, log=print):
    """{'<mod folder>|<level>': {'sig', 'archives', 'cps': {mode: [[x, z], ...]}}} for every level of every mod (cached)"""
    gf = _tools(here); root = os.path.dirname(here); fp = os.path.join(here, "levels_index.json")
    try: old_ = json.load(open(fp)); old = old_.get("levels", {}) if old_.get("ver") == INDEX_VER else {}   # v59z88: an index read before the block-comment fix is read again
    except (OSError, ValueError): old = {}
    mods = gf._ci(root, "Mods"); new = {}; n_read = 0; t0_ = time.time(); told_ = ON_SLOW is None
    for md in sorted(os.listdir(mods)) if mods else []:
        mdir = os.path.join(mods, md)
        if not os.path.isdir(mdir): continue
        for lvl, arcs in gf.all_levels([mdir]).items():
            k = f"{md}|{lvl}"; sg = gf.sig(arcs)
            if k in old and gf.sig_same(sg, old[k].get("sig")): new[k] = dict(old[k], archives=arcs, sig=sg); continue   # s8t345 sigsize: a time-zone date shift is no change (gamefs.sig_same); review: this PC's paths + dates (an index from another install / a moved game folder held absolute paths that do not exist here)
            if not told_ and time.time() - t0_ > INDEX_SLOW_S:
                told_ = True
                try: ON_SLOW("reading the levels of the installed mods (once)")
                except Exception as e: log(f"LEVEL index: on_slow failed {e!r}")
            cps = {}
            for f in arcs:
                try:
                    for name, b in gf.read_some(f, lambda n: n.endswith("/controlpoints.con")).items():
                        cps[name.split("/")[-2]] = _cp_positions(b)
                except Exception as e: log(f"LEVEL index: {os.path.basename(f)} unreadable {e!r}")
            new[k] = {"sig": sg, "archives": arcs, "cps": cps}; n_read += 1
    try: json.dump({"ver": INDEX_VER, "levels": new}, open(fp, "w"))
    except OSError: pass
    log(f"LEVEL index: {len(new)} levels in the game folder ({n_read} read now, {len(new) - n_read} cached)")
    return new

def live_cps(ctx, timeout=20.0):
    """[(x, z)] of the running round's control points (empty if the game gave none within timeout)"""
    st = {"ptrs": None, "pos": {}, "n": None}
    def on(data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        tag, raw = p[1], bytes.fromhex(p[3])
        if tag == "LV0":
            mgr = struct.unpack_from("<I", raw, 0)[0]
            if mgr: ctx.send(f"peek LV1 {mgr + 0x108:#x} 8")
        elif tag == "LV1":
            b0, b1 = struct.unpack_from("<II", raw, 0); n = (b1 - b0) // 4 if b1 >= b0 else 0
            if 0 < n <= 64: st["n"] = n; ctx.send(f"peek LV2 {b0:#x} {4 * n:x}")
        elif tag == "LV2":
            st["ptrs"] = [struct.unpack_from("<I", raw, 4 * k)[0] for k in range(len(raw) // 4)]
            for k, a in enumerate(st["ptrs"]):
                if a: ctx.send(f"peek LV3_{k} {a + 0xA4:#x} c")
        elif tag.startswith("LV3_"):
            x, y, z = struct.unpack_from("<3f", raw, 0); st["pos"][int(tag[4:])] = (x, z)
    ctx.on("peek LV", on)
    t_end = time.time() + timeout; t_ask = 0.0
    while time.time() < t_end:
        if st["n"] and len(st["pos"]) >= st["n"]: break
        if time.time() - t_ask > 2.0: t_ask = time.time(); st["pos"].clear(); ctx.send(f"peek LV0 {MGR_PTR:#x} 4")
        ctx.pump(time.time() + 0.2)
    return [st["pos"][k] for k in sorted(st["pos"])]

def match(idx, live, chain_names=None):
    """-> list of (key, mode, n) candidates, best first"""
    out = []
    if not live: return out
    extra = {}
    for k, rec in idx.items():
        for mode, P in (rec.get("cps") or {}).items():
            # v59z88: the file may list MORE points than the game runs (a script switch the reader does not follow) - every live point must be
            # in the file, 2+ live points, and at least half of the file's points live; the same number of points always ranks first
            if len(P) < len(live) or (len(P) != len(live) and (len(live) < 2 or 2 * len(live) < len(P))): continue
            if all(any((px - x) ** 2 + (pz - z) ** 2 <= MATCH_M ** 2 for px, pz in P) for x, z in live): out.append((k, mode)); extra[(k, mode)] = len(P) - len(live)
    pri = [c.lower() for c in (chain_names or [])]
    def rank(c):
        md = c[0].split("|")[0].lower()
        return (extra.get(c, 0), pri.index(md) if md in pri else len(pri) + (0 if md == "bf1942" else 1), 0 if c[1].lower() == "singleplayer" else 1)
    return sorted(set(out), key=rank)

def key_of(mod_folder, level): return level if mod_folder.lower() == "bf1942" else f"{mod_folder}_{level}"

# s8t371 NO-FLAG LEVELS (USER 2026-12-08: make the bots play Coral Sea. FACT [V scratchpad t371]: Coral_Sea has no ControlPoints.con in any mode, so
# the game reports no control point and match() never finds it - the brain stepped aside as 'no level'). RULE [D]: when the game reports NO point,
# the levels whose files place no point in any mode are tried by their VEHICLES: a 'vehs' list of the whole map against each such level's
# ObjectSpawns spawners - a live vehicle within VMATCH_M of a spawner of that level whose templates hold its name counts; the level with the most
# (at least VMATCH_MIN) wins, its mode = the mode folder holding most of the matched spawners. A level with points never matches this way.
# Switch vdetect (0 = as before).
VMATCH_M, VMATCH_MIN = 25.0, 2
try:
    from . import switches as _sw371; VDETECT_ON = _sw371.flag("vdetect", True)
except Exception: VDETECT_ON = True

# s8t413 SPAWNDELAY (USER 2026-12-10: 'Can you find this out [whether / how fast a destroyed AA gun respawns] so you know this from map to map?'.
# FACTS [V EoD Battle_of_Britain.rfa conquest/ObjectSpawnTemplates.con]: 'ObjectTemplate.create ObjectSpawner AlliesAASpawner' ->
# setObjectTemplate 1/2 aa_allies, MinSpawnDelay 5, MaxSpawnDelay 10, SpawnDelayAtStart 0, TimeToLive 45, Distance 40 - a destroyed AA gun is back
# (empty) 5-10 s later; other levels write 'SpawnDelay N' (one value).) RULE: spawn_delays() reads the running level's ObjectSpawnTemplates
# (CURRENT archives, every mode folder, the running mode last = wins) -> {object template: min / max respawn s, delay at start, TimeToLive,
# spawners}; cached per level and mode, logged once ('SPAWNDELAY'). No switch (data only; its users have theirs).
_SPAWN_DELAYS = {}
def _spawn_templates(txt):
    """ObjectSpawnTemplates text -> {spawner: dict(tpls=set, min, max, delay, start, ttl)}"""
    S, cur, rem = {}, None, False
    for raw in txt.replace("\r", "").split("\n"):
        p = raw.strip().split()
        if not p: continue
        c = p[0].lower()
        if c == "beginrem": rem = True; continue
        if c == "endrem": rem = False; continue
        if rem or c == "rem": continue
        if c == "objecttemplate.create" and len(p) >= 3: cur = S.setdefault(p[2].lower(), dict(tpls=set())) if p[1].lower() == "objectspawner" else None; continue
        if c == "objecttemplate.active" and len(p) >= 2: cur = S.get(p[1].lower()); continue
        if cur is None or len(p) < 2: continue
        if c == "objecttemplate.setobjecttemplate" and len(p) >= 3: cur["tpls"].add(p[2].lower()); continue
        k = {"objecttemplate.minspawndelay": "min", "objecttemplate.maxspawndelay": "max", "objecttemplate.spawndelay": "delay",
             "objecttemplate.spawndelayatstart": "start", "objecttemplate.timetolive": "ttl"}.get(c)
        if k:
            try: cur[k] = float(p[1])
            except ValueError: pass
    return S

def spawn_delays(log=print):
    """s8t413 SPAWNDELAY -> {object template (lower case): dict(min, max, start, ttl, n)} for the running level (rules above), {} when unknown"""
    key = (CURRENT.get("key"), CURRENT.get("mode"))
    if key in _SPAWN_DELAYS: return _SPAWN_DELAYS[key]
    out = {}
    try:
        import os as _os, sys as _sys
        tl_ = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "tools")   # rfa / lzo readers (supplyauto.level_texts does the same)
        if tl_ not in _sys.path: _sys.path.insert(0, tl_)
        from .breach import _spawn_texts
        tx = _spawn_texts(CURRENT.get("archives") or [])
        modes = [m for m in ("coop", "conquest", "singleplayer") if m != CURRENT.get("mode")] + ([CURRENT["mode"]] if CURRENT.get("mode") else [])
        for md in modes:
            S = _spawn_templates(tx.get(f"{md}/objectspawntemplates.con") or "")
            if not S: continue
            new = {}
            for s in S.values():
                mn = s.get("min", s.get("delay")); mx = s.get("max", s.get("delay", mn))
                for tp in s["tpls"]:
                    o = new.get(tp)
                    new[tp] = dict(min=mn if o is None or o["min"] is None or (mn is not None and mn < o["min"]) else o["min"],
                                   max=mx if o is None or o["max"] is None or (mx is not None and mx > o["max"]) else o["max"],
                                   start=s.get("start"), ttl=s.get("ttl"), n=(o["n"] if o else 0) + 1, mode=md)
            out.update(new)
    except Exception as e_: log(f"SPAWNDELAY {CURRENT.get('level')}: spawner templates unreadable {e_!r}")
    _SPAWN_DELAYS[key] = out
    if out:
        f_ = lambda d: "?" if d["min"] is None else (f"{d['min']:.0f}" if d["min"] == d["max"] else f"{d['min']:.0f}-{d['max']:.0f}")
        log(f"SPAWNDELAY {CURRENT.get('level')} ({len(out)} templates): " + ", ".join(f"{k} {f_(d)} s" for k, d in sorted(out.items())[:40]))
    return out

def _spawner_layout(gf, arcs):
    """-> [(x, z, {template names, lower case}, mode folder)] of every spawner in a level's ObjectSpawns files (any mode)"""
    tpl, out = {}, []
    want = lambda n: n.endswith("/objectspawntemplates.con") or n.endswith("/objectspawns.con")
    texts = {}
    for f in arcs:
        try: texts.update(gf.read_some(f, want))
        except Exception: continue
    for name, b in texts.items():
        if not name.endswith("templates.con"): continue
        cur = None
        for line in b.decode("latin1", "replace").splitlines():
            p = line.split()
            if len(p) >= 3 and p[0].lower() == "objecttemplate.create": cur = p[2].lower() if p[1].lower() == "objectspawner" else None
            elif len(p) >= 3 and cur and p[0].lower() == "objecttemplate.setobjecttemplate": tpl.setdefault(cur, set()).add(p[2].lower())
    for name, b in texts.items():
        if name.endswith("templates.con"): continue
        md = name.split("/")[-2]; cur = None
        for line in b.decode("latin1", "replace").splitlines():
            p = line.split()
            if len(p) >= 2 and p[0].lower() == "object.create": cur = p[1].lower()
            elif len(p) >= 2 and cur and p[0].lower() == "object.absoluteposition":
                try: x, _y, z = (float(v) for v in p[1].split("/")[:3]); out.append((x, z, tpl.get(cur, set()), md))
                except ValueError: pass
                cur = None
    return out

def detect_vehicles(ctx, here, idx, gf, log=print, timeout=12.0):
    """-> (key, mode) of the no-flag level whose spawners hold the live vehicles (rule NO-FLAG LEVELS), else None"""
    cands = [k for k, rec in idx.items() if not any((rec.get("cps") or {}).values())]
    if not cands: return None
    st = {"rows": [], "got": False, "done": False}
    def on(d):
        if st["done"] or st["got"]: return
        for line in d.splitlines():
            p = line.split()
            if len(p) >= 6 and p[0] == "V":
                try: st["rows"].append((p[2].lower(), float(p[3]), float(p[5])))
                except ValueError: pass
        if "entries=" in d: st["got"] = True
    ctx.on("vehs ", on)
    t_end = time.time() + timeout; t_ask = 0.0
    while time.time() < t_end and not st["got"]:
        if time.time() - t_ask > 3.0: t_ask = time.time(); st["rows"].clear(); ctx.send("vehs 2048 2048 3000")
        ctx.pump(time.time() + 0.2)
    st["done"] = True; rows = list(st["rows"])
    try: ctx.handlers.remove(("vehs ", on)); ctx.__dict__.pop("_disp", None)   # the first matching handler takes a reply: vehicles.py's 'vehs ' must get them later
    except (AttributeError, ValueError): pass
    if not rows: log(f"LEVEL vehicle match: no vehicle list ({len(cands)} levels without control points)"); return None
    best = None
    for k in cands:
        lay = _spawner_layout(gf, idx[k].get("archives") or [])
        if not lay: continue
        n, modes = 0, {}
        for nm, x, z in rows:
            hit = [s for s in lay if nm in s[2] and (s[0] - x) ** 2 + (s[1] - z) ** 2 <= VMATCH_M ** 2]
            if hit: n += 1; modes[hit[0][3]] = modes.get(hit[0][3], 0) + 1
        if n >= VMATCH_MIN and (best is None or n > best[0]): best = (n, k, max(modes, key=modes.get))
    log(f"LEVEL vehicle match: {len(rows)} live vehicles vs {len(cands)} levels without control points -> " + (f"{best[1]} ({best[0]} vehicles at its spawners, mode {best[2]})" if best else "none"))
    return (best[1], best[2]) if best else None

def detect(ctx, here, log=print):
    """-> CURRENT dict (key, level, mod, chain, archives, how) or {} when the level could not be found"""
    gf = _tools(here); root = os.path.dirname(here)
    cmd = os.environ.get("BF42_GAMECMD", ""); mod = game_mod(cmd)
    chain = gf.mod_chain(root, mod) if mod else []
    log(f"LEVEL game command line {cmd!r} -> mod {mod or 'unknown'} chain {[os.path.basename(c) for c in chain]}")
    t0 = time.time(); idx = index(here, log); live = live_cps(ctx)
    log(f"LEVEL live control points ({len(live)}): {[(round(x), round(z)) for x, z in live]} ({time.time() - t0:.1f} s)")
    global LIVE_N; LIVE_N = len(live)
    cands = match(idx, live, [os.path.basename(c) for c in chain])
    if not cands and not live and VDETECT_ON:   # s8t371 NO-FLAG LEVELS (rule at VDETECT_ON)
        try: vd_ = detect_vehicles(ctx, here, idx, gf, log)
        except Exception as e_: vd_ = None; log(f"LEVEL vehicle match failed {e_!r}")
        if vd_: cands = [vd_]
    if not cands: log("LEVEL no level in the game folder matches the live control points"); return {}
    k, mode = cands[0]; mfold, lvl = k.split("|", 1)
    if not chain: mod = mfold; chain = gf.mod_chain(root, mfold)
    # s8t347 (rule at TIED below): the modes of this level whose points are the live ones just as well - the points cannot tell them apart
    P_ = idx[k].get("cps") or {}
    tied = [c[1] for c in cands if c[0] == k and len(P_.get(c[1]) or []) == len(P_.get(mode) or [])] if CPM_ON else [mode]
    how_t = ""
    if len(tied) > 1:
        sm_ = seen_mode(here, key_of(mfold, lvl))
        if sm_ and sm_.get("mode") in tied and sm_["mode"] != mode:
            how_t = f"; the modes {tied} place the same points - {sm_['mode']} as the vehicles showed it on {sm_.get('when', '?')} (Maps/{key_of(mfold, lvl)}/mode_seen.json)"; mode = sm_["mode"]
        else: how_t = f"; the modes {tied} place the same points - {mode} " + ("as the vehicles showed it last time" if sm_ and sm_.get("mode") == mode else "for now") + " (brainlib/modecheck.py tells them apart by the vehicles)"
    CURRENT.clear(); CURRENT.update(key=key_of(mfold, lvl), level=lvl, mod=mod or mfold, mod_folder=mfold, chain=chain, archives=idx[k]["archives"], mode=mode,
                                   live=[(round(x, 2), round(z, 2)) for x, z in live], tied=tied,
                                   how=f"{len(live)} live CPs = {mode}/ControlPoints.con" + (f" (other matching levels: {_others})" if (_others := sorted({c[0] for c in cands} - {k})) else "") + how_t)
    log(f"LEVEL {CURRENT['level']} (mod folder {mfold}, data folder Maps/{CURRENT['key']}): {CURRENT['how']}")
    try: spawn_delays(log)   # s8t413 SPAWNDELAY: respawn times of this level's spawners, logged once
    except Exception as e_: log(f"SPAWNDELAY failed {e_!r}")
    return CURRENT

# s8t347 (USER 2026-12-05, step 5 of BF42AI_review_of_DISCUSS_WITH_BURD.md: 'make sure that the map data comes from the appropriate game mode (i.e. any
# differences between Conquest and Coop such as the flags)'). The map build now holds the points / gun spawners / vehicle spawners of EVERY game mode
# (tools/cpmodes.py, MAPGEN 27), each tagged with its modes. RULES [D]:
#   - ROUND POINTS: the points of this round are the map data's points within MATCH_M of a point the game reports (CURRENT['live'], read by detect):
#     Nav.keep_cps drops the others (bf42brain at load), mode_view does the same to vehicles.json. No live points (a game that reports none) -> the
#     points tagged with the running mode; no tags (data built before s8t347) -> every point, as before.
#   - MODE DATA: vehicles.json 'cp_by_mode' (team / radius / capturable / only-team as the running mode's templates say), the running mode's vehicle
#     spawners (crew.mode_spawns) and gun spawners (in_mode: guns.json 'modes').
#   - TIED: when two modes place the very same points, the live points cannot tell them apart (match ranks co-op first). Maps/<key>/mode_seen.json,
#     written by brainlib/modecheck.py from where the game's vehicles stand, picks the mode the round showed last time; a new verdict that is not
#     the loaded mode hands over to a fresh brain.
# Switch 'cpmodes' (0 = none of this: every point, co-op first, as before).
try:
    from . import switches as _sw347; CPM_ON = _sw347.flag("cpmodes", True)
except Exception: CPM_ON = True

def seen_mode(here, key):
    """Maps/<key>/mode_seen.json (brainlib/modecheck.py) -> dict or None"""
    try:
        d = json.load(open(os.path.join(here, "Maps", key, "mode_seen.json")))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError): return None

def active_cps(cps_xz, cp_modes=None):
    """{name: (x, z)} of a map's points -> the names of this round's points (rule ROUND POINTS above)"""
    if not CPM_ON or not cps_xz: return set(cps_xz or ())
    live = CURRENT.get("live") or []
    if live:
        keep = {n for n, p in cps_xz.items() if any((p[0] - x) ** 2 + (p[1] - z) ** 2 <= MATCH_M ** 2 for x, z in live)}
        if keep: return keep
    m = (CURRENT.get("mode") or "").lower()
    if m and cp_modes:
        keep = {n for n in cps_xz if m in [str(q).lower() for q in (cp_modes.get(n) or [])]}
        if keep: return keep
    return set(cps_xz)

CP_KEYS = ("cp_radius", "cp_team", "cp_capturable", "cp_only_team")
def mode_view(d):
    """vehicles.json dict as this round sees it (a new dict; the file's dict unchanged): 'cps' and the CP_KEYS only for this round's points, the
    running mode's values ('cp_by_mode') over the first mode's"""
    if not CPM_ON or not isinstance(d, dict) or not d.get("cps"): return d
    try:
        names = active_cps({n: (p[0], p[2]) for n, p in d["cps"].items()}, d.get("cp_modes"))
        bm = (d.get("cp_by_mode") or {}).get((CURRENT.get("mode") or "").lower()) or {}
        out = dict(d); out["cps"] = {n: p for n, p in d["cps"].items() if n in names}
        for k in CP_KEYS:
            if k not in d and k not in bm: continue
            src = dict(d.get(k) or {}); src.update(bm.get(k) or {})
            out[k] = {n: v for n, v in src.items() if n in names}
        if d.get("tank_routes"):   # s8t347 (review): a tank route only from a spawner this mode places ('modes', vehmap) to a point of this round
            out["tank_routes"] = [r for r in d["tank_routes"] if not isinstance(r, dict) or (in_mode(r) and r.get("to") in (None, *names)
                                  and (not r.get("cp") or r["cp"] in names))]
        return out
    except (TypeError, ValueError, KeyError, IndexError): return d

def in_mode(rec):
    """a record of the map data with 'modes' (guns.json spawner) placed by the running mode? (no 'modes' / mode unknown / switch off -> True)"""
    ms = rec.get("modes") if isinstance(rec, dict) else None
    m = (CURRENT.get("mode") or "").lower()
    return not CPM_ON or not ms or not m or m in [str(q).lower() for q in ms]

def data_path(here, base):
    """v56: game-wide data of the running mod - <base>_<mod>.json (tools/modgen.py) when it exists, else the base game's <base>_bf1942.json"""
    mod = CURRENT.get("mod")
    if mod and mod.lower() != "bf1942":
        p = os.path.join(here, f"{base}_{mod}.json")
        if os.path.exists(p): return p
    return os.path.join(here, f"{base}_bf1942.json")

def _ensure_once(here, log=print, timeout=300):
    """v56 (switch modgenbg 0): run tools/modgen.py for the running mod (not the base game: its files are the checked hand builds) - it returns at once when the
    files are up to date with the installed archives"""
    import subprocess
    mod = CURRENT.get("mod")
    if not mod or mod.lower() == "bf1942": return True
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, os.path.join(here, "tools", "modgen.py"), os.path.dirname(here), mod], cwd=here, timeout=timeout,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ok = r.returncode == 0 and all(os.path.exists(os.path.join(here, f"{b}_{mod}.json")) for b in ("vehicles", "weapons", "guns"))
    except Exception as e: log(f"MODGEN {mod} failed to run {e!r}"); return False
    log(f"MODGEN {mod}: {'ok' if ok else 'FAILED (modwork/' + mod + '/modgen.log, modgen_crash.log)'} in {time.time() - t0:.1f} s - game data "
        + ("vehicles / weapons / guns_" + mod + ".json" if ok else "falls back to the base game's files"))
    return ok

# s8t456 MODGENBG (USER 2026-12-17: an FHSW player on release 0.1 got kits_FHSW.json but no vehicles_ / weapons_ / guns_FHSW.json; 'Fix all three'). FACTS [V]: modgen writes its three
# files at its end; the brain ended it after 300 s at every start (subprocess timeout) and the next start began from nothing - FH alone takes 74-100 s on the user's PC, so a slow PC
# with a bigger mod never got them and its bots played with the base game's vehicles and weapons. RULES [D]: modgen starts as soon as the mod is known (beside the map build), detached
# and below normal priority; the brain waits MOD_WAIT_S for it, then plays with the files there are while it goes on - also after the game has closed; when it is done a fresh brain
# takes over at the next round start (reload.mod_due). Switch modgenbg (0 = as before: ended after 300 s).
MOD_WAIT_S, MOD_SLOW_S = 300.0, 6.0   # longest wait at the start / modgen not back by then = it makes the files (the check 'up to date' takes ~1 s)
RC_BUSY = 3                           # tools/modgen.py: another modgen of this mod is at work
_MODP = {}                            # mod -> (Popen, start time)

def _bg_on():
    try: from . import switches as _sw; return _sw.flag("modgenbg", True)
    except Exception: return True

def _mod_files(here, mod): return all(os.path.exists(os.path.join(here, f"{b}_{mod}.json")) for b in ("vehicles", "weapons", "guns"))

def mod_lock(here, mod):
    """a modgen of this mod is at work"""
    try: return _tools(here).lock_held(os.path.join(here, "modwork", mod, "modgen.lock"))
    except Exception: return False

def mod_start(here, log=print):
    """start modgen for the running mod without waiting -> True when started (the base game's files are the checked hand builds)"""
    import subprocess
    mod = CURRENT.get("mod")
    if not mod or mod.lower() == "bf1942" or not _bg_on(): return False
    fl = 0
    if os.name == "nt": fl = 0x08000000 | 0x00000200 | 0x00004000   # CREATE_NO_WINDOW (its own steps inherit the hidden console) | NEW_PROCESS_GROUP | BELOW_NORMAL
    try: _MODP[mod] = (subprocess.Popen([sys.executable, os.path.join(here, "tools", "modgen.py"), os.path.dirname(here), mod], cwd=here, creationflags=fl, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=(os.name != "nt")), time.time())
    except Exception as e: log(f"MODGEN {mod} failed to run {e!r}"); return False
    return True

def ensure_mod_data(here, log=print, tick=None, on_slow=None, wait=MOD_WAIT_S):
    """v56 / s8t456: the running mod's data made or checked -> True / False (failed) / "busy" (still being made: it goes on in the background) / "quit".
    tick(s): lets s seconds pass, true = stop waiting; on_slow(): called once when it is making files"""
    if not _bg_on(): return _ensure_once(here, log)
    mod = CURRENT.get("mod")
    if not mod or mod.lower() == "bf1942": return True
    if mod not in _MODP and not mod_start(here, log): return False
    t0 = time.time(); told = False; tick = tick or (lambda s: time.sleep(s))
    while True:
        p, ts = _MODP[mod]; rc = p.poll()
        if rc == RC_BUSY and not mod_lock(here, mod):   # the other one is done: check its files
            if not mod_start(here, log): return False
            continue
        if rc is not None and rc != RC_BUSY: break
        if not told and time.time() - ts > MOD_SLOW_S:
            told = True; log(f"MODGEN {mod}: the mod's data is being made (modwork/{mod}/modgen.log)")
            if on_slow: on_slow()
        if time.time() - t0 > wait:
            log(f"MODGEN {mod}: not ready after {time.time() - ts:.0f} s - it goes on in the background; this brain plays with " + (f"the older vehicles / weapons / guns_{mod}.json" if _mod_files(here, mod) else "the base game's files"))
            return "busy"
        if tick(0.1 if time.time() - t0 < 3.0 else 1.0): return "quit"
    ok = rc == 0 and _mod_files(here, mod)
    log(f"MODGEN {mod}: {'ok' if ok else 'FAILED (modwork/' + mod + '/modgen.log, modgen_crash.log)'} in {time.time() - ts:.1f} s - game data "
        + ("vehicles / weapons / guns_" + mod + ".json" if ok else "falls back to the base game's files"))
    return ok
