"""v59z213 GEOMETRY WALLS (USER 2026-11-29: 'is there any way for the map generator to be better at this? we've done hundreds of rounds now so ideally
it should be learning and improving to the point where rounds don't require as much plays for bots to learn'). The walking map as built is the game's
infantry pathmap (+ buildings) and leaves many static objects open; bots then learn them as walls by getting stuck, map by map. FACTS [V session
scratchpad wall_audit.py / wall_audit_sum.py / wall_audit_tpl.py, 12 played maps, 758 learned walls (>= 2 events, open as built) vs 32615 walked cells]:
a static object inside the cell between 0.5 and 1.8 m above the terrain - 43.8 % of the learned walls, 1.1 % of the walked cells; vehicle spawners
(parked vehicles, held back by navrules) 26 %, building doorways 26-35 %, shore 10 %; clean small objects: stones_euro_l_m1 45 learned / 4 walked,
greencammo_m1 28 / 1, tent2 23 / 1, lrgfrenchfarm_m1 24 / 0, repport_box1_m1 18 / 0 - but decks / floors (woodbrdg_m1 0 / 19, berlin_waterwall_m1
0 / 28, bunkers, bridges) are walked ON, so a height band over the terrain is not the rule.
RULE [D] (tools/gatelanes.py's lane rule, map-wide): every static object's soldier collision mesh with full rotation (worldnav.rotm, verified s8t306),
sampled where it meets a body (0.5-1.8 m over the terrain) -> candidate 1 m cells (that + 1 cell round); on them the worldnav 0.25 m standable-surface
graph (terrain + up-facing triangles with head room, step / slope / body-height ray links) is flooded from the open terrain round each patch; a
candidate cell is a WALL when it is not open (reach >= REACH_OPEN with the centre + 4 neighbours reached), a static object takes part of it
(terrain share < GROUND_FULL) and the flood reached less than REACH_WALL of it. Left out: barbed wire / doors / objects bots must reach (hazards OBST_SKIP_WORDS minus the rock words), the 2D cells a
through-building link starts from + 1 round (the walking map's nav_<level>.bin meta 'links', tools/bldlinks.py). Output Maps/<level>/geo_walls.json
{"_ver", "cells": {"x,z": template}} -> brainlib/navrules.py 'geo' (blocked like obstacles.json; walk evidence opens).
usage: python geowalls.py staticobjects.con colstore.pkl heightmap.raw nav_<level>.bin out.json"""
import sys, os, math, json, time, pickle, collections
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
import tplres, worldnav
import navio   # s8t501: walking maps, packed or not
GW_VER = 5   # s8t498: 5 = fences: borders between open cells nobody can cross (tools/fences.py); s8t342: 4 = ground the game's map left blocked opened by the geometry (OPEN_MAX_DEG, out['open']); s8t341: 3 = cliff rims + jump links (CLIFF_DY)
OB_BAND = (0.5, 1.8)                 # [D] over the terrain: what a walking body can neither step onto nor pass under
REACH_OPEN, GROUND_FULL = 0.5, 0.99  # [D] as gatelanes.py
FLAT_NY, FLOOR_MIN_H = 0.95, 0.3     # [D] a floor / deck: up-facing within 18 deg of level, this far over the terrain (not a ground slab)
# REACH_WALL: a not-open cell is a wall only when the flood reached less than this share of it. FACT [V session scratchpad geo_feat.py / geo_holdout.py,
# 12 maps, hold-one-map-out]: cells reached >= 75 % (only the centre blocked: a pillar, a rail, a deck edge) were walked 135 times vs next to a learned
# wall 68; below 75 %: 37 vs 376. All walls: 153 of 713 learned walls within 1 m, 172 walked cells walled; with REACH_WALL: 124 / 37 (0.6: 119 / 30,
# 0.9: 153 / 167). A floor-area 'structure' rule (dropping walls of objects with >= 4 m2 of reached floor) lost Omaha's farm / box walls: 82 / 52;
# template trust from the other maps' evidence changed 1 cell - left out until the maps carry more evidence [D]
REACH_WALL = 0.75
# (v59z213 first draft kept every cell within 1.5 m of a nav_bld 'entry' node: 1492 Omaha wall cells - entry nodes ring every structure, not doorways)
# v59z222 THIN WALLS (USER 2026-12-01 'Yes, fix them': bots jam at walls). FACTS [V Omaha round 02:30 + simsolid.py spans]: the Axis base's camouflage nets are 0.25-0.5 m thick walls (z 1775,
# x 1003-1011); the 1 m cells they stand in are reached by the flood on BOTH sides - the rule above called them open and bots walked straight at them (GUNWALK (1010,1775) 32 stuck lines,
# 88 of 145 GUNWALK / MOVE stuck lines of five rounds stand at a wall with the target behind it). NOW: an obstructed cell whose ground lies in two pieces on ONE level (SPLIT_DY) that are
# not joined inside a 1 m strip of three cells (W-cell-E or S-cell-N) cannot be crossed that way -> a wall; two open cells whose common border no link crosses -> one of them is a wall; a doorway / gap
# joins the pieces, a bank or a deck over the ground is another level
SPLIT_MIN, SPLIT_DY, QUAY_DY = 3, 0.6, 2.5   # [D] samples (0.25 m) of the cell in a piece / height difference of one level / a quay's foot: this far over the water level
# s8t341 CLIFF RIMS (ver 3; USER 2026-12-05 Broodseinde: 'Bots don't seem to navigate trenches effectively. They also cannot seem to get out of the trenches once
# they're in ... as opposed to jumping over them or doing what I did and finding a low point to jump out of them'). FACTS [V scratchpad t341 trench341.py on the
# German trenches (966,804), (1136,954), (938,752) + rungw341.py (this tool, ver 2, 5438 walls, none on those edges); bf42brain.log 02:09-02:21: stuck 15.1 % of
# bot-seconds, rising 9 -> 15 % over 8 rounds]: trench pieces are objects whose top is the ground men stand on and whose channel floor is the terrain 2.5-4.5 m
# lower; the walking map is open across those steps (thin revetment lines at most) - a man walks the 2D route into the channel and can never climb the 2D route
# out. Every rule above is about walls on ONE level, so a step between levels was never a wall. NOW [D]: two 4-neighbour cells, both open on the walking map
# (with the walls so far), where no piece of the 0.25 m standable graph joins them (a ramp, stair, trench ladder with rungs, the ground under a deck join them)
# and the higher cell's top stands CLIFF_DY or more above the lower cell's top -> the HIGH cell is a wall (the rim: the channel stays a corridor, its ramps and
# ladders are its ways out, the ground above goes round). A step of JUMP_UP_MIN to CLIFF_DY -> no wall (the player's run-up jumps rose up to 1.54 m [V
# s8t142 HJUMP]) and a jump link up it (out['jumps'], key 'g<cell x>,<cell z>,<dir8>'; take-off NOTE_TAKEOFF_M before the step as brainlib/move.py) - the bots
# jump out there on the move (JUMP_SPOT) instead of after a stuck. Not at a quay / bank by the water (QUAY_DY), not at a through-building link's end cell.
# Review s8t341 FACTS [V scratchpad rv341_diag.py / cdiag341.py / colfaces341.py on the staged first draft: 83 walls on the map, none near the German trenches]:
# Broodseinde's water level is 75.0, the trench channel floors are OBJECT floors at ~75.5 and the terrain under the pieces lies at 73-74 - drowned; the draft
# skipped every pair below wl + QUAY_DY, and the drowned terrain (1.8 m+ of room under each piece) joined every cell at ground level; trench_straight1_m1's
# top view: flat faces 2.0-3.0 m up over the whole piece but a ~1-2 m slot; a cell's top was its highest node (one stray node at +4.06); the draft walled
# hospital_m1 rooms (two roofs side by side over the floor). NOW [D]: nodes deeper than WET_DY under the water take no part; a cell's top = its CLIFF_MIN_N-th
# highest node; the high side needs reached ground; ring cells are high sides too (one node of a ring cell in a piece is a join - no links inside ring cells);
# the quay exemption only where the low side's top is TERRAIN at the waterline (SHORE_DY) with open swim-deep water within 2 cells; T2's high piece must be reached and over no lower piece of the cell, and a neighbour any lower
# piece joins is no wall; a wall that cuts two cells apart (cuts) stays open; jump links after all walls, diagonal ones where two steps meet at a right angle.
# Switches geocliff / geojump (switches.txt).
CLIFF_DY, JUMP_UP_MIN, CLIFF_MIN_N, NOTE_TAKEOFF_M, GEO_JUMPS_MAX, WET_DY, SHORE_DY = 1.5, 0.6, 3, 1.5, 6000, 1.0, 0.3
# s8t342 GEO OPEN (ver 4; USER 2026-12-05 Broodseinde quick test: 'Bots still can't get to the two artillery pieces in the allied spawn' + 'Bots are still routinely
# getting stuck in trenches'). FACTS [V bf42brain.log 12:37-12:46 + scratchpad t342 bld342.py / slope342.py]: the British base - both 6in26cwt guns (600,820) /
# (598,840), the Stokes pits, Zonnebeke_Spawn5, the British trench lines - lies in ONE blocked blob of the game's infantry map, 130361 flat dry cells (x 427-725,
# z 487-1130) touching open ground with 0.92 % of its cells; tools/navslope.py v5 calls it ENCLOSED (the boundary's median slope 2.3 deg < BOUND_FLAT_DEG: a fenced
# yard) and keeps its ring blocked, so its 122253 candidate cells were never joined to open ground and none was opened; the building map has no node within 2 m
# of either gun (open terrain far from any static object lies in no worldnav zone). Every walk to the guns ended 'final approach timeout (34.48 m from the
# entry)' on the straight leg from open ground (REARFB); a gunner sat 6 min in the Stokes pit (POCKET FAR 'a stall on a far way out' x20); 0 of 26.9 tries at
# gun (600,820) in the failure ledger. The fence a yard rule guards against is GEOMETRY, which this tool has. NOW [D]: a cell of such an area (navslope's blob
# rule on the game's own map: >= OPEN_AREA_MIN flat dry blocked cells touching open ground with < OPEN_AREA_TOUCH of them, enclosed or not; steep cells up to
# OPEN_MAX_DEG beside them too), still blocked with the static evidence, dry (not wet, terrain no deeper than WET_DY under the water), inside the combat area
# (OPEN_COMBAT_M in), slope <= OPEN_MAX_DEG, is opened when the geometry agrees - no static object near it (no candidate cell of this tool: terrain only), or a
# candidate cell the standable-surface flood reached as an open cell (>= REACH_OPEN with its core) and not walled - and it joins (4 neighbours through such
# cells) ground that is open with a walking field. The walls of this tool (thin walls, borders, cliff rims) and the jump links are then judged with those cells
# open. Out: geo_walls.json 'open' {"x,z": "a" (terrain) | "b" (object cell reached)} -> brainlib/navrules.py 'geo_open' (opened at the brain start; learned
# blocks, wire, deck rims, obstacles and geometry walls win). Switch geoopen.
OPEN_MAX_DEG, OPEN_AREA_MIN, OPEN_AREA_TOUCH, OPEN_COMBAT_M = 40.0, 500, 0.05, 10.0   # [D] = tools/navslope.py OPEN_MAX_DEG / AREA_MIN / AREA_TOUCH / COMBAT_MARGIN_M
# ANCHORS (same session, offline check). FACTS [V scratchpad t342 run342.py / open342.py, staged ver 4 without this rule]: FH_Battle_Of_Foy 83920 cells opened - thin
# strips along the walking map's edges (west of the Allied base, the whole south edge, a patch at the top), 0 of its 12277 human-walked cells among them;
# FH Omaha Charlie 30817 - only the two beach flanks (x 736-830 / 1140-1209, z 900-1030), 0 walked; Broodseinde 142517 - the British base (both guns, the
# Stokes pits, Zonnebeke_Spawn5 with no open cell within 8 m), 860 walked. Ground nothing has to be reached on only gives routes new ways round the map's
# edge. NOW [D]: a piece of opened ground (4-neighbour connected) is kept only when it holds, within ANCHOR_R of one of its cells, something men must reach
# that the walking map cuts off today (no open cell with a field within STRAND_R): a soldier spawn or object spawner (vehicle, gun, kit) of any game mode,
# a control point, a map gun's entry / position, a vehicle spawn - or ANCHOR_WALK_N cells a player walked. Switch geoopenanchor (0 = every piece)
ANCHOR_R, STRAND_R, ANCHOR_WALK_N = 6.0, 8.0, 3
# Review s8t342 (map-build reviewer + skeptic, confirmed): (1) the cells are picked against the file + only the evidence that BLOCKS (open_evidence: no trap
# corridors, walked / jumped / ray-cleared cells - traps.json is rewritten by the trap audit right after this step, so a corridor cell left out of 'open' would
# stay a blocked line through the opened ground); (2) cells the brain keeps shut whatever 'open' says (deck rim, wire, small objects, learned >= LEARN_MIN away
# from a vehicle spawner, a static room's doorway excepted) are no candidates - walls() would judge 'only way' through them; (3) keys the last file opened that
# this run does not are written 'off' (navrules plan names them, so a cell the background bake wrote open is closed again); (4) no slope_info in the work copy
# (navslope failed in the build) -> the Maps copy's, else GEO OPEN is left out (no combat-area guard known)
try:
    from brainlib import switches as _sw41
    CLIFF_ON = _sw41.flag("geocliff", True); GEOJUMP_ON = _sw41.flag("geojump", True); OPEN_ON = _sw41.flag("geoopen", True); FENCES_ON = _sw41.flag("geofences", True); ANCHOR_ON = _sw41.flag("geoopenanchor", True)
