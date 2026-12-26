"""v59z72 ONE RULE for which cells of the walking map the evidence opens or closes - used by navauto (at brain start) and tools/navlearn.py (the
bake), so the two cannot drift apart.
WHY (USER Tobruk test s8t141: bots piled against sandbags 'very frequently', 4 pics). FACTS [V s8t141 log + map]: stuck events 2204 in 14 min
(test before: 160); of the first 100 logged stuck positions 83 had, within 2 m ahead, a cell that v59z67 / v59z70 had opened only because a
replay player 'walked' it. tools/replaylearn.py counts a body up to WALK_DY_HI 2.0 m over the terrain as on the ground (the body point is 1.0 m
above the feet): a player who ran + jumped onto a 1 m sandbag wall and ran along / across it 'walked' those cells, and they became plain ground
on the map. The same test's strip survey (game rays) read those cells right: of 44 such stuck spots it had probed, 42 were 'wall', 2 'gap'.
RULE [D]: evidence = learned_blocks.json (bot stuck events), human_walk.json, human_jumps.json 'cells', strip_survey.json 'cells' (g / j).
  - a cell with learn_min or more stuck events is BLOCKED, whoever walked it (was: a human's walk outranked them);
  - a cell that is open on the map as first built stays open;
  - a cell that is blocked on the map as first built opens only as
      'walk+rays'  a player walked it AND the game's rays found its strip clear (survey 'g'), or
      'jump'       a jump crossed it (human_jumps cells) or the rays found a low obstacle (survey 'j') - crossed by jumping (jump links), or
      'rays'       the rays alone found it clear - only with SURVEY_OPEN_ALL (off: one test showed 2 of 44 wrong);
    every such cell is SOFT: a bot stuck in front of it with no jump left to try closes it (move.py learn_soft; for good from learn_min events).
  - v59z91: a 'deck rim' cell (deck_rim.json, tools/deckrim.py: beside a deck that stands DECK_H or more above it, decks over water) is
    BLOCKED before every other rule.
  - v59z199: the doorway / inside cells of a static room (obstacles.json 'open': a tent) are OPEN next; v59z200: a cell under barbed wire
    (hazards.json 'wires') is BLOCKED next; a cell under a small static object (obstacles.json 'cells', brainlib/hazards.py build_obstacles:
    sandbags, crates, barrels, hedgehogs, tent walls...) is BLOCKED next.
The map as first built = <nav>_prelearn.bin (kept by the first bake) or, on a map never baked, the file as it is."""
import json, math, os, struct
try: from . import navfile   # s8t501 NAVPACK
except ImportError: import navfile
LEARN_MIN, HUMAN_WALK_MIN = 2, 1
SURVEY_OPEN_ALL = False
# s8t509 WALLPROOF. FACT [V learned_blocks / human_walk / strip_survey of 55 maps]: of 2,974 cells closed by stuck bots 363 were walked by a player; the rays had looked at 58 of these: 46 clear, 12 a low obstacle. RULE [D] (switch wallproof): a cell that is
# open on the map as built, walked by a player and clear by the game's rays is no wall, however many bots got stuck there (comrades, vehicles) - open, soft (a stuck bot closes it for the round)
try:
    from . import switches as _sw509; WALLPROOF_ON = _sw509.flag("wallproof", True)
except Exception: WALLPROOF_ON = True
WALL_RUN_MIN, WALL_RUN_LEARNED = 3, 2   # [D] v59z146 wall lines (see plan)
# s8t490 SPAWNWALL. FACT [V Alpenfestung learned_blocks.json + 5 server rounds 2026-12-21]: men stuck 14 times at (1172.8,784.8) beside the Lumbermill flag, a static wall 0.42 m ahead each time; the cell (1172,785) had 39 stuck
# events and was held back at every start (a vehicle spawner within VSPAWN_R) - the one hole in the bunker1_m1 wall row 1170..1178. RULE [D]: a learned cell at a spawner with SPAWN_WALL_N events that touches a wall cell of the
# geometry (geo / obst) is that wall. Over all maps: 10 cells (Alpenfestung 2, FH Omaha 8), none of the parked-plane cells of Market Garden / Fall Weiss / Midway (no wall beside them). Switch spawnwall
try:
    try: from .switches import flag as _fl_sw
    except ImportError: from switches import flag as _fl_sw
    SPAWNWALL_ON = _fl_sw("spawnwall", True)
except Exception: SPAWNWALL_ON = True
SPAWN_WALL_N = 8
VSPAWN_R = 6.0   # [D] v59z95: a learned (stuck) cell this near a vehicle spawner is not applied - see plan()

