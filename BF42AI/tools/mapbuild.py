"""v55 (USER 2026-11-02: "make it automatically run for every new map the user plays ... seamless between every possible mod combination ...
automatically generating the necessary data when the user loads a new map or a new map on a new mod"). Builds Maps/<key>/ for one level of
one mod chain with the same tools and rules as the hand builds of Stalingrad / Tobruk (REFERENCE 7.4, 9 'Tobruk map pipeline'):
  stage FAST (what a round needs): map.json (mapinfo), nav_<key>_nolinks.bin + nav_<key>.bin (buildnav3; the copy gets building links in
    stage SLOW), vnav.bin (vnavgen), vehicles.json (vehmap), guns.json (guns.py; its game-wide output stays in the work folder);
    supply points and barbed wire are added by the brain at start (supplyauto / hazards);
  stage SLOW (building interiors): survey -> worldnav -> navpack -> navclear -> navbridge -> navstep -> spotgen, then bldlinks
    (nav_<key>.bin with through-building links). Order as REFERENCE 7.4 (navstep after navbridge).
Inputs come only from the game folder: the level's archives (base + patches), the chain's objects*.rfa + standardMesh*.rfa (plus the level's
own archives - custom maps ship their objects inside), Init/Terrain.con worldSize / yScale -> BF_WORLD / BF_YSCALE, BF_COLL_INHERIT=1 (the
Tobruk rule). Every step runs as a child process with BF42AI/pylib (numpy / scipy, installed there by brainlib/mapauto.py) on its path.
Writes Maps/<key>/build.json (stages, per-step result / seconds, source archive signature) and Maps/<key>/build.log; files are written to the
work folder first and copied into Maps/<key>/ only when the step succeeded.
usage: python mapbuild.py <game root> <mod> <level> <key> [fast|slow|all]"""
import sys, os, json, time, shutil, subprocess, traceback
TOOLS = os.path.dirname(os.path.abspath(__file__)); HERE = os.path.dirname(TOOLS); sys.path.insert(0, TOOLS)
import gamefs
SKIP_EXT = (".dds", ".tga", ".wav", ".ogg", ".bik", ".rs")
WN_PROBE_S, WN_IDLE_S, WN_WAIT_S = 120, 900, 8 * 3600   # [D] s8t340 switch wnkeep: an earlier worldnav still running - probe / dead after / longest wait
MAPGEN_VER = 37               # s8t430: 37 = vehmap on levels with a point nobody can take in a round (cpmodes SLOWCP); s8t426: 36 = roadgen; s8t424: 35 = vburn; v57: a newer generator redoes the steps in GEN_REDO once (map data kept usable meanwhile); v59z175: 13 = stripprior
# s8t366: 28 = wading cost (tools/navwater.py WADE COST, WATER_VER 3; USER 2026-12-07 'Yes, fix it here' - the Wake lagoon route waded at 1.0-1.28 m beside
# 1.44 m swim water): navwater on the work walking map (re-patch keeps its grid), navslope (its fields carry the cost) and bldlinks (the file with building
# links, stage SLOW, seconds); buildnav3 too only when the work walking map is gone. Not worldnav / survey / geowalls / trapaudit (no cell changes)
# s8t347: 27 = the control points of EVERY game mode (USER 2026-12-05 step 5 of BF42AI_review_of_DISCUSS_WITH_BURD.md: 'make sure that the map data comes
# from the appropriate game mode (i.e. any differences between Conquest and Coop such as the flags)'; rule + facts at tools/cpmodes.py, switch cpmodes):
# vehmap (cp_modes / cp_by_mode / every mode's spawners) and guns ('modes' per gun spawner) on every map; the walking map and what reads its points or
# box (GEN_REDO_27_NAV) only on levels whose modes place points elsewhere (_cp_modes_differ) - elsewhere the merged list is the co-op one
# s8t344: 26 = asset audit (tools/assetaudit.py -> assets.json; USER 2026-12-05 after the FH Stalingrad howitzers nobody manned: 'make sure the fix is built into
# the map generator so this doesn't happen again ... Ideally this is fixed so bots automatically recognize any vehicle/emplacement on any map automatically'):
# every gun / gun vehicle / vehicle spawner of the map with the brain rule that can use it (holder, defence, SUPPORT fire at a point the team attacks - with a
# line of fire over the terrain -, coast, air) or why none can; the brain's support rule reads its line-of-fire table (brainlib/assets.py, gunuse SUPPORT_ON),
# the start log / audit_report.txt list idle guns and unusable vehicles. Stage FAST, after vehmap / guns / vnavgen, seconds; redone whenever its inputs change
# (vehicles.json, guns.json, gun_templates.json, the vehicle / kit data of the mod, the tool, brainlib/vehlearn.py - signature in build.json). Optional (not
# part of fast_done). Switch 'assetaudit' (0 = the step is skipped)
# s8t342: 25 = ground the game's map left blocked opened by the geometry (tools/geowalls.py ver 4 GEO OPEN -> geo_walls.json 'open', brainlib/navrules 'geo_open';
# USER 2026-12-05 Broodseinde quick test 'Bots still can't get to the two artillery pieces in the allied spawn': the whole British base lay in one blocked blob
# navslope kept shut as an 'enclosed yard'); the trap audit is redone on the opened map. As 24: NOT the survey (a missing store.pkl makes it anyway)
# s8t341: 24 = trench / cliff rims (tools/geowalls.py ver 3: a walking-map step between two open cells the standable-surface graph cannot cross, the high side
# CLIFF_DY or more above the low one -> the high cell is a wall; a lower step = a jump link up; USER 2026-12-05 Broodseinde 'Bots don't seem to navigate trenches
# effectively. They also cannot seem to get out of the trenches once they're in'). geowalls needs store.pkl (survey); the trap audit reads the walls. Review
# s8t341: NOT the survey - a new survey re-dates store.pkl and the worldnav keep test (store_mt) would throw away a graph an earlier worldnav finished (3.5 h on
# Broodseinde); a missing store.pkl makes the survey again anyway (nd_ below)
# s8t340: 23 = the vehicle map's box holds every vehicle spawn, control point, repair point and stationary gun (tools/vnavgen.py --pts; USER 2026-12-04 'Yes fix
# the notes you'd change and apply them for every map's vehicles/emplacements'; FACT [V Broodseinde]: the Ger77er spawns / German guns at x 1300-1416 lay 85-200 m
# outside the box 492..1216 - no heights, no cells there). vnavgen now runs after vehmap / guns and reads their files; vclear (stage SLOW) is redone only when
# the box changed (it is made over that box; brainlib/vnav.load_clear ignores a file of another box meanwhile)
# s8t337: 22 = trap audit (USER 2026-12-04: 'Can you build it into the map generator so it can discover these things without using Claude to test in order to
# find these issues? I will be releasing this mod, so I want the mod to be able to audit and fix issues on its own'): tools/trapaudit.py -> traps.json - can a
# soldier's body walk from every soldier spawn, gun and kit to the open walking map (static collision meshes over the height map)? Pockets (sandbag rings filled
# solid, spawn slots) get open cells + jump links, unreachable guns / kits are listed (brainlib/navrules 'trap', move.add_links, gunuse / spawnsel / kitpick).
# Optional (not part of slow_done); survey is redone for the mesh store it reads. Switch 'trapaudit' (0 = the step is skipped)
# v59z232: 21 = ships as the co-op game loads them + vehicle obstacles (USER 2026-12-02 FH Iwo Jima: 'Planes were crashing during takeoff. Most notably,
# on the allied carrier.'): tools/navalgen.py reads the 'if v_is_coop' branches with v_is_coop = True (Bunker_Hill / Enterprise hull = Enterprise_hull_SP_M1,
# Conquest-only spawners and spawn points dropped) and writes veh_obst.json (first collision meshes above the vehicle deck); ladderaxis is redone with it
# (it patches the new naval.json - a kept 'ok' would leave the new file without ladder normals)
# v59z222: 20 = thin walls (tools/geowalls.py ver 2: walls thinner than a 1 m cell - camouflage nets, house walls, sandbags - reached from both sides were open; USER 2026-12-01
# 'Yes, fix them': 899 of 2095 real stuck lines of 21 Omaha rounds stand beside one, 629 beside a cell the learned map still had open); survey is redone for the mesh store it reads
# v59z221: 19 = pitch and roll everywhere (USER 2026-12-01 '"map generator ignores tilt" make sure that is no longer the case'): the parts of object
# templates with their whole transform (tools/tplres.py + objrot.py: the furniture of houses, dropped before, stands in the building graph, the geometry
# walls, the lanes and the vehicle clearance), wire strips as the coil lies, repair depots, gun entries, the strip prior; what bots learned in the
# buildings is carried over to the new graph by place (tools/bldcarry.py)
# v59z218: 18 = gate lanes ver 2 (tools/gatelanes.py: the lanes / width across every barbed-wire coil as if blown, checked on the walking map as built)
# v59z216: 17 = vehicle clearance (tools/vclear.py -> vclear.bin: the real room round objects, slopes that end in water); survey is redone for the mesh store
# v59z213: 16 = geometry walls (tools/geowalls.py -> geo_walls.json: cells static objects take by their collision meshes, read by brainlib/navrules
# 'geo' - USER 2026-11-29 'rounds don't require as much plays for bots to learn'); survey is redone for the mesh store it reads
# v59z212: 15 = gate lanes (tools/gatelanes.py -> gate_lanes.json: the walkable cells round every barbed-wire coil as if blown, and the rock cells,
# from the collision meshes - USER 2026-11-29 'the sim/map generator should know what the routes will be before they see recorded evidence');
# survey is redone for the mesh store it reads (deleted after slow_done)
# v59z199: 14 = StaticObjects 'Object.Rotation' read case-blind (FACT [V scan of this PC's level archives 2026-11-28]: ~40 of ~69 FH StaticObjects
# files and bf1942 Karden_Khaos / Reichsbahn write 'Object.Rotation' - the others, e.g. FH Fall_Weiss-1939, 'Object.rotation'; worldnav / vehmap /
# supplymap compared 'Object.rotation' -> every object yaw 0 on the former:
# FH Omaha Charlie's door bunkers (yaw -180) had their insides built mirrored, no repair depot was read) - redone only on such levels (GEN_IF)
GEN_REDO_14 = ("vehmap", "survey", "worldnav", "navpack", "navclear", "navbridge", "navstep", "spotgen", "bldlinks", "deckrim")
def _cap_rotation(lv):
    try:
        import re as _re
        for n_, (o_, b_) in gamefs.read_entries(lv, lambda n: n.lower().endswith("staticobjects.con")).items():
            if _re.search(rb"(?m)^\s*Object\.Rotation\b", b_): return True
    except Exception: return True   # unreadable: redo (safe, only slower)
    return False