except Exception: CLIFF_ON = GEOJUMP_ON = OPEN_ON = FENCES_ON = ANCHOR_ON = True
def _fence_holes():
    """s8t500: borders left open only because a piece would be cut off (tools/fences.py HOLES)"""
    if not LAST_FENCES: return []
    import fences
    return sorted([*k_, v_] for k_, v_ in fences.HOLES.items())
LAST_FENCES = {}   # s8t498: the fences of the last walls() run -> {(x, z, dir): rise}
LAST_FGROUND = {}  # ... and the height of the ground beside them
LAST_JUMPS = []   # s8t341: the jump links of the last walls() run -> [x0, z0, ux, uz, key, rise]
LAST_OPEN = {}    # s8t342: the cells the last walls() run opened -> {(x, z): 'a' | 'b'}
def _tyv(T, x, z):   # the terrain height (bilinear, as obstructed()) at numpy arrays of points
    H, cell, n = T.h, T.cell, T.n
    u, v = np.clip(x / cell, 0, n - 1.001), np.clip(z / cell, 0, n - 1.001); i0, j0 = u.astype(int), v.astype(int); fu, fv = u - i0, v - j0
    return H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i0 + 1] * fu * (1 - fv) + H[j0 + 1, i0] * (1 - fu) * fv + H[j0 + 1, i0 + 1] * fu * fv
def open_cand(m, gfile, gev, T, wl):
    """s8t342 (GEO OPEN, rules above): the cells to open where the geometry agrees -> (set of (x, z), info). m = the walking file's meta, gfile = its grid as built,
    gev = the grid with the static evidence (navrules), wl = water level"""
    import navwater
    from scipy import ndimage
    if not m.get("slope_info"): return set(), {"skipped": "no slope_info (navslope did not run): no combat area known"}   # review s8t342 (4)
    w, h, x0, z0 = int(m["w"]), int(m["h"]), int(m["x0"]), int(m["z0"]); sz = w * h
    G = np.frombuffer(bytes(gfile), np.uint8, sz).reshape(h, w) != 0
    if m.get("slope"):   # the game's own map: tools/navslope.py's openings closed again (its blobs, as navslope.area_mask saw them)
        G = G | (np.frombuffer(bytes(navwater.dec(m["slope"], sz)), np.uint8, sz).reshape(h, w) != 0)
    E = np.frombuffer(bytes(gev), np.uint8, sz).reshape(h, w) != 0
    Wt = (np.frombuffer(bytes(navwater.dec(m["wet"], sz)), np.uint8, sz).reshape(h, w) != 0) if m.get("wet") else np.zeros((h, w), bool)
    si = m.get("slope_info") or {}; maxs = float(si.get("maxslope") or 30.0); ca = si.get("combat")
    X, Z = np.meshgrid(x0 + np.arange(w) + 0.5, z0 + np.arange(h) + 0.5)
    ty = _tyv(T, X, Z); gx = (_tyv(T, X + 1.0, Z) - _tyv(T, X - 1.0, Z)) / 2.0; gz = (_tyv(T, X, Z + 1.0) - _tyv(T, X, Z - 1.0)) / 2.0
    sl = np.degrees(np.arctan(np.hypot(gx, gz)))   # (navslope.slopes: central difference over DD = 1 m)
    dry = ~Wt & ((ty >= wl - WET_DY) if wl is not None else np.ones((h, w), bool))
    s8 = np.ones((3, 3), bool); flat = G & dry & (sl < maxs)
    lab, nl = ndimage.label(flat, structure=s8)
    touch = flat & ndimage.binary_dilation(~G, structure=s8)
    size = np.bincount(lab.ravel(), minlength=nl + 1); nt = np.bincount(lab.ravel(), weights=touch.ravel().astype(float), minlength=nl + 1)
    good = (size >= OPEN_AREA_MIN) & (nt < OPEN_AREA_TOUCH * size); good[0] = False
    area = good[lab]
    steep = G & dry & (sl >= maxs) & (sl <= OPEN_MAX_DEG) & ndimage.binary_dilation(area, structure=s8)
    c = (area | steep) & E & dry & (sl <= OPEN_MAX_DEG)
    if ca:
        c &= (X >= ca[0] + OPEN_COMBAT_M) & (X <= ca[2] - OPEN_COMBAT_M) & (Z >= ca[1] + OPEN_COMBAT_M) & (Z <= ca[3] - OPEN_COMBAT_M)
    jz, jx = np.nonzero(c)
    info = {"blobs": int(nl), "areas": int(good.sum()), "area_cells": int(area.sum()), "steep_beside": int(steep.sum()), "candidates": int(c.sum()), "maxslope": maxs}
    return set(zip((jx + x0).tolist(), (jz + z0).tolist())), info