# v59z100 FENCE OBJECTS AND FAILED JUMP LINKS (USER Market Garden test 6, pic: Allied soldiers 'going back and forth at this corner seemingly
# unable to get out'). FACTS [V test 6 log + map files]: bots 13, 19, 44, 45 stood at (1124-1127,1378-1382) from 16:56:12 to the end of the game,
# west of the church yard fence (churcfence_m1 at (1127.49,1381.99), z 1374-1390.5; its gate is at z 1391-1396). The walking map as built
# blocks the fence line; the strip survey read it 'j' (knee ray hits the stone base, the rays above pass the iron railing: 'chest (0, 0.0)
# knee (1, 0.341, 0x8FB490)'), so the cells were opened and jump links s1125,1378,1129,1378 / s1125,1379,1129,1379 laid across it.
# 'JUMPSPOT link s1125,1378,1129,1378 off for this run: 3 jumps, none got over'; 'JUMPSTUCK bot44 still stuck (2.0 m since the jump)'. The
# same object is in hazards.json as a fence the bots are steered around ('HAZARD bot19 obstacle churcfence_m1 on its way -> detour'): route
# and steering disagreed. A failed link was only 'off for this run'. RULES [D]:
#   - a cell under a FENCE OBJECT's footprint (hazards.json 'fences', brainlib/hazards.py v59z17) is not opened by the survey's 'j'; a
#     player's own jump across it (human_jumps cells) still opens it;
#   - a survey link that failed JUMP_FAIL_N jumps with none over (jump_failed.json, written by move.py at the round's end) is closed for
#     good: its strip cells stay blocked and the link is not loaded.
JUMP_FAIL_N = 3
def strip_cells(key):
    """the 1 m cells strictly between the two open end cells of a survey strip key 'ax,az,bx,bz' (an 's' prefix is ignored)"""
    try: ax, az, bx, bz = (int(q) for q in key.lstrip("s").split(","))
    except ValueError: return []
    n = max(abs(bx - ax), abs(bz - az))
    return [(ax + round((bx - ax) * q / n), az + round((bz - az) * q / n)) for q in range(1, n)] if n > 1 else []
def fence_cells(lvl):
    """{'x,z': template name} of every 1 m cell under a fence object's footprint (hazards.json: x, z, cos, sin, [lx0, lx1, lz0, lz1], name, y)"""
    try: fs = json.load(open(os.path.join(lvl, "hazards.json"))).get("fences") or []
    except (OSError, ValueError): return {}
    out = {}
    for f in fs:
        try: ox, oz, c, s_, fp, name = float(f[0]), float(f[1]), float(f[2]), float(f[3]), [float(q) for q in f[4]], str(f[5])
        except (TypeError, ValueError, IndexError): continue
        nx = int((fp[1] - fp[0]) / 0.25) + 1; nz = int((fp[3] - fp[2]) / 0.25) + 1
        for a in range(nx + 1):
            lx = min(fp[1], fp[0] + 0.25 * a)
            for b in range(nz + 1):
                lz = min(fp[3], fp[2] + 0.25 * b)
                out[f"{int(math.floor(ox + c * lx + s_ * lz))},{int(math.floor(oz - s_ * lx + c * lz))}"] = name   # world = (c*lx + s*lz, -s*lx + c*lz), hazards._in_rect
    return out
# v59z200 BARBED WIRE ON THE WALKING MAP (USER 2026-11-28 Omaha Charlie test 3: 'Bots still routinely kill themselves on barbed wire'). FACTS [V replays
# 20261128-154901 / -155540, scratchpad rep_wire.py]: FH_Barbwire_m1 hurts 5 hp about once a second with no attacker (soldiers have 30 hp) and blocks
# the body; round 2: 22 Allied deaths inside a coil footprint from wire hits only + 8 mixed with fire; the game's pathmap (the walking map) does not
# hold spawned wire, so routes, hold slots (bot28 OBJHOLD slot (970.9,1078.0) in coil 37) and gun walks (bot8 GUNWALK through coil 113) went into it.
# Offline (wire_routes.py, 2D + building links, doors open as the fields are baked): with every coil shut all five points stay reachable from the
# beach and the bluff is reached through the bunkers only. RULE [D]: every 1 m cell under a barbed-wire footprint (hazards.json 'wires' with
# 'barb', + WIRE_PAD_M) is BLOCKED (after the deck rim and a room's doorway, before everything else); a coil the brain saw blown opens at run
# time (brainlib/breach.py) - the walking fields stay as baked (the bunker route stays first).
WIRE_PAD_M = 0.25
# s8t500 SPIKENAV. FACT [V Broodseinde bs506, bot7 15:50:03-15:50:18]: BF1918's own wire (o_nvabwire01x2_m1) is a 'stake' of hazards.json (s8t444): the guard stops men in front of it, but the walking map did not hold it, so routes led through it
# and men stood before it, turned and jumped (27 of the round's 'goal inside barbed wire' lines at one route point, 17 stuck reports). RULE [D]: the cells under stakes are shut like those under barbed wire. Switch spikenav
try:
    from . import switches as _sw500; SPIKENAV_ON = _sw500.flag("spikenav", True)