GEN_REDO_27_NAV = ("buildnav3", "navwater", "navslope", "bldlinks", "deckrim", "spotgen", "vnavgen", "vclear", "geowalls", "trapaudit")
def _cp_modes_differ(lv):
    """s8t347: True when a mode folder places a control point with no co-op point within cpmodes.MERGE_M (2D) - the merged list then differs from the
    co-op list the old build had - or the level has no co-op folder; unreadable -> True (redo: safe, only slower). FACT [V cpm_all over this PC's 16
    extracted levels]: GuadalCanal / Anzio / Hellendoorn ctf folders place 4-5 of the co-op points - fewer points, the same list: no redo"""
    try:
        import cpmodes, re as _re
        if not cpmodes._on(): return False
        P = {}
        for n_, (o_, b_) in gamefs.read_entries(lv, lambda n: n.lower().endswith("/controlpoints.con")).items():
            pts_ = []
            for m_ in _re.finditer(rb"(?im)^\s*object\.absoluteposition\s+(\S+)", b_):
                v_ = m_.group(1).decode("latin1").split("/")
                try: pts_.append((float(v_[0]), float(v_[2])))
                except (ValueError, IndexError): pass
            P[n_.lower().replace("\\", "/").split("/")[-2]] = pts_
        if "singleplayer" not in P: return bool(P)
        sp_ = P["singleplayer"]; r2_ = cpmodes.MERGE_M ** 2
        return any(not all(any((x - u) ** 2 + (z - w) ** 2 <= r2_ for u, w in sp_) for x, z in q_) for m_, q_ in P.items() if m_ != "singleplayer")
    except Exception: return True
def _slow_cps(lv):
    """s8t430 (GEN 37): True when a ControlPointTemplates.con of the level has a point that only its control times keep from changing hands
    (cpmodes SLOWCP) - vehicles.json then marked it capturable; unreadable -> True (redo: safe, seconds)"""
    try:
        import cpmodes, io as _io
        for n_, (o_, b_) in gamefs.read_entries(lv, lambda n: n.lower().endswith("/controlpointtemplates.con")).items():
            if any(c_.get("slow") for c_ in cpmodes.templates(_io.StringIO(b_.decode("latin1"))).values()): return True
        return False
    except Exception: return True
