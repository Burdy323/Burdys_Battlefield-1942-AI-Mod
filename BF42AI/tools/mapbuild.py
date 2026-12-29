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
import sys, os, json, time, shutil, struct, subprocess, threading, traceback, zlib
TOOLS = os.path.dirname(os.path.abspath(__file__)); HERE = os.path.dirname(TOOLS); sys.path.insert(0, TOOLS)
import gamefs, objfiles, workers, gamewait
import navio   # s8t501: walking maps, packed or not (brainlib/navfile.py)
LOCK = threading.RLock()   # s8t441: steps may run side by side (beside())
SKIP_EXT = (".dds", ".tga", ".wav", ".ogg", ".bik", ".rs")
WN_PROBE_S, WN_IDLE_S, WN_WAIT_S = 120, 900, 8 * 3600   # [D] s8t340 switch wnkeep: an earlier worldnav still running - probe / dead after / longest wait
# s8t510 LADDERLINK / HOPLINK: 62 = laddergen again (ladders by their surface material, tools/laddergen.py) and bldseal (the jumps that lead to guns, spawns and kits: tools/hops.py); bldlinks too when the ladders a
# man can climb are others than the ones its links were made with (st 'climbs')
MAPGEN_VER = 63               # s8t500 FENCEWHOLE: 60 = geowalls again (tools/fences.py: walls of flooded trenches, at link ends, 'fence_holes'; switch fences is on now); s8t500 DECKUSE: 59 = vdeck again on maps with a deck kept for what stands on it (trench parapets were 'bridges' for their machine guns); s8t500 HILLSPEED: 58 = + the step climb (tools/climbgen.py: true terrain heights, the climb of every planner step; 1 s) and vledge again (things standing on bridges), buildings again (LOWPOSTS: thin posts of 2.5-4 m); s8t499 VLEDGE: 57 = + the step vledge (tools/vledge.py: the drop beside a bridge's road, 5-10 s and the survey); s8t498 FENCES (OFF, switch 'fences': 55 and 56 ask for nothing any more - before they are switched on geowalls needs a new number): 56 = geowalls again (the fences are made on the map without the cells men learned shut); 55 = geowalls again (tools/fences.py: borders between open cells nobody can cross -> geo_walls.json 'fences'); COLLWORD: 54 = everything again on maps with objects whose templates write 'HasCollisionPhysics' without 'set' (tools/tplres.py read only 'setHasCollisionPhysics': no collision mesh for EoD's temple, houses,
# bunkers, sandbags, palm trees, the houses 'r_ruswh_m1' of Goodwood / Kharkov, hangar1_m1, ammunition boxes, medicine lockers, repair depots) - _coll_plain; 53 = deckrim again on maps with a dry bridge (OWNROAD: a bridge's own road painted on the floor is no street under it; UNDERSIDE: passages through the open sides); s8t474: 52 = deckrim 'under' (UNDERWAY: walking passages on the floor under decks, the brain's second walking level); s8t472: 51 = vdeck 'spans' + deckrim dry bridges (DRYDECK: walking decks over dry drops, walled sides); s8t469: 50 = vdeck again (BRIDGEDECK: bridges the tank map cannot cross); s8t459 part 2: 49 = doors.json from bldseal with door-shaped breakables found by shape (BREAKFIND); s8t459: 48 = bldseal.json (tools/bldseal.py: building-map way out of every spawn / gun / kit with the doors shut; the narrow passages to open); s8t458: 47 = no building links that run under a deck from side to side (bldlinks UNDERPASS); s8t457 part 2: 46 = naval.json 'ramp' (travel / speed of the bundle the driver's pitch turns) + deck flag 32 for nodes an object touches; s8t457: 45 = ship deck nodes a man's body does not pass get flag 32 (tools/decktight.py); s8t455: 44 = naval.json with the spawn group of every ship / craft spawn point and damageFromWater per vehicle; s8t454: 43 = deck cells judged at deck level (geowalls), deck tails, links from under a deck dropped, vdeck.json (piers for vehicles); s8t453: 42 = navalgen ship walk check (naval.json walk_check, deck flag 8) on every ship map; s8t441: 41 = doorcheck (doors.json: way-in points behind a wall; bldlinks again when paths use one); 40 = wayout (wayout.bin: the ways out of closed ground) on every map; s8t440: 39 = shoregen (shore_walls.json: banks no swimmer can climb) on maps with water; s8t437: 38 = SHORELAND on maps with a played point on closed ground (navslope + vnavgen shore parts); s8t430: 37 = vehmap on levels with a point nobody can take in a round (cpmodes SLOWCP); s8t426: 36 = roadgen; s8t424: 35 = vburn; v57: a newer generator redoes the steps in GEN_REDO once (map data kept usable meanwhile); v59z175: 13 = stripprior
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
def _coll_plain(objs, lv):
    """s8t498 COLLWORD: how many static objects of the level hold a template with 'HasCollisionPhysics' written without 'set' (their collision was not read before GEN 54)"""
    try:
        plain, kids, cur = set(), {}, None
        for n_, (o_, b_) in gamefs.read_entries(objs + lv, lambda n: n.lower().endswith(".con")).items():
            if b"asCollisionPhysics" not in b_ and b"ddTemplate" not in b_ and b"addtemplate" not in b_: continue
            for l_ in b_.decode("latin1").splitlines():
                p_ = l_.split(None, 3)
                if len(p_) < 2: continue
                c_ = p_[0].lower()
                if c_ == "objecttemplate.create" and len(p_) >= 3: cur = p_[2].lower(); plain.discard(cur); kids[cur] = []
                elif c_ == "objecttemplate.activesafe" and len(p_) >= 3: cur = p_[2].lower()
                elif c_ == "objecttemplate.hascollisionphysics" and cur: plain.add(cur)
                elif c_ == "objecttemplate.addtemplate" and cur: kids.setdefault(cur, []).append(p_[1].lower())
        memo = {}
        def has(t, d=0):
            if t not in memo: memo[t] = False; memo[t] = t in plain or (d < 5 and any(has(k, d + 1) for k in kids.get(t, ())))
            return memo[t]
        return sum(1 for n_, (o_, b_) in gamefs.read_entries(lv, lambda n: n.lower().endswith("staticobjects.con")).items() for l_ in b_.decode("latin1").splitlines()
                   if l_.lower().lstrip().startswith("object.create") and len(l_.split()) > 1 and has(l_.split()[1].lower()))
    except Exception: return 1   # unreadable: redo (safe, only slower)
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
def _dry_spans(*dirs):
    """s8t492: True when vdeck.json of one of the folders lists a dry bridge, or none can be read"""
    seen = False
    for d in dirs:
        try: v = json.load(open(os.path.join(d, "vdeck.json")))
        except (OSError, ValueError): continue
        seen = True
        if v.get("spans"): return True
    return not seen