def anchor_points(so, navf, m):
    """s8t342 (ANCHORS, rule at ANCHOR_R): -> ([(x, z, kind)] of what men must reach, {(x, z): walks} human-walked cells). Soldier spawns / object spawners of
    every game mode (the level folder's SoldierSpawns.con / ObjectSpawns.con), the control points (the walking file's 'cps'), the map's guns (Maps/<key>/
    guns.json entries + positions) and vehicle spawns (vehicles.json), Maps/<key>/human_walk.json"""
    pts = []
    for dp, _, fs in os.walk(os.path.dirname(os.path.abspath(so))):
        for f in fs:
            fl = f.lower()
            if fl not in ("soldierspawns.con", "objectspawns.con"): continue
            try:
                for l in open(os.path.join(dp, f), encoding="latin1"):
                    p = l.split()
                    if len(p) >= 2 and p[0].lower() == "object.absoluteposition":
                        try: v = [float(t) for t in p[1].split("/")[:3]]; pts.append((v[0], v[2], "spawn" if fl == "soldierspawns.con" else "spawner"))
                        except (ValueError, IndexError): pass
            except OSError: pass
    for v in (m.get("cps") or {}).values():
        try: pts.append((float(v[0]), float(v[1]), "point"))
        except (TypeError, ValueError, IndexError): pass
    lvl = os.path.join(BF42AI, "Maps", os.path.basename(os.path.dirname(os.path.abspath(navf))))
    try:
        for gn in json.load(open(os.path.join(lvl, "guns.json"))).get("guns") or []:
            try: pts.append((float(gn["pos"][0]), float(gn["pos"][2]), "gun"))
            except (KeyError, TypeError, ValueError, IndexError): pass
            for e in (gn.get("byTeam") or {}).values():
                try: pts.append((float(e["entry"][0]), float(e["entry"][2]), "gun"))
                except (KeyError, TypeError, ValueError, IndexError): pass
    except (OSError, ValueError, AttributeError): pass
    try:
        vd = json.load(open(os.path.join(lvl, "vehicles.json")))
        for s in (vd.get("vehicle_spawns") or []) + (vd.get("vehicle_spawns_conquest") or []):
            try: pts.append((float(s["pos"][0]), float(s["pos"][2]), "vehicle"))
            except (KeyError, TypeError, ValueError, IndexError): pass
    except (OSError, ValueError, AttributeError): pass
    walked = {}
    try:
        for k_, n_ in (json.load(open(os.path.join(lvl, "human_walk.json"))).get("cells") or {}).items():
            try: walked[tuple(int(t) for t in k_.split(","))] = n_
            except ValueError: pass
    except (OSError, ValueError, AttributeError): pass
    return pts, walked
SKIP_WORDS = ("ammo", "medic", "supply", "weaponbox", "repair", "flag", "barb", "door", "spawn")   # hazards.OBST_SKIP_WORDS without the rock words
def skip(t): t = t.lower().replace("cammo", "camo"); return any(w in t for w in SKIP_WORDS)   # v59z222: 'ammo' matched every camouflage net (greencammo_m1, cammo_net: 28 learned walls on 12 maps, never walled here)
def all_tris(objs, colstore):
    out = []; own = []
    for oi, o in enumerate(objs):
        if skip(o["t"]): continue
        R = worldnav.rotm(*o["rot"]) @ np.diag(o["scale"]); P = np.array(o["pos"])
        for f, off, rot, coll in tplres.meshes(o["t"]):
            if coll != "1" or f not in colstore or not colstore[f] or isinstance(off[0], str): continue
            V, F, _ = colstore[f][-1]
            if len(V) == 0 or len(F) == 0: continue   # s8t450 (Tarawa build 2026-12-15: 'matmul: Input operand 1 has a mismatch in its core dimension 0' killed worldnav / vclear / wayout / shoregen -> no deck rim for the pier): a collision mesh without vertices or faces adds nothing
            L = np.array([v[:3] for v in V]); Rk = worldnav.rotm(*rot) if rot != (0, 0, 0) else np.eye(3)
            W = (R @ (Rk @ L.T + np.array(off)[:, None])).T + P; t = W[np.array([f_[:3] for f_ in F])]; out.append(t); own += [oi] * len(t)
    return (np.concatenate(out), np.array(own)) if out else (np.zeros((0, 3, 3)), np.zeros(0, int))
_OB = None
def _obinit(tris, T): global _OB; _OB = (tris, T)
def _ob(use):
    """obstructed() for these triangles -> [(triangle, point, cell x, cell z)]"""
    import fastgeo
    tris, T = _OB; R = []
    for idx, P in fastgeo.samples(tris[use], 0.125, 300):
        h = P[:, :, 1] - _tyv(T, P[:, :, 0], P[:, :, 2]); r, c = np.nonzero((h >= OB_BAND[0]) & (h <= OB_BAND[1]))
        if not len(r): continue
        x, z = np.floor(P[r, c, 0]).astype(np.int64), np.floor(P[r, c, 2]).astype(np.int64); t = use[idx[r]]; m = np.r_[True, (t[1:] != t[:-1]) | (x[1:] != x[:-1]) | (z[1:] != z[:-1])]; t, c, x, z = t[m], c[m], x[m], z[m]
        o = np.lexsort((c, z, x, t)); t, c, x, z = t[o], c[o], x[o], z[o]; m = np.r_[True, (t[1:] != t[:-1]) | (x[1:] != x[:-1]) | (z[1:] != z[:-1])]; R.append(np.stack([t[m], c[m], x[m], z[m]]))
    return R
def obstructed(tris, own, T):
    """{1 m cell: owner object} where a triangle point lies OB_BAND over the terrain under it (0.125 m sampling). s8t441: many triangles at once, the cells in the same order as one by one"""
    import fastgeo
    out = {}
    if not len(tris): return out
    lo, hi = tris[:, :, 1].min(1), tris[:, :, 1].max(1); g = fastgeo.ground(T, (tris[:, 0, 0] + tris[:, 1, 0] + tris[:, 2, 0]) / 3, (tris[:, 0, 2] + tris[:, 1, 2] + tris[:, 2, 2]) / 3)
    use = ~((hi < g + OB_BAND[0] - 3) | (lo > g + OB_BAND[1] + 3)); R = []   # the rest: far above / below the ground here (roofs, foundations)
    n = T.n; b = max(1, int(round(8.0 / T.cell))); nb = (n + b - 1) // b; e = np.pad(T.h, ((0, nb * b + 1 - n),) * 2, mode="edge"); f = lambda fn: fn.reduce([fn.reduce(e[dj:dj + nb * b, di:di + nb * b].reshape(nb, b, nb, b), axis=(1, 3)) for di in (0, 1) for dj in (0, 1)])
    g0, g1 = f(np.minimum), f(np.maximum); w = lambda v: np.clip(np.floor(v / (T.cell * b)), 0, nb - 1).astype(int); i0, i1, j0, j1 = w(tris[:, :, 0].min(1)), w(tris[:, :, 0].max(1)), w(tris[:, :, 2].min(1)), w(tris[:, :, 2].max(1)); near = (i1 - i0 <= 1) & (j1 - j0 <= 1)   # the ground's lowest / highest point in the 8 m blocks under a triangle
    mn, mx = np.minimum.reduce([g0[j, i] for j in (j0, j1) for i in (i0, i1)]), np.maximum.reduce([g1[j, i] for j in (j0, j1) for i in (i0, i1)]); use = np.flatnonzero(use & ~(near & ((hi < mn + OB_BAND[0] - 0.01) | (lo > mx + OB_BAND[1] + 0.01))))
    import workers
    J = [use[i] for i in fastgeo.shares(tris[use], 0.125, 300, 1_500_000)]; R = [r for L in workers.run(_ob, J, workers.count(len(J)), _obinit, (tris, T)) for r in L]
    if not R: return out
    t, c, x, z = np.concatenate(R, 1); o = np.lexsort((c, t)); t = t[o]; K = list(zip(x[o].tolist(), z[o].tolist())); cut = np.flatnonzero(np.r_[True, t[1:] != t[:-1], True]).tolist(); w = own[t[cut[:-1]]].tolist()
    for i, v in enumerate(w):
        for key in set(K[cut[i]:cut[i + 1]]): out.setdefault(key, v)
    return out