GEN_REDO = {37: ("vehmap", "taximap"),   # s8t430: vehmap only on levels with a SLOWCP point (_slow_cps); taximap (RWYEDGE, SAME_STAND_M, NOTAXI) on all
            36: ("roadgen",),   # s8t426 ROADS: the level's roads from its ground textures (tools/roadgen.py -> roads.json)
            35: ("vburn",),   # s8t424 VBURN: the level's vehicle map checked against its buildings (tools/vburn.py -> vburn.json)
            34: ("taximap",),   # s8t422 RUNWAYS: runways.json (taxisim.find_runways) + runway take-off lines
            33: ("taximap",),   # s8t422: taxi routes for every plane stand (tools/taximap.py -> taxi_routes.json)
            32: ("buildings",),   # s8t421: + trees placed outside StaticObjects.con (EoD vegetation.con) in buildings.json
            31: ("buildings",),   # s8t419: + trees (their .tm boxes) in buildings.json
            30: ("buildings",),   # s8t417: building heights for planes (tools/bldheights.py -> buildings.json) on every map
            29: ("levelveh", "assets", "guns"),   # s8t418: vehphys 'heli' (helicopters) into every map's vehicles_level.json; guns.py bare '-' fix (the step failed on EoD maps)
            28: ("navwater", "navslope", "bldlinks"), 27: ("vehmap", "guns"), 26: ("levelveh", "assets"),25: ("geowalls", "trapaudit"),24: ("geowalls", "trapaudit"), 23: ("vnavgen",),22: ("survey", "trapaudit"), 21: ("navalgen", "ladderaxis", "guns"), 20: ("survey", "geowalls"),19: GEN_REDO_14 + ("gatelanes", "geowalls", "vclear", "guns", "stripprior"), 18: ("survey", "gatelanes"), 17: ("survey", "vclear"), 16: ("survey", "geowalls"), 15: ("survey", "gatelanes"), 14: GEN_REDO_14, 2: ("guns",), 3: ("vehmap",), 4: ("navalgen",), 5: ("laddergen",), 6: ("ladderaxis",), 7: ("ladderaxis",), 8: ("vehmap",), 9: ("survey", "spotgen"), 10: ("buildnav3", "navwater", "navslope", "bldlinks"), 11: ("deckrim",), 12: ("vehmap",), 13: ("stripprior",)}   # review s8t332: 21 + guns (guns.json teamLock, tools/guns.py)   # v59z138: 12 = tank routes for spawners with no team (Object.setOSId -> CP owner) + tank / car engine spawners   # v59z91: 11 = deck_rim.json (tools/deckrim.py, stage SLOW)   # v59z90: 10 = walking-map box holds the spawn points (buildnav3 box_ver 2)
#     # v59z81: 9 = spots around stationary guns + 120 m around the points (survey rebuilds the mesh store spotgen reads)
#   # v59z41: 8 = vehmap cp_only_team (onlyTakeableByTeam)   # v59z: 7 = ladderaxis on the work copy   # v57: guns.py now lists AT guns (Pak 40 / AT25) too; v58j: vehmap routes from co-op + Conquest spawners

def _navbox(path):
    """v59z90: (x0, z0, w, h) of a nav_<level>.bin, None when unreadable"""
    try:
        import struct
        with open(path, "rb") as fh: n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n))
        return (m["x0"], m["z0"], m["w"], m["h"])
    except (OSError, ValueError, KeyError, struct.error): return None

def _vnavbox(path):
    """s8t340: (x0, z0, fw, fh) of a vnav.bin, None when missing / unreadable"""
    try:
        import zlib, struct
        raw = zlib.decompress(open(path, "rb").read())
        if raw[:5] != b"BFVN1": return None
        n = struct.unpack_from("<I", raw, 5)[0]; m = json.loads(raw[9:9 + n].decode())
        return (m["x0"], m["z0"], m["fw"], m["fh"])
    except (OSError, ValueError, KeyError, struct.error, zlib.error): return None