def _use_decks(*dirs):
    """s8t500: True when vdeck.json of one of the folders has a deck that is no bridge (kept for a point / spawn on it), or none can be read"""
    seen = False
    for d in dirs:
        try: v = json.load(open(os.path.join(d, "vdeck.json")))
        except (OSError, ValueError): continue
        seen = True
        if any(not q.get("bridge") for q in v.get("decks") or []): return True
    return not seen
def _slow_cps(lv):
    """s8t430 (GEN 37): True when a ControlPointTemplates.con of the level has a point that only its control times keep from changing hands
    (cpmodes SLOWCP) - vehicles.json then marked it capturable; unreadable -> True (redo: safe, seconds)"""
    try:
        import cpmodes, io as _io
        for n_, (o_, b_) in gamefs.read_entries(lv, lambda n: n.lower().endswith("/controlpointtemplates.con")).items():
            if any(c_.get("slow") for c_ in cpmodes.templates(_io.StringIO(b_.decode("latin1"))).values()): return True
        return False
    except Exception: return True
GEN_REDO_38 = ("navslope", "vnavgen", "taximap", "roadgen", "vclear", "vburn", "gatelanes", "deckrim", "bldlinks", "geowalls", "trapaudit")
def _closed_points(out, lk, work):
    """s8t437 (GEN 38): the points / vehicle spawns whose surroundings (CP_OPEN_M) are closed on the walking map as built (Essen: the Allied main base
    across the river, every Allied bot idle) -> their names; [] = nothing to redo. No walking map / unreadable -> []"""
    try:
        import struct, ghostobj
        if not ghostobj.shore_on(): return []   # switch shoreland
        with navio.opened(os.path.join(out, f"nav_{lk}_nolinks.bin")) as fh: n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n)); g = fh.read(m["w"] * m["h"])
        w, h, R = m["w"], m["h"], 8; pts = [(k, v[0], v[1]) for k, v in m["cps"].items()]
        try: pts += [(str(s.get("spawner")), s["pos"][0], s["pos"][2]) for s in json.load(open(os.path.join(out, "vehicles.json"))).get("vehicle_spawns") or () if s.get("cp")]
        except (OSError, ValueError, KeyError, TypeError): pass
        bad = []
        for k, x, z in pts:
            a, b = int(x - m["x0"]), int(z - m["z0"])
            if not (R <= a < w - R and R <= b < h - R): continue
            if all(g[j * w + a - R:j * w + a + R + 1].count(0) == 0 for j in range(b - R, b + R + 1)): bad.append(k)
        return bad if os.path.exists(os.path.join(work, f"nav_{lk}_nolinks.bin")) else []
    except (OSError, ValueError, KeyError, struct.error): return []
def _water_map(out, lk, work):
    """s8t440 -> True when the walking map of the level has a water level (tools/navwater.py water_info)"""
    import struct
    for d_, n_ in ((work, f"nav_{lk}_nolinks.bin"), (out, f"nav_{lk}_nolinks.bin")):
        try:
            with navio.opened(os.path.join(d_, n_)) as fh: n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n))
            return (m.get("water_info") or {}).get("level") is not None
        except (OSError, ValueError, struct.error): continue
    return False
# s8t459 DOORCELLS (FACT [V FH Tarawa bf42brain.log 21:44:35 'DOORCHECK doors.json belongs to another building map (None / 376727 nodes) - not used'; build.log: doorcheck made
# again in every build since s8t441 'store.pkl is gone and doorcheck read it'): tools/doorcheck.py's way-in points and brainlib/breach.py's breakable-door cache were
# BOTH Maps/<key>/doors.json - the brain's first start wrote its doors over the build's file (DOORCHECK never used after it), and the next build saw a file of
# another building map and made the survey + doorcheck again. The build's file is doorcells.json now.
DOORCELLS = "doorcells.json"
OPEN_REDO = 200   # [D] cells (navauto.START_REGRID_MIN)
def _open_n(*dirs):
    """s8t510 OPENLINK (facts: brainlib/navrules.open_ground): cells of the first geo_walls.json the geometry opened"""
    for d in dirs:
        try: return sum(1 for v in (json.load(open(os.path.join(d, "geo_walls.json"))).get("open") or {}).values() if v != "off")
        except (OSError, ValueError, AttributeError): pass
    return 0
def _climbs(out):
    """s8t510: the ladders of ladders.json that can become links (navgraph.LAD_RISE_MIN / LAD_RISE_M) -> [[foot x, foot z, head y], ...]"""
    try: return sorted([c["foot"][0], c["foot"][2], c["head"][1]] for c in json.load(open(os.path.join(out, "ladders.json"))).get("climbs") or () if 0.8 <= c["head"][1] - c["foot"][1] <= 5.0)
    except (OSError, ValueError, KeyError, TypeError, IndexError): return []