except Exception: SPIKENAV_ON = True
def wire_cells(lvl):
    """{'x,z': template} of every 1 m cell under a barbed-wire footprint (+ WIRE_PAD_M) - hazards.json 'wires'"""
    try: hz = json.load(open(os.path.join(lvl, "hazards.json"))); ws = list(hz.get("wires") or [])
    except (OSError, ValueError): return {}
    if SPIKENAV_ON and (hz.get("_ver") or 0) >= 8: ws += hz.get("spikes") or []   # s8t500 (older files call planks stakes)
    out = {}
    for f in ws:
        try: ox, oz, c, s_, fp, name = float(f[0]), float(f[1]), float(f[2]), float(f[3]), [float(q) for q in f[4]], str(f[5])
        except (TypeError, ValueError, IndexError): continue
        if "barb" not in name and not name.endswith("|spike"): continue
        x0_, x1_, z0_, z1_ = fp[0] - WIRE_PAD_M, fp[1] + WIRE_PAD_M, fp[2] - WIRE_PAD_M, fp[3] + WIRE_PAD_M
        nx = int((x1_ - x0_) / 0.25) + 1; nz = int((z1_ - z0_) / 0.25) + 1
        for a in range(nx + 1):
            lx = min(x1_, x0_ + 0.25 * a)
            for b in range(nz + 1):
                lz = min(z1_, z0_ + 0.25 * b)
                out[f"{int(math.floor(ox + c * lx + s_ * lz))},{int(math.floor(oz - s_ * lx + c * lz))}"] = name
    return out
# s8t337 TRAP AUDIT (USER 2026-12-04: '... I want the mod to be able to audit and fix issues on its own'): tools/trapaudit.py (map build) writes traps.json - the
# 1 m cells a soldier's body walks through from a spawn / gun / kit to the open map that the map as built + the static evidence shut ('open': trench floors, the
# insides of sandbag rings that obstacles.json fills solid) and the cells over the lowest low wall of a shut-in pocket ('jump', crossed by the trap jump links).
# RULE [D]: a trap cell is OPEN (after the deck rim, a room's doorway and barbed wire; before obstacles, geometry walls and learned cells) and SOFT (a stuck bot
# closes it for the run, move.py learn_soft); cells / places the run-time stuck ledger (brainlib/stuckaudit.py) found not to help are left out (stuck_audit.json
# 'trap_off'). FACT [V scratchpad t337 traps_foy.json]: Foy - the east pits E10-E12, gun 20's ring, the MG42 ring (1068,1017) and the Allied base spawn slots
# are pockets (walls 0.5-0.93 m); 314 open + 44 jump cells. Switch 'trapuse' (0 = as before).
try:
    from . import switches as _sw37
    TRAP_ON = _sw37.flag("trapuse", True); LEDGER_ON = _sw37.flag("stuckaudit", True) and _sw37.flag("selffix", True)
except Exception:
    try:
        import switches as _sw37; TRAP_ON = _sw37.flag("trapuse", True); LEDGER_ON = _sw37.flag("stuckaudit", True) and _sw37.flag("selffix", True)
    except Exception: TRAP_ON = LEDGER_ON = True
def trap_cells(lvl):
    """{'x,z': 'open' | 'jump' | 'off'} of Maps/<level>/traps.json (no file = {}). 'off' = a cell of stuck_audit.json 'trap_off' (or every cell with switch
    trapuse 0): it stays in the evidence so plan() puts it back to the other rules / the map as built - the background bake (tools/navlearn_auto.py) may have
    baked it open into the walking file, and a cell no evidence names keeps what the file says"""
    try: d = json.load(open(os.path.join(lvl, "traps.json")))
    except (OSError, ValueError): return {}
    if not isinstance(d, dict) or d.get("_ver") != 1: return {}
    out = {k: "open" for k in (d.get("open") or {})}
    out.update({k: "jump" for k in (d.get("jump") or {})})
    try: off = (json.load(open(os.path.join(lvl, "stuck_audit.json"))).get("trap_off") or {}) if LEDGER_ON else {}   # review: switches stuckaudit / selffix 0 = no remedy acts
    except (OSError, ValueError, AttributeError): off = {}
    for k in out:
        if not TRAP_ON or k in off: out[k] = "off"
    return out
def jump_failed(lvl):
    """{link key 's ax,az,bx,bz'} of the survey links that failed for good (jump_failed.json: key -> [jumps over, jumps not over])"""
    try: d = json.load(open(os.path.join(lvl, "jump_failed.json"))).get("links") or {}
    except (OSError, ValueError): return set()
    return {k for k, v in d.items() if isinstance(v, list) and len(v) == 2 and v[0] == 0 and v[1] >= JUMP_FAIL_N}