class Pieces:
    """s8t441: the nodes of every 1 m cell in the pieces their links INSIDE the cell join, and which pieces are linked across the cells' borders: what hangs together in a few cells is put together
    from these few pieces, not node by node. use = which nodes take part"""
    def __init__(self, a, b, cell, nc, use=None):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        import fastgeo
        n = len(cell); ok = np.ones(n, bool) if use is None else use; m = ok[a] & ok[b]; a, b = a[m], b[m]; i = cell[a] == cell[b]; _, lab = connected_components(coo_matrix((np.ones(int(i.sum()), np.int8), (a[i], b[i])), shape=(n, n)), directed=False)
        k = np.flatnonzero(ok); _, first, inv = np.unique(lab[k], return_index=True, return_inverse=True); rank = np.empty(len(first), np.int64); o = np.argsort(first, kind="stable"); rank[o] = np.arange(len(o)); pid = np.full(n, -1, np.int64); pid[k] = rank[inv.ravel()]   # numbered by their first node: a cell's pieces follow each other
        N = len(first); self.c0 = np.searchsorted(cell[k[first[o]]], np.arange(nc + 1)).tolist(); self.nodes = k[np.argsort(pid[k], kind="stable")].tolist(); self.n0 = np.concatenate([[0], np.cumsum(np.bincount(pid[k], minlength=N))]).tolist()
        u, v = pid[a[~i]], pid[b[~i]]; e = fastgeo.uniq(np.concatenate([u * max(N, 1) + v, v * max(N, 1) + u])); self.nb = (e % max(N, 1)).tolist(); self.nb0 = np.searchsorted(e // max(N, 1), np.arange(N + 1)).tolist()
class Near:
    """the links of every node: get(node) -> the nodes it is linked with, in the order the links were found"""
    def __init__(self, a, b, n):
        import array
        from scipy.sparse import _sparsetools as st
        r, c = np.stack([a, b], 1).ravel().astype(np.int32), np.stack([b, a], 1).ravel().astype(np.int32); p = np.empty(n + 1, np.int32); d = np.empty(len(r), np.int32); one = np.ones(len(r), np.int8); st.coo_tocsr(n, n, len(r), r, c, one, p, d, np.empty(len(r), np.int8))
        self.p = p.tolist(); self.d = array.array("i"); self.d.frombytes(d.tobytes())
    def get(self, u, _=()): return self.d[self.p[u]:self.p[u + 1]]
def stand_graph(cells, isring, tris, own, T, q):
    """s8t441: the standable 0.25 m samples of the 1 m cells (Zone.graph's rule) and the links between neighbouring ones - tests in batches, the nodes and links in the order of the cells ->
    (node arrays x, y, z, ground, owner, floor, sample), links a -> b, first node of every sample [len + 1]"""
    import fastgeo, workers
    G = worldnav.GRID; C = np.array(cells, np.int64).reshape(-1, 2); nc = len(C); ns = q * q; li, lj = np.repeat(np.arange(q), q), np.tile(np.arange(q), q)
    X = (C[:, 0][:, None] + li * G).ravel(); Z = (C[:, 1][:, None] + lj * G).ravel(); TY = fastgeo.ground(T, X, Z); F = fastgeo.Tris(tris)
    nv = np.cross(F.B - F.A, F.C - F.A); ln = np.linalg.norm(nv, axis=1) + 1e-12; up = np.abs(nv[:, 1] / ln) >= worldnav.UPNY; flat = np.abs(nv[:, 1]) / ln >= FLAT_NY; hs, hy, hk = fastgeo.lattice(F, C, G, q)
    S, Y, g, K, R = fastgeo.standing(hs, hy, hk, up, TY, worldnav.HEAD); O = np.where(K >= 0, own[K], -1); L = (K >= 0) & flat[K] & (R >= TY[S] + FLOOR_MIN_H) if len(tris) else np.zeros(len(S), bool); cn = np.bincount(S, minlength=nc * ns); st = np.concatenate([[0], np.cumsum(cn)])
    x0, z0 = int(C[:, 0].min()) - 1, int(C[:, 1].min()) - 1; W = np.full((int(C[:, 0].max()) - x0 + 2, int(C[:, 1].max()) - z0 + 2), -1, np.int64); W[C[:, 0] - x0, C[:, 1] - z0] = np.arange(nc); D = ((1, 0), (0, 1), (1, 1), (1, -1))
    ii, jj = np.array([[a + d[0] for d in D] for a in li]).ravel(), np.array([[a + d[1] for d in D] for a in lj]).ravel(); far = np.tile([worldnav.STEP0 + math.hypot(d[0] * G, d[1] * G) * worldnav.SLOPE for d in D], ns); A, B = [], []
    for c0 in range(0, nc, 20000):
        c = np.arange(c0, min(nc, c0 + 20000)); w = W[C[c, 0][:, None] - x0 + ii // q, C[c, 1][:, None] - z0 + jj // q]; b = w * ns + (ii % q) * q + jj % q; a = c[:, None] * ns + np.repeat(np.arange(ns), 4); ok = (w >= 0) & ~(isring[c][:, None] & isring[w])
        r, j = np.nonzero(ok); a, b = a[r, j], b[r, j]; m = (cn[a] > 0) & (cn[b] > 0); a, b, j = a[m], b[m], j[m]; r, n = fastgeo.spread(np.zeros(len(a), np.int64), cn[a] * cn[b]); k, m = st[a[r]] + n % cn[a[r]], st[b[r]] + n // cn[a[r]]
        ok = np.abs(Y[m] - Y[k]) <= far[j[r]]; A.append(k[ok]); B.append(m[ok])
    A, B = np.concatenate(A), np.concatenate(B); N = np.stack([X[S], Y, Z[S]], 1); J = [(N[A[a:a + 200000]], N[B[a:a + 200000]]) for a in range(0, len(A), 200000)]
    bad = np.concatenate(list(workers.run(_bl, J, workers.count(len(J)), _binit, (tris,)))) if J else np.zeros(0, bool); return (N[:, 0], Y, N[:, 2], g, O, L, S), A[~bad], B[~bad], st
_TR = None
def _binit(t):
    global _TR; import fastgeo; _TR = fastgeo.Tris(t)
def _bl(j): return _TR.blocked(j[0], j[1], worldnav.CLEAR)
# s8t454 DECKWALL (USER 2026-12-17 FH Tarawa pic 4). FACTS [V geo_walls.json + nav_bld.bin + the pier's mesh]: a 2D cell on a pier / bridge means the DECK (deck_rim.json), but the thin-
# wall rule judged every level of it: the braced pile row under the Betio pier at z 1096 split the sand below into two pieces -> cells (1402..1404,1096) and (1406,1096) walled on a
# deck that is free there for 3.5 m beside the crate. That one row closed the pier for all 130 m: every route of the men landed at its head went under it. RULE [D]: in a deck cell only
# the nodes from DECK_LEVEL_M under the deck's surface up count, and the surface itself is reached ground. Build switch deckwall (0 = as before)
DECK_LEVEL_M = 1.0   # [D]
def deck_only(cells, N, A, B, st, deck, ns):
    """the stand_graph() parts without the nodes that lie under a deck -> (node arrays, links a, b, first node per sample, node is a deck's surface)"""
    h = np.array([deck.get(c, np.nan) for c in cells], float)[N[6] // ns]; on = ~np.isnan(h); keep = ~(on & (N[1] < np.where(on, h, 0.0) - DECK_LEVEL_M)); surf = on & (np.abs(N[1] - np.where(on, h, 0.0)) < 0.5)
    if keep.all(): return N, A, B, st, surf
    new = np.cumsum(keep) - 1; m = keep[A] & keep[B]; N = tuple(v[keep] for v in N); return N, new[A[m]], new[B[m]], np.concatenate([[0], np.cumsum(np.bincount(N[6], minlength=len(cells) * ns))]), surf[keep]
def walls(tris, own, objs, T, entries=(), log=print, grid2=None, wl=None, ocand=None, osrc=None, oanch=None, deck=None, whole=None):
    """s8t342: ocand = the cells open_cand() picked (GEO OPEN), osrc(c) = the open cell c has a walking field (the opening flood starts there), oanch =
    anchor_points() (None = no anchor test); the cells opened -> LAST_OPEN"""
    LAST_OPEN.clear()
    t0 = time.time(); ob = obstructed(tris, own, T); log(f"obstructed cells {len(ob)} ({time.time() - t0:.0f} s)")
    cand = set((x + dx, z + dz) for x, z in ob for dx in (-1, 0, 1) for dz in (-1, 0, 1))
    ring = set((x + dx, z + dz) for x, z in cand for dx in (-1, 0, 1) for dz in (-1, 0, 1)) - cand
    ent0 = set(entries)   # v59z222: a thin wall beside a link's end cell is a wall (only the cell itself is kept)
    ent = set((x + dx, z + dz) for x, z in entries for dx in (-1, 0, 1) for dz in (-1, 0, 1))   # link-end cells + 1 round
    xs = [c[0] for c in cand | ring]; zs = [c[1] for c in cand | ring]
    if not xs: return {}, {}, {}
    zb = [min(xs) - 1, min(zs) - 1, max(xs) + 2, max(zs) + 2]; q = int(round(1 / worldnav.GRID))
    tb0, tb1 = tris.min(1), tris.max(1); sel = (tb1[:, 0] >= zb[0]) & (tb0[:, 0] <= zb[2]) & (tb1[:, 2] >= zb[1]) & (tb0[:, 2] <= zb[3])   # = Zone's own selection
    cells = list(cand | ring); cix = {c: i for i, c in enumerate(cells)}; isr = np.array([c in ring for c in cells])
    N_, LA, LB, st_ = stand_graph(cells, isr, tris[sel], own[sel], T, q); surf_ = None
    if deck: n0_ = len(N_[1]); N_, LA, LB, st_, surf_ = deck_only(cells, N_, LA, LB, st_, deck, q * q); log(f"deck cells {sum(1 for c in cells if c in deck)}: {n0_ - len(N_[1])} nodes under a deck left out")   # s8t454 DECKWALL
    (NX, NY, NZ, NGR, NO, NF, NS) = N_; nn = len(NY); nodes = list(zip(NX.tolist(), NY.tolist(), NZ.tolist(), NGR.tolist(), NO.tolist(), NF.tolist())); ns = q * q; sst = st_.tolist()
    log(f"candidate cells {len(cand)}, ring {len(ring)}, nodes {nn} ({time.time() - t0:.0f} s)")
    adj = Near(LA, LB, nn)
    class at:   # the nodes of a 0.25 m sample
        @staticmethod
        def get(p, _=()):
            i = cix.get((p[0] // q, p[1] // q))
            if i is None: return _
            i = i * ns + (p[0] % q) * q + p[1] % q; return range(sst[i], sst[i + 1])
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    nc_, lab = connected_components(coo_matrix((np.ones(len(LA), np.int8), (LA, LB)), shape=(nn, nn)), directed=False); seed = isr[NS // ns] & (NGR == 1); seed = seed if surf_ is None else seed | surf_; has = np.zeros(nc_, bool); has[lab[seed]] = True; SEEN = has[lab]; seen = bytearray(SEEN.tobytes())
    log(f"links {len(LA)}, seeds {int(seed.sum())}, reached {int(SEEN.sum())} ({time.time() - t0:.0f} s)")
    m_ = SEEN & NF; floor = {int(o): float(v) for o, v in enumerate(np.bincount(NO[m_], minlength=1) * (worldnav.GRID * worldnav.GRID)) if v} if m_.any() else {}   # per object: m2 of its flat surfaces >= FLOOR_MIN_H over the terrain the flood REACHED (a deck / floor people walk on)
    hits = lambda m: (np.bincount(NS[m], minlength=len(cells) * ns) > 0).reshape(-1, ns); RE, GN, FL = hits(SEEN), hits(NGR == 1), hits(SEEN & NF)   # per cell: its samples reached / on bare terrain / reached on a floor
    h_ = q // 2; CORE = RE[:, [h_ * q + h_, (h_ - 1) * q + h_, (h_ + 1) * q + h_, h_ * q + h_ - 1, h_ * q + h_ + 1]].all(1).tolist(); RN, GNN, FLN = RE.sum(1).tolist(), GN.sum(1).tolist(), FL.sum(1).tolist()
    out = {}; why = collections.Counter(); objout = {}
    cn_ = {}; PC_ = {}   # cell -> its reached nodes
    def cnodes(c):
        v = cn_.get(c)
        if v is None: i = cix.get(c); v = cn_[c] = [] if i is None else list(range(sst[i * ns], sst[i * ns + ns]))   # (a room the flood did not reach counts too: its wall stands between it and the reached ground - the Omaha MG42 house (891,1279))
        return v
    def comps(cs, ok=None):
        """the pieces the reached nodes of the cells cs form among themselves -> [{cell: [nodes]}] (s8t341: ok = which nodes take part, default all)"""
        key = "dry" if ok is not None else "all"; Q = PC_.get(key)   # s8t441: from the cells' ready-made pieces (ok = cliffs()' dry nodes)
        if Q is None: Q = PC_[key] = Pieces(LA, LB, NS // ns, len(cells), None if ok is None or wl is None else NY >= wl - WET_DY)
        win = {}; parts = []; c0, nb, nb0, n0, nd = Q.c0, Q.nb, Q.nb0, Q.n0, Q.nodes
        for c in cs:
            i = cix.get(c)
            if i is not None:
                for p in range(c0[i], c0[i + 1]): win[p] = c
        left = dict(win)
        for s0 in win:
            if s0 not in left: continue
            comp = [s0]; del left[s0]; d_ = {}
            for u in comp:
                c = win[u]
                if c in d_: d_[c] += nd[n0[u]:n0[u + 1]]
                else: d_[c] = nd[n0[u]:n0[u + 1]]
                if left:
                    for v in nb[nb0[u]:nb0[u + 1]]:
                        if v in left: del left[v]; comp.append(v)
            parts.append(d_)
        return parts
    def rch(ks): return any(seen[k] for k in ks)   # (a roof nobody reaches joins nothing: the camouflage net's own top over the base's MG42)
    def lev(ks): return sorted(nodes[k][1] for k in ks)[len(ks) // 2]
    def quay(y, cs):   # the foot of a quay / sea wall at the water whose top is walked: men drop off it to the boats (Anzio harbour 97, Mimoyecques (901,1536) 209 real passes [V replays]) - left as it is
        return wl is not None and y < wl + QUAY_DY and any(seen[k] and nodes[k][1] > y + SPLIT_DY for c in cs for k in cnodes(c))
    def split(cx, cz):
        """not to be crossed straight (a 1 m strip of three cells): the piece that joins one neighbour to this cell and the piece that joins the opposite one are two, on one level"""
        for dx, dz in ((1, 0), (0, 1)):
            a, c, b = (cx - dx, cz - dz), (cx, cz), (cx + dx, cz + dz)
            if len(cnodes(a)) < SPLIT_MIN or len(cnodes(b)) < SPLIT_MIN: continue
            A = []; B = []
            for q_, d_ in enumerate(comps((a, c, b))):
                if len(d_.get(c, ())) < 2: continue
                if len(d_.get(a, ())) >= SPLIT_MIN: A.append((q_, d_[c], rch(d_[c])))
                if len(d_.get(b, ())) >= SPLIT_MIN: B.append((q_, d_[c], rch(d_[c])))
            if not (A and B) or {v[0] for v in A if v[2]} & {v[0] for v in B}: continue
            A, B = ([(v[0], lev(v[1]), v[2]) for v in L_] for L_ in (A, B))   # (s8t441: the heights only where they are asked)
            if any(abs(v[1] - u[1]) < SPLIT_DY and (v[2] or u[2]) and not quay(v[1], (a, c, b)) for v in A for u in B): return True
        return False
    okc = set()   # s8t342: candidate cells the flood reached as open cells (GEO OPEN takes only these of the object cells)
    for (cx, cz) in cand:
        i_ = cix[(cx, cz)]; reach, gnd, core = RN[i_], GNN[i_], CORE[i_]   # (how many of its samples)
        if (cx, cz) in ob and (cx, cz) not in ent0 and reach / ns >= 0.25 and split(cx, cz):   # v59z222
            o = ob[(cx, cz)]; out[f"{cx},{cz}"] = [objs[o]["t"].lower(), int(o), round(reach / ns, 2), round(gnd / ns, 2), 0.0, 2]; why["split by a thin wall"] += 1
            if str(o) not in objout: objout[str(o)] = [objs[o]["t"].lower(), round(floor.get(o, 0.0), 2)]
            continue
        if reach / ns >= REACH_OPEN and core: okc.add((cx, cz)); continue
        if gnd / ns >= GROUND_FULL: why["bare terrain (slope)"] += 1; continue
        if reach / ns >= REACH_WALL: why["mostly reached (rail / pillar on a walked floor)"] += 1; continue
        if (cx, cz) in ent: why["link end kept"] += 1; continue
        o = ob.get((cx, cz))
        if o is None:   # the nearest obstructing object of the 3 x 3
            o = next((ob[(cx + dx, cz + dz)] for dx in (0, 1, -1) for dz in (0, 1, -1) if (cx + dx, cz + dz) in ob), -1)
        flr = FLN[i_] / ns   # reached floor / deck share
        out[f"{cx},{cz}"] = [objs[o]["t"].lower() if o >= 0 else "?", int(o), round(reach / ns, 2), round(gnd / ns, 2), round(flr, 2), int(core)]; why["wall"] += 1
        if o >= 0 and str(o) not in objout: objout[str(o)] = [objs[o]["t"].lower(), round(floor.get(o, 0.0), 2)]
    # v59z222: a wall on the border of two open cells (neither is split): one of them is closed - the one with more such borders, then the obstructed one, then the less reached one
    bad = collections.defaultdict(set); ring1 = {(x + dx, z + dz) for x, z in ob for dx in (-1, 0, 1) for dz in (-1, 0, 1)} & cand
    for c in ring1:
        if f"{c[0]},{c[1]}" in out or len(cnodes(c)) < 6: continue
        for dx, dz in ((1, 0), (0, 1)):
            d = (c[0] + dx, c[1] + dz)
            if d not in ring1 or f"{d[0]},{d[1]}" in out or len(cnodes(d)) < 6 or (c not in ob and d not in ob): continue
            ps = comps((c, d)); pc = [q_[c] for q_ in ps if len(q_.get(c, ())) >= SPLIT_MIN]; pd = [q_[d] for q_ in ps if len(q_.get(d, ())) >= SPLIT_MIN]
            if any(len(q_.get(c, ())) >= SPLIT_MIN and len(q_.get(d, ())) >= SPLIT_MIN and (rch(q_[c]) or rch(q_[d])) for q_ in ps): continue
            if any(abs(lev(u_) - lev(v_)) < SPLIT_DY and (rch(u_) or rch(v_)) and not quay(lev(u_), (c, d)) for u_ in pc for v_ in pd): bad[c].add(d); bad[d].add(c)
    # s8t342 GEO OPEN (rules at OPEN_MAX_DEG): the picked cells the geometry agrees with (terrain only, or a candidate cell reached as open and not walled) that join
    # open ground with a walking field (4 neighbours through such cells) are opened; the walls below (borders, thin walls kept, cliff rims) and the jump links see them open
    g2_ = grid2 if grid2 is not None else (lambda c: False)
    src_ = osrc if osrc is not None else (lambda c: True)
    N4o = ((1, 0), (-1, 0), (0, 1), (0, -1))
    def open_flood(okset):
        res = {}; dq = collections.deque()
        for c in okset:
            for dx, dz in N4o:
                e = (c[0] + dx, c[1] + dz)
                if e not in okset and f"{e[0]},{e[1]}" not in out and not g2_(e) and src_(e): res[c] = "b" if c in cand else "a"; dq.append(c); break
        while dq:
            c = dq.popleft()
            for dx, dz in N4o:
                e = (c[0] + dx, c[1] + dz)
                if e in okset and e not in res: res[e] = "b" if e in cand else "a"; dq.append(e)
        return res
    acells = walked_ = None   # s8t342 ANCHORS (rule at ANCHOR_R): cells within ANCHOR_R of a cut-off spawn / spawner / point / gun / vehicle spawn
    if ocand and oanch is not None:
        apts_, walked_ = oanch; acells = set(); nst_ = collections.Counter(); rs_, ra_ = int(math.ceil(STRAND_R)), int(math.ceil(ANCHOR_R))
        for ax, az, kd in apts_:
            cx, cz = int(math.floor(ax)), int(math.floor(az))
            if any(not g2_((cx + dx, cz + dz)) and src_((cx + dx, cz + dz)) for dx in range(-rs_, rs_ + 1) for dz in range(-rs_, rs_ + 1) if dx * dx + dz * dz <= STRAND_R * STRAND_R): continue
            nst_[kd] += 1; acells.update((cx + dx, cz + dz) for dx in range(-ra_, ra_ + 1) for dz in range(-ra_, ra_ + 1) if dx * dx + dz * dz <= ANCHOR_R * ANCHOR_R)
        log(f"GEO OPEN anchors: {len(apts_)} places, cut off from the walking map: {dict(nst_)}; human-walked cells {len(walked_)}")
    def anchored(res, count=False):   # the pieces (4 neighbours) of opened ground holding an anchor cell or ANCHOR_WALK_N walked cells
        if acells is None: return res
        left = set(res); keep = {}
        while left:
            s0 = left.pop(); comp = [s0]; i_ = 0
            while i_ < len(comp):
                c = comp[i_]; i_ += 1
                for dx, dz in N4o:
                    e = (c[0] + dx, c[1] + dz)
                    if e in left: left.remove(e); comp.append(e)
            if any(c in acells for c in comp) or sum(1 for c in comp if c in walked_) >= ANCHOR_WALK_N: keep.update((c, res[c]) for c in comp)
            elif count: why["opened ground with nothing to reach left shut (no cut-off spawn / point / gun / walk)"] += len(comp)
        return keep
    opened = {}
    if ocand:
        opened = open_flood({c for c in ocand if f"{c[0]},{c[1]}" not in out and (c not in cand or c in okc)}); n1_ = len(opened); opened = anchored(opened, count=True)
        log(f"GEO OPEN: {len(ocand)} picked, {sum(1 for c in ocand if c in cand)} of them by objects ({sum(1 for c in ocand if c in okc)} reached as open), joined to open ground {n1_}, "
            f"with something to reach {len(opened)} ({time.time() - t0:.0f} s)")
    blk = (lambda c: f"{c[0]},{c[1]}" in out or (g2_(c) and c not in opened)) if grid2 is not None else (lambda c: f"{c[0]},{c[1]}" in out)
    N8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
    def way(a, b, lim=10, shut=None):
        # a walk of at most lim steps between two cells on the walking map with the walls so far (and the cell shut)
        dq = collections.deque([(a, 0)]); sn = {a}
        while dq:
            c, d_ = dq.popleft()
            if c == b: return True
            if d_ >= lim: continue
            for dx, dz in N8:
                e = (c[0] + dx, c[1] + dz)
                if e in sn or e == shut or abs(e[0] - a[0]) > 6 or abs(e[1] - a[1]) > 6 or blk(e): continue
                if dx and dz and (blk((c[0] + dx, c[1])) or blk((c[0], c[1] + dz)) or shut in ((c[0] + dx, c[1]), (c[0], c[1] + dz))): continue
                sn.add(e); dq.append((e, d_ + 1))
        return False
    def cuts(c, ok=None):
        # closing the open cell c cuts two cells it joins on foot off from each other (s8t341: ok = which nodes take part, as comps)
        nb = [(c[0] + dx, c[1] + dz) for dx, dz in N8[:4] if not blk((c[0] + dx, c[1] + dz)) and len(cnodes((c[0] + dx, c[1] + dz))) >= SPLIT_MIN]
        if len(nb) < 2: return False
        ps = [{n_ for n_ in nb if len(d_.get(n_, ())) >= SPLIT_MIN} for d_ in comps([c] + nb, ok) if len(d_.get(c, ())) >= 2]
        return any(not way(a_, b_, shut=c) for g_ in ps for a_ in g_ for b_ in g_ if a_ < b_)
    def borders(bad, keep):
        while bad:
            c = max(bad, key=lambda q_: (q_ not in keep, len(bad[q_]), q_ in ob, -len(cnodes(q_)), q_))
            if c in keep: break
            if c in ent0 or cuts(c): keep.add(c); continue
            for d in bad.pop(c):
                bad[d].discard(c)
                if not bad[d]: bad.pop(d)
            o = ob.get(c, -1); out[f"{c[0]},{c[1]}"] = [objs[o]["t"].lower() if o >= 0 else "?", int(o), round(len(cnodes(c)) / (q * q), 2), 0.0, 0.0, 3]; why["wall on a cell border"] += 1
    pairs_ = {c: set(v) for c, v in bad.items()}; borders(bad, set())
    # v59z222: thin-wall cells that are the only short way between two open cells they join on foot (a gap in a fence, a step between rocks, the lane along a net) stay open, the wall then goes to the
    # cell on its other side. FACT [V Omaha, 23 replays]: without this 53 of 13231 real passes through the new wall cells had no other way within 7 steps (250 at the base's net, two cells in a row)
    reop = set(); thin = {tuple(int(v) for v in k_.split(",")) for k_, v_ in out.items() if v_[5] in (2, 3)}
    for a in sorted({(c[0] + dx, c[1] + dz) for c in thin for dx, dz in N8[:4]} - thin):
        if blk(a): continue
        src = [k for k in cnodes(a) if seen[k]]
        if len(src) < SPLIT_MIN: continue
        cell = lambda k: (int(math.floor(nodes[k][0])), int(math.floor(nodes[k][2])))
        par = {k: None for k in src}; dq = collections.deque(src); hit = collections.defaultdict(list)
        while dq:
            k = dq.popleft(); kc = cell(k)
            if kc != a and kc not in thin: continue
            for v in adj.get(k, ()):
                vc = cell(v)
                if v in par or max(abs(vc[0] - a[0]), abs(vc[1] - a[1])) > 5 or vc == a: continue
                if vc in thin: par[v] = k; dq.append(v)
                elif kc != a and not blk(vc): par[v] = k; hit[vc].append(v)
        for b, ks in hit.items():
            if len(ks) < SPLIT_MIN or way(a, b): continue
            ch = []; k = ks[0]
            while k is not None:
                kc = cell(k)
                if kc in thin and kc not in ch: ch.append(kc)
                k = par[k]
            for c in ch: thin.discard(c); reop.add(c); out.pop(f"{c[0]},{c[1]}", None); why["thin wall kept open (the only way)"] += 1
    for c in reop:   # the border walls of the cells opened again: the other cell is closed where that cuts nothing
        bad2 = {c: {d for d in pairs_.get(c, ()) if f"{d[0]},{d[1]}" not in out}}
        if not bad2[c]: continue
        for d in bad2[c]: bad2.setdefault(d, set()).add(c)
        borders(bad2, {c} | reop)
    LAST_JUMPS.clear()
    if CLIFF_ON: cliffs(cand, ring, ob, objs, nodes, cnodes, comps, lev, blk, ent0, out, why, q, wl, seen, cuts, at)
    if opened:   # s8t342: the opened cells a wall took are not opened; what the walls cut off from the open ground with a field is not opened either (a pocket)
        n0_ = len(opened); keep_ = anchored(open_flood({c for c in opened if f"{c[0]},{c[1]}" not in out})); LAST_OPEN.update(keep_)
        why["opened - ground the game's map left blocked (geometry agrees)"] = len(keep_)
        if n0_ - len(keep_): why["opened then walled / cut off"] = n0_ - len(keep_)
    LAST_FENCES.clear()
    if FENCES_ON and whole is not None:   # s8t498 (last: on the map as it is written - an opened cell taken back above is closed)
        try:
            import fences
            op_, ox_, oz_, ow_, oh_ = whole[:5]   # closed = a wall found here, or closed on the map without the cells men learned shut
            shut_ = lambda c: f"{c[0]},{c[1]}" in out or not (0 <= c[0] - ox_ < ow_ and 0 <= c[1] - oz_ < oh_) or (not op_[(c[1] - oz_) * ow_ + c[0] - ox_] and c not in opened) or (c in opened and c not in LAST_OPEN)
            f_, w_, gy_ = fences.make(cand, ring, nodes, cnodes, comps, seen, shut_, ent0, wl, WET_DY, CLIFF_DY, q, log=log, grid=whole, opened=opened); LAST_FENCES.update(f_); LAST_FGROUND.clear(); LAST_FGROUND.update(gy_); why.update({k_: v_ for k_, v_ in w_.items() if v_})
        except Exception as e_: log(f"FENCES failed, none made: {e_!r}")
    return out, dict(why), objout
def cliffs(cand, ring, ob, objs, nodes, cnodes, comps, lev, blk, ent0, out, why, q, wl, seen, cuts, at):
    """s8t341 CLIFF RIMS (rules at CLIFF_DY): walls the high cell of every uncrossable step of CLIFF_DY+ between two walking-map-open cells (T1: on the cell
    border; T2: a step face inside a cell - its low and high pieces side by side, the high one over no lower ground) into out; lower steps -> LAST_JUMPS.
    Nodes under the water deeper than WET_DY take no part (a swim, not ground: the drowned terrain under Broodseinde's trench pieces joined every cell)."""
    wet = (lambda k: nodes[k][1] < wl - WET_DY) if wl is not None else (lambda k: False)
    ok = lambda k: not wet(k)
    A_, R_ = {}, {}
    def an(c):   # the cell's dry nodes
        v = A_.get(c)
        if v is None: v = A_[c] = [k for k in cnodes(c) if ok(k)]
        return v
    def rn(c):   # ... the flood reached (ground people walk on)
        v = R_.get(c)
        if v is None: v = R_[c] = [k for k in an(c) if seen[k]]
        return v
    def top(ks):   # a cell's top level: its CLIFF_MIN_N-th highest node (one stray node is no level)
        return sorted((nodes[k][1] for k in ks), reverse=True)[CLIFF_MIN_N - 1] if len(ks) >= CLIFF_MIN_N else None
    def low_top(d):   # the low side's top: its reached nodes, else all its dry nodes (a channel nobody walks into on the graph)
        r = rn(d); ks = r if len(r) >= CLIFF_MIN_N else an(d); return top(ks), ks
    OW_ = {}
    def open_wet(e):   # a 1 m cell with OPEN water deeper than WET_DY: a 0.25 m sample whose only node is drowned terrain (no floor over it)
        v = OW_.get(e)
        if v is None:
            v = OW_[e] = any((lambda ks: bool(ks) and all(nodes[k][3] == 1 and wet(k) for k in ks))(at.get((e[0] * q + i, e[1] * q + j))) for i in range(q) for j in range(q))
        return v
    def shore(d, ks, y):   # the low side is TERRAIN at the waterline by open water (a quay's foot: SHORE_DY over the water, swim-deep water within 2 cells): men
        # drop off there to the boats - left as it is (an object floor is no shore; Broodseinde's whole battlefield lies within QUAY_DY of its water level -
        # its flooded trench floors and crater banks above the waterline are no shore)
        if wl is None or y is None or y > wl + SHORE_DY: return False
        tk = [k for k in ks if nodes[k][1] >= y - SPLIT_DY]
        if 2 * sum(1 for k in tk if nodes[k][3] == 1) <= len(tk): return False
        if any(open_wet((d[0] + a, d[1] + b)) for a in range(-2, 3) for b in range(-2, 3)): why["cliff by open water left (quay / bank)"] += 1; return True
        return False
    def wall(c, o, code):
        out[f"{c[0]},{c[1]}"] = [objs[o]["t"].lower() if o >= 0 else "?", int(o), round(len(cnodes(c)) / (q * q), 2), 0.0, 0.0, code]
    def owner(c, d=None):
        return ob.get(c, ob.get(d, -1)) if d is not None else ob.get(c, -1)
    def xz(ks): return {(int(math.floor(nodes[k][0] * q)), int(math.floor(nodes[k][2] * q))) for k in ks}
    N4 = ((1, 0), (-1, 0), (0, 1), (0, -1)); allc = cand | ring
    rims = {}; jumps = {}   # high cell -> (owner, rise, code) / (low cell, (ux, uz)) -> rise
    # T1: c (cand or ring) the high side of a border to d no dry piece of the standable graph crosses at d's top (c's own lower ground joining d counts:
    # a bridge over the channel keeps the channel)
    for c in sorted(allc):
        if blk(c) or c in ent0: continue
        hc = top(rn(c))
        if hc is None: continue
        for dx, dz in N4:
            d = (c[0] + dx, c[1] + dz)
            if d not in allc or (c not in cand and d not in cand) or d in ent0 or blk(d): continue
            hd, kd = low_top(d)
            if hd is None or hc - hd < JUMP_UP_MIN or shore(d, kd, hd): continue
            dts = {k for k in kd if nodes[k][1] >= hd - SPLIT_DY}; nc_ = 1 if c in ring else 2; nd_ = 1 if d in ring else 2   # (no links inside a ring cell: one node of it is a join)
            if any(len(p_.get(c, ())) >= nc_ and sum(1 for k in p_.get(d, ()) if k in dts) >= nd_ for p_ in comps((c, d), ok)): continue   # a ramp / stair / ladder with rungs joins them
            if hc - hd >= CLIFF_DY:
                if c not in rims or rims[c][1] < hc - hd: rims[c] = (owner(c, d), round(hc - hd, 2), 4)
            else:
                u_ = (-dx, -dz); jumps[(d, u_)] = max(jumps.get((d, u_), 0.0), round(hc - hd, 2))
    # T2: the step face runs through M - a reached high piece of M over no lower ground of M (else a deck / floor / roof), a lower piece CLIFF_DY or more
    # below it beside it that joins neighbours too: the neighbours only the high piece joins (no lower piece of M joins them) are walls - M keeps its low half
    for M in sorted(cand):
        if blk(M) or M in ent0 or len(an(M)) < CLIFF_MIN_N: continue
        nb = [e for e in ((M[0] + dx, M[1] + dz) for dx, dz in N4) if e in allc and not blk(e) and len(an(e)) >= CLIFF_MIN_N]
        if len(nb) < 2: continue
        P = []
        for p_ in comps([M] + nb, ok):
            km = p_.get(M, ())
            if len(km) >= CLIFF_MIN_N: P.append((lev(km), xz(km), {e for e in nb if len(p_.get(e, ())) >= (1 if e in ring else CLIFF_MIN_N)}, any(seen[k] for k in km), km))
        if len(P) < 2: continue
        for lh, sh, jh, rh, kh in P:
            if not rh or not jh: continue
            lower = [e_ for e_ in P if e_[0] < lh - SPLIT_DY]
            drop = [e_ for e_ in lower if lh - e_[0] >= CLIFF_DY and e_[2] and not shore(M, e_[4], e_[0])]
            if not drop or any(len(sh & e_[1]) >= 0.25 * min(len(sh), len(e_[1])) for e_ in lower): continue   # (stacked over lower ground: not a cliff top)
            ljn = set().union(*(e_[2] for e_ in lower))
            for e in sorted(jh - ljn):
                ye = top(rn(e))
                if e in ent0 or ye is None or ye < lh - SPLIT_DY or e in rims: continue
                rims[e] = (owner(e, M), round(lh - min(e_[0] for e_ in drop), 2), 5)
    for c in sorted(rims):   # the walls - not where closing the cell cuts two cells it joins on foot apart (a narrow raised walkway)
        o, rise, code = rims[c]
        if blk(c): continue
        if cuts(c, ok): why["cliff rim kept (the only way)"] += 1; continue
        wall(c, o, code); why["cliff rim (no climb)" if code == 4 else "cliff face beside the cell (no climb)"] += 1
    if not GEOJUMP_ON: return
    # the low steps: a jump link up each from the low cell (take-off NOTE_TAKEOFF_M before the border), after all walls (none into a wall); a low cell with
    # steps on two sides at right angles gets the diagonal too (JUMPSPOT_DEG 35 misses a face met at 45 deg)
    byd = collections.defaultdict(dict)
    for (d, u_), r_ in jumps.items():
        if not blk(d) and not blk((d[0] + u_[0], d[1] + u_[1])): byd[d][u_] = r_
    seenj = set()
    for d in sorted(byd):
        us = byd[d]; cand_u = [(u_[0], u_[1], r_) for u_, r_ in sorted(us.items())]
        for (a_, b_) in (((1, 0), (0, 1)), ((1, 0), (0, -1)), ((-1, 0), (0, 1)), ((-1, 0), (0, -1))):
            if a_ in us and b_ in us and not blk((d[0] + a_[0] + b_[0], d[1] + a_[1] + b_[1])): cand_u.append((0.7071 * (a_[0] + b_[0]), 0.7071 * (a_[1] + b_[1]), min(us[a_], us[b_])))
        for ux, uz, r_ in cand_u:
            if len(LAST_JUMPS) >= GEO_JUMPS_MAX: return
            tx, tz = d[0] + 0.5 - ux * (NOTE_TAKEOFF_M - 0.5), d[1] + 0.5 - uz * (NOTE_TAKEOFF_M - 0.5)
            if blk((int(math.floor(tx)), int(math.floor(tz)))): tx, tz = d[0] + 0.5, d[1] + 0.5
            d8 = int(((math.degrees(math.atan2(ux, uz)) + 22.5) % 360.0) // 45.0); kj = (int(tx // 2.0), int(tz // 2.0), d8)   # (one link per 2 m take-off cell and direction, as brainlib/move.py)
            if kj in seenj: continue
            seenj.add(kj); LAST_JUMPS.append([round(tx, 2), round(tz, 2), round(float(ux), 4), round(float(uz), 4), f"g{d[0]},{d[1]},{d8}", r_]); why["low step - jump link"] += 1
def with_evidence(navf, grid, m, learned=True):
    # the walking map the bots get, without the geometry walls: the file as built + the map's evidence (obstacles, wire, learned, walked cells - navrules); 'only way' is judged on it
    # (FACT [Omaha base (1006,1779)]: on the bare file a way round the net's lane led through cells the evidence closes: 240 of 23 replays' real passes cut off)
    try:
        from brainlib import navrules
        lvl = os.path.join(BF42AI, "Maps", os.path.basename(os.path.dirname(os.path.abspath(navf)))); ev = navrules.evidence(lvl); ev["geo"] = {}; ev["geo_open"] = {}; g = bytearray(grid)   # (s8t342: nor the last run's openings)
        if not learned: ev["learned"] = {k: 0 for k in ev["learned"]}   # s8t498 FENCES: as built - a cell men learned shut may be the border the fences show (brain: navrules.fence_purge)
        for k, v in navrules.plan(bytes(grid), int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"]), ev)[0].items(): g[k] = v
        return g
    except Exception as e: print("evidence not read, the bare walking map is used:", repr(e)); return grid
def open_evidence(navf, grid, m):
    """review s8t342 (1) + (2): -> (the file as built + only the evidence that blocks, as bytes; {(x, z)} the brain keeps shut whatever 'open' says; the last
    geo_walls.json 'open' keys {"x,z"} (values a / b / off))"""
    from brainlib import navrules
    lvl = os.path.join(BF42AI, "Maps", os.path.basename(os.path.dirname(os.path.abspath(navf)))); ev = navrules.evidence(lvl)
    for k_ in ("geo", "geo_open", "trap", "walk", "jumps", "survey"): ev[k_] = {}
    g = bytearray(grid)
    for k, v in navrules.plan(bytes(grid), int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"]), ev)[0].items(): g[k] = v
    lm = getattr(navrules, "LEARN_MIN", 2); vr = getattr(navrules, "VSPAWN_R", 0.0); vs = list(ev.get("vspawn") or ())
    def near_vs(x, z): return any((x + 0.5 - a) ** 2 + (z + 0.5 - b) ** 2 <= vr * vr for a, b in vs)
    keys = set(ev.get("wire") or {}) | set(ev.get("obst") or {}) | {k for k, v in (ev.get("learned") or {}).items() if (v or 0) >= lm}
    keys -= set(ev.get("obst_open") or {}); keys |= set(ev.get("deckrim") or {})
    shut = set()
    for k in keys:
        try: x, z = (int(t) for t in k.split(","))
        except ValueError: continue
        if k in (ev.get("learned") or {}) and k not in (ev.get("wire") or {}) and k not in (ev.get("obst") or {}) and k not in (ev.get("deckrim") or {}) and vs and near_vs(x, z): continue   # held back at a vehicle spawner (navrules plan)
        shut.add((x, z))
    return bytes(g), shut
def _prev_open(navf):
    """review s8t342 (3): the keys {"x,z"} of the last geo_walls.json 'open' in Maps/<key> (values a / b / off)"""
    try:
        d_ = json.load(open(os.path.join(BF42AI, "Maps", os.path.basename(os.path.dirname(os.path.abspath(navf))), "geo_walls.json")))
        if isinstance(d_, dict) and (d_.get("_ver") or 0) >= 4 and isinstance(d_.get("open"), dict): return set(d_["open"])
    except (OSError, ValueError): pass
    return set()
def _slope_info_maps(navf):
    """review s8t342 (4): slope_info of the Maps copy of the walking file (brainlib/navauto patches it when the build's navslope step failed), else None"""
    try:
        import struct
        lk = os.path.basename(navf); lvl = os.path.join(BF42AI, "Maps", os.path.basename(os.path.dirname(os.path.abspath(navf))))
        with navio.opened(os.path.join(lvl, lk)) as fh: n_ = struct.unpack("<I", fh.read(4))[0]; return json.loads(fh.read(n_)).get("slope_info") or None
    except (OSError, ValueError, KeyError): return None
if __name__ == "__main__":
    so, store, hm, navf, outp = sys.argv[1:6]; t0 = time.time()
    objs = worldnav.objects(so); T = worldnav.Terrain(open(hm, "rb").read())
    tris, own = all_tris(objs, pickle.load(open(store, "rb")))
    entries = []; grid2 = wl = None; ocand = osrc = oanch = None; oinfo = {}; m_ = raw_ = fld_ = None; oprev = _prev_open(navf)
    try:   # the 2D cells the through-building links start from (tools/bldlinks.py meta['links'] = [cellA, cellB, cost10, nodeA, nodeB, up])
        import struct
        with navio.opened(navf) as fh:
            n_ = struct.unpack("<I", fh.read(4))[0]; m_ = json.loads(fh.read(n_)); rest_ = fh.read(int(m_["w"]) * int(m_["h"])); wl = (m_.get("water_info") or {}).get("level"); fld_ = fh.read()
        raw_ = bytes(rest_)   # s8t342: the grid as built (GEO OPEN picks from it)
        free_ = with_evidence(navf, rest_, m_, learned=False); rest_ = with_evidence(navf, rest_, m_); gx0_, gz0_, gw_, gh_ = int(m_["x0"]), int(m_["z0"]), int(m_["w"]), int(m_["h"]); grid2 = lambda c: not (0 <= c[0] - gx0_ < gw_ and 0 <= c[1] - gz0_ < gh_) or bool(rest_[(c[1] - gz0_) * gw_ + c[0] - gx0_])
        for l_ in m_.get("links") or []:
            for c_ in l_[:2]: entries.append((int(m_["x0"]) + c_ % m_["w"], int(m_["z0"]) + c_ // m_["w"]))
    except Exception as e: print("no through-building links read:", repr(e))
    if OPEN_ON and m_ is not None and raw_ is not None and grid2 is not None:
        try:   # s8t342 GEO OPEN: the cells to open where the geometry agrees + where the opening flood starts (open with a walking field: the nav file's fields)
            sz_ = gw_ * gh_; fin_ = np.zeros(sz_, bool)
            for i_ in range(len(m_.get("order") or [])): fin_ |= np.frombuffer(fld_, np.uint16, sz_, 2 * sz_ * i_) != 65535
            if not m_.get("slope_info"):   # review s8t342 (4)
                si_ = _slope_info_maps(navf)
                if si_: m_["slope_info"] = si_; print("GEO OPEN: slope_info from the Maps copy (the work copy has none)", flush=True)
            gb_, shut_ = open_evidence(navf, raw_, m_)   # review s8t342 (1) + (2)
            ocand, oinfo = open_cand(m_, raw_, gb_, T, wl)
            n0_ = len(ocand); ocand = {c for c in ocand if c not in shut_}; oinfo["shut_by_evidence"] = n0_ - len(ocand)
            osrc = lambda c: 0 <= c[0] - gx0_ < gw_ and 0 <= c[1] - gz0_ < gh_ and bool(fin_[(c[1] - gz0_) * gw_ + c[0] - gx0_])
            if ANCHOR_ON: oanch = anchor_points(so, navf, m_); oinfo["anchor_places"] = len(oanch[0]); oinfo["walked_cells"] = len(oanch[1])
            print(f"GEO OPEN picked {len(ocand)} cells: {oinfo}", flush=True)
        except Exception as e: ocand = osrc = oanch = None; print("GEO OPEN left out:", repr(e))
    print(f"objects {len(objs)} triangles {len(tris)} link-end cells {len(set(entries))}", flush=True)
    deck_ = {}
    if __import__("bsw").switch("deckwall", True):   # s8t454 DECKWALL (deck_rim.json is made before this step)
        try: deck_ = {tuple(int(v) for v in k.split(",")): float(h) for k, h in (json.load(open(os.path.join(os.path.dirname(os.path.abspath(navf)), "deck_rim.json"))).get("deck") or {}).items()}
        except (OSError, ValueError, TypeError): deck_ = {}
    cells, why, objout = walls(tris, own, objs, T, entries, log=lambda s: print(s, flush=True), grid2=grid2, wl=wl, ocand=ocand, osrc=osrc, oanch=oanch, deck=deck_,
                               whole=(bytes(free_).translate(bytes([1]) + bytes(255)), gx0_, gz0_, gw_, gh_, [(l_[0], l_[1]) for l_ in m_.get("links") or []]) if grid2 is not None else None)
    oinfo["opened"] = len(LAST_OPEN)
    oopen_ = {f"{c[0]},{c[1]}": v for c, v in sorted(LAST_OPEN.items())}
    # review s8t342 (3): what the last file opened (or had 'off') and this run does not -> 'off', the switch geoopen 0 included (the brain also turns every key
    # off itself then)
    off_ = sorted(k for k in oprev if k not in oopen_); oopen_.update({k: "off" for k in off_}); oinfo["off"] = len(off_)
    json.dump({"_ver": GW_VER, "_source": "tools/geowalls.py (v59z213): StaticObjects collision meshes, full rotation, 0.25 m standable flood",
               "cells": cells, "objects": objout, "why": why,
               "jumps": list(LAST_JUMPS), "jumps_note": "s8t341: jump links up low steps (take-off x, z, direction x, z, key, rise m) -> brainlib/navrules.geo_links -> the Mover",
               "fences": sorted([*k_, v_] for k_, v_ in LAST_FENCES.items()), "fence_ground": sorted([*k_, v_] for k_, v_ in LAST_FGROUND.items()) if LAST_FENCES else [], "fence_holes": _fence_holes(), "fences_note": "s8t498: borders nobody can cross on foot, [x, z, dir, step m]: dir 0 = between (x, z) and (x + 1, z), 1 = between (x, z) and (x, z + 1); tools/fences.py -> brainlib/navrules.geo_fences -> brainlib/nav.py",
               "open": oopen_, "open_info": oinfo,
               "open_note": "s8t342: cells the game's map left blocked that the geometry opens (a = terrain, no object near; b = object cell the standable flood reached as open; off = opened by an earlier run, not now - back to the other rules) -> brainlib/navrules.py 'geo_open'"},
              open(outp, "w"))
    print(f"wrote {outp}: {len(cells)} wall cells {why} in {time.time() - t0:.0f} s; by template {collections.Counter(v[0] for v in cells.values()).most_common(8)}; "
          f"objects with a reached floor >= 4 m2: {sum(1 for v in objout.values() if v[1] >= 4)} of {len(objout)}")