GEN_REDO = {62: ("laddergen", "bldseal"),   # s8t510 (seconds a map; bldlinks up to 20 s where ladders were found)
            61: ("padtypes",),   # s8t506 (tools/padtypes.py: which vehicles each repair point serves, 1-3 s a map)
            60: ("geowalls",),   # s8t500 (12-67 s a map, once)
            59: ("vdeck",),   # s8t500 DECKUSE (tools/vdeck.py), only maps with such a deck (_use_decks)
            58: ("buildings", "vledge", "climb"),   # s8t500 LOWPOSTS (buildings.json "posts": street lamps; vburn follows by its sig), HILLSPEED, VLEDGE 3
            57: ("vledge",),   # s8t499 VLEDGE (55 / 56 were geowalls again for the fences of s8t498, which are off)
            53: ("deckrim", "bldlinks", "geowalls", "trapaudit", "doorcheck", "wayout"),   # s8t492 OWNROAD / UNDERSIDE (tools/deckrim.py), only maps with a dry bridge (vdeck.json 'spans'); the steps after deckrim read its cells, as for GEN 51
            52: ("deckrim",),   # s8t474 UNDERWAY (tools/deckrim.py 'under': passages under decks; nothing else reads them)
            51: ("vdeck", "deckrim", "bldlinks", "geowalls", "trapaudit", "doorcheck", "wayout"),   # s8t472 DRYDECK (tools/vdeck.py 'spans' -> tools/deckrim.py: bridges over dry drops are walking decks with walled sides; the steps after deckrim read its cells, as for GEN 43)
            50: ("vdeck",),   # s8t469 BRIDGEDECK (tools/vdeck.py: bridges the tank map cannot cross are vehicle decks)
            49: ("bldseal",),   # s8t459 BREAKFIND
            48: ("bldseal", "doorcheck"),   # s8t459 BLDSEAL, DOORCELLS
            47: ("bldlinks", "doorcheck", "wayout", "trapaudit"),   # s8t458 UNDERPASS
            46: ("navalgen", "ladderaxis"),   # s8t457 part 2: ramp data, DECKTOUCH
            45: ("navalgen", "ladderaxis"),   # s8t457: deck flag 32 (tight for a body) in deck_<tpl>.bin
            44: ("navalgen", "ladderaxis"),   # s8t455: spawn groups of ship / craft spawn points, water damage per vehicle template (naval.json)
            43: ("deckrim", "bldlinks", "geowalls", "trapaudit", "doorcheck", "wayout", "vdeck"),   # s8t454 FH Tarawa pier: TAIL (deckrim), DECKLINK (bldlinks), DECKWALL (geowalls), vehicle decks (vdeck)
            42: ("navalgen", "ladderaxis"),   # s8t453 SHIP WALK CHECK (navalgen walk_check: trapped deck nodes = flag 8, a verdict per ship spawn point)
            41: ("doorcheck",),   # s8t441 (and bldlinks, when paths of the map start behind a wall: doors.json info 'bad_links')
            40: ("wayout",),   # s8t441
            39: ("shoregen",),   # s8t440 (and bldlinks, when the links of the map lead from the water to such a bank: shore_walls.json info 'bad_links')
 38: GEN_REDO_38,   # s8t437: only where _closed_points finds one
            37: ("vehmap", "taximap"),   # s8t430: vehmap only on levels with a SLOWCP point (_slow_cps); taximap (RWYEDGE, SAME_STAND_M, NOTAXI) on all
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

def _keep_old(out, W, lk):
    """s8t501: the building map and the walking map the learned building routes (bld_learned.json) belong to, kept for tools/bldcarry.py while both are made again.
    FACT [V mapwork/*/old_nav_*.bin, 20 of 43 maps, 422 MB]: a map's first build has a walking map but no building map yet - only that half was kept, bldcarry wants both, so
    it stayed for good, and the next rebuild put a new building map beside the first build's walking map: 'does not belong to the old map files', the learned routes were
    lost. RULE: both or none; a whole pair left by a build that was stopped is the older one and stays"""
    ns = ("nav_bld.bin", f"nav_{lk}.bin")
    if all(os.path.exists(W("old_" + n)) for n in ns): return
    both = all(os.path.exists(os.path.join(out, n)) for n in ns)
    for n in ns:
        if both: shutil.copy2(os.path.join(out, n), W("old_" + n))
        elif os.path.exists(W("old_" + n)): os.remove(W("old_" + n))
def _navbox(path):
    """v59z90: (x0, z0, w, h) of a nav_<level>.bin, None when unreadable"""
    try:
        import struct
        with navio.opened(path) as fh: n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n))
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
    root, mod, level, key = sys.argv[1:5]; which = sys.argv[5] if len(sys.argv) > 5 else "all"; root = os.path.abspath(root)   # (s8t441: the steps run in their own folders - a relative path pointed nowhere)
    out = os.path.join(HERE, "Maps", key); work = os.path.join(HERE, "mapwork", key); os.makedirs(out, exist_ok=True); os.makedirs(work, exist_ok=True)
    logp = os.path.join(out, "build.log"); stp = os.path.join(out, "build.json")
    def log(s):
        with LOCK, open(logp, "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
    try: st = json.load(open(stp))
    except (OSError, ValueError): st = {}
    chain = gamefs.mod_chain(root, mod); lv = gamefs.level_archives(chain, level)
    if not lv and st.get("steps"): log(f"no archive for level {level} of mod {mod} - nothing done, the record of {st.get('mod')} {st.get('level')} is kept"); return 2   # s8t500 (a call with a wrong level name wiped Crete's record: everything had to be made again)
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
    if st.get("steps") and int(st.get("gen") or 1) < 54:   # s8t498 COLLWORD
        cp_ = _coll_plain(objs, lv); log(f"GEN 54: {cp_} objects whose collision was not read before" + (" - everything is made again" if cp_ else ""))
        if cp_: st = {"steps": {}}
    if st.get("steps") and int(st.get("gen") or 1) < 63:   # s8t513 MODEFILES (tools/gamefs.py): a level whose objects or ground stand in files of their own per game mode had none in our maps
        gamefs.MODE_LEVELS.clear()
        try: gamefs.read_entries(lv, lambda n: n.endswith(("/staticobjects.con", "/init/terrain.con", "/heightmap.raw")))
        except (OSError, ValueError): pass
        if gamefs.MODE_LEVELS: log(f"GEN 63: {', '.join(sorted({n_.rsplit('/', 1)[-1] for n_ in gamefs.MODE_LEVELS}))} per game mode - everything is made again"); st = {"steps": {}}
    for gv in range(int(st.get("gen") or 1) + 1, MAPGEN_VER + 1):
        if gv == 14 and not _cap_rotation(lv): continue   # v59z199: only levels whose StaticObjects write 'Object.Rotation'
        if gv == 53 and int(st.get("gen") or 1) >= 51 and not _dry_spans(out, work): continue   # s8t492: no dry bridge (vdeck of GEN 51 has looked)
        if gv == 59 and not _use_decks(out, work): continue   # s8t500 DECKUSE
        redo_ = GEN_REDO.get(gv, ())
        if gv == 38:   # s8t437
            cl_ = _closed_points(out, key.lower(), work)
            if not cl_: continue
            log(f"GEN 38: {len(cl_)} point(s) / vehicle spawn(s) on ground the walking map closes ({', '.join(cl_[:6])}) - the walking and vehicle maps are made again (shore land)"); st["shore_new"] = len(cl_)   # the corrected map is used at once (below), not only after bldlinks
        if gv == 37 and not _slow_cps(lv): redo_ = tuple(q for q in redo_ if q != "vehmap")   # s8t430
        if gv == 27 and _cp_modes_differ(lv): redo_ = redo_ + GEN_REDO_27_NAV; log(f"GEN 27: the game modes place other control points - the walking map and {', '.join(GEN_REDO_27_NAV[1:])} are made again")
        if gv == 28 and not os.path.exists(os.path.join(work, f"nav_{key.lower()}_nolinks.bin")): redo_ = ("buildnav3",) + redo_   # s8t366: no work walking map to re-patch
        if gv == 62 and _open_n(out) >= OPEN_REDO: redo_ = redo_ + ("doorcheck", "bldlinks", "geowalls"); st["openlink"] = _open_n(out); log(f"GEN 62: {st['openlink']} cells of ground opened by the geometry - the ways into its trenches and buildings are made again")
        for n in redo_:
            if n == "worldnav" and "steps" in st: st["steps"][n] = {"ok": False, "redo": gv}   # s8t340 (wnkeep): a record without 'store_mt' - an old graph is never kept
            else: st.get("steps", {}).pop(n, None)
    # second review s8t340: a slow step dropped here (or before, by a run that ended early) is a slow stage to run - brainlib/mapauto starts stage SLOW
    # only for 'not slow_done' once the generation is current, so a build killed before its slow part would otherwise never finish
    if st.get("slow_done") and not all((st.get("steps") or {}).get(n, {}).get("ok") for n in ("navstep", "spotgen", "bldlinks")): st["slow_done"] = False
    st["gen"] = MAPGEN_VER
    # s8t456 VDBBASE: the mod's vehicle data (tools/modgen.py) came after this map's first build - ships, landing craft and traps were worked out with the base game's vehicles: those steps again
    # (levelveh / assets / taximap see the new file by their own signature)
    if st.get("vdb_base") and os.path.exists(os.path.join(HERE, f"vehicles_{mod}.json")):
        for n in ("navalgen", "ladderaxis", "trapaudit"): st.get("steps", {}).pop(n, None)
        st["vdb_base"] = False; log(f"vehicles_{mod}.json is there now - navalgen and trapaudit are made again with it")
    st.update(ver=1, mod=mod, level=level, key=key, chain=[os.path.basename(c) for c in chain], sources=srcsig, sources_crc=gamefs.crc_map(sfiles))   # s8t345: crc32 per archive (gamefs.sig_covered)
    def save():
        with LOCK:
            for k_ in range(20):
                try: s_ = json.dumps(st, indent=1); break
                except RuntimeError: time.sleep(0.01)   # (the other step's thread is just noting something)
            with open(stp, "w") as f: f.write(s_)
    def beside(fn):
        """s8t441 (USER 2026-12-14: 'apply this to every aspect of the map generator'): fn() - steps that need nothing of what comes next here - side by side with it; call what is returned to wait for them.
        One after the other as before while the game runs (a round must not stutter), on a PC with fewer than 4 cores, with BF_SIDE=0 and when the steps are recorded (BF_BENCH)"""
        if os.environ.get("BF_BENCH") or os.environ.get("BF_SIDE") == "0" or (os.cpu_count() or 1) < 4 or workers.game_runs(): fn(); return lambda: None
        err = []
        def go():
            try: fn()
            except BaseException as e_: err.append(e_)
        th = threading.Thread(target=go); th.start()
        def wait():
            th.join()
            if err: raise err.pop()
        return wait
    if not lv: st["error"] = f"no archive for level {level} in {[os.path.basename(c) for c in chain]}"; save(); log(st["error"]); return 2
    log(f"BUILD {key}: level {level} mod chain {st['chain']} archives {[os.path.basename(f) for f in lv]} stage {which}")
    # ---- extract (once per source signature)
    ldir_root = os.path.join(work, "level"); odir = os.path.join(work, "objects")
    if not st.get("extracted"):
        t0 = time.time(); shutil.rmtree(ldir_root, ignore_errors=True); shutil.rmtree(odir, ignore_errors=True)
        nl = gamefs.extract(lv, ldir_root, want=lambda n: not n.endswith(SKIP_EXT))
        no = objfiles.write(odir, gamefs.read_entries(objs + lv, lambda n: n.endswith(".con")))   # s8t441: one file instead of thousands (tools/objfiles.py: 12 s + 40 s of reading them -> 0.5 s)
        st["extracted"] = True; save(); log(f"extracted level {nl} files, object templates {no} files in {time.time() - t0:.0f} s")
        if gamefs.BAD_ENTRIES: log(f"s8t418: skipped {len(gamefs.BAD_ENTRIES)} archive entries that would not unpack: {gamefs.BAD_ENTRIES[:5]}")
    if not objfiles.isdir(odir): objfiles.write(odir, gamefs.read_entries(objs + lv, lambda n: n.endswith(".con")))   # (a cleaned work folder)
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
    env = dict(os.environ); env.setdefault("OPENBLAS_NUM_THREADS", "1"); env.setdefault("OMP_NUM_THREADS", "1")   # s8t498 ONEBLAS
    env["PYTHONPATH"] = os.pathsep.join([os.path.join(HERE, "pylib"), os.path.join(HERE, "brainlib"), TOOLS] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    shared = os.path.join(HERE, "mapwork", "_shared")   # s8t441: what all maps of a mod have in common (tools/tplres.py: the table of the mod's object templates)
    for f_ in (os.listdir(shared) if os.path.isdir(shared) else ()):
        try:
            if time.time() - os.path.getmtime(os.path.join(shared, f_)) > 30 * 86400: os.remove(os.path.join(shared, f_))
        except OSError: pass
    env.update(BF_TPL_CACHE=shared, BF_COLL_INHERIT="1", BF_OBJ_RFAS=os.pathsep.join(objs + lv), BF_MESH_RFAS=os.pathsep.join(meshes + lv))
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
    def _bench(name, args):
        """s8t441, env BF_BENCH=1 (tools/stepbench.py): the step's command, its input files as they were and what it made, kept in <work>/bench/<step> - a quicker version of a step is compared with it byte for byte"""
        b_ = W(os.path.join("bench", name)); shutil.rmtree(b_, ignore_errors=True); os.makedirs(os.path.join(b_, "in")); os.makedirs(os.path.join(b_, "out")); t_ = time.time()
        fs_ = {os.path.basename(a_) for q_ in args for a_ in q_.split("|") if os.path.dirname(os.path.abspath(a_)) == os.path.abspath(work)}; was_ = {}
        for f_ in fs_:
            if os.path.isfile(W(f_)):
                was_[f_] = os.path.getmtime(W(f_))
                try: os.link(W(f_), os.path.join(b_, "in", f_)) if f_.startswith(("graph.", "store.")) else shutil.copy2(W(f_), os.path.join(b_, "in", f_))
                except OSError: shutil.copy2(W(f_), os.path.join(b_, "in", f_))
        json.dump({"args": args, "work": os.path.abspath(work), "env": {k_: v_ for k_, v_ in env.items() if k_.startswith("BF_") and k_ != "BF_BENCH"}}, open(os.path.join(b_, "cmd.json"), "w"))
        def done():
            for f_ in fs_:
                if os.path.isfile(W(f_)) and was_.get(f_) != os.path.getmtime(W(f_)):
                    try: os.link(W(f_), os.path.join(b_, "out", f_)) if f_.startswith(("graph.", "store.")) else shutil.copy2(W(f_), os.path.join(b_, "out", f_))
                    except OSError: shutil.copy2(W(f_), os.path.join(b_, "out", f_))
            json.dump({"s": round(time.time() - t_, 1)}, open(os.path.join(b_, "time.json"), "w"))
        return done
    def run(name, args, outputs, need=()):
        """child process; outputs = [(work file, Maps file)] copied when it succeeded"""
        if st["steps"].get(name, {}).get("ok"): return True
        if any(not st["steps"].get(n, {}).get("ok") for n in need): log(f"{name}: skipped (needs {need})"); return False
        if env.get("BF_HOLD"): gamewait.hold(log, name, env["BF_HOLD"])   # s8t513 BGWAIT
        t0 = time.time(); fl = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        mk_ = {}
        if name == "worldnav":   # s8t340 (wnkeep): which survey this worldnav reads, recorded BEFORE it starts - a run that is killed leaves it for the next build
            try: mk_ = {"start": round(t0), "store_mt": os.path.getmtime(W("store.pkl"))}
            except OSError: mk_ = {"start": round(t0)}
            with LOCK: st["steps"][name] = dict(ok=False, **mk_); save()
        bn_ = _bench(name, args) if os.environ.get("BF_BENCH") else None
        with open(W(name + ".log"), "w") as lf:
            r = subprocess.call([sys.executable, os.path.join(TOOLS, args[0])] + args[1:], cwd=work, env=env, stdout=lf, stderr=subprocess.STDOUT, creationflags=fl)
        if bn_: bn_()
        ok = r == 0 and all(os.path.exists(w) and os.path.getsize(w) > 0 for w, _ in outputs)
        if ok:
            for w, m in outputs:
                if m: shutil.copy2(w, os.path.join(out, m))
        try: tail = open(W(name + ".log"), errors="replace").read()[-300:].strip().replace("\n", " | ")
        except OSError: tail = ""
        with LOCK: st["steps"][name] = dict({"ok": ok, "s": round(time.time() - t0), "rc": r}, **mk_); save()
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
        base_ = not os.path.exists(vj) and mod.lower() != "bf1942"; had_ = (st["steps"].get("navalgen") or {}).get("ok")   # s8t456 VDBBASE
        if not os.path.exists(vj): vj = os.path.join(HERE, "vehicles_bf1942.json")
        if not had_: st["vdb_base"] = base_
        nd = W("naval"); w1_ = beside(lambda: run("laddergen", ["laddergen.py", init, W("ladders.json")], [(W("ladders.json"), "ladders.json")])); w2_ = beside(lambda: run("stripprior", ["tplprior.py", "--build", key, "--out", W("strip_prior.json")], [(W("strip_prior.json"), "strip_prior.json")]))   # (what they are: below)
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
        w1_()
        cl_ = _climbs(out)   # s8t510 LADDERLINK
        if cl_ != (st.get("climbs") or []):
            st["climbs"] = cl_
            if st["steps"].get("bldlinks"): st["steps"].pop("bldlinks", None); st["slow_done"] = False; log(f"laddergen: {len(cl_)} ladders a man can climb - the links through buildings are made again with them")
            save()
        # v59z175 (USER 2026-11-22: 'Build the new-map strip prior from the shared object data'): gap / jump strip cells the other maps' surveys learned
        # near the same object templates (tools/tplprior.py --build) -> strip_prior.json; brainlib/survey.py probes those strips first. Optional.
        w2_()
    roads_ = lambda: None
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
        elif ok_n and ((st.get("shore_new") and len(_closed_points(out, lk, work)) < st["shore_new"]) or _navbox(os.path.join(out, f"nav_{lk}.bin")) != _navbox(W(f"nav_{lk}_nolinks.bin"))):
            # v59z90: the walking map was rebuilt with another box (GEN 10: spawn points inside) - the file with building links still has the
            # old box; both files must cover the same cells, so the new one stands in until bldlinks (stage SLOW) has rebuilt the links
            shutil.copy2(W(f"nav_{lk}_nolinks.bin"), os.path.join(out, f"nav_{lk}.bin")); st["steps"].pop("bldlinks", None); st["slow_done"] = False; sh_ = st.pop("shore_new", None); save()   # second review s8t340: + slow_done
            for q_ in (f"nav_{lk}_prelearn.bin", f"nav_{lk}_nolinks_prelearn.bin"):   # s8t437: the kept originals of the old map (navrules, survey, the simulator read them)
                try: os.remove(os.path.join(out, q_))
                except OSError: pass
            log(f"walking map {'opened at a played point' if sh_ else 'box changed'}, box {_navbox(W(f'nav_{lk}_nolinks.bin'))}: nav_{lk}.bin replaced by the new map without building links until bldlinks has run")
        run("vehmap", ["vehmap.py", init, W("vehicles.json"), odir], [(W("vehicles.json"), "vehicles.json")])
        run("padtypes", ["padtypes.py", os.path.join(out, "vehicles.json"), odir, W("padtypes.json")], [(W("padtypes.json"), "padtypes.json")])   # s8t506 PADTYPES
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
                   [os.path.join(TOOLS, n_) for n_ in ("assetaudit.py", "levelveh.py", "vehphys.py", "vehsize.py")] + [os.path.join(HERE, "brainlib", "vehlearn.py"), os.path.join(HERE, "switches.txt")]   # s8t344 verify: vgunarmed / levelveh change the output
            sig_ = [[os.path.basename(p_), round(os.path.getmtime(p_)), os.path.getsize(p_)] for p_ in ins_ if os.path.exists(p_)]
            for n_ in ("levelveh", "assets"):
                if (st["steps"].get(n_) or {}).get("sig") != sig_: st["steps"].pop(n_, None)
            if _lv_on and run("levelveh", ["levelveh.py", odir, os.path.join(HERE, "modwork", mod, "game"), os.path.join(out, "vehicles.json"), vdb_, W("vehicles_level.json"), "--kits"] + kdb_ + ["--meshes", os.pathsep.join(os.path.abspath(p_) for p_ in list(meshes) + list(lv))],   # s8t487: hull sizes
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
            sig_ = [[os.path.basename(p_), round(os.path.getmtime(p_)), navio.size(p_)] for p_ in ins_ if os.path.exists(p_)]   # s8t501: the unpacked size (packing a map changes nothing)
            if (st["steps"].get("taximap") or {}).get("sig") != sig_: st["steps"].pop("taximap", None)
            if run("taximap", ["taximap.py", HERE, key, mod, W("taxi_routes.json")], [(W("taxi_routes.json"), "taxi_routes.json"), (W("runways.json"), "runways.json")]) and "sig" not in st["steps"]["taximap"]:
                st["steps"]["taximap"]["sig"] = sig_; save()
        roads_ = beside(road_step)   # s8t426: after vnavgen (its ground) and taximap (its runways)
    if which in ("slow", "all") and st.get("fast_done"):
        # s8t513 BGWAIT (tools/gamewait.py): an open slow step (a new map, a newer generator) waits for the end of the game; nothing to do = no waiting
        if gamewait.on() and not all((st["steps"].get(n) or {}).get("ok") for n in ("worldnav", "navstep", "spotgen", "bldlinks")):
            env["BF_HOLD"] = W("bgwait.txt"); roads_(); gamewait.hold(log, "building interiors", env["BF_HOLD"]); gamewait.turn()
        if which == "slow": naval_steps()   # v59z105
        if not st["steps"].get("worldnav", {}).get("ok"):   # v59z221: the building graph is made again - the files the learned building routes belong to
            _keep_old(out, W, lk)
        # review s8t340 (FACT [V FH_Battle_Of_Foy build.json / mapwork]: gen 22, slow_done, survey ok, store.pkl gone - deleted after slow_done; GEN 23 drops
        # vclear when the vehicle-map box changes and vclear.py loads store.pkl -> it would fail on every such map for good): a step that reads the mesh
        # store is to run and store.pkl is gone -> survey again first
        try:   # s8t337 switch trapaudit (read here: final review s8t340 - a step switched off never runs, so it is no reason to make the survey again)
            sys.path.insert(0, HERE); from brainlib import switches as _sw37; _ta_on = _sw37.flag("trapaudit", True)
        except Exception: _ta_on = True
        # s8t454 (FACT [V Tarawa build.log 2026-12-17 00:11:35]: 'doorcheck: FAILED rc 1 ... No such file ... store.pkl' - the check below dropped the step because the building map
        # had changed, AFTER this list was made: nobody had asked for the survey's file): the same test first
        try:
            if json.load(open(os.path.join(out, DOORCELLS))).get("n") != struct.unpack_from("<i", zlib.decompressobj().decompress(open(next(p_ for p_ in (W("nav_bld.bin"), os.path.join(out, "nav_bld.bin")) if os.path.exists(p_)), "rb").read(4096), 64), 5)[0]: st["steps"].pop("doorcheck", None)
        except Exception: pass
        nd_ = [n_ for n_ in ("vclear", "vdeck", "vledge", "climb", "gatelanes", "worldnav", "navclear", "navbridge", "navstep", "spotgen", "geowalls", "trapaudit", "wayout", "doorcheck", "bldseal") + (("shoregen",) if _water_map(out, lk, work) else ())
               if not st["steps"].get(n_, {}).get("ok") and (n_ not in ("vclear", "vdeck", "vledge", "climb") or os.path.exists(os.path.join(out, "vnav.bin"))) and (n_ != "trapaudit" or _ta_on)]
        if nd_ and st["steps"].get("survey", {}).get("ok") and not os.path.exists(W("store.pkl")):
            st["steps"].pop("survey", None); save(); log(f"survey: made again - store.pkl is gone and {', '.join(nd_)} read it")
        sv0_ = bool(st["steps"].get("survey", {}).get("ok"))   # s8t340 (wnkeep): the survey was not made again in this run
        run("survey", ["survey.py", so, W("store.pkl")], [(W("store.pkl"), None)])
        # s8t340 (FACT [V Broodseinde build.log]: 4 slow builds ended inside worldnav - the vehicles never got vclear, which needs only the survey and takes
        # 5-12 s on the other maps): vclear first, before the long building steps (it was after geowalls)
        def cars_():   # s8t441: the vehicles' steps, beside the building map
          roads_()
          if os.path.exists(os.path.join(out, "vnav.bin")): run("vclear", ["vclear.py", init, so, W("store.pkl"), hm, os.path.join(out, "vnav.bin"), W("vclear.bin")], [(W("vclear.bin"), "vclear.bin")], need=("survey",))   # v59z216, optional
          if os.path.exists(os.path.join(out, "vnav.bin")): run("vdeck", ["vdeck.py", init, so, W("store.pkl"), hm, os.path.join(out, "vnav.bin"), W("vdeck.json"), os.path.join(HERE, f"vehicles_{mod}.json")], [(W("vdeck.json"), "vdeck.json")], need=("survey",))   # s8t454: raised decks (piers) vehicles can drive on, optional
          if os.path.exists(os.path.join(out, "vnav.bin")): run("vledge", ["vledge.py", init, so, W("store.pkl"), hm, os.path.join(out, "vnav.bin"), W("vledge.json")], [(W("vledge.json"), "vledge.json")], need=("survey",))   # s8t499: the drop beside a bridge's road, optional
          if os.path.exists(os.path.join(out, "vnav.bin")): run("climb", ["climbgen.py", init, hm, os.path.join(out, "vnav.bin"), W("climb.bin")], [(W("climb.bin"), "climb.bin")])   # s8t500: true terrain heights, optional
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
        cars_w = beside(cars_); gates_w = beside(lambda: run("gatelanes", ["gatelanes.py", so, W("store.pkl"), hm, W("gate_lanes.json")] + (["--nav", W(f"nav_{lk}_nolinks.bin")] if os.path.exists(W(f"nav_{lk}_nolinks.bin")) else []), [(W("gate_lanes.json"), "gate_lanes.json")], need=("survey",)))   # v59z212, optional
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
                gm_, sm_ = os.path.getmtime(W("graph.bin")), os.path.getmtime(W("store.pkl"))
                same_ = (rec_.get("store_mt") is not None and abs(rec_["store_mt"] - sm_) < 1.0 and gm_ >= rec_.get("start", 0)) if isinstance(rec_, dict) else (sv0_ and gm_ >= sm_)
                gok_ = l2_.startswith("TOTAL nodes") and os.path.getsize(W("graph.bin")) > 0 and same_
            except OSError: gok_ = False
            if gok_: st["steps"]["worldnav"] = dict(rec_ if isinstance(rec_, dict) else {}, ok=True, kept=True); save(); log(f"worldnav: ok - kept the graph an earlier worldnav finished from this survey ({l2_[:100]})")
        if st["steps"].get("worldnav", {}).get("ok") and not st["steps"].get("navpack", {}).get("ok") and not os.path.exists(W("graph.bin")): st["steps"].pop("worldnav", None)   # s8t441: a build broken off before the binary form
        run("worldnav", ["worldnav.py", so, W("store.pkl"), hm, W("graph.bin"), "1"], [(W("graph.bin"), None)], need=("survey",))
        run("navpack", ["navpack.py", W("graph.bin"), W("nav_bld.bin")], [(W("nav_bld.bin"), None)], need=("worldnav",))
        for n in ("navclear", "navbridge", "navstep"):   # in place on the work copy (REFERENCE 7.4 order)
            run(n, [n + ".py", so, W("store.pkl"), hm, W("nav_bld.bin")], [(W("nav_bld.bin"), None)], need=("navpack",))
        if all(st["steps"].get(n, {}).get("ok") for n in ("navclear", "navbridge", "navstep")) and os.path.exists(W("nav_bld.bin")): shutil.copy2(W("nav_bld.bin"), os.path.join(out, "nav_bld.bin"))   # v59z105: a re-run with a cleaned work folder
        cars_w(); gates_w()
        if not os.path.exists(W("nav_bld.bin")) and os.path.exists(os.path.join(out, "nav_bld.bin")): shutil.copy2(os.path.join(out, "nav_bld.bin"), W("nav_bld.bin"))   # v59z90: a cleaned work folder
        spots_w = beside(lambda: run("spotgen", ["spotgen.py", so, W("store.pkl"), hm, cp, W("nav_bld.bin"), W("spots.bin")], [(W("spots.bin"), "spots.bin")], need=("navstep",)))   # s8t441: nothing below reads it
        # v59z91: decks over water (bridges, piers) - the cells beside them are blocked by the brain / the bake (brainlib/navrules.py 'deckrim');
        # from the map as built (work copy: no learned cells) + the building graph + the level's height map; optional (not part of slow_done)
        # s8t366 review: BEFORE bldlinks (was after geowalls) - bldlinks clears the wading cost on its deck cells (tools/navwater.deck_cells)
        run("deckrim", ["deckrim.py", W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), W("deck_rim.json")] + lv, [(W("deck_rim.json"), "deck_rim.json")], need=("navstep", "buildnav3"))
        # s8t440: banks beside deep water that no swimmer can climb (tools/shoregen.py) - before bldlinks (no links from the water to them); optional, maps with water
        # s8t441: the ways out of closed ground and the doorway check (what they are: below) run beside it - neither reads the shore file
        wn_ = [p_ for p_ in (W(f"nav_{lk}_nolinks.bin"), os.path.join(out, f"nav_{lk}_nolinks_prelearn.bin"), os.path.join(out, f"nav_{lk}_nolinks.bin")) if os.path.exists(p_)]
        way_w = beside(lambda: run("wayout", ["wayout.py", so, W("store.pkl"), hm, wn_[0], W("wayout.bin"), out], [(W("wayout.bin"), "wayout.bin")], need=("survey",))) if wn_ else (lambda: None)
        bp_ = next((p_ for p_ in (W("nav_bld.bin"), os.path.join(out, "nav_bld.bin")) if os.path.exists(p_)), None); door_w = lambda: None
        if bp_ and wn_:
            try: dn_ = json.load(open(os.path.join(out, DOORCELLS))).get("n"); bn_ = struct.unpack_from("<i", zlib.decompressobj().decompress(open(bp_, "rb").read(4096), 64), 5)[0]
            except Exception: dn_ = bn_ = None
            if dn_ != bn_: st["steps"].pop("doorcheck", None)
            dwas_ = bool(st["steps"].get("doorcheck", {}).get("ok")); lp_ = [p_ for p_ in (os.path.join(out, f"nav_{lk}.bin"),) if os.path.exists(p_) and st["steps"].get("bldlinks", {}).get("ok")]
            door_w = beside(lambda: run("doorcheck", ["doorcheck.py", so, W("store.pkl"), hm, wn_[0], bp_, W(DOORCELLS)] + lp_, [(W(DOORCELLS), DOORCELLS)], need=("survey", "navstep")))
        if _water_map(out, lk, work):
            pn_ = [p_ for p_ in (W(f"nav_{lk}_nolinks.bin"), os.path.join(out, f"nav_{lk}_nolinks_prelearn.bin"), os.path.join(out, f"nav_{lk}_nolinks.bin")) if os.path.exists(p_)]
            for n_ in ("deck_rim.json",):
                if not os.path.exists(W(n_)) and os.path.exists(os.path.join(out, n_)): shutil.copy2(os.path.join(out, n_), W(n_))
            ln_ = [p_ for p_ in (W(f"nav_{lk}.bin"), os.path.join(out, f"nav_{lk}.bin")) if os.path.exists(p_)]
            was_ = bool(st["steps"].get("shoregen", {}).get("ok"))
            if pn_: run("shoregen", ["shoregen.py", so, W("store.pkl"), hm, pn_[0], W("shore_walls.json")] + ln_[:1], [(W("shore_walls.json"), "shore_walls.json")], need=("survey",))
            if pn_ and not was_ and st["steps"].get("shoregen", {}).get("ok") and st["steps"].get("bldlinks", {}).get("ok"):
                try: in_ = json.load(open(W("shore_walls.json"))).get("info") or {}; bl_ = int(in_.get("bad_links") or 0) + int(in_.get("high_links") or 0)
                except (OSError, ValueError): bl_ = 0
                if bl_:
                    log(f"shoregen: {bl_} building links lead from the water to a bank nobody can climb or start on a floor high over it - bldlinks is made again"); st["steps"].pop("bldlinks", None)
                    _keep_old(out, W, lk)   # s8t441: what was learned about the old links is carried over (bldcarry below)
                    if not os.path.exists(W(f"nav_{lk}_nolinks.bin")): shutil.copy2(pn_[0], W(f"nav_{lk}_nolinks.bin"))
        # s8t441 WAYOUT (USER 2026-12-13 'make sure the fixes apply to all future map generations'): the walk out of every closed cell (tools/wayout.py); optional
        way_w()
        # s8t441 DOORCHECK: way-in points of buildings whose open ground lies behind a wall (tools/doorcheck.py); again when the building map was made again
        if bp_ and wn_:
            door_w()
            if not dwas_ and lp_ and st["steps"].get("doorcheck", {}).get("ok"):
                try: bl_ = int((json.load(open(W(DOORCELLS))).get("info") or {}).get("bad_links") or 0)
                except (OSError, ValueError): bl_ = 0
                if bl_:
                    log(f"doorcheck: {bl_} building links start or end behind a wall - bldlinks is made again"); st["steps"].pop("bldlinks", None)
                    _keep_old(out, W, lk)
                    if not os.path.exists(W(f"nav_{lk}_nolinks.bin")): shutil.copy2(wn_[0], W(f"nav_{lk}_nolinks.bin"))
                    if not os.path.exists(W("nav_bld.bin")): shutil.copy2(bp_, W("nav_bld.bin"))
        run("bldlinks", ["bldlinks.py", W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), W(f"nav_{lk}.bin")], [(W(f"nav_{lk}.bin"), f"nav_{lk}.bin")], need=("navstep", "buildnav3"))
        if all(os.path.exists(W("old_" + n_)) for n_ in ("nav_bld.bin", f"nav_{lk}.bin")) and st["steps"].get("bldlinks", {}).get("ok"):   # v59z221
            lf_ = os.path.join(out, "bld_learned.json"); st["steps"].pop("bldcarry", None)
            if os.path.exists(lf_): run("bldcarry", ["bldcarry.py", W("old_nav_bld.bin"), W(f"old_nav_{lk}.bin"), os.path.join(out, "nav_bld.bin"), os.path.join(out, f"nav_{lk}.bin"), lf_], [])
            for n_ in ("nav_bld.bin", f"nav_{lk}.bin"):
                try: os.remove(W("old_" + n_))
                except OSError: pass
        elif st["steps"].get("bldlinks", {}).get("ok"):   # s8t501: half a pair from an older version is of no use (_keep_old)
            for n_ in ("nav_bld.bin", f"nav_{lk}.bin"):
                if os.path.exists(W("old_" + n_)): os.remove(W("old_" + n_))
        if not os.path.exists(W(f"nav_{lk}.bin")) and os.path.exists(os.path.join(out, f"nav_{lk}.bin")): shutil.copy2(os.path.join(out, f"nav_{lk}.bin"), W(f"nav_{lk}.bin"))   # v59z213: link ends for geowalls
        run("geowalls", ["geowalls.py", so, W("store.pkl"), hm, W(f"nav_{lk}.bin"), W("geo_walls.json")], [(W("geo_walls.json"), "geo_walls.json")], need=("survey", "bldlinks"))   # v59z213, optional
        on_ = _open_n(work, out)   # s8t510 OPENLINK: ground the geometry has just opened - the ways in were worked out while it was blocked: once more
        if st["steps"].get("geowalls", {}).get("ok") and abs(on_ - int(st.get("openlink") or 0)) >= OPEN_REDO and bp_ and wn_ and os.path.exists(W("store.pkl")):
            st["openlink"] = on_; log(f"geowalls: {on_} cells of ground opened by the geometry - the ways into its trenches and buildings are made again")
            for n_ in ("doorcheck", "bldlinks", "geowalls"): st["steps"].pop(n_, None)
            save(); run("doorcheck", ["doorcheck.py", so, W("store.pkl"), hm, wn_[0], bp_, W(DOORCELLS)], [(W(DOORCELLS), DOORCELLS)], need=("survey", "navstep"))
            if not os.path.exists(W(f"nav_{lk}_nolinks.bin")): shutil.copy2(wn_[0], W(f"nav_{lk}_nolinks.bin"))
            if not os.path.exists(W("nav_bld.bin")): shutil.copy2(bp_, W("nav_bld.bin"))
            run("bldlinks", ["bldlinks.py", W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), W(f"nav_{lk}.bin")], [(W(f"nav_{lk}.bin"), f"nav_{lk}.bin")], need=("navstep", "buildnav3"))
            run("geowalls", ["geowalls.py", so, W("store.pkl"), hm, W(f"nav_{lk}.bin"), W("geo_walls.json")], [(W("geo_walls.json"), "geo_walls.json")], need=("survey", "bldlinks"))
        # s8t337: the trap audit (see MAPGEN_VER 22) - the walking map as built + the static evidence, the building map, the mesh store; optional
        # (switch trapaudit: _ta_on, read before the survey above)
        if _ta_on:
            vj_ = os.path.join(HERE, f"vehicles_{mod}.json")
            if not os.path.exists(vj_): vj_ = os.path.join(HERE, "vehicles_bf1942.json")
            run("trapaudit", ["trapaudit.py", so, W("store.pkl"), hm, W(f"nav_{lk}_nolinks.bin"), W("nav_bld.bin"), init, W("traps.json"), "--key", key, "--root", root,
                              "--mod", mod, "--level", level, "--vdb", vj_], [(W("traps.json"), "traps.json")], need=("survey", "navstep", "buildnav3"))
        # s8t459 BLDSEAL (USER 2026-12-17 FH Tarawa command bunker): can every spawn / gun / kit on the building map leave it with the doors shut? (tools/bldseal.py, ~1 s)
        vjs_ = os.path.join(HERE, f"vehicles_{mod}.json")
        run("bldseal", ["bldseal.py", W("nav_bld.bin") if os.path.exists(W("nav_bld.bin")) else os.path.join(out, "nav_bld.bin"), init, "-", W("bldseal.json"), "--key", key, "--root", root,
                        "--mod", mod, "--level", level, "--vdb", vjs_ if os.path.exists(vjs_) else os.path.join(HERE, "vehicles_bf1942.json")], [(W("bldseal.json"), "bldseal.json")], need=("buildnav3", "bldlinks"))
        spots_w(); st["slow_done"] = all(st["steps"].get(n, {}).get("ok") for n in ("navstep", "spotgen", "bldlinks")); save()
        if st["slow_done"]:   # the big intermediates (graph.json can be hundreds of MB) - logs stay
            for n in ("graph.bin", "graph.json", "graph.npz", "store.pkl", "bgwait.txt"):
                try: os.remove(W(n))
                except OSError: pass
    if which in ("slow", "all") and not any(os.path.exists(os.path.join(out, n_)) and time.time() - os.path.getmtime(os.path.join(out, n_)) < 1800 for n_ in ("navlearn_auto.lock", "navwater_auto.lock", "navslope_auto.lock")):
        for d_ in (out, work): navio.pack_folder(d_, log)   # s8t501 NAVPACK: files an older version left unpacked
    roads_(); log(f"BUILD {key} stage {which} done: fast {st.get('fast_done')} slow {st.get('slow_done')}")
    return 0

if __name__ == "__main__":
    try: sys.exit(main())
    except Exception:
        try:
            with open(os.path.join(HERE, "mapbuild_crash.log"), "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
        except OSError: pass
        sys.exit(1)