def _failed_cells(lvl):
    out = set()
    for k in jump_failed(lvl):
        if str(k).startswith("s"): out.update(f"{x},{z}" for x, z in strip_cells(k))   # s8t341: the geometry links' 'g' keys name no strip
    return out
def geo_fences(lvl):
    """s8t498 FENCES (tools/fences.py, rules at nav.FENCE_DY): the map build's borders between open cells nobody can cross on foot -> ([[x, z, dir, step]], [[x, z, height of the ground]]); empty without
    the file / with switch fences 0"""
    try:
        from . import switches as _sw98
        if not _sw98.flag("fences", True): return [], []
        whole = _sw98.flag("fencewhole", True) and _sw98.flag("deadexit", True)
    except Exception: whole = False
    try: d = json.load(open(os.path.join(lvl, "geo_walls.json")))
    except (OSError, ValueError): return [], []
    if not isinstance(d, dict) or (d.get("_ver") or 0) < 5: return [], []
    ok = lambda L: [e for e in L or [] if isinstance(e, (list, tuple)) and len(e) >= 3 and all(isinstance(v, (int, float)) for v in e)]
    H = ok(d.get("fence_holes")) if whole else []   # s8t500 FENCEWHOLE: the walls without the holes left for cut-off pieces - deadexit.py leads men out of those
    return ok(d.get("fences")) + H, ok(d.get("fence_ground"))
def geo_links(lvl):
    """s8t341 (tools/geowalls.py ver 3, rules at CLIFF_DY there): the map build's jump links up low steps -> [(take-off x, z, direction x, z, key)] for
    Mover.add_links; links that failed for good (jump_failed.json, 'g' keys, brainlib/move.py save_jump_failed) are left out; [] without the file / switch geojump 0"""
    try:
        from . import switches as _sw41
        if not _sw41.flag("geojump", True): return []
    except Exception: pass
    try: d = json.load(open(os.path.join(lvl, "geo_walls.json")))
    except (OSError, ValueError): return []
    if not isinstance(d, dict) or (d.get("_ver") or 0) < 3: return []
    bad = jump_failed(lvl); out = []
    for e in d.get("jumps") or []:
        try:
            x0, z0, ux, uz, key = float(e[0]), float(e[1]), float(e[2]), float(e[3]), str(e[4])
            n_ = math.hypot(ux, uz)
            if n_ > 1e-6 and key not in bad: out.append((x0, z0, ux / n_, uz / n_, key))
        except (TypeError, ValueError, IndexError): pass
    return out
def _cells(lvl, name):
    try: return json.load(open(os.path.join(lvl, name))).get("cells", {}) or {}
    except (OSError, ValueError): return {}
# s8t342 GEO OPEN (USER 2026-12-05 Broodseinde quick test: 'Bots still can't get to the two artillery pieces in the allied spawn'). FACT [V scratchpad t342
# slope342.py / bld342.py]: the whole British base (both 6in guns, the Stokes pits, a spawn, the British trench lines) lay in one blocked blob of the game's
# infantry map that tools/navslope.py v5 kept shut as an 'enclosed yard'. tools/geowalls.py ver 4 opens such ground where the collision geometry agrees (rules at
# its OPEN_MAX_DEG) -> geo_walls.json 'open'. RULE [D]: such a cell, blocked on the map as first built, is OPEN - after the deck rim, a room's doorway, barbed
# wire, trap cells, small static objects, geometry walls and learned cells (all of those win), not soft (a stuck bot's probes still learn it shut: nav.learn).
# Switch geoopen (0 = as before).
def geo_open(lvl):
    """{'x,z': 'a' | 'b' | 'off'} of geo_walls.json 'open' (ver >= 4), {} without the file. Review s8t342 (as trap_cells): 'off' = opened by an earlier map
    build, not by this one, or every key with switch geoopen 0 - plan() names the cell so it goes back to the other rules / the map as built (the background
    bake may have written it open into the walking file, and a cell no evidence names keeps what the file says)"""
    on_ = True
    try:
        from . import switches as _sw42
        on_ = _sw42.flag("geoopen", True)
    except Exception: pass
    try: d = json.load(open(os.path.join(lvl, "geo_walls.json")))
    except (OSError, ValueError): return {}
    if not isinstance(d, dict) or (d.get("_ver") or 0) < 4: return {}
    o = d.get("open") or {}
    if not isinstance(o, dict): return {}
    return o if on_ else {k: "off" for k in o}