def main():
    root, mod, level, key = sys.argv[1:5]; which = sys.argv[5] if len(sys.argv) > 5 else "all"
    out = os.path.join(HERE, "Maps", key); work = os.path.join(HERE, "mapwork", key); os.makedirs(out, exist_ok=True); os.makedirs(work, exist_ok=True)
    logp = os.path.join(out, "build.log"); stp = os.path.join(out, "build.json")
    def log(s):
        with open(logp, "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
    try: st = json.load(open(stp))
    except (OSError, ValueError): st = {}
    chain = gamefs.mod_chain(root, mod); lv = gamefs.level_archives(chain, level)
    objs = gamefs.object_archives(chain); meshes = gamefs.mesh_archives(chain)
    sfiles = gamefs.sig_files(lv + objs + meshes)   # s8t370 SIG FILTER: archives with only bot set-up / listed in sigignore do not count
    for f_ in lv + objs + meshes:
        if f_ not in sfiles: log(f"sources: {os.path.basename(f_)} not counted ({gamefs.sig_ignored(f_)})")
    srcsig = gamefs.sig(sfiles)
    ign_ = set()   # an older record that still lists such an archive is not 'changed'; review s8t370: name AND size (same-name archives across the mod chain)
    for f_ in lv + objs + meshes:
        if f_ not in sfiles:
            try: ign_.add((os.path.basename(f_).lower(), os.path.getsize(f_)))
            except OSError: pass
    def _rec_ign(r_):
        try: return (str(r_[0]).lower(), int(r_[1])) in ign_
        except (TypeError, ValueError, IndexError): return False
    rec_ = [r_ for r_ in (st.get("sources") or []) if not _rec_ign(r_)]
    if not gamefs.sig_same(srcsig, rec_, sfiles, st.get("sources_crc")): st = {"steps": {}}   # new map or changed archives -> everything again (v55b: as sets; s8t345 sigsize: gamefs.sig_same - a time-zone date shift or a recorded crc32 match is no change)
    for gv in range(int(st.get("gen") or 1) + 1, MAPGEN_VER + 1):
        if gv == 14 and not _cap_rotation(lv): continue   # v59z199: only levels whose StaticObjects write 'Object.Rotation'
        redo_ = GEN_REDO.get(gv, ())
        if gv == 37 and not _slow_cps(lv): redo_ = tuple(q for q in redo_ if q != "vehmap")   # s8t430
        if gv == 27 and _cp_modes_differ(lv): redo_ = redo_ + GEN_REDO_27_NAV; log(f"GEN 27: the game modes place other control points - the walking map and {', '.join(GEN_REDO_27_NAV[1:])} are made again")
        if gv == 28 and not os.path.exists(os.path.join(work, f"nav_{key.lower()}_nolinks.bin")): redo_ = ("buildnav3",) + redo_   # s8t366: no work walking map to re-patch
        for n in redo_:
            if n == "worldnav" and "steps" in st: st["steps"][n] = {"ok": False, "redo": gv}   # s8t340 (wnkeep): a record without 'store_mt' - an old graph is never kept
            else: st.get("steps", {}).pop(n, None)
    # second review s8t340: a slow step dropped here (or before, by a run that ended early) is a slow stage to run - brainlib/mapauto starts stage SLOW
    # only for 'not slow_done' once the generation is current, so a build killed before its slow part would otherwise never finish
    if st.get("slow_done") and not all((st.get("steps") or {}).get(n, {}).get("ok") for n in ("navstep", "spotgen", "bldlinks")): st["slow_done"] = False
    st["gen"] = MAPGEN_VER
    st.update(ver=1, mod=mod, level=level, key=key, chain=[os.path.basename(c) for c in chain], sources=srcsig, sources_crc=gamefs.crc_map(sfiles))   # s8t345: crc32 per archive (gamefs.sig_covered)
    def save(): json.dump(st, open(stp, "w"), indent=1)
    if not lv: st["error"] = f"no archive for level {level} in {[os.path.basename(c) for c in chain]}"; save(); log(st["error"]); return 2
    log(f"BUILD {key}: level {level} mod chain {st['chain']} archives {[os.path.basename(f) for f in lv]} stage {which}")
    # ---- extract (once per source signature)
    ldir_root = os.path.join(work, "level"); odir = os.path.join(work, "objects")
    if not st.get("extracted"):
        t0 = time.time(); shutil.rmtree(ldir_root, ignore_errors=True); shutil.rmtree(odir, ignore_errors=True)
        nl = gamefs.extract(lv, ldir_root, want=lambda n: not n.endswith(SKIP_EXT))
        no = gamefs.extract(objs + lv, odir, want=lambda n: n.endswith(".con"))
        st["extracted"] = True; save(); log(f"extracted level {nl} files, object templates {no} files in {time.time() - t0:.0f} s")
        if gamefs.BAD_ENTRIES: log(f"s8t418: skipped {len(gamefs.BAD_ENTRIES)} archive entries that would not unpack: {gamefs.BAD_ENTRIES[:5]}")
    init = None
    for dp, _, fs in os.walk(ldir_root):
        if any(f.lower() == "init.con" for f in fs) and any(f.lower() == "staticobjects.con" for f in fs): init = dp; break
    if init is None: st["error"] = "no level folder with Init.con + StaticObjects.con in the archives"; save(); log(st["error"]); return 2
    L = lambda rel: gamefs.find_ci(init, rel)
    ws = ys = None
    for line in open(L("Init/Terrain.con") or os.devnull, encoding="latin1"):
        p = line.split()
        if len(p) >= 2 and p[0].lower() == "geometrytemplate.worldsize": ws = p[1]
        if len(p) >= 2 and p[0].lower() == "geometrytemplate.yscale": ys = p[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([os.path.join(HERE, "pylib"), os.path.join(HERE, "brainlib"), TOOLS] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    env.update(BF_COLL_INHERIT="1", BF_OBJ_RFAS=os.pathsep.join(objs + lv), BF_MESH_RFAS=os.pathsep.join(meshes + lv))
    if ws: env["BF_WORLD"] = ws
    if ys: env["BF_YSCALE"] = ys
    so, hm, cp = L("StaticObjects.con"), L("Heightmap.raw"), L("singleplayer/ControlPoints.con")
    try:   # s8t347 (MAPGEN 27): spotgen reads the points of every mode ('|'-joined, tools/spotgen.cps_from); switch cpmodes 0 = co-op only
        import cpmodes
        if cpmodes._on():
            cpl_ = [gamefs.find_ci(d_, "ControlPoints.con") for d_ in cpmodes.mode_dirs(init).values()]
            if [c_ for c_ in cpl_ if c_]: cp = "|".join(c_ for c_ in cpl_ if c_)
    except Exception as e_: log(f"cpmodes: control point files not listed ({e_!r}) - co-op points only")
    lk = key.lower(); W = lambda n: os.path.join(work, n)
    def run(name, args, outputs, need=()):
        """child process; outputs = [(work file, Maps file)] copied when it succeeded"""
        if st["steps"].get(name, {}).get("ok"): return True
        if any(not st["steps"].get(n, {}).get("ok") for n in need): log(f"{name}: skipped (needs {need})"); return False
        t0 = time.time(); fl = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        mk_ = {}
        if name == "worldnav":   # s8t340 (wnkeep): which survey this worldnav reads, recorded BEFORE it starts - a run that is killed leaves it for the next build
            try: mk_ = {"start": round(t0), "store_mt": os.path.getmtime(W("store.pkl"))}
            except OSError: mk_ = {"start": round(t0)}
            st["steps"][name] = dict(ok=False, **mk_); save()
        with open(W(name + ".log"), "w") as lf:
            r = subprocess.call([sys.executable, os.path.join(TOOLS, args[0])] + args[1:], cwd=work, env=env, stdout=lf, stderr=subprocess.STDOUT, creationflags=fl)
        ok = r == 0 and all(os.path.exists(w) and os.path.getsize(w) > 0 for w, _ in outputs)
        if ok:
            for w, m in outputs:
                if m: shutil.copy2(w, os.path.join(out, m))
        try: tail = open(W(name + ".log"), errors="replace").read()[-300:].strip().replace("\n", " | ")
        except OSError: tail = ""
        st["steps"][name] = dict({"ok": ok, "s": round(time.time() - t0), "rc": r}, **mk_); save()
        log(f"{name}: {'ok' if ok else 'FAILED rc %s' % r} in {time.time() - t0:.0f} s - {tail[-200:]}")
        return ok
    def road_step():
        """s8t426 ROADGEN (MAPGEN 36, switch roads; USER 2026-12-11: 'Can you make the bots learn where roads are?'; method and facts in tools/roadgen.py):
        the level's roads from its ground textures -> roads.json; made again when the archives, the vehicle map, the runways or the rule change.
        Optional step, in both stages (the fast one: a new map gets its roads in its first round - crew.load_roads looks for the file)"""
        try: sys.path.insert(0, HERE); from brainlib import switches as _sw426; on_ = _sw426.flag("roads", True)
        except Exception: on_ = True
        if not on_ or not os.path.exists(os.path.join(out, "vnav.bin")): return
        ins_ = [os.path.abspath(p_) for p_ in lv] + [os.path.join(out, "vnav.bin"), os.path.join(out, "runways.json"), os.path.join(TOOLS, "roadgen.py")]
        sig_ = [[os.path.basename(p_), round(os.path.getmtime(p_)), os.path.getsize(p_)] for p_ in ins_ if os.path.exists(p_)]
        if (st["steps"].get("roadgen") or {}).get("sig") != sig_: st["steps"].pop("roadgen", None)
        if run("roadgen", ["roadgen.py", HERE, os.path.abspath(root), mod, level, key, W("roads.json")], [(W("roads.json"), "roads.json")]) and "sig" not in st["steps"]["roadgen"]:
            st["steps"]["roadgen"]["sig"] = sig_; save()
    def naval_steps():
        """v59z105 (FACT [V GuadalCanal build.log 2026-11-15]: the level archive changed at 17:51, the rebuild set fast_done at 17:58:29 while
        the old naval.json stood in, the game crashed 48 s later with navalgen running - every later start saw fast_done and ran stage SLOW,
        which did not hold navalgen: naval.json stayed the one from before the change for three rounds). The naval steps are now run by
        BOTH stages (a finished step is skipped), and brainlib/mapauto starts stage SLOW when build.json has no navalgen result."""
        vj = os.path.join(HERE, f"vehicles_{mod}.json")
        if not os.path.exists(vj): vj = os.path.join(HERE, "vehicles_bf1942.json")
        nd = W("naval")
        if run("navalgen", ["navalgen.py", init, nd, vj], [(os.path.join(nd, "naval.json"), None), (os.path.join(nd, "sea.bin"), None)]):
            # v59z: ladder face normals on the WORK copy, before the copy (s8t30 FACT: this loop re-copied the old work naval.json over the patched
            # Maps copy at every build, 00:50:34, ladderaxis re-patched it at 00:50:35 - the brain read it in between: 0 'front point' climbs)
            run("ladderaxis", ["ladderaxis.py", os.path.join(nd, "naval.json")], [(os.path.join(nd, "naval.json"), None)])
            import filecmp
            for f in (os.listdir(nd) if os.path.isdir(nd) else ()):   # v59z: only changed files; v59z90: a work folder without naval/ (step done earlier, folder cleaned) no longer stops the build (the brain may be reading them; an unchanged copy is a needless rewrite)
                src_, dst_ = os.path.join(nd, f), os.path.join(out, f)
                if not (os.path.exists(dst_) and filecmp.cmp(src_, dst_, shallow=False)): shutil.copy2(src_, dst_)
        # v59r (USER 2026-11-05: ladder usage on every map): land ladders = 'ladder*' / '*_lad_*' meshes in every static object's template tree
        # (tools/laddergen.py) -> ladders.json; optional (not part of fast_done)
        run("laddergen", ["laddergen.py", init, W("ladders.json")], [(W("ladders.json"), "ladders.json")])
        # v59z175 (USER 2026-11-22: 'Build the new-map strip prior from the shared object data'): gap / jump strip cells the other maps' surveys learned
        # near the same object templates (tools/tplprior.py --build) -> strip_prior.json; brainlib/survey.py probes those strips first. Optional.
        run("stripprior", ["tplprior.py", "--build", key, "--out", W("strip_prior.json")], [(W("strip_prior.json"), "strip_prior.json")])
    if which in ("fast", "all"):
        if not os.path.exists(os.path.join(out, "map.json")): open(W("map.json"), "w").write("{}")
        else: shutil.copy2(os.path.join(out, "map.json"), W("map.json"))
        run("mapinfo", ["mapinfo.py", init, W("map.json")], [(W("map.json"), "map.json")])
        ok_n = run("buildnav3", ["buildnav3.py", init, W(f"nav_{lk}_nolinks.bin")], [(W(f"nav_{lk}_nolinks.bin"), None)]) \
                and run("navwater", ["navwater.py", W(f"nav_{lk}_nolinks.bin")] + lv, [(W(f"nav_{lk}_nolinks.bin"), f"nav_{lk}_nolinks.bin")], need=("buildnav3",))
        if ok_n:   # v58o: 30-36 deg ground (not required: on failure brainlib/navauto.slope patches the files at the next brain start)
            run("navslope", ["navslope.py", W(f"nav_{lk}_nolinks.bin")] + lv, [(W(f"nav_{lk}_nolinks.bin"), f"nav_{lk}_nolinks.bin")], need=("navwater",))
        if ok_n and not os.path.exists(os.path.join(out, f"nav_{lk}.bin")):
            shutil.copy2(W(f"nav_{lk}_nolinks.bin"), os.path.join(out, f"nav_{lk}.bin"))   # without building links until stage SLOW adds them
        elif ok_n and _navbox(os.path.join(out, f"nav_{lk}.bin")) != _navbox(W(f"nav_{lk}_nolinks.bin")):
            # v59z90: the walking map was rebuilt with another box (GEN 10: spawn points inside) - the file with building links still has the
            # old box; both files must cover the same cells, so the new one stands in until bldlinks (stage SLOW) has rebuilt the links
            shutil.copy2(W(f"nav_{lk}_nolinks.bin"), os.path.join(out, f"nav_{lk}.bin")); st["steps"].pop("bldlinks", None); st["slow_done"] = False; save()   # second review s8t340: + slow_done
            log(f"walking-map box changed to {_navbox(W(f'nav_{lk}_nolinks.bin'))}: nav_{lk}.bin replaced by the new map without building links until bldlinks has run")
        run("vehmap", ["vehmap.py", init, W("vehicles.json"), odir], [(W("vehicles.json"), "vehicles.json")])
        run("guns", ["guns.py", odir, init, W("guns_game.json"), W("guns.json")], [(W("guns.json"), "guns.json"), (W("guns_game.json"), "gun_templates.json")])
        # s8t340 (GEN 23): after vehmap / guns - the box holds their spawns, points and guns (the map folder's copies; a missing file is skipped)
        vb0_ = _vnavbox(os.path.join(out, "vnav.bin")) if not st["steps"].get("vnavgen", {}).get("ok") else None
        pts_ = [p_ for p_ in (os.path.join(out, "vehicles.json"), os.path.join(out, "guns.json")) if os.path.exists(p_)]
        if run("vnavgen", ["vnavgen.py", init, W("vnav.bin")] + (["--pts"] + pts_ if pts_ else []), [(W("vnav.bin"), "vnav.bin")]) and vb0_ is not None:
            vb1_ = _vnavbox(os.path.join(out, "vnav.bin"))
            if vb1_ != vb0_ and st["steps"].pop("vclear", None) is not None:
                st["slow_done"] = False   # review s8t340: brainlib/mapauto starts stage SLOW for it even when this run ends before its own slow part
                save(); log(f"vehicle-map box changed {vb0_} -> {vb1_}: vclear is made again over the new box (stage SLOW)")
        # 2026-11-17 (USER LD_Omaha_Day1: bots never used the Pak 40 - FACT: the hand-built guns_bf1942.json had only the two MGs, so the gunner had no
        # Pak40 template and ran it as an MG): the templates of this build go into the map folder too; brainlib/gunner.py fills any gun the
        # game-wide file lacks from them, so a gun type first seen on a new map is always known
        # v59 (USER 2026-11-03 step 8 naval): sea depth, ship hulls / nets / ladders / child spawners, deck graphs (tools/navalgen.py) - any level;
        # a map without ships still gets naval.json (no ships) + sea.bin. Not required for fast_done (the land AI does not need it).
        # v59z29 (s8t61 FACT [V Iwo_Jima build.log]: the land data was done at +45 s, navalgen took 317 s more, the bots waited 368 s): with a
        # naval.json already in the map folder the brain can start now (that file is used this round; the new one is copied when ready)
        if os.path.exists(os.path.join(out, "naval.json")) and all(st["steps"].get(n, {}).get("ok") for n in ("buildnav3", "navwater", "vnavgen", "vehmap")):
            st["fast_done"] = True; save(); log("FAST data ready (existing naval.json used until navalgen finishes)")
        naval_steps()
        st["fast_done"] = all(st["steps"].get(n, {}).get("ok") for n in ("buildnav3", "navwater", "vnavgen", "vehmap")); save()
        # s8t344 (GEN 26, switches levelveh / assetaudit; after fast_done - a first build never waits for them): the level's own vehicles (tools/levelveh.py ->
        # vehicles_level.json), then the asset audit over the map folder's vehicles.json / guns.json / gun_templates.json - both redone when an input changed
        try:
            sys.path.insert(0, HERE); from brainlib import switches as _sw44; _aa_on = _sw44.flag("assetaudit", True); _lv_on = _sw44.flag("levelveh", True)
        except Exception: _aa_on = _lv_on = True
        if os.path.exists(os.path.join(out, "vehicles.json")) and (_aa_on or _lv_on):
            vdb_ = os.path.join(HERE, f"vehicles_{mod}.json")
            if not os.path.exists(vdb_): vdb_ = os.path.join(HERE, "vehicles_bf1942.json")
            kdb_ = [p_ for p_ in (os.path.join(HERE, f"kits_{m_}.json") for m_ in sorted({mod, "bf1942"})) if os.path.exists(p_)]
            gdb_ = os.path.join(HERE, f"guns_{mod}.json")
            if not os.path.exists(gdb_): gdb_ = os.path.join(HERE, "guns_bf1942.json")   # the brain's gun templates (brainlib/gunner.py)
            ins_ = [os.path.join(out, n_) for n_ in ("vehicles.json", "guns.json", "gun_templates.json")] + [vdb_, gdb_] + kdb_ + \
                   [os.path.join(TOOLS, n_) for n_ in ("assetaudit.py", "levelveh.py", "vehphys.py")] + [os.path.join(HERE, "brainlib", "vehlearn.py"), os.path.join(HERE, "switches.txt")]   # s8t344 verify: vgunarmed / levelveh change the output
            sig_ = [[os.path.basename(p_), round(os.path.getmtime(p_)), os.path.getsize(p_)] for p_ in ins_ if os.path.exists(p_)]
            for n_ in ("levelveh", "assets"):
                if (st["steps"].get(n_) or {}).get("sig") != sig_: st["steps"].pop(n_, None)
            if _lv_on and run("levelveh", ["levelveh.py", odir, os.path.join(HERE, "modwork", mod, "game"), os.path.join(out, "vehicles.json"), vdb_, W("vehicles_level.json"), "--kits"] + kdb_,
                              [(W("vehicles_level.json"), "vehicles_level.json")]) and "sig" not in st["steps"]["levelveh"]:
                st["steps"]["levelveh"]["sig"] = sig_; save()
            vl_ = os.path.join(out, "vehicles_level.json")
            if _aa_on and hm and run("assets", ["assetaudit.py", init, os.path.join(out, "vehicles.json"), os.path.join(out, "guns.json"), os.path.join(out, "gun_templates.json"), hm,
                                                W("assets.json"), "--here", HERE, "--mod", mod, "--key", key, "--objects", odir] + (["--vlevel", vl_] if _lv_on and os.path.exists(vl_) else []),
                                     [(W("assets.json"), "assets.json")]) and "sig" not in st["steps"]["assets"]:
                st["steps"]["assets"]["sig"] = sig_; save()
        # s8t417 (GEN 30, switch bldheights; USER 2026-12-10: 'have the map generator also automatically find this data out for future map generations'):
        # every static object's height and box from its collision meshes -> buildings.json (rule and format: brainlib/bldheights.py; the brain makes the
        # file itself when it is missing). Reads the archives itself (no survey / store.pkl); ~2 s on Battle_of_Britain; after fast_done
        try:
            sys.path.insert(0, HERE); from brainlib import switches as _sw417; _bh_on = _sw417.flag("bldheights", True)
        except Exception: _bh_on = True
        if _bh_on: run("buildings", ["bldheights.py", HERE, key, os.pathsep.join(os.path.abspath(p_) for p_ in lv), os.pathsep.join(os.path.abspath(c_) for c_ in chain), W("buildings.json")], [(W("buildings.json"), "buildings.json")])   # absolute: the step runs in the work folder
        # s8t422 TAXIMAP (GEN 33, switch taximap; USER 2026-12-11: 'the map generator/bots should know how to get their planes to the runway if they need
        # to in order to take off'): every plane stand's straight run checked, a taxi route stored where it is blocked (tools/taximap.py -> taxi_routes.json,
        # rules in brainlib/taxisim.py); the mod's airframes (tools/airframe.py) made first when missing (EoD had none: every plane was a 14 m square)
        try: _tm_on = _sw417.flag("taximap", True)
        except Exception: _tm_on = True
        if _tm_on and os.path.exists(os.path.join(out, "assets.json")):
            afp_ = os.path.join(HERE, f"airframes_{mod}.json")
            if not os.path.exists(afp_) and mod.lower() != "bf1942": st["steps"].pop("airframes", None); run("airframes", ["airframe.py", mod], [(afp_, None)])
            ins_ = [os.path.join(out, "assets.json"), afp_, os.path.join(TOOLS, "taximap.py"), os.path.join(HERE, "brainlib", "taxisim.py"), os.path.join(out, f"nav_{lk}.bin"), os.path.join(out, "vnav.bin")]
            sig_ = [[os.path.basename(p_), round(os.path.getmtime(p_)), os.path.getsize(p_)] for p_ in ins_ if os.path.exists(p_)]
            if (st["steps"].get("taximap") or {}).get("sig") != sig_: st["steps"].pop("taximap", None)
            if run("taximap", ["taximap.py", HERE, key, mod, W("taxi_routes.json")], [(W("taxi_routes.json"), "taxi_routes.json"), (W("runways.json"), "runways.json")]) and "sig" not in st["steps"]["taximap"]:
                st["steps"]["taximap"]["sig"] = sig_; save()
        road_step()   # s8t426: after vnavgen (its ground) and taximap (its runways)
    if which in ("slow", "all") and st.get("fast_done"):
        if which == "slow": naval_steps()   # v59z105
        if not st["steps"].get("worldnav", {}).get("ok"):   # v59z221: the building graph is made again - the files the learned building routes belong to
            for n_ in ("nav_bld.bin", f"nav_{lk}.bin"):
                if os.path.exists(os.path.join(out, n_)) and not os.path.exists(W("old_" + n_)): shutil.copy2(os.path.join(out, n_), W("old_" + n_))
        # review s8t340 (FACT [V FH_Battle_Of_Foy build.json / mapwork]: gen 22, slow_done, survey ok, store.pkl gone - deleted after slow_done; GEN 23 drops
        # vclear when the vehicle-map box changes and vclear.py loads store.pkl -> it would fail on every such map for good): a step that reads the mesh
        # store is to run and store.pkl is gone -> survey again first
        try:   # s8t337 switch trapaudit (read here: final review s8t340 - a step switched off never runs, so it is no reason to make the survey again)
            sys.path.insert(0, HERE); from brainlib import switches as _sw37; _ta_on = _sw37.flag("trapaudit", True)
        except Exception: _ta_on = True
        nd_ = [n_ for n_ in ("vclear", "gatelanes", "worldnav", "navclear", "navbridge", "navstep", "spotgen", "geowalls", "trapaudit")
               if not st["steps"].get(n_, {}).get("ok") and (n_ != "vclear" or os.path.exists(os.path.join(out, "vnav.bin"))) and (n_ != "trapaudit" or _ta_on)]
        if nd_ and st["steps"].get("survey", {}).get("ok") and not os.path.exists(W("store.pkl")):
            st["steps"].pop("survey", None); save(); log(f"survey: made again - store.pkl is gone and {', '.join(nd_)} read it")
        sv0_ = bool(st["steps"].get("survey", {}).get("ok"))   # s8t340 (wnkeep): the survey was not made again in this run
        run("survey", ["survey.py", so, W("store.pkl")], [(W("store.pkl"), None)])
        # s8t340 (FACT [V Broodseinde build.log]: 4 slow builds ended inside worldnav - the vehicles never got vclear, which needs only the survey and takes
        # 5-12 s on the other maps): vclear first, before the long building steps (it was after geowalls)
        if os.path.exists(os.path.join(out, "vnav.bin")): run("vclear", ["vclear.py", init, so, W("store.pkl"), hm, os.path.join(out, "vnav.bin"), W("vclear.bin")], [(W("vclear.bin"), "vclear.bin")], need=("survey",))   # v59z216, optional
        # s8t424 VBURN (MAPGEN 35; USER 2026-12-11: 'make sure these building errors don't happen again for future map generations'; rule and facts in
        # tools/vburn.py / brainlib/vnav.py BLDBURN): the level's own vehicle map checked against its buildings once vnav.bin, vclear.bin (just above) and
        # buildings.json (fast stage) are there -> vburn.json + a build.log line; made again when one of them or the rule changes (sig). Optional step.
        vb_in_ = [os.path.join(out, n_) for n_ in ("vnav.bin", "vclear.bin", "buildings.json", "vehicles.json")] + [os.path.join(TOOLS, "vburn.py"), os.path.join(HERE, "brainlib", "vnav.py")]
        if all(os.path.exists(p_) for p_ in vb_in_[:3]):
            vbs_ = [[os.path.basename(p_), round(os.path.getmtime(p_)), os.path.getsize(p_)] for p_ in vb_in_ if os.path.exists(p_)]
            if (st["steps"].get("vburn") or {}).get("sig") != vbs_: st["steps"].pop("vburn", None)
            if run("vburn", ["vburn.py", HERE, key, W("vburn.json")], [(W("vburn.json"), "vburn.json")]) and "sig" not in st["steps"]["vburn"]:
                st["steps"]["vburn"]["sig"] = vbs_; save()
        road_step()   # s8t426
        if not all(os.path.exists(p_) for p_ in vb_in_[:3]) and not st["steps"].get("vburn", {}).get("ok"): log(f"vburn: not yet - waits for {', '.join(os.path.basename(p_) for p_ in vb_in_[:3] if not os.path.exists(p_))}")
        run("gatelanes", ["gatelanes.py", so, W("store.pkl"), hm, W("gate_lanes.json")] + (["--nav", W(f"nav_{lk}_nolinks.bin")] if os.path.exists(W(f"nav_{lk}_nolinks.bin")) else []), [(W("gate_lanes.json"), "gate_lanes.json")], need=("survey",))   # v59z212, optional
        # s8t340 KEEP AN EARLIER WORLDNAV (FACT [V mapwork/bf1918_broodseinde/worldnav.log + process list 2026-12-05 01:30]: the 23:31 build's worldnav.py
        # lived on after mapbuild.py ended rc 0xC000013A at 23:33 and ran its 519 zones alone - mean 24 s a zone on this trench map, ~3.5 h (Foy: 16 min);
        # nobody would use its graph.json, the next build would run it from the start again, and its run() would truncate the log the live one writes).
        # NOW: an unfinished worldnav.log (last line not 'TOTAL nodes') -> is a worldnav.py for this work folder running (process list; unknown -> its log
        # grows within max(WN_PROBE_S, 2 x its longest zone + 60 s) - final review: a zone line comes only when a zone ends, Anzio's longest 278 s)? -> wait
        # for it (until 'TOTAL'; gone from the process list, or its log idle that long -> dead, made again; at most WN_WAIT_S). A finished graph is kept
        # only when it belongs to this survey (final review: worldnav writes graph.json at its END, so 'newer than store.pkl' alone is no proof): the
        # worldnav record (written before it starts) names this store.pkl, or - no record (a build before s8t340) - the survey was not made again in this
        # run. Content is read, not the directory size (NTFS updates that late for a file another process holds open). Switch wnkeep.
        try: _wk_on = _sw37.flag("wnkeep", True)
        except Exception: _wk_on = True
        if _wk_on and not st["steps"].get("worldnav", {}).get("ok") and st["steps"].get("survey", {}).get("ok") and os.path.exists(W("worldnav.log")):
            def _wn_tail():
                try: b_ = open(W("worldnav.log"), "rb").read()
                except OSError: return -1, "", 0.0
                ln_ = b_.decode("latin1", "replace").strip().splitlines(); zt_ = 0.0
                for l_ in ln_:
                    p_ = l_.split()
                    if len(p_) > 3 and p_[0] == "zone" and p_[-1] == "s":
                        try: zt_ = max(zt_, float(p_[-2]))
                        except ValueError: pass
                return len(b_), (ln_[-1] if ln_ else ""), zt_
            def _wn_alive():
                """True / False: a worldnav.py for this work folder runs now (process list); None: unknown"""
                try:
                    r_ = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                         "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | ForEach-Object { $_.CommandLine }"],
                                        capture_output=True, text=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if r_.returncode != 0: return None
                    wl_ = os.path.normcase(os.path.abspath(work))
                    return any("worldnav.py" in l_.lower() and wl_ in os.path.normcase(l_) for l_ in r_.stdout.splitlines())
                except Exception: return None
            n0_, l0_, zt0_ = _wn_tail()
            if l0_ and not l0_.startswith("TOTAL nodes"):
                pr_ = max(WN_PROBE_S, 2.0 * zt0_ + 60.0); al_ = _wn_alive()
                if al_ is None:
                    time.sleep(pr_); n1_, l1_, _z = _wn_tail(); al_ = n1_ > n0_ >= 0
                if al_:
                    log(f"worldnav: an earlier build's worldnav is still running (at '{l0_[:60]}') - waiting for it")
                    tw_ = tg_ = time.time(); nl_ = n0_
                    while time.time() - tw_ < WN_WAIT_S:
                        time.sleep(60); nn_, ll_, _z = _wn_tail()
                        if ll_.startswith("TOTAL nodes"): log(f"worldnav: the earlier worldnav finished after {time.time() - tw_:.0f} s of waiting"); break
                        if nn_ > nl_: nl_ = nn_; tg_ = time.time()
                        a2_ = _wn_alive()
                        if a2_ is False: time.sleep(5); nn_, ll_, _z = _wn_tail()   # it may have printed TOTAL just before it ended
                        if ll_.startswith("TOTAL nodes"): log(f"worldnav: the earlier worldnav finished after {time.time() - tw_:.0f} s of waiting"); break
                        if a2_ is False: log(f"worldnav: the earlier worldnav ended at '{ll_[:60]}' without finishing - made again"); break
                        if a2_ is None and time.time() - tg_ > max(WN_IDLE_S, pr_): log(f"worldnav: the earlier worldnav's log stopped growing at '{ll_[:60]}' - made again"); break
            n2_, l2_, _z = _wn_tail(); rec_ = st["steps"].get("worldnav")
            try:
                gm_, sm_ = os.path.getmtime(W("graph.json")), os.path.getmtime(W("store.pkl"))
                same_ = (rec_.get("store_mt") is not None and abs(rec_["store_mt"] - sm_) < 1.0 and gm_ >= rec_.get("start", 0)) if isinstance(rec_, dict) else (sv0_ and gm_ >= sm_)
                gok_ = l2_.startswith("TOTAL nodes") and os.path.getsize(W("graph.json")) > 0 and same_
            except OSError: gok_ = False
            if gok_: st["steps"]["worldnav"] = dict(rec_ if isinstance(rec_, dict) else {}, ok=True, kept=True); save(); log(f"worldnav: ok - kept the graph an earlier worldnav finished from this survey ({l2_[:100]})")
        run("worldnav", ["worldnav.py", so, W("store.pkl"), hm, W("graph.json"), "1"], [(W("graph.json"), None)], need=("survey",))
        run("navpack", ["navpack.py", W("graph.json"), W("graph.npz"), W("nav_bld.bin")], [(W("nav_bld.bin"), None)], need=("worldnav",))
        for n in ("navclear", "navbridge", "navstep"):   # in place on the work copy (REFERENCE 7.4 order)
            run(n, [n + ".py", so, W("store.pkl"), hm, W("nav_bld.bin")], [(W("nav_bld.bin"), None)], need=("navpack",))
        if all(st["steps"].get(n, {}).get("ok") for n in ("navclear", "navbridge", "navstep")) and os.path.exists(W("nav_bld.bin")): shutil.copy2(W("nav_bld.bin"), os.path.join(out, "nav_bld.bin"))   # v59z105: a re-run with a cleaned work folder
        run("spotgen", ["spotgen.py", so, W("store.pkl"), hm, cp, W("nav_bld.bin"), W("spots.bin")], [(W("spots.bin"), "spots.bin")], need=("navstep",))
        if not os.path.exists(W("nav_bld.bin")) and os.path.exists(os.path.join(out, "nav_bld.bin")): shutil.copy2(os.path.join(out, "nav_bld.bin"), W("nav_bld.bin"))   # v59z90: a cleaned work folder
        # v59z91: decks over water (bridges, piers) - the cells beside them are blocked by the brain / the bake (brainlib/navrules.py 'deckrim');
        # from the map as built (work copy: no learned cells) + the building graph + the level's height map; optional (not part of slow_done)
        # s8t366 review: BEFORE bldlinks (was after geowalls) - bldlinks clears the wading cost on its deck cells (tools/navwater.deck_cells)
        run("deckrim", ["deckrim.py", W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), W("deck_rim.json")] + lv, [(W("deck_rim.json"), "deck_rim.json")], need=("navstep", "buildnav3"))
        run("bldlinks", ["bldlinks.py", W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), W(f"nav_{lk}.bin")], [(W(f"nav_{lk}.bin"), f"nav_{lk}.bin")], need=("navstep", "buildnav3"))
        if all(os.path.exists(W("old_" + n_)) for n_ in ("nav_bld.bin", f"nav_{lk}.bin")) and st["steps"].get("bldlinks", {}).get("ok"):   # v59z221
            lf_ = os.path.join(out, "bld_learned.json"); st["steps"].pop("bldcarry", None)
            if os.path.exists(lf_): run("bldcarry", ["bldcarry.py", W("old_nav_bld.bin"), W(f"old_nav_{lk}.bin"), os.path.join(out, "nav_bld.bin"), os.path.join(out, f"nav_{lk}.bin"), lf_], [])
            for n_ in ("nav_bld.bin", f"nav_{lk}.bin"):
                try: os.remove(W("old_" + n_))
                except OSError: pass
        if not os.path.exists(W(f"nav_{lk}.bin")) and os.path.exists(os.path.join(out, f"nav_{lk}.bin")): shutil.copy2(os.path.join(out, f"nav_{lk}.bin"), W(f"nav_{lk}.bin"))   # v59z213: link ends for geowalls
        run("geowalls", ["geowalls.py", so, W("store.pkl"), hm, W(f"nav_{lk}.bin"), W("geo_walls.json")], [(W("geo_walls.json"), "geo_walls.json")], need=("survey", "bldlinks"))   # v59z213, optional
        # s8t337: the trap audit (see MAPGEN_VER 22) - the walking map as built + the static evidence, the building map, the mesh store; optional
        # (switch trapaudit: _ta_on, read before the survey above)
        if _ta_on:
            vj_ = os.path.join(HERE, f"vehicles_{mod}.json")
            if not os.path.exists(vj_): vj_ = os.path.join(HERE, "vehicles_bf1942.json")
            run("trapaudit", ["trapaudit.py", so, W("store.pkl"), hm, W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), init, W("traps.json"), "--key", key, "--root", root,
                              "--mod", mod, "--level", level, "--vdb", vj_], [(W("traps.json"), "traps.json")], need=("survey", "navstep", "buildnav3"))
        st["slow_done"] = all(st["steps"].get(n, {}).get("ok") for n in ("navstep", "spotgen", "bldlinks")); save()
        if st["slow_done"]:   # the big intermediates (graph.json can be hundreds of MB) - logs stay
            for n in ("graph.json", "graph.npz", "store.pkl"):
                try: os.remove(W(n))
                except OSError: pass
    log(f"BUILD {key} stage {which} done: fast {st.get('fast_done')} slow {st.get('slow_done')}")
    return 0

if __name__ == "__main__":
    try: sys.exit(main())
    except Exception:
        try:
            with open(os.path.join(HERE, "mapbuild_crash.log"), "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
        except OSError: pass
        sys.exit(1)