def open_ground(nv, folder):
    """s8t510 OPENLINK. FACT [V Broodseinde]: the map build worked out the ways into trenches and buildings (doorcheck, bldlinks, bldseal) on the walking map as first built, where the ground of geo_open is still
    blocked: 0 of 6940 links and none of 14,676 way-in points of the British base's trenches led anywhere. RULE: those steps open that ground on their own copy first (the file itself stays as built; the brain
    opens it at start, navrules.plan) -> number of cells opened. folder: the build's work folder; without a geo_walls.json there the level's own (Maps)"""
    for d in (folder, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Maps", os.path.basename(os.path.abspath(folder)))):
        if os.path.exists(os.path.join(d, "geo_walls.json")): break
    else: return 0
    if not isinstance(nv.grid, bytearray): nv.grid = bytearray(nv.grid)
    n = 0
    for c, v in geo_open(d).items():
        if v == "off": continue
        try: x, z = (int(q) - o for q, o in zip(c.split(","), (nv.x0, nv.z0)))
        except ValueError: continue
        if 0 <= x < nv.w and 0 <= z < nv.h and nv.grid[z * nv.w + x]: nv.grid[z * nv.w + x] = 0; n += 1
    return n
def evidence(lvl):
    return dict(learned=_cells(lvl, "learned_blocks.json"), walk=_cells(lvl, "human_walk.json"), jumps=_cells(lvl, "human_jumps.json"), survey=_cells(lvl, "strip_survey.json"),
                deckrim=_cells(lvl, "deck_rim.json"),   # v59z91: cells beside an elevated deck over water (tools/deckrim.py) - always blocked
                fence=fence_cells(lvl), jfail=_failed_cells(lvl),   # v59z100
                vspawn=_vspawns(lvl),
                obst=_cells(lvl, "obstacles.json"),   # v59z199: under small static objects (brainlib/hazards.py build_obstacles) - blocked
                geo=_cells(lvl, "geo_walls.json"),    # v59z213: static objects by the collision geometry (tools/geowalls.py, map build) - blocked unless walked
                obst_open=_obst_open(lvl),            # v59z199: doorway + inside of a static room (a tent) - open
                wire=wire_cells(lvl),                 # v59z200: under barbed wire - blocked
                shore=shore_cells(lvl),               # s8t440: open cells beside deep water no swimmer can climb up to (tools/shoregen.py, map build) - blocked unless walked
                trap=trap_cells(lvl),                 # s8t337: a soldier body's way out of / into a spawn / gun / kit pocket (tools/trapaudit.py) - open, soft
                geo_open=geo_open(lvl))               # s8t342: ground the game's map left blocked that the geometry opens (tools/geowalls.py ver 4) - open
SWIM_GOOD_N, SWIM_GOOD_R = 3, 2   # [D] s8t440: real swim exits at a spot that open the shore walls within SWIM_GOOD_R cells of it (more than twice the stalls there)
def shore_cells(lvl):
    """s8t440 {'x,z': rise} of shore_walls.json 'cells' (rule at tools/shoregen.py) without those beside a proven swim exit; {} with the switch swimshore 0"""
    try:
        from . import switches as sw_
        if not sw_.flag("swimshore", True): return {}
    except ImportError: pass   # (tools run with brainlib itself on the path)
    c = _cells(lvl, "shore_walls.json")
    if not c: return {}
    try: sx = json.load(open(os.path.join(lvl, "swim_exits.json")))
    except (OSError, ValueError): return c
    b_ = sx.get("bad") or {}
    for key, n in (sx.get("good") or {}).items():
        if n < SWIM_GOOD_N or n <= 2 * b_.get(key, 0): continue
        try: x, z = (int(v) for v in key.split(","))
        except ValueError: continue
        for dx in range(-SWIM_GOOD_R, SWIM_GOOD_R + 1):
            for dz in range(-SWIM_GOOD_R, SWIM_GOOD_R + 1): c.pop(f"{x + dx},{z + dz}", None)
    return c
def _obst_open(lvl):
    try: return json.load(open(os.path.join(lvl, "obstacles.json"))).get("open", {}) or {}
    except (OSError, ValueError): return {}
def _vspawns(lvl):
    """v59z95: [(x, z)] of every vehicle spawner of the level (Maps/<level>/vehicles.json, co-op + Conquest)"""
    try: d = json.load(open(os.path.join(lvl, "vehicles.json")))
    except (OSError, ValueError): return []
    out = []
    for s in [s_ for k_, L_ in d.items() if k_.startswith("vehicle_spawns") and isinstance(L_, list) for s_ in L_]:   # s8t347: every mode's list
        try: out.append((float(s["pos"][0]), float(s["pos"][2])))
        except (KeyError, IndexError, TypeError, ValueError): pass
    return out
def deck_cells(lvl):
    """v59z91: (deck {'x,z': surface height}, rim {'x,z': 1}, deck_h) of Maps/<level>/deck_rim.json, empty when there is none"""
    try: d = json.load(open(os.path.join(lvl, "deck_rim.json")))
    except (OSError, ValueError): return {}, {}, 1.5
    return d.get("deck") or {}, d.get("cells") or {}, float(d.get("deck_h") or 1.5)
def deck_purge(lvl, log=print):
    """v59z91: stuck events counted on deck / rim cells before the brain knew the levels apart (s8t162: 196 cells with 2+ events on the Arnhem
    bridge footprint, from bots UNDER the deck - the bridge was closed in the 2D map) are taken out of learned_blocks.json ONCE per deck file
    (marker 'deck_purge' = its cell counts); later events there are counted only from a bot on the deck's own level (nav.learn) [D]"""
    deck, rim, _ = deck_cells(lvl)
    if not deck: return 0
    fp = os.path.join(lvl, "learned_blocks.json")
    try: d = json.load(open(fp))
    except (OSError, ValueError): return 0
    mark = [len(deck), len(rim)]
    if d.get("deck_purge") == mark: return 0
    c = d.get("cells") or {}; gone = [k for k in c if k in deck or k in rim]
    for k in gone: c.pop(k, None)
    d["cells"] = c; d["deck_purge"] = mark
    try: json.dump(d, open(fp, "w"), indent=0)
    except OSError as e: log(f"NAVRULES deck purge not saved: {e!r}"); return 0
    log(f"NAVRULES deck purge: {len(gone)} learned cells on {len(deck)} deck / {len(rim)} rim cells removed from learned_blocks.json (counted before the levels were told apart)")
    return len(gone)
def fence_purge(lvl, log=print):
    """s8t498 FENCES: the cells men learned shut beside a border the map did not know (Broodseinde: 121 of 639 lie at a fence) go back to 'never stuck here' ONCE per list of fences (marker 'fence_purge' = their number): the fence explains
    those jams, the learned cells would keep the trench shut. Count 0, not removed: plan() then gives the cell back as it was built, also where a bake wrote it shut"""
    fences, _ = geo_fences(lvl)
    if not fences: return 0
    fp = os.path.join(lvl, "learned_blocks.json")
    try: d = json.load(open(fp))
    except (OSError, ValueError): return 0
    if not isinstance(d, dict) or d.get("fence_purge") == len(fences): return 0
    at = {f"{int(x) + i},{int(z) + j}" for x, z, s, *_ in fences for i, j in ((0, 0), (1, 0) if int(s) == 0 else (0, 1))}
    c = d.get("cells") or {}; gone = [k for k in c if k in at and c[k]]
    for k in gone: c[k] = 0
    d["cells"] = c; d["fence_purge"] = len(fences)
    try:
        json.dump(d, open(fp + ".new", "w"), indent=0); os.replace(fp + ".new", fp)
    except OSError as e: log(f"NAVRULES fence purge not saved: {e!r}"); return 0
    log(f"NAVRULES fence purge: {len(gone)} learned cells beside {len(fences)} fences start again at 0 (learned before the map knew the fences)")
    return len(gone)
def base_grid(nav_path, sig, cur):
    """the walking grid as first built: <nav>_prelearn.bin with the same origin / size, else cur"""
    try:
        with navfile.opened(nav_path[:-4] + "_prelearn.bin") as fh:
            n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n))
            if [m["x0"], m["z0"], m["w"], m["h"]] == list(sig):
                g = fh.read(sig[2] * sig[3])
                if len(g) == sig[2] * sig[3]: return g
    except (OSError, ValueError, KeyError): pass
    return bytes(cur)
def plan(base, x0, z0, w, h, ev, learn_min=LEARN_MIN):
    """-> (want {cell index: 0 open | 1 blocked} for every cell the evidence speaks about, soft set of (x, z) world cells, counts by reason)"""
    learned, walk, jumps, survey = ev["learned"], ev["walk"], ev["jumps"], ev["survey"]; want = {}; soft = set(); n = {}
    deckrim = ev.get("deckrim") or {}
    fence = ev.get("fence") or {}; jfail = ev.get("jfail") or ()   # v59z100
    # v59z95 (FACT [V Market Garden test 4 log + learned_blocks.json + vehicles.json]: 440 of 440 take-off checks of the two Mustangs failed
    # ('no clear 220 m run') and no plane flew; the walking map as built is open there - all 17 blocked cells in the wing corridor's first
    # 12 m are learned stuck cells (2-26 events) within 4 m of the two fighter spawners: bots walked into the parked planes. 56 of the
    # map's 310 learned cells lie within 6 m of a vehicle spawner): the obstacle at a spawner is the vehicle that stands there, not the
    # ground - such a learned cell is held back [D]
    vsp = {}
    for sx_, sz_ in ev.get("vspawn") or ():
        vsp.setdefault((int(sx_) // 8, int(sz_) // 8), []).append((sx_, sz_))
    def at_spawn(x, z):
        bx, bz = x // 8, z // 8
        for ax in (bx - 1, bx, bx + 1):
            for az in (bz - 1, bz, bz + 1):
                for sx_, sz_ in vsp.get((ax, az), ()):
                    if (x + 0.5 - sx_) ** 2 + (z + 0.5 - sz_) ** 2 <= VSPAWN_R * VSPAWN_R: return True
        return False
    def bump(r): n[r] = n.get(r, 0) + 1
    obst = ev.get("obst") or {}; obst_open = ev.get("obst_open") or {}   # v59z199
    wire = ev.get("wire") or {}   # v59z200
    geo = ev.get("geo") or {}     # v59z213
    trap = ev.get("trap") or {}   # s8t337
    gopen = ev.get("geo_open") or {}   # s8t342
    shore = ev.get("shore") or {}      # s8t440
    for key in set(learned) | set(walk) | set(jumps) | set(survey) | set(deckrim) | set(obst) | set(obst_open) | set(wire) | set(geo) | set(trap) | set(gopen) | set(shore):
        try: x, z = (int(v) for v in key.split(","))
        except ValueError: continue
        gx, gz = x - x0, z - z0
        if not (0 <= gx < w and 0 <= gz < h): continue
        k = gz * w + gx
        if key in deckrim: want[k] = 1; bump("deck rim"); continue   # v59z91: beside an elevated deck - no step between the levels, whatever was walked / jumped
        if key in obst_open:   # v59z199: a static room's doorway / inside (hazards.build_obstacles room()) - its walls are blocked, this is the way in
            want[k] = 0; bump("static room doorway / inside" + (" (was blocked)" if base[k] else "")); continue
        if key in wire:   # v59z200: barbed wire (hurts and blocks) - whatever was walked / jumped
            want[k] = 1; bump("barbed wire (blocked as built)" if base[k] else "barbed wire"); continue
        if trap.get(key, "off") != "off":   # s8t337 (rule at TRAP_ON): the body's way out of a pocket / over its low wall - open, soft (a stuck bot closes it for the run)
            want[k] = 0; soft.add((x, z)); bump(("trap audit jump cell" if trap[key] == "jump" else "trap audit body way") + (" (was blocked)" if base[k] else "")); continue
        if key in obst:   # v59z199: under a small static object's collision (brainlib/hazards.py build_obstacles) - whatever was walked / jumped
            want[k] = 1; bump("static object (blocked as built)" if base[k] else "static object"); continue
        # v59z213 GEOMETRY WALLS (USER 2026-11-29: '...ideally it should be learning and improving to the point where rounds don't require as much
        # plays for bots to learn'): tools/geowalls.py walls the cells static objects take by their collision meshes (full rotation, 0.25 m standable
        # flood) at map build - before any round. FACT [V session scratchpad geo_measure.py, FH Omaha with none of its evidence used]: 1462 new
        # walls, 102 of the 182 learned walls walled (56 %, 124 within 1 m), 4 walked cells walled. A cell a player walked / jumped is left to the
        # evidence below (the player is the proof) [D]
        if key in geo and walk.get(key, 0) < HUMAN_WALK_MIN and jumps.get(key, 0) < 1:
            want[k] = 1; bump("static object by geometry (blocked as built)" if base[k] else "static object by geometry"); continue
        if key in shore and walk.get(key, 0) < HUMAN_WALK_MIN and jumps.get(key, 0) < 1:   # s8t440 (rule at shore_cells)
            want[k] = 1; bump("bank no swimmer can climb (blocked as built)" if base[k] else "bank no swimmer can climb"); continue
        if WALLPROOF_ON and learned.get(key, 0) >= learn_min and base[k] == 0 and survey.get(key) == "g" and walk.get(key, 0) >= HUMAN_WALK_MIN:   # s8t509 WALLPROOF
            want[k] = 0; soft.add((x, z)); bump("learned, but walked by a player and clear by the rays (open)"); continue
        if learned.get(key, 0) >= learn_min:
            if vsp and at_spawn(x, z) and not (SPAWNWALL_ON and learned[key] >= SPAWN_WALL_N and any(q in geo or q in obst for q in (f"{x + i},{z + j}" for i in (-1, 0, 1) for j in (-1, 0, 1)))): bump("learned at a vehicle spawner (held back)")
            else: want[k] = 1; bump("learned"); continue
        if gopen.get(key, "off") != "off" and base[k]: want[k] = 0; bump("open ground by geometry (blocked as built)"); continue   # s8t342 GEO OPEN (rule at geo_open; 'off' falls through)
        if not base[k]: want[k] = 0; continue
        sv = survey.get(key)
        if walk.get(key, 0) >= HUMAN_WALK_MIN and sv == "g": want[k] = 0; soft.add((x, z)); bump("walk+rays")
        elif jumps.get(key, 0) >= 1 or (sv == "j" and key not in fence and key not in jfail): want[k] = 0; soft.add((x, z)); bump("jump")
        elif sv == "j": want[k] = 1; bump("low obstacle by the rays, but a fence object (kept closed)" if key in fence else "jump link failed (kept closed)")   # v59z100
        elif sv == "g" and SURVEY_OPEN_ALL: want[k] = 0; soft.add((x, z)); bump("rays")
        else:
            want[k] = 1
            if walk.get(key, 0) >= HUMAN_WALK_MIN: bump("walked, not confirmed by rays (kept closed)")
            elif sv == "g": bump("rays clear, nobody walked (held back)")
    # v59z146 WALL LINES (USER 2026-11-20 pic: Axis bots 'clipping on a tent in the main axis spawn, unable to leave'). FACTS [V FH Fall Weiss files]:
    # the game's own walking map (prelearn) draws the tent at (792..798, 152..168) with walls at x 792 / 798, z 168 and one door at (794,152); the
    # soldier spawn (795.665, 156.6987) [V soldierspawns.con] is inside; strip_survey 'g' (rays clear) on every strip across x 798 z 153..167 and
    # human_walk 1 round on x 798 z 156..170 (the player walked just outside the canvas) -> 'walk+rays' opened the east wall; learned_blocks
    # 2..7 stuck events closed most of x 798 again but 798,158 / 160 / 162 (1 event) and 798,156 (none) stayed open; log 01:26-01:29: 44 STUCKPOS
    # in one 4 m cell at (796-797, 164-167) heading NE through the canvas. RULE [D]: along a map row / column, a run of cells that are opened
    # by the evidence (soft) or learned blocked, holding at least WALL_RUN_LEARNED learned-blocked cells and WALL_RUN_MIN cells in all, is a wall
    # the evidence got wrong - its soft cells are closed too
    lb_ = {k for k, v in want.items() if v == 1 and learned.get(f"{x0 + k % w},{z0 + k // w}", 0) >= learn_min}
    # s8t337: a trap-audit cell is not part of a wall line (the soldier body fits there by the collision meshes; stuck men next to a ring's wall are what made
    # the learned cells; a stuck bot closes the cell for the run and the stuck ledger switches it off for good when it does not help)
    so_ = {(sx_ - x0) + (sz_ - z0) * w for sx_, sz_ in soft if trap.get(f"{sx_},{sz_}", "off") == "off"}
    if lb_ and so_:
        cand_ = lb_ | so_; shut_ = set()
        for step_, span_ in ((1, w), (w, h)):   # along a row (x steps) and along a column (z steps)
            seen_ = set()
            for k0 in cand_:
                if k0 in seen_: continue
                run_ = [k0]; seen_.add(k0)
                for d_ in (step_, -step_):
                    k1 = k0 + d_
                    while k1 in cand_ and (step_ == w or k1 // w == k0 // w):
                        run_.append(k1); seen_.add(k1); k1 += d_
                if len(run_) >= WALL_RUN_MIN and sum(1 for q in run_ if q in lb_) >= WALL_RUN_LEARNED: shut_.update(q for q in run_ if q in so_)
        for q in shut_: want[q] = 1; soft.discard((x0 + q % w, z0 + q // w)); bump("opened, in a wall line stuck bots proved (closed)")
    # v59z91b POCKETS (USER Market Garden test s8t163: 'multiple infantry sat still while I fired at them'). FACTS [V s8t163 log + map]: 44 STILL
    # lines 'plan None' for Allied bots at (1109.2,1445.8), (1101.8,1311.7), (1102.9,1314.9), (1215.0,1294.1) - house spawn points; 'OBJNONE ...
    # no objective reachable' 623 times. Those spots lie in blocked building cells; on the map as built the nearest open cell is the street
    # (walk 38-154 m to the church point), on the baked map it is a cell opened by a player's walk / jump INSIDE the footprint that touches no
    # open ground (single cells and diagonal tracks: only part of his track met the 'rays clear' rule) -> no field value -> no objective, and
    # the 'building exit' rule (no open cell within 1 m) no longer fired either. RULE [D]: cells the evidence opens stay closed unless their
    # group (4-neighbours) touches ground that is open on the map as built and not closed by the evidence.
    opened_ = [k for k, v in want.items() if v == 0 and base[k]]
    if opened_:
        oset = set(opened_); seen = set()
        for k0 in opened_:
            if k0 in seen: continue
            comp = [k0]; seen.add(k0); st = [k0]; anchored = False
            while st:
                c = st.pop(); cx, cz = c % w, c // w
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    a, b = cx + dx, cz + dz
                    if not (0 <= a < w and 0 <= b < h): continue
                    q = b * w + a
                    if q in oset:
                        if q not in seen: seen.add(q); st.append(q); comp.append(q)
                    elif not base[q] and want.get(q, 0) == 0: anchored = True
            if not anchored:
                for c in comp: want[c] = 1; soft.discard((x0 + c % w, z0 + c // w)); bump("opened but cut off from open ground (kept closed)")
    return want, soft, n
