"""v54 INFANTRY HAZARDS (USER 2026-11-02: "Infantry should avoid standing on barbed-wire as it damages them, and infantry should avoid running
into vehicles"). One guard for every on-foot move: Mover.step (ctl / wp follower) and every DLL 'mv' walk command (core.Ctx.send filter).
FACTS [D, game data]:
- barbed wire = static objects of the stock Obstacle templates stebarbwire_m1 / stebarbwire2_m1 (Objects/MOVE_FILES/Stebarbwire*; the only
  wire templates in Objects.rfa). Collision mesh (standardMesh.rfa, tools/smparse.py): stebarbwire_m1 local x -0.88..0.88, z -5.09..5.22,
  y -0.29..1.63; stebarbwire2_m1 x -4.98..5.14, z -1.02..1.03. Collision material 110; materialManagerSettings.con has a 'barbwire' damage
  section [U which rows apply to soldiers]; the damage itself is the user's observation.
- placement: StaticObjects.con Object.absolutePosition + Object.rotation yaw; world = pos + (c*ox + s*oz, -s*ox + c*oz) (VERIFIED s7t19
  offline: the game's own infantry pathmap is blocked on 654/654 1 m samples along the wire axis with this sign, 412/654 with the opposite;
  same as vehmap 'yaw -> fwd (sin, cos)' [V vp1]). Tobruk: 110 wires, Stalingrad 9. The infantry pathmap already blocks them, so planned
  routes avoid wire; direct moves (fight zig-zag, cover dashes, under-fire moves, supply, escort, ...) did not check it.
- vehicles: land-vehicle footprints from their template trees' collision meshes (tools/vehsize.py -> vehicles_bf1942.json 'footprint'
  [x0, x1, z0, z1] local, z forward): Sherman -1.71..1.28 / -3.01..2.76, Panzer IV -1.56..1.53 / -3.11..3.04, Tiger -1.83..1.81 / -2.86..4.28.
DESIGN [D]: a move segment (bot -> target, first LOOK_M) that enters a wire footprint + SOLDIER_R, or a vehicle footprint + VEH_MARGIN_M
(moving vehicles also at their position VEH_PREDICT_S ahead), is replaced for this tick by the smallest turn (+-20 .. 120 deg, keeping the
side chosen in the last SIDE_KEEP_S) whose DETOUR_M leg is clear of hazards and open on the pathmap. Not applied to the hazard that holds
the target itself (a bot walking to a vehicle to board / repair / place charges, or to a goal inside wire). A bot standing inside a wire
footprint walks out the shortest way that is not away from its target."""
import math, os, json
from .core import person_row   # s8t347
from . import legsight   # s8t493

SOLDIER_R = 0.5          # [D] soldier body radius added to the wire footprint [U real collision radius]
WIRE_STOP_M = 0.7        # [D] v59z200: a goal inside barbed wire -> the bot stops this far beyond the footprint + SOLDIER_R, on its side
VEH_MARGIN_M = 1.2       # [D] clearance kept from a vehicle hull
VEH_PREDICT_S = 1.5      # [D] a moving vehicle also blocks where it will be this far ahead
VEH_MIN_SPD = 1.0        # [D] m/s - slower counts as parked
LOOK_M, DETOUR_M, STEP_M = 5.0, 4.0, 0.5   # [D] checked part of the move / detour leg length / sample spacing
# s8t432 VEHSQUEEZE (USER 2026-12-12: 'the axis engineers should remove the mines so the tanks can advance'). FACTS [V sim Wake s432on2 + offline replay on
# the real map]: the tank waiting for the mine stood in the gateway of the causeway (1121,1182); engineer bot8, 21 m from the mine, circled 95 s at
# (1119,1185.5) (3 CIRCLE rows, 'time limit'): with VEH_MARGIN_M 1.2 no detour leg passes, the 4 m legs flip between two sides for ever, while ~0.8 m is
# free beside the hull. RULE [D] (switch vehsqueeze): the same PARKED vehicle in the way for SQ_S -> a small search (SQ_CELL cells, SQ_WIN_M around
# the man, SOLDIER_R + SQ_M from hulls, foot map, no wire) gives the way past it; none -> as before. 0 = as before
try:
    from . import switches as _sw432
    SQUEEZE_ON = _sw432.flag("vehsqueeze", True)
except Exception: SQUEEZE_ON = True
SQ_S, SQ_GAP_S, SQ_KEEP_S, SQ_WIN_M, SQ_CELL, SQ_M, SQ_GAIN_M = 1.5, 2.0, 1.5, 9.0, 0.5, 0.05, 1.5
SQ_THIN_M = 0.33   # [D] s8t490 ANYSQUEEZE: the second look, a man's bare body
SIDE_KEEP_S = 2.0        # [D] keep the chosen side this long (no dithering left/right)
ABOVE_M = 2.5            # [D] a bot this far above a wire / vehicle (upper floor, roof) ignores it
SWIM_EXIT_S = 55.0       # [D] v57: a soldier this long in deep water heads for the nearest land (game data: WaterDamageDelay 90 s, then
#                          hpLostWhileDamageFromWater 1 per s - CommonSoldierData.inc) - 35 s left to reach it
SWIM_DMG_S = 90.0        # v59z166: the game's WaterDamageDelay (above) - a swimmer boarding a landing craft (crew.swim_board) is not sent ashore before it
EXIT_FAIL_S, EXIT_FAIL_M = 8.0, 6.0   # [D] v59z130: a swim exit not reached in this long while still this close = failed (excluded)
SWIM_GAP_S = 3.0         # [D] out of the water this long = a new swim (the game's own timer reset rule is [U])
TARGET_SKIP_M = 2.5      # [D] a vehicle whose footprint is within this of the move target is the bot's destination -> not avoided
VEH_DEFAULT = {"VTHeavyTank": (-1.8, 1.8, -3.0, 4.3), "VTLightTank": (-1.6, 1.6, -3.1, 3.1), "VTArtillery": (-1.3, 1.3, -3.0, 2.9),
               "VTApc": (-1.3, 1.3, -2.8, 4.1), "VTScoutCar": (-0.9, 0.9, -1.8, 1.6), "VTStationaryMG": (-0.6, 0.6, -0.6, 0.6),
               "VTAAGun": (-1.2, 1.2, -1.8, 2.0), "VTDefGun": (-1.2, 1.2, -1.8, 2.0)}   # [D] fallback per vtype = the measured stock vehicles above
WIRE_FP = {"stebarbwire_m1": (-0.88, 0.88, -5.09, 5.22), "stebarbwire2_m1": (-4.98, 5.14, -1.02, 1.03),   # [D] collision meshes (see above)
           "fh_barbedwire_m1": (-1.0, 1.0, -5.5, 5.5)}   # v59z199 [V offline]: FH spawner -> FH_Barbwire_m1 (PCO, hitpoints 50) -> FH_Barbwire_m1_M1 mesh, 0.5 m raster
WIRE_DEFAULT = WIRE_FP["stebarbwire_m1"]
# s8t410 PLANEFP (USER 2026-12-10: 'I notice a lot of bots snagging on parked planes and vehicles across many maps'. FACTS [V BoB rounds 20:20-20:53,
# STUCKPOS vs the VEHS positions]: of 201 on-foot stucks, 45 within 10 m of a parked Ju88A, 4 of a BF109 (y2: 'STUCKPOS ... at (366,211) ... pathmap
# blocked ahead 00000 | clear to target True', Ju88A 2.1 m away); [V vehicles_bf1942.json] 21 land vehicles have a 'footprint', NO plane does
# (bf109 / spitfire None) and VEH_DEFAULT has no plane vtype -> the guard never saw a plane: men walked into wings and fuselages. [V
# airframes_<mod>.json 'tris'] each plane's collision triangles, local +x right wing, +z nose (tools/airframe.py).) RULES [D]: a plane's footprint
# = its triangles' ground projection on a PLANEFP_CELL raster, merged into rectangles (wing, fuselage, tail), from the running mod's airframes
# file, else any airframes file with that plane name, else PLANE_DEFAULT by vtype (cross: wing + fuselage); the guard tests every rectangle; a
# plane more than PLANE_ABOVE_M above the man (flying) is ignored. Switch planefp.
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTransport", "VTAirplane")
PLANEFP_CELL, PLANEFP_MAX_RECTS, PLANE_ABOVE_M = 1.0, 24, 4.0
# s8t410 (same switch) [V vehicles_*.json]: land vtypes with neither a footprint nor a VEH_DEFAULT - FH VTTankHunter (stug3b / stug3g / marderii /
# semoventel40) and bf1918 VTArmoredCar (charron / ehrhardt / austin...): fallback boxes [D] from the measured stock sizes above
VEH_DEFAULT_410 = {"VTTankHunter": (-1.5, 1.5, -3.0, 3.2), "VTArmoredCar": (-1.1, 1.1, -2.5, 2.6)}
PLANE_DEFAULT = {"VTFighter": ((-5.6, 5.6, -1.2, 1.0), (-0.7, 0.7, -5.0, 3.5), (-1.8, 1.8, -5.0, -3.8)),
                 "VTDiveBomber": ((-7.0, 7.0, -1.4, 1.2), (-0.8, 0.8, -6.0, 4.0), (-2.2, 2.2, -6.0, -4.6)),
                 "VTBomber": ((-10.5, 10.5, -1.8, 1.6), (-1.0, 1.0, -8.0, 7.0), (-3.0, 3.0, -8.0, -6.2)),
                 "VTLevelBomber": ((-16.0, 16.0, -2.4, 2.0), (-1.3, 1.3, -11.0, 11.0), (-4.5, 4.5, -11.0, -8.6))}
try:
    from . import switches as _sw410; PLANEFP_ON = _sw410.flag("planefp", True)
except Exception: PLANEFP_ON = True
def plane_boxes(fp, n=3):
    """s8t425 PLANEHULL (rule at crew.PLANEHULL_ON): the rectangles of plane_rects / PLANE_DEFAULT -> at most n boxes (x0, x1, z0, z1) one behind the other
    along the fuselage that cover them, joined where that adds the least ground (tail, wing, nose)"""
    if not fp: return None
    R = [tuple(float(q) for q in r) for r in (fp if isinstance(fp[0], (tuple, list)) else (fp,))]
    zs = sorted({r[2] for r in R} | {r[3] for r in R}); S = []
    for a, b in zip(zs, zs[1:]):
        c = [r for r in R if r[2] < b - 1e-6 and r[3] > a + 1e-6]
        if c: S.append((min(r[0] for r in c), max(r[1] for r in c), a, b))
    area = lambda r: (r[1] - r[0]) * (r[3] - r[2])
    while len(S) > max(1, n):
        b_ = None
        for k in range(len(S) - 1):
            u, v = S[k], S[k + 1]; j = (min(u[0], v[0]), max(u[1], v[1]), u[2], v[3]); w = area(j) - area(u) - area(v)
            if b_ is None or w < b_[0]: b_ = (w, k, j)
        S[b_[1]:b_[1] + 2] = [b_[2]]
    return tuple(S)
def plane_rects(tris, cell=PLANEFP_CELL, max_rects=PLANEFP_MAX_RECTS):
    """s8t410 PLANEFP: collision triangles [x0,y0,z0, x1,y1,z1, x2,y2,z2] (plane-local) -> tuple of rectangles (x0, x1, z0, z1) covering their
    ground projection on a cell raster (rows of x runs, equal runs of neighbouring rows merged), or None"""
    cells = set()
    for t in tris or ():
        if len(t) < 9: continue
        P = ((t[0], t[2]), (t[3], t[5]), (t[6], t[8]))
        for a, b in ((P[0], P[1]), (P[1], P[2]), (P[2], P[0])):   # edges (vertical faces project to lines)
            n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (0.5 * cell)))
            for k in range(n + 1): cells.add((math.floor((a[0] + (b[0] - a[0]) * k / n) / cell), math.floor((a[1] + (b[1] - a[1]) * k / n) / cell)))
        x0, x1 = min(p[0] for p in P), max(p[0] for p in P); z0, z1 = min(p[1] for p in P), max(p[1] for p in P)
        den = (P[1][1] - P[2][1]) * (P[0][0] - P[2][0]) + (P[2][0] - P[1][0]) * (P[0][1] - P[2][1])
        if abs(den) < 1e-9: continue
        for cx in range(math.floor(x0 / cell), math.floor(x1 / cell) + 1):
            for cz in range(math.floor(z0 / cell), math.floor(z1 / cell) + 1):
                px, pz = (cx + 0.5) * cell, (cz + 0.5) * cell
                l1 = ((P[1][1] - P[2][1]) * (px - P[2][0]) + (P[2][0] - P[1][0]) * (pz - P[2][1])) / den
                l2 = ((P[2][1] - P[0][1]) * (px - P[2][0]) + (P[0][0] - P[2][0]) * (pz - P[2][1])) / den
                if l1 >= 0.0 and l2 >= 0.0 and l1 + l2 <= 1.0: cells.add((cx, cz))
    if not cells: return None
    rows = {}
    for cx, cz in cells: rows.setdefault(cz, []).append(cx)
    runs = {}
    for cz, xs in rows.items():
        xs.sort(); r_ = []; s_ = p_ = xs[0]
        for q in xs[1:]:
            if q != p_ + 1: r_.append((s_, p_)); s_ = q
            p_ = q
        r_.append((s_, p_)); runs[cz] = r_
    rects = []; open_ = {}
    for cz in sorted(runs):
        nxt = {}
        for run in runs[cz]:
            if run in open_ and open_[run][1] == cz - 1: nxt[run] = (open_[run][0], cz)
            else: nxt[run] = (cz, cz)
        for run, (z0_, z1_) in open_.items():
            if run not in nxt or nxt[run][0] != z0_: rects.append((run[0], run[1], z0_, z1_))
        open_ = nxt
    rects += [(run[0], run[1], z0_, z1_) for run, (z0_, z1_) in open_.items()]
    if len(rects) > max_rects:   # many tiny rows: one rectangle per 4-row band instead
        band = {}
        for cx, cz in cells: b_ = cz // 4; lo, hi = band.get(b_, (cx, cx)); band[b_] = (min(lo, cx), max(hi, cx))
        rects = [(lo, hi, b_ * 4, b_ * 4 + 3) for b_, (lo, hi) in band.items()]
    return tuple((r[0] * cell, (r[1] + 1) * cell, r[2] * cell, (r[3] + 1) * cell) for r in rects)   # [D] a custom template named *barb* without a known mesh


# v59z221 (USER 2026-12-01: '"map generator ignores tilt" make sure that is no longer the case'): every static object is placed with yaw, pitch AND roll
# (tools/objrot.py, one rotation for the brain and the map build). FACTS [V session scratchpad tilt_survey.py]: 1587 of the 123 levels' wire coils and
# 1313 fences lean more than 1 deg; Omaha's gate coil 86 is rolled 36.5 deg: its 2.0 m wide rectangle covers -1.40..0.80 m of its frame, not -1..1
WIRE_TOP_M, FENCE_TOP_M = 1.0, 1.5    # [D] height of the leaning box whose shadow is the footprint (a body meets that much of it)
def _objrot():
    """tools/objrot.py (the tools folder beside brainlib)"""
    import sys as _sys
    t_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    if t_ not in _sys.path: _sys.path.insert(0, t_)
    import objrot
    return objrot

def wires_from_static(text):
    """[(x, z, c, s, fp, name, y, (pitch, roll))] for every wire object in a StaticObjects.con text; fp = the rectangle in the object's yaw frame a coil
    of WIRE_TOP_M height covers as it lies (v59z221)"""
    O = _objrot(); out = []
    for t, pos, rot in O.statics(text):
        if "barb" not in t: continue
        y = math.radians(rot[0]); fp = WIRE_FP.get(t, WIRE_DEFAULT)
        if O.tilted(rot): fp = tuple(round(q, 3) for q in O.tilt_rect(fp, rot, 0.0, WIRE_TOP_M))
        out.append((pos[0], pos[2], math.cos(y), math.sin(y), fp, t, pos[1], (rot[1], rot[2])))
    return out


# v59z17 FENCES (USER s8t45 pic: a bot ran into a fence; 'please do this and apply it to all maps'). FACTS [V offline on this PC's archives
# 2026-11-05]: StaticObjects.con fence objects: Midway eu_fence_m1 x15; Stalingrad milifence_large / _smal / _bend1 / _bend2 / _gate / _pole
# (57 total); Tobruk none (barbed wire only). Template -> GeometryTemplate file -> standardMesh .sm collision mesh (tools/smparse.py, the LAST
# collision mesh = the soldier one, worldnav rule): eu_fence_m1 x -7.90..7.86, z -0.09..0.10 (a 15.8 m fence); milifence_large_m1 x -14.88..
# 15.24, z -0.33..0.27; the same lookup gives stebarbwire_m1 x -0.88..0.88 z -5.09..5.22 = WIRE_FP exactly (validates the chain). [D]: every
# StaticObjects object whose template name contains 'fence' is a hazard like barbed wire (footprint = union of its template tree's collision
# meshes, children offset / yawed), read from the running mod's Objects + StandardMesh archives and the level's own archives at brain start,
# cached in Maps/<key>/hazards.json (_ver 3, rebuilt once on every map that has the old cache).
FENCE_WORDS = ("fence",)
# s8t444 SPIKES (USER 2026-12-14 Charlie Don't Surf, pic 3: 'bots should recognize the pointed bamboo sticks as barbed wire - a few of them died to it this round
# standing still and losing health'). FACTS [V EoD archives, scratchpad t444 punji.py / punjimat.py]: punji1_m1 / punji2_m1 are 'Obstacle' templates built like
# stebarbwire_m1 (collision physics, an AI 'Physical' plugin) and every collision face of their meshes is material 110 - the stock barbed wire's material
# (stebarbwire_m1 / stebarbwire2_m1: 110 only); boxes x -2.48..2.17 z -5.88..6.30 / x -2.09..2.17 z -4.05..5.47. [V replay_20261214-205457 'a' rows] a soldier
# inside a punji field loses 5 of 30 hp per touch with no attacker (as FH wire), 330 hp lost in the round; the worst field (1067,850) lies beside the
# stilt hut men were jammed at. Only 'barb' templates were wire, so the stakes were no hazard. RULE [D] (switch spikewire): every StaticObjects template
# (not a bundle, not 'barb' / fence) whose soldier collision faces are SPIKE_SHARE or more of the wire templates' materials (read from the wire templates
# of the mod chain, else SPIKE_MATS_DEF) is a wire hazard: footprint = its collision box in the object's frame (tilted like a wire), name '<template>|spike'
# (breach / gate lanes / navrules keep taking only 'barb' coils - stakes are not blown). The guard keeps moves out, a goal inside stops outside, a man
# standing still inside walks out (Hazards.still_tick). Cached in hazards.json 'spikes' (HAZ_VER 6). 0 = as before.
# s8t506 UNDERWIRE. FACTS [V audit, Broodseinde server round, 12 aud1 maps]: six coils lie level on the rim of a hollow at (921,831), their base 1.1-1.8 m over its floor (terrain 74.2-74.3, coils at y 75.5-76.0). The only way out of the hollow leads
# under them; this module took its first way point for 'inside barbed wire', stopped the man in the shadow of the next coil and sent him back out of that: six men turned on 1.7 m for 47-245 s (767 s together), haz_wire_goal_out 28342.
# bot1 stood 'in the wire' for 4 minutes without losing health - a coil over his chest does not touch him. Coils that lie on a slope: 1.18 m (p90) between the middle and the ground at their ends - the same thing.
# RULE [D] (switch underwire): a coil laid level (tilt up to 3 deg) whose base is UNDERWIRE_M or more over the ground AT THE POINT ASKED FOR is not there for a man on that ground. 0 = as before
try:
    from . import switches as _sw506u; UNDERWIRE_ON = _sw506u.flag("underwire", True)
except Exception: UNDERWIRE_ON = True
UNDERWIRE_M = 1.0
try:
    from . import switches as _sw444; SPIKE_ON = _sw444.flag("spikewire", True)
except Exception: SPIKE_ON = True
SPIKE_TAG, SPIKE_SHARE, SPIKE_MATS_DEF = "|spike", 0.5, (110,)
STILL_TICK_S, STILL_S, STILL_M = 0.5, 1.5, 0.4   # [D] s8t444: checked twice a second; standing = moved < 0.4 m in 1.5 s (wire / stakes hurt ~1 per s)
# s8t490 FENCEFIT. FACT [V FH_Omaha 12-21 06:14-06:22, scratchpad p3 wire1.py / fen.py]: three men circled up to minutes before the fence eu_fence_m1 (1105.8,1453.4), rotation -130/-83/-38: it lies on the ground, and the box of its tilted corners in
# its YAW frame is 13.5 x 11 m (its neighbours: 16 x 1 m) - ground the walking map calls open and the guard forbade. 29 fences on 12 maps were 2-16 times too big (Gold Beach 11, Mimoyecques 3, Stalingrad 3). RULE [D]: a leaning fence = the
# narrowest TURNED rectangle over its shadow (fit_rect); one that lies flat (its up axis under FENCE_FLAT) is no obstacle: the game's own walking map leaves it open, a man steps or jumps over it. Switch fencefit (the cache version follows it)
try:
    from . import switches as _sw490; FENCEFIT_ON, ANYSQ_ON = _sw490.flag("fencefit", True), _sw490.flag("anysqueeze", True)
except Exception: FENCEFIT_ON = ANYSQ_ON = True
FENCE_FLAT = 0.5   # cos 60 deg
def fit_rect(fp, rot, y1):
    """rectangle fp (x0, x1, z0, z1), y1 high, leaning by rot (yaw, pitch, roll) -> (yaw rad, rectangle): the narrowest box over its shadow; None = it lies flat"""
    O = _objrot(); M = O.mat(0.0, rot[1], rot[2])
    if abs(O.app(M, (0.0, 1.0, 0.0))[1]) < FENCE_FLAT: return None
    P = [O.app(M, (lx, ly, lz)) for lx in fp[:2] for lz in fp[2:4] for ly in (0.0, y1)]; best = None
    for a in range(-45, 45):   # the box turned by a deg in the yaw frame: world = (c*lx + s*lz, -s*lx + c*lz)
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a)); X = [c * p[0] - s * p[2] for p in P]; Z = [s * p[0] + c * p[2] for p in P]; r = (min(X), max(X), min(Z), max(Z))
        k = (r[1] - r[0]) * (r[3] - r[2]) + 0.001 * abs(a)
        if best is None or k < best[0]: best = (k, a, r)
    return math.radians(rot[0] + best[1]), tuple(round(q, 3) for q in best[2])
HAZ_VER = (9 if FENCEFIT_ON else 8) if SPIKE_ON else 5   # s8t500: 8 / 9 = harm_mats (were 6 / 7); s8t490: 7 = FENCEFIT; s8t444: 6 = spikes; v59z221: 5 = pitch / roll (wires_from_static, fences_from_static, template parts); v59z199: 4 = 'Object.Rotation' read case-blind (FH levels: every wire / fence was yaw 0) + FH wire footprint
def hurts(name):
    """s8t444: a wire entry that damages a man standing in it (barbed wire / stakes), not a fence"""
    return "barb" in name or name.endswith(SPIKE_TAG)

def harm_mats(sets):
    """the materials that hurt, of the material sets of the wire templates: the stock wire's own when a template has it, else what all of them share, else all (s8t500: the wooden posts of a mod's
    wire counted too, and EoD_Men_of_Valor's planks, crates and truck beds were 'stakes' nobody walked on)"""
    sets = [s for s in sets if s]; al = set().union(*sets) if sets else set()
    if not al or al & set(SPIKE_MATS_DEF): return set(SPIKE_MATS_DEF)
    return set.intersection(*sets) or al


def spikes_from_static(static, here, cons, log=print):
    """s8t444 SPIKES -> ([(x, z, c, s, fp, name|spike, y, (pitch, roll))], {template: box}) for the stake objects of a StaticObjects.con text"""
    import smparse
    O = _objrot(); st_ = list(O.statics(static))
    names = {t for t, _, _ in st_ if "barb" not in t and not any(w_ in t for w_ in FENCE_WORDS)}
    wnames = {t for t, _, _ in st_ if "barb" in t} | set(WIRE_FP)
    parts, sm, types = _tpl_meshes(names | wnames, here, cons, log)
    def faces(n):
        out = []
        for mf, off, Rm in parts.get(n, []):
            b_ = sm.get(mf + ".sm")
            if b_ is None: continue
            try: cm = smparse.colmeshes(b_)
            except Exception: continue
            if cm and cm[-1][1]: out.append((cm[-1][0], cm[-1][1], off, Rm))
        return out
    wm = harm_mats([{f[3] for V, F, off, Rm in faces(n) for f in F} for n in sorted(wnames)]); box = {}
    for n in names:
        if types.get(n) == "bundle": continue
        fl_ = faces(n); nf = sum(len(F) for V, F, _, _ in fl_)
        if not nf or sum(1 for V, F, _, _ in fl_ for f in F if f[3] in wm) < SPIKE_SHARE * nf: continue
        xs, zs = [], []
        for V, F, off, Rm in fl_:
            for v in V: p_ = O.add(off, O.app(Rm, v)); xs.append(p_[0]); zs.append(p_[2])
        box[n] = (round(min(xs), 3), round(max(xs), 3), round(min(zs), 3), round(max(zs), 3))
    out = []
    for t, pos, rot in st_:
        if t not in box: continue
        y = math.radians(rot[0]); fp = box[t]
        if O.tilted(rot): fp = tuple(round(q, 3) for q in O.tilt_rect(fp, rot, 0.0, WIRE_TOP_M))
        out.append((pos[0], pos[2], math.cos(y), math.sin(y), fp, t + SPIKE_TAG, pos[1], (rot[1], rot[2])))
    return out, box
FENCE_CELL, FENCE_MAX_RECTS = 0.5, 40   # [D] raster cell of a fence footprint / most strips per template (more = not a fence: skipped)

def _fence_footprints(names, here, cons, log=print):
    """{template: (x0, x1, z0, z1)} from the template tree's collision meshes; names = lowercase template names"""
    parts, sm, _ = _tpl_meshes(names, here, cons, log)
    return _fp_rects(parts, sm)

def _tpl_meshes(names, here, cons, log=print):
    """v59z199 (split out of _fence_footprints): ({template: [(mesh file, offset, 3 x 3 rotation)]}, {mesh file.sm: bytes}, {template: object type});
    v59z221: the parts' yaw, pitch and roll composed down the template tree (was: yaws added up, offsets turned by yaw only)"""
    _or = _objrot()
    import re as _re
    tools = os.path.join(here, "tools")
    import sys as _sys
    if tools not in _sys.path: _sys.path.insert(0, tools)
    import gamefs, smparse, rfa, lzo
    try:
        from . import level as _lv
        chain = list(_lv.CURRENT.get("chain") or [])
    except Exception: chain = []
    if not chain: chain = gamefs.mod_chain(os.path.dirname(here), "bf1942")
    OT, GT = {}, {}
    def fl(v):
        m = _re.match(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', tools/vehcrew.fl)
    def parse(txt):
        cur = curg = None
        for raw in txt.replace("\r", "").split("\n"):
            p = raw.strip().split()
            if not p: continue
            c = p[0].lower()
            if c == "objecttemplate.create" and len(p) >= 3: cur = {"geom": None, "kids": [], "type": p[1].lower()}; OT[p[2].lower()] = cur; curg = None
            elif c == "objecttemplate.activesafe" and len(p) >= 3: cur = OT.get(p[2].lower())
            elif cur is not None and c == "objecttemplate.geometry" and len(p) >= 2: cur["geom"] = p[1].lower()
            elif cur is not None and c == "objecttemplate.addtemplate" and len(p) >= 2: cur["kids"].append([p[1].lower(), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)])
            elif cur is not None and c == "objecttemplate.setposition" and len(p) >= 2 and cur["kids"]: cur["kids"][-1][1] = tuple(fl(v) for v in p[1].split("/"))   # s8t456 BARELINE (tools/tplres.py)
            elif cur is not None and c == "objecttemplate.setrotation" and len(p) >= 2 and cur["kids"]: cur["kids"][-1][2] = tuple(fl(v) for v in p[1].split("/"))
            elif c == "geometrytemplate.create" and len(p) >= 3: curg = {"type": p[1].lower(), "file": None}; GT[p[2].lower()] = curg
            elif curg is not None and c == "geometrytemplate.file" and len(p) >= 2: curg["file"] = p[1].replace("\\", "/").split("/")[-1].lower()
    for f in gamefs.object_archives(chain):   # Objects.rfa ~1.3 MB (base game): every .con, mod load order
        try:
            for n_, (o_, b_) in gamefs.read_entries([f], lambda n: n.endswith(".con")).items(): parse(b_.decode("latin1", "replace"))
        except Exception as e: log(f"HAZARDS fence templates: {os.path.basename(f)} unreadable {e!r}")
    for t_ in cons: parse(t_)   # the level's own templates override
    def meshes(name, off=(0.0, 0.0, 0.0), R=_or.I3, dep=0, out=None):
        out = [] if out is None else out; t = OT.get(name)
        if not t or dep > 4: return out
        g = GT.get(t["geom"]) if t["geom"] else None
        if g and g["type"] == "standardmesh" and g["file"]: out.append((g["file"], off, R))
        for k, pp, rr in t["kids"]:
            pp = (tuple(pp) + (0.0, 0.0, 0.0))[:3]; rr = (tuple(rr) + (0.0, 0.0, 0.0))[:3]
            meshes(k, _or.add(off, _or.app(R, pp)), R if rr == (0.0, 0.0, 0.0) else _or.mul(R, _or.mat(*rr)), dep + 1, out)
        return out
    parts = {n: meshes(n) for n in names}
    want = {m[0] + ".sm" for ms in parts.values() for m in ms}
    sm = {}
    for f in gamefs.mesh_archives(chain):
        try: sm.update({k.split("/")[-1]: v for k, v in gamefs.read_some(f, lambda n: n.split("/")[-1] in want).items()})
        except Exception as e: log(f"HAZARDS fence meshes: {os.path.basename(f)} unreadable {e!r}")
    return parts, sm, {n: (OT.get(n) or {}).get("type") for n in names}

def _fp_rects(parts, sm):
    import smparse
    # template-local footprint as a list of thin rectangles: the collision triangles (y within the soldier's 0.2-1.8 m band above the mesh
    # floor [D]) rasterised at FENCE_CELL, rows of cells merged into runs, runs with the same x range stacked (an L-shaped corner piece =
    # two strips, not its 15 x 15 / 30 x 30 m bounding box)
    out = {}
    for n, ms in parts.items():
        cells = set()
        for mf, off, Rm in ms:
            b = sm.get(mf + ".sm")
            if b is None: continue
            try: cm = smparse.colmeshes(b)
            except Exception: continue
            if not cm or not cm[-1][0]: continue
            V, F = cm[-1][0], cm[-1][1]; O_ = _objrot()
            W = [O_.add(off, O_.app(Rm, v)) for v in V]
            for f_ in F:
                a, b_, c3 = W[f_[0]], W[f_[1]], W[f_[2]]
                L = max(math.dist(a, b_), math.dist(b_, c3), math.dist(a, c3)); k = max(1, int(L / (FENCE_CELL * 0.5)))
                for u in range(k + 1):
                    for w_ in range(k + 1 - u):
                        t1, t2 = u / k, w_ / k; t0 = 1.0 - t1 - t2
                        px = t0 * a[0] + t1 * b_[0] + t2 * c3[0]; pz = t0 * a[2] + t1 * b_[2] + t2 * c3[2]
                        cells.add((int(math.floor(px / FENCE_CELL)), int(math.floor(pz / FENCE_CELL))))
        if not cells: continue
        rows = {}
        for cx, cz in cells: rows.setdefault(cz, []).append(cx)
        runs = []
        for cz, xs in rows.items():
            xs.sort(); st_ = xs[0]; pv = xs[0]
            for x_ in xs[1:] + [None]:
                if x_ is not None and x_ == pv + 1: pv = x_; continue
                runs.append((st_, pv, cz)); st_ = pv = x_
        runs.sort(key=lambda r: (r[0], r[1], r[2])); rects = []
        for x0, x1, cz in runs:
            if rects and rects[-1][0] == x0 and rects[-1][1] == x1 and rects[-1][3] == cz - 1: rects[-1][3] = cz
            else: rects.append([x0, x1, cz, cz])
        R = [(round(r[0] * FENCE_CELL, 2), round((r[1] + 1) * FENCE_CELL, 2), round(r[2] * FENCE_CELL, 2), round((r[3] + 1) * FENCE_CELL, 2)) for r in rects]
        if len(R) <= FENCE_MAX_RECTS: out[n] = R
    return out


# v59z199 STATIC OBSTACLES ON THE WALKING MAP (USER 2026-11-28 Omaha Charlie co-op test 2: 'A lot of bots are getting stuck on objects -
# especially sandbags'). FACTS [V offline, this PC's FH archives + the s8t291 test logs]: the walking map is the game's own infantry pathmap
# (+ buildings) and that map leaves most small static objects open - at the object's own position it blocks stebarrel1/2_m1 0 of 38 / 34,
# fh_tank_barrier_02 0 of 41, sandbag_2m_m1 3 of 19, sandbagu_m1 0 of 14, sandbagl_m1 0 of 4, stecrate1_m1 8 of 34, tankobs_ste_m1 226 of 451;
# the 200 STUCKPOS + 200 STILL + 80 JUMPSTUCK lines of the two test rounds had within 3 m tankobs_ste_m1 85, stecrate2_m1 58, stecrate1_m1 36,
# bigtent_m1 21, sandbagl_m1 20, repport_box1_m1 17, stebarrel1_m1 17, eu_fence_m1 13, stebarrel2_m1 11. RULE [D]: every StaticObjects
# object whose template tree has a collision mesh is rasterised at OBST_CELL (the soldier collision mesh = the last one, triangles sampled,
# only the parts OBST_BAND above the object's own origin - what a walking body meets - and only walls: steeper than OBST_FLAT); a 1 m cell with OBST_MIN_SUB or more covered
# sub-cells is BLOCKED on the walking map (brainlib/navrules.py 'obst', baked like the learned cells). Left out: bundles (buildings - the
# pathmap / building data have them), templates wider than OBST_MAX_M or with less than OBST_MIN_AREA of covered band, and objects bots must
# reach (OBST_SKIP_WORDS: supply / medic / ammo boxes). Walls that ring space in (room()): a way in at sub-cell level = a room, its doorway
# and inside cells are written as OPEN ('open': navrules opens them whatever else closed them - FACT [V]: soldier spawns (994.5,1341.8) and
# (939.1,1807.3) stand inside bigtent_m1 tents (collision walls 0.3-1.8 m: one 1.0 m doorway at an end); the test's two biggest stuck clusters (996,1340) 53 events and
# (940,1808) 17 were those tents, and the walking map had learned the (995,1343) doorway cell shut); no way in = solid, filled.
# Cached in Maps/<key>/obstacles.json (OBST_VER).
# s8t371 HOUSES THAT ARE NOT FILLED (USER 2026-12-08 'Lets do the Stalingrad fix'; server developer, for_burd/2_DETAIL.md: 'both Conquest town flags
# stand inside the ruin stalingrad1_m1, whose floor the start-up obstacle rule closes ("static object 933" cells); open_k returns None'). FACTS [V
# scratchpad t371 obst.py / probe3.py on this PC's archives]: Stalingrad's ruin_stalingrad1_m1 (4 objects, 731 cells) and stalingrad1_m1 (3 objects,
# 530 cells - the house the REFERENCE 7.3 climb tests walked into) were FILLED solid: walls ring 86-113 inner cells and room() found no way in. The
# game's walking map leaves the inside open for these AND for the closed houses (Omaha suburbhouse_*_closed, Tobruk afr_house*_closed, Berlin
# citymesh*_closed: all inside cells open), and the building map reaches the inside of 2 closed Tobruk houses but not of 2 enterable Stalingrad
# ones - neither tells them apart. RULES [D]: (a) DOOR STEP - when the doorway search finds no way in, it is repeated with only the walls more
# than OBST_DOOR_STEP above the ground (a door sill / raised floor is stepped over): 3 of the 4 ruins get a doorway, no closed house does;
# (b) ANCHOR INSIDE - an object that still has no way in but holds a control point (any game mode) or a soldier spawn point inside is not
# filled: it is left to the walking map as built (as bundles are) - a level designer places flags and spawns only where soldiers stand.
# Switch obstdoor (0 = as before; the cache version follows it).
OBST_DOOR_STEP = 0.6   # [D] m - the highest sill / floor step the doorway search steps over (pitjump / GEOJUMP climb more)
try:
    from . import switches as _sw371; OBSTDOOR_ON = _sw371.flag("obstdoor", True)
except Exception: OBSTDOOR_ON = True
OBST_VER = 5 if OBSTDOOR_ON else 4   # s8t371: 5 = DOOR STEP + ANCHOR INSIDE; v59z221: 4 = pitch / roll of template parts too; v59z200: 2 = walls measured above the terrain under them (Heightmap.raw), not above the object's origin
# v59z220: 3 = pitch / roll applied (USER 2026-12-01 Omaha test 02:30: 'Allied bots by the right bunker routinely get stuck on the low sandbag'). FACTS [V
# session scratchpad bagmesh.py / bag_cross.py, replay_20261201-022948]: sandbagl_m1 at (1074.75,29.44,1124.15) lies on the slope with rotation
# -90/-6.5/4.1; by yaw alone the north half of its 8 m arm is 'under the ground' and the rest one cell west: cells (1074-1075,1128-1132) stayed open
# between the beach and the east bunker's door - 11 JUMPSTUCK lines at (1075.4,1129-1131.3) 'knee ray 0.30-0.41 m', 45 s standing at its faces
OBST_TILT_DEG = 1.0                   # [D] an object pitched / rolled more than this is placed with its full rotation (worldnav.rotm: yaw, pitch, roll - checked s8t306)
OBST_TILT_STEP = 0.1                  # [D] m - a wall's height range is sampled this fine when it leans
OBST_CELL, OBST_BAND, OBST_MIN_SUB = 0.25, (0.3, 1.8), 3
OBST_MAX_M, OBST_MIN_AREA = 17.0, 0.4
OBST_FLAT = 0.7                       # [D] triangles flatter than this (|normal y|; 45 deg) are floors / tops - the lcvp_static hull floor is at y 0.4
OBST_FLOOR_Y = (-0.3, 0.7)            # [D] an up-facing flat triangle this low is a floor: an object whose walls enclose floor is hollow (walked into)
OBST_ROOM_MIN = 4                     # [D] an enclosed space of this many 1 m cells or more may be a room with a doorway (bigtent_m1: 1.0 m door)
OBST_SKIP_WORDS = ("ammo", "medic", "supply", "weaponbox", "repair", "flag", "barb", "door", "spawn",   # wire / doors: their own rules (live state)
                   "stone", "rock", "boulder", "cliff")   # v59z200: natural rocks lie tilted in slopes (Omaha stones_euro_l_m1 at the flank: rotation 15.3/-4.3/-10.8, 9 x 10 m;
#   pitch / roll are not applied here [U sign]) - the player ran across (868.5,1161.0) inside its footprint, the game's pathmap blocks 8 of 30 at their centre,
#   7 of 480 stuck lines lay near one: left to the walking map as built

def _level_terrain(files):
    """v59z200: h(x, z) -> terrain height (m) from the level archives' Heightmap.raw + Init/Terrain.con (worldSize, yScale) - the model of
    tools/worldnav.Terrain [V there] (u16 grid, n = sqrt(size / 2), cell = worldSize / n, height = raw x yScale / 256, bilinear); None when absent"""
    import struct as _st
    tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    import sys as _sys
    if tools not in _sys.path: _sys.path.insert(0, tools)
    import rfa, lzo
    hm = tc = None
    for f in files:   # base first, patches after: later wins
        try: data = open(f, "rb").read()
        except OSError: continue
        for e in rfa.entries(data):
            n_ = e[0].replace("\\", "/").lower()
            if n_.endswith("/heightmap.raw") or n_.endswith("/init/terrain.con"):
                raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
                if n_.endswith(".raw"): hm = raw
                else: tc = raw.decode("latin1", "replace")
    if not hm or "worldsize" not in (tc or "").lower():   # s8t513 MODEFILES (tools/gamefs.py): Terrain.con only runs another file, the heights have another name
        import gamefs
        for n_, (_o, b_) in gamefs.read_entries([f for f in files if os.path.exists(f)], lambda n: n.endswith(("/heightmap.raw", "/init/terrain.con"))).items():
            if n_.endswith(".raw"): hm = b_
            else: tc = b_.decode("latin1", "replace")
    if not hm: return None
    ws, ys = 1024.0, 0.7
    for line in (tc or "").splitlines():
        p = line.split()
        if len(p) >= 2 and p[0].lower() == "geometrytemplate.worldsize": ws = float(p[1])
        if len(p) >= 2 and p[0].lower() == "geometrytemplate.yscale": ys = float(p[1])
    n = int(round((len(hm) // 2) ** 0.5)); H = _st.unpack_from(f"<{n * n}H", hm, 0); cell = ws / n; k = ys / 256.0
    def h(x, z):
        u, v = x / cell, z / cell; i0, j0 = max(0, min(n - 1, int(u))), max(0, min(n - 1, int(v))); fu, fv = u - int(u), v - int(v)
        i1, j1 = min(i0 + 1, n - 1), min(j0 + 1, n - 1)
        return (H[j0 * n + i0] * (1 - fu) * (1 - fv) + H[j0 * n + i1] * fu * (1 - fv) + H[j1 * n + i0] * (1 - fu) * fv + H[j1 * n + i1] * fu * fv) * k
    return h

def _tpl_points(parts, sm, band=OBST_BAND, cell=OBST_CELL):
    """_tpl_points_loop with numpy (s8t441: 19 s -> 2 s on Broodseinde, the same cells in the same order); without numpy the loops"""
    try: import numpy as np
    except ImportError: return _tpl_points_loop(parts, sm, band, cell)
    import smparse
    names = list(parts); TR, TI, BAD = [], [], set(); mesh = {}
    for ti, n in enumerate(names):
        for mf, off, Rm in parts[n]:
            if mf not in mesh:
                b = sm.get(mf + ".sm"); cm = None
                if b is not None:
                    try: cm = smparse.colmeshes(b)
                    except Exception: cm = None
                mesh[mf] = (np.array([v[:3] for v in cm[-1][0]], float), np.array([f_[:3] for f_ in cm[-1][1]], np.int64).reshape(-1, 3)) if cm and cm[-1][0] else None
            if mesh[mf] is None: continue
            V, F = mesh[mf]; F = F[(F < len(V)).all(1)]; W = np.stack([off[q] + (Rm[q][0] * V[:, 0] + Rm[q][1] * V[:, 1] + Rm[q][2] * V[:, 2]) for q in range(3)], 1); TR.append(W[F]); TI.append(np.full(len(F), ti))
    if not TR: return {}
    T, I = np.concatenate(TR), np.concatenate(TI); a, b_, c3 = T[:, 0], T[:, 1], T[:, 2]; u, v = (b_ - a).T, (c3 - a).T
    nx, ny, nz = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]; nn = np.sqrt(nx * nx + ny * ny + nz * nz); ok = nn > 1e-9; ny = ny / np.where(ok, nn, 1.0); y0, y1 = T[:, :, 1].min(1), T[:, :, 1].max(1)
    isf = ok & (ny > OBST_FLAT) & (y1 <= OBST_FLOOR_Y[1]) & (y0 >= OBST_FLOOR_Y[0]); use = isf | (ok & ~(np.abs(ny) > OBST_FLAT) & (True if band is None else ~((y1 < band[0]) | (y0 > band[1])))); lo, hi = (band if band is not None else (-1e9, 1e9))
    f = np.flatnonzero(use); L = np.sqrt(np.max([((T[f][:, q] - T[f][:, q - 1]) ** 2).sum(1) for q in range(3)], axis=0)) if len(f) else np.zeros(0); ks = np.clip((L / (cell * 0.5)).astype(int), 1, 400); o = np.argsort(ks, kind="stable"); R = []
    for g in np.split(o, np.flatnonzero(np.diff(ks[o])) + 1) if len(o) else []:
        k = int(ks[g[0]]); uu, ww = np.meshgrid(np.arange(k + 1), np.arange(k + 1), indexing="ij"); m = uu + ww <= k; t1, t2 = uu[m] / k, ww[m] / k; t0 = 1.0 - t1 - t2
        for s in range(0, len(g), max(1, 200_000 // len(t0))):
            q = f[g[s:s + max(1, 200_000 // len(t0))]]; P = [t0 * T[q, 0, e][:, None] + t1 * T[q, 1, e][:, None] + t2 * T[q, 2, e][:, None] for e in range(3)]; fl = isf[q][:, None]; r, c = np.nonzero((P[1] >= np.where(fl, -9.0, lo)) & (P[1] <= np.where(fl, 9.0, hi)))
            if not len(r): continue
            py = P[1][r, c]; R.append(_cells_of(np, I[q[r]] * 2 + isf[q[r]], np.floor(P[0][r, c] / cell).astype(np.int64), np.floor(P[2][r, c] / cell).astype(np.int64), q[r] * (1 << 17) + c, py, py))
    out = {}
    if not R: return out
    t, x, z, o, a, b = _cells_of(np, *(np.concatenate([r[q] for r in R]) for q in range(6))); s = np.lexsort((o, t)); t, x, z, a, b = t[s], x[s], z[s], a[s], b[s]
    for ti, n in enumerate(names):
        i, j, k = np.searchsorted(t, (2 * ti, 2 * ti + 1, 2 * ti + 2))
        if i == j: continue
        out[n] = (dict(zip(zip(x[i:j].tolist(), z[i:j].tolist()), map(list, zip(a[i:j].tolist(), b[i:j].tolist())))), max(int(x[i:j].max() - x[i:j].min()) + 1, int(z[i:j].max() - z[i:j].min()) + 1) * cell, set(zip(x[j:k].tolist(), z[j:k].tolist())))
    return out
def _cells_of(np, t, x, z, o, a, b):
    """one entry per (t, x, z): first o, lowest a, highest b"""
    x0, z0 = int(x.min()), int(z.min()); w = int(z.max()) - z0 + 1; code = (t * (int(x.max()) - x0 + 1) + x - x0) * w + z - z0; s = np.argsort(code); c = code[s]; f = np.flatnonzero(np.r_[True, c[1:] != c[:-1]]); k = s[f]
    return t[k], x[k], z[k], np.minimum.reduceat(o[s], f), np.minimum.reduceat(a[s], f), np.maximum.reduceat(b[s], f)
def _tpl_points_loop(parts, sm, band=OBST_BAND, cell=OBST_CELL):
    """{template: ({local OBST_CELL sub-cell (ix, iz): [wall y min, wall y max]}, max extent m, floor sub-cells)} - v59z200: every wall (steeper
    than OBST_FLAT) with its height range in the template's frame; band=None keeps all heights (the terrain test is per placed object)"""
    import smparse
    out = {}
    for n, ms in parts.items():
        cells, floor = {}, set()
        for mf, off, Rm in ms:
            b = sm.get(mf + ".sm")
            if b is None: continue
            try: cm = smparse.colmeshes(b)
            except Exception: continue
            if not cm or not cm[-1][0]: continue
            V, F = cm[-1][0], cm[-1][1]; O_ = _objrot()
            W = [O_.add(off, O_.app(Rm, v)) for v in V]
            for f_ in F:
                try: a, b_, c3 = W[f_[0]], W[f_[1]], W[f_[2]]
                except IndexError: continue
                ux, uy, uz = b_[0] - a[0], b_[1] - a[1], b_[2] - a[2]; vx, vy, vz = c3[0] - a[0], c3[1] - a[1], c3[2] - a[2]
                nx_, ny_, nz_ = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx; nn_ = math.sqrt(nx_ * nx_ + ny_ * ny_ + nz_ * nz_)
                if nn_ <= 1e-9: continue
                if ny_ / nn_ > OBST_FLAT and max(a[1], b_[1], c3[1]) <= OBST_FLOOR_Y[1] and min(a[1], b_[1], c3[1]) >= OBST_FLOOR_Y[0]: isf, lo, hi = True, -9.0, 9.0   # a floor facing up, near the ground
                elif abs(ny_) / nn_ > OBST_FLAT: continue   # a top / bottom / gentle slope is walked on, not run into
                elif band is not None and (max(a[1], b_[1], c3[1]) < band[0] or min(a[1], b_[1], c3[1]) > band[1]): continue
                else: isf, lo, hi = False, (band[0] if band else -1e9), (band[1] if band else 1e9)
                L = max(math.dist(a, b_), math.dist(b_, c3), math.dist(a, c3)); k = max(1, min(400, int(L / (cell * 0.5))))
                for u in range(k + 1):
                    for w_ in range(k + 1 - u):
                        t1, t2 = u / k, w_ / k; t0 = 1.0 - t1 - t2
                        py = t0 * a[1] + t1 * b_[1] + t2 * c3[1]
                        if not lo <= py <= hi: continue
                        px = t0 * a[0] + t1 * b_[0] + t2 * c3[0]; pz = t0 * a[2] + t1 * b_[2] + t2 * c3[2]
                        sc_ = (int(math.floor(px / cell)), int(math.floor(pz / cell)))
                        if isf: floor.add(sc_)
                        else:
                            r_ = cells.get(sc_)
                            if r_ is None: cells[sc_] = [py, py]
                            elif py < r_[0]: r_[0] = py
                            elif py > r_[1]: r_[1] = py
        if not cells: continue
        xs = [c[0] for c in cells]; zs = [c[1] for c in cells]
        out[n] = (cells, max(max(xs) - min(xs) + 1, max(zs) - min(zs) + 1) * cell, floor)
    return out

def _anchor_points(files):
    """s8t371: [(x, z)] of every control point and soldier spawn point of every game mode in the level archives (ControlPoints.con /
    SoldierSpawns.con, 'rem' lines and 'beginrem' ... 'endrem' blocks left out) - places soldiers stand (rule ANCHOR INSIDE)"""
    import sys as _sys
    tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    if tools not in _sys.path: _sys.path.insert(0, tools)
    import rfa, lzo
    out = []
    for f in files:
        try: data = open(f, "rb").read()
        except OSError: continue
        for e in rfa.entries(data):
            n_ = e[0].replace("\\", "/").lower()
            if not (n_.endswith("/controlpoints.con") or n_.endswith("/soldierspawns.con")): continue
            raw = lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]]
            skip = False
            for line in raw.decode("latin1", "replace").splitlines():
                p = line.split()
                if not p: continue
                k = p[0].lower()
                if k == "beginrem": skip = True
                elif k == "endrem": skip = False
                elif not skip and k == "object.absoluteposition" and len(p) >= 2:
                    try: x, _y, z = (float(v) for v in p[1].split("/")[:3]); out.append((x, z))
                    except ValueError: pass
    return out
def build_obstacles(here, level, log=print):
    """-> ({'x,z': template} blocked 1 m cells, {template: [objects, cells, solid-filled, hollow-skipped, rooms with a doorway]},
    {'x,z': template} room doorway / inside cells - OPEN) from the level's StaticObjects.con (see the rule above)"""
    from .supplyauto import level_texts
    static, cons_, files = level_texts(here, level)
    if static is None: return {}, {}, {}
    O_ = _objrot(); objs = [(t_, list(p_), r_[0], (r_[1], r_[2])) for t_, p_, r_ in O_.statics(static)]   # v59z221: template, position, yaw, (pitch, roll)
    names = {o[0] for o in objs if o[1] is not None and not any(w in o[0] for w in OBST_SKIP_WORDS)}
    if not names: return {}, {}, {}
    parts, sm, types = _tpl_meshes(names, here, cons_, log)
    try: terr = _level_terrain(files)
    except Exception as e: terr = None; log(f"OBSTACLES {level}: height map unreadable {e!r} - walls taken {OBST_BAND} m above each object's origin")
    pts = _tpl_points({n: m for n, m in parts.items() if types.get(n) != "bundle"}, sm, band=None if terr else OBST_BAND)
    keep = {n: v for n, v in pts.items() if v[1] <= OBST_MAX_M and len(v[0]) * OBST_CELL * OBST_CELL >= OBST_MIN_AREA}
    cells, per = {}, {}
    nterr = [0, 0]
    def tilted(pos, yaw, pr, sub_cells, lo=None):
        """v59z220: world() for an object with pitch / roll: the sub-cells' walls (height ranges) as points turned by yaw, pitch, roll (worldnav.rotm)"""
        R = O_.mat(yaw, pr[0], pr[1])   # v59z221: tools/objrot.py
        out = {}; rng = isinstance(sub_cells, dict)
        for sc_ in sub_cells:
            lx, lz = (sc_[0] + 0.5) * OBST_CELL, (sc_[1] + 0.5) * OBST_CELL; hit_ = False
            if rng:
                y0, y1 = sub_cells[sc_]; n_ = max(1, int(math.ceil((y1 - y0) / OBST_TILT_STEP))); ys_ = [y0 + (y1 - y0) * q_ / n_ for q_ in range(n_ + 1)]
            else: ys_ = [0.0]
            for ly in ys_:
                wx = pos[0] + R[0][0] * lx + R[0][1] * ly + R[0][2] * lz; wy = pos[1] + R[1][0] * lx + R[1][1] * ly + R[1][2] * lz; wz = pos[2] + R[2][0] * lx + R[2][1] * ly + R[2][2] * lz
                if rng:
                    g_ = terr(wx, wz) if terr else pos[1]
                    if not g_ + (OBST_BAND[0] if lo is None else lo) <= wy <= g_ + OBST_BAND[1]: continue
                hit_ = True
                out.setdefault((int(math.floor(wx)), int(math.floor(wz))), set()).add((int(math.floor(wx / OBST_CELL)), int(math.floor(wz / OBST_CELL))))
            if rng: nterr[0 if hit_ else 1] += 1
        return out
    def world(pos, c_, s_, sub_cells, lo=None):
        """sub-cells -> {1 m cell: {world sub-cells}}; a dict of wall y ranges (template frame) keeps only the walls OBST_BAND above the terrain
        under them (v59z200: a rock half sunk in a slope is not a wall where the ground covers it - FACT [V replay 141812]: the player ran
        across (868.5,1161.0), inside stones_euro_l_m1's footprint, which the origin-relative band had filled as solid)"""
        out = {}
        rng = isinstance(sub_cells, dict)
        for sc_ in sub_cells:
            ix, iz = sc_; lx, lz = (ix + 0.5) * OBST_CELL, (iz + 0.5) * OBST_CELL
            wx, wz = pos[0] + c_ * lx + s_ * lz, pos[2] - s_ * lx + c_ * lz   # world = pos + (c*lx + s*lz, -s*lx + c*lz) (SUPPLY_ROT, _in_rect)
            if rng:
                y0, y1 = sub_cells[sc_]
                g_ = terr(wx, wz) if terr else pos[1]
                if pos[1] + y1 < g_ + (OBST_BAND[0] if lo is None else lo) or pos[1] + y0 > g_ + OBST_BAND[1]: nterr[1] += 1; continue
                nterr[0] += 1
            out.setdefault((int(math.floor(wx)), int(math.floor(wz))), set()).add((int(math.floor(wx / OBST_CELL)), int(math.floor(wz / OBST_CELL))))
        return out
    from collections import deque
    M_ = int(round(1.0 / OBST_CELL))
    def dil(W, r): return {(c[0] + a, c[1] + b) for c in W for a in range(-r, r + 1) for b in range(-r, r + 1)}
    def flood(Wd, box, goal=None):
        """BFS on the sub-grid from the box border through cells not in Wd -> (reached {cell: parent}, first reached goal cell or None)"""
        x0_, x1_, z0_, z1_ = box; par = {}; dq = deque()
        for x in range(x0_, x1_ + 1):
            for z in (z0_, z1_): par[(x, z)] = None; dq.append((x, z))
        for z in range(z0_ + 1, z1_):
            for x in (x0_, x1_): par[(x, z)] = None; dq.append((x, z))
        while dq:
            c = dq.popleft()
            if goal is not None and c in goal: return par, c
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (c[0] + d[0], c[1] + d[1])
                if q in par or q in Wd or not (x0_ <= q[0] <= x1_ and z0_ <= q[1] <= z1_): continue
                par[q] = c; dq.append(q)
        return par, None
    def room(Wsub):
        """-> (interior 1 m cells, door 1 m cells or None) of a ring of walls on the sub-grid: interior = shut in when gaps up to ~1.25 m are
        closed (walls grown 2 sub-cells); door = the cells on the shortest way in with walls grown 1 sub-cell (rotated walls leave diagonal
        gaps on the world sub-grid; a 1.0 m doorway keeps 0.5 m) - None when there is no way in"""
        xs_ = [c[0] for c in Wsub]; zs_ = [c[1] for c in Wsub]; box = (min(xs_) - 4, max(xs_) + 4, min(zs_) - 4, max(zs_) + 4)
        D2 = dil(Wsub, 2); out2, _ = flood(D2, box)
        inner = {(x, z) for x in range(box[0], box[1] + 1) for z in range(box[2], box[3] + 1)} - D2 - set(out2)
        cnt = {}
        for c in inner: cnt[(c[0] // M_, c[1] // M_)] = cnt.get((c[0] // M_, c[1] // M_), 0) + 1
        I = {k for k, v in cnt.items() if v >= 4}
        if not I: return set(), None
        par, hit = flood(dil(Wsub, 1), box, goal=inner)
        if hit is None: return I, None
        door = set(); c = par[hit]
        while c is not None and c not in out2:   # back along the way in until the sub-cell lies outside with the gaps closed
            big = (c[0] // M_, c[1] // M_)
            if big not in I: door.add(big)
            c = par[c]
        return I, door
    opened = {}; dstep = [0]; danch = []
    anchors = _anchor_points(files) if OBSTDOOR_ON else []
    for n, pos, yaw, pr_ in objs:
        if pos is None or n not in keep: continue
        c_, s_ = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        tl_ = O_.tilted((yaw, pr_[0], pr_[1]), OBST_TILT_DEG)   # v59z220
        wc = tilted(pos, yaw, pr_, keep[n][0]) if tl_ else world(pos, c_, s_, keep[n][0])
        S = {k1 for k1, ss in wc.items() if len(ss) >= OBST_MIN_SUB}
        r_ = per.setdefault(n, [0, 0, 0, 0, 0]); r_[0] += 1
        if len(S) >= 8:   # walls that ring space in: with a way in at sub-cell level = a room (doorway + inside OPEN, whatever else closed them:
            # a tent with a soldier spawn inside); no way in: solid (filled), or a floor inside (hollow, way in unknown - not blocked at all)
            I, door = room(set().union(*wc.values()))
            if I and door is None and OBSTDOOR_ON:   # s8t371 DOOR STEP: only the walls above a sill / raised floor
                wd_ = tilted(pos, yaw, pr_, keep[n][0], lo=OBST_DOOR_STEP) if tl_ else world(pos, c_, s_, keep[n][0], lo=OBST_DOOR_STEP)
                I2, door2 = room(set().union(*wd_.values())) if wd_ else (set(), None)
                if door2 is not None and len(I2) >= OBST_ROOM_MIN: I, door = I2, door2; dstep[0] += 1
            if I:
                if door is not None and len(I) >= OBST_ROOM_MIN:
                    S -= door; S -= I; r_[4] += 1
                    for k1 in door | I: opened[f"{k1[0]},{k1[1]}"] = n
                else:
                    Fl = {k1 for k1, ss in (tilted(pos, yaw, pr_, keep[n][2]) if tl_ else world(pos, c_, s_, keep[n][2])).items() if len(ss) >= OBST_MIN_SUB}
                    if I & Fl: r_[3] += 1; continue
                    if OBSTDOOR_ON and any((int(math.floor(ax)), int(math.floor(az))) in I for ax, az in anchors): r_[3] += 1; danch.append(n); continue   # s8t371 ANCHOR INSIDE
                    x0_, x1_ = min(c[0] for c in S) - 1, max(c[0] for c in S) + 1; z0_, z1_ = min(c[1] for c in S) - 1, max(c[1] for c in S) + 1
                    seen_ = set(); st_ = [(x, z) for x in range(x0_, x1_ + 1) for z in (z0_, z1_)] + [(x, z) for z in range(z0_, z1_ + 1) for x in (x0_, x1_)]
                    while st_:   # solid: every 1 m cell the walls shut in, not only the deep inside
                        c = st_.pop()
                        if c in seen_ or c in S or not (x0_ <= c[0] <= x1_ and z0_ <= c[1] <= z1_): continue
                        seen_.add(c); st_.extend(((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)))
                    S |= I | ({(x, z) for x in range(x0_, x1_ + 1) for z in range(z0_, z1_ + 1)} - seen_); r_[2] += 1
        for k1 in S:
            key = f"{k1[0]},{k1[1]}"
            if key not in cells: r_[1] += 1
            cells[key] = n
    for k in opened: cells.pop(k, None)   # another object's wall over a doorway / room floor: the room wins (it was found walkable)
    if OBSTDOOR_ON: log(f"OBSTACLES {level}: s8t371 obstdoor - {dstep[0]} rooms found over a door step, {len(danch)} objects left to the walking map (flag / spawn inside: {sorted(set(danch))}), {len(anchors)} flag / spawn points read")
    return cells, per, opened

def ensure_obstacles(here, level, log=print):
    """Maps/<level>/obstacles.json up to date (built from the level archives when missing / older) -> number of blocked cells"""
    fp = os.path.join(here, "Maps", level, "obstacles.json")
    try:
        d = json.load(open(fp))
        if d.get("_ver") == OBST_VER: return len(d.get("cells") or {})
    except (OSError, ValueError): pass
    cells, per, opened = build_obstacles(here, level, log)
    try:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        json.dump({"_ver": OBST_VER, "_source": "brainlib/hazards.py build_obstacles (v59z199) from the level archives", "templates": per, "cells": cells,
                   "open": opened}, open(fp, "w"))
    except OSError as e: log(f"OBSTACLES {level}: not saved {e!r}")
    top = sorted(per.items(), key=lambda kv: -kv[1][1])[:12]
    log(f"OBSTACLES {level}: {len(cells)} walking-map cells under {sum(v[0] for v in per.values())} small static objects ({len(per)} templates) -> {fp} | "
        + ", ".join(f"{n} {v[0]}x/{v[1]} cells" for n, v in top)
        + " | rooms (doorway kept open): " + (", ".join(f"{n} {v[4]}x" for n, v in per.items() if v[4]) or "none")
        + " | hollow, no way in found (not blocked): " + (", ".join(f"{n} {v[3]}x" for n, v in per.items() if v[3]) or "none"))
    return len(cells)

def fences_from_static(text, fps):
    """[(x, z, c, s, fp, name, y)] per strip of every fence object (template in fps: list of strips) in a StaticObjects.con text - the wire tuple format"""
    O = _objrot(); out = []
    for t, pos, rot in O.statics(text):
        if t not in fps: continue
        y = math.radians(rot[0]); tl_ = O.tilted(rot)
        if tl_ and FENCEFIT_ON:   # s8t490
            for r in fps[t]:
                q_ = fit_rect(r, rot, FENCE_TOP_M)
                if q_: out.append((pos[0], pos[2], math.cos(q_[0]), math.sin(q_[0]), q_[1], t, pos[1], (rot[1], rot[2])))
            continue
        for r in fps[t]:   # one entry per strip (v59z221: the strip of a leaning fence = the shadow of FENCE_TOP_M of it)
            out.append((pos[0], pos[2], math.cos(y), math.sin(y), tuple(round(q, 3) for q in O.tilt_rect(r, rot, 0.0, FENCE_TOP_M)) if tl_ else tuple(r), t, pos[1], (rot[1], rot[2])))
    return out

def load_wires(here, level, log=print):
    """Maps/<level>/hazards.json (cache) or the level archives on this PC (supplyauto.level_texts) -> wire + fence list (v59z17)"""
    fp = os.path.join(here, "Maps", level, "hazards.json")
    try:
        d = json.load(open(fp))
        if d.get("_ver") == HAZ_VER: return [tuple(w) for w in d.get("wires", [])] + [tuple(w) for w in d.get("fences", [])] + [tuple(w) for w in d.get("spikes", [])]
    except (OSError, ValueError): pass
    try:
        from .supplyauto import level_texts
        static, cons_, files = level_texts(here, level)
    except Exception as e: log(f"HAZARDS {level}: archive read failed {e!r}"); return []
    if static is None: log(f"HAZARDS {level}: no StaticObjects.con found - no wire data"); return []
    ws = wires_from_static(static)
    fs, fps = [], {}
    try:
        names = {t_ for t_, _, _ in _objrot().statics(static) if any(w_ in t_ for w_ in FENCE_WORDS)}
        if names:
            fps = _fence_footprints(names, here, cons_, log)
            fs = fences_from_static(static, fps)
            miss = sorted(names - set(fps))
            if miss: log(f"HAZARDS {level}: no collision mesh found for fence templates {miss} - not avoided")
    except Exception as e: log(f"HAZARDS {level}: fence data failed {e!r}")
    sp, spb = [], {}
    if SPIKE_ON:   # s8t444 SPIKES
        try: sp, spb = spikes_from_static(static, here, cons_, log)
        except Exception as e: log(f"HAZARDS {level}: stake data failed {e!r}")
    try:
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        json.dump({"_ver": HAZ_VER, "_source": f"brainlib/hazards.py (v54 wires, v59z17 fences, s8t444 stakes) from {[os.path.basename(f) for f in files]}", "wires": [list(w) for w in ws],
                   "fences": [list(w) for w in fs], "fence_footprints": fps, "spikes": [list(w) for w in sp], "spike_boxes": spb}, open(fp, "w"))
    except OSError: pass
    log(f"HAZARDS {level}: {len(ws)} barbed-wire objects, {len(fs)} fence objects ({len(fps)} templates), {len(sp)} stake objects ({sorted(spb)}: wire material) from the level archives -> {fp}")
    return ws + fs + sp


class Hazards:
    def __init__(self, ctx, veh, nav, wires, vdata):
        self.ctx, self.veh, self.nav = ctx, veh, nav
        self.wires = wires; self.side = {}; self.hfn = None; self.n_log = 0; self.y = None; self.log_t = {}; self.swim = {}
        self.fp = {k: tuple(v["footprint"]) for k, v in (vdata or {}).items() if v.get("footprint")}
        self.cell = {}
        for wi, w in enumerate(wires):   # 8 m buckets: a wire / fence is listed in every bucket its footprint can reach (v59z17: fences up to 30 m)
            r_ = max(abs(q) for q in w[4]) + SOLDIER_R; k_ = int(math.ceil(r_ / 8.0))
            for dx in range(-k_, k_ + 1):
                for dz in range(-k_, k_ + 1): self.cell.setdefault((int(w[0] // 8) + dx, int(w[1] // 8) + dz), set()).add(wi)
        self.pfp = {}; self._af = None   # s8t410 PLANEFP: plane footprints by template (lazy)
        from .hullgoal import HullGoal; self.hgoal = HullGoal(self)   # s8t490 HULLGOAL
        ctx.log(f"HAZARDS {sum(1 for w in wires if 'barb' in w[5] and 'fence' not in w[5])} barbed-wire + {sum(1 for w in wires if w[5].endswith(SPIKE_TAG))} stake + {sum(1 for w in wires if 'fence' in w[5])} fence objects, {len(self.fp)} vehicle footprints from game data")
        self.still = {}   # s8t444 SPIKES: man -> (x, z, since) while he stands in barbed wire / stakes
    # ---- geometry ----
    @staticmethod
    def _in_rect(px, pz, ox, oz, c, s, fp, m):
        dx, dz = px - ox, pz - oz; lx = c * dx - s * dz; lz = s * dx + c * dz   # inverse of world = (c*lx + s*lz, -s*lx + c*lz)
        return fp[0] - m <= lx <= fp[1] + m and fp[2] - m <= lz <= fp[3] + m
    @staticmethod
    def _in_fp(px, pz, ox, oz, c, s, fp, m):
        """s8t410 PLANEFP: one rectangle (x0, x1, z0, z1) or a tuple of them"""
        if fp and isinstance(fp[0], (tuple, list)):
            dx, dz = px - ox, pz - oz; lx = c * dx - s * dz; lz = s * dx + c * dz
            return any(r[0] - m <= lx <= r[1] + m and r[2] - m <= lz <= r[3] + m for r in fp)
        return Hazards._in_rect(px, pz, ox, oz, c, s, fp, m)
    def _plane_fp(self, name, vtype):
        """s8t410 PLANEFP (rules at PLANEFP_ON) -> rectangles of plane template name"""
        n_ = (name or "").lower()
        if n_ in self.pfp: return self.pfp[n_]
        if self._af is None:
            self._af = []
            try:
                from . import level as _lv
                here_ = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); own_ = _lv.data_path(here_, "airframes")
                import glob as _gl
                for p_ in [own_] + sorted(q for q in _gl.glob(os.path.join(here_, "airframes_*.json")) if os.path.abspath(q) != os.path.abspath(own_)):
                    try: self._af.append({k.lower(): v.get("tris") for k, v in (json.load(open(p_)).get("planes") or {}).items()})
                    except (OSError, ValueError, AttributeError) as e_: self.ctx.log(f"HAZARDS airframes {os.path.basename(p_)} unreadable {e_!r}")
            except Exception as e_: self.ctx.log(f"HAZARDS airframes unreadable {e_!r}")
        fp = src = None
        for k, d_ in enumerate(self._af):
            if d_.get(n_):
                try: fp = plane_rects(d_[n_])
                except Exception as e_: fp = None; self.ctx.inc("haz_planefp_exc")
                if fp: src = "own mod" if k == 0 else "another mod"; break
        if not fp: fp = PLANE_DEFAULT.get(vtype) or PLANE_DEFAULT["VTFighter"]; src = "default " + str(vtype)
        self.pfp[n_] = fp; self.ctx.inc("haz_planefp")
        self.ctx.log(f"HAZARDS plane footprint {name}: {len(fp)} rectangles ({src}), x {min(r[0] for r in fp):.1f}..{max(r[1] for r in fp):.1f} z {min(r[2] for r in fp):.1f}..{max(r[3] for r in fp):.1f}")
        return fp
    def _wire_at(self, x, z):
        for wi in self.cell.get((int(x // 8), int(z // 8)), ()):
            w = self.wires[wi]
            if self.y is not None and len(w) > 6 and self.y - w[6] > ABOVE_M: continue
            if self._in_rect(x, z, w[0], w[1], w[2], w[3], w[4], SOLDIER_R):
                if UNDERWIRE_ON and self.hfn is not None and self._over_him(w, x, z): self.ctx.inc("haz_wire_over"); continue
                return ("w", wi)
        return None
    def _over_him(self, w, x, z):
        """s8t506 UNDERWIRE (rule at UNDERWIRE_ON): the level coil w hangs UNDERWIRE_M or more over the ground at (x, z)"""
        if len(w) < 8 or not hurts(w[5]) or "barb" not in w[5] or max(abs(w[7][0]), abs(w[7][1])) > 3.0: return False
        try: return w[6] - self.hfn(x, z) >= UNDERWIRE_M
        except Exception: self.ctx.inc("haz_underwire_exc"); return False
    def _vlist(self):
        """[(key, row, sin, cos, footprint, reach)] of every vehicle, once per state packet"""
        # v59z175 (sim profile: 48365 calls, 1.8 s of 65 s): the per-vehicle part (alive, heading, footprint) once per state packet; position tests per call
        s_ = getattr(self.ctx, "s_seq", None) if getattr(self, "ctx", None) is not None else None; vc_ = self.__dict__.get("_vh_c")
        if vc_ is None or s_ is None or vc_[0] != s_:
            L_ = []
            for r_, v in self.veh.v.items():
                if not self.veh.alive(v): continue
                fp = self.fp.get((v.get("name") or "").lower()) or VEH_DEFAULT.get(v.get("vtype"))
                if fp is None and PLANEFP_ON: fp = VEH_DEFAULT_410.get(v.get("vtype"))   # s8t410
                if fp is None and PLANEFP_ON and v.get("vtype") in PLANE_VT: fp = self._plane_fp(v.get("name"), v.get("vtype"))   # s8t410 PLANEFP
                if fp is None: continue
                fx, fz = v.get("fx", 0.0), v.get("fz", 1.0); n_ = math.hypot(fx, fz) or 1.0
                fr_ = max(abs(q) for r in (fp if isinstance(fp[0], (tuple, list)) else (fp,)) for q in r)
                L_.append((r_, v, fx / n_, fz / n_, fp, fr_))   # heading (sin, cos), reach
            vc_ = self._vh_c = (s_, L_)
        return vc_
    def _vehs(self, i, x, z, gx, gz, now):
        """[(key, x, z, c, s, fp)] vehicle rectangles to avoid near the bot (moving ones twice: now and predicted)"""
        out = []; vc_ = self._vlist(); fo_ = self.hgoal.foreign if getattr(self, "hgoal", None) is not None else ()
        for r_, v, s, c, fp, fr_ in vc_[1]:
            w_ = LOOK_M + max(15.0, fr_ + VEH_MARGIN_M + 1.0)   # s8t410: a bomber's wing reaches beyond 15 m
            if abs(v["x"] - x) > w_ or abs(v["z"] - z) > w_: continue
            if self.y is not None and self.y - v.get("y", self.y) > ABOVE_M: continue
            if self.y is not None and isinstance(fp[0], (tuple, list)) and v.get("y", self.y) - self.y > PLANE_ABOVE_M: continue   # s8t410: a plane overhead
            if r_ not in fo_ and self._in_fp(gx, gz, v["x"], v["z"], c, s, fp, TARGET_SKIP_M): continue   # the bot is going TO this vehicle (s8t490 HULLGOAL: not when it only stands on his way)
            out.append((r_, v["x"], v["z"], c, s, fp))
            if v.get("speed", 0.0) > VEH_MIN_SPD: out.append((r_, v["x"] + v.get("vx", 0.0) * VEH_PREDICT_S, v["z"] + v.get("vz", 0.0) * VEH_PREDICT_S, c, s, fp))
        return out
    def _hit(self, x0, z0, x1, z1, vs, skip_w, inside=()):
        for vv in inside:   # v54b: a vehicle the bot already stands next to only blocks legs that lead TOWARD its centre
            if (x1 - x0) * (x0 - vv[1]) + (z1 - z0) * (z0 - vv[2]) < 0.0: return ("v", vv[0])
        d = math.hypot(x1 - x0, z1 - z0); n = max(1, int(d / STEP_M))
        for t in range(1, n + 1):
            px, pz = x0 + (x1 - x0) * t / n, z0 + (z1 - z0) * t / n
            h = self._wire_at(px, pz)
            if h and h != skip_w: return h
            for vv in vs:
                if self._in_fp(px, pz, vv[1], vv[2], vv[3], vv[4], vv[5], VEH_MARGIN_M): return ("v", vv[0])
        return None
    def _open(self, x0, z0, x1, z1):
        nv = self.nav
        if nv is None: return True
        d = math.hypot(x1 - x0, z1 - z0); n = max(1, int(d / 1.0))
        for t in range(1, n + 1):
            k = nv._k(x0 + (x1 - x0) * t / n, z0 + (z1 - z0) * t / n)
            if k is None or nv.grid[k]: return False
        return True
    # ---- s8t432 VEHSQUEEZE (rule at SQUEEZE_ON) ----
    def _tight(self, px, pz, vs, m=SOLDIER_R + SQ_M):
        """may a man stand here, right beside a hull?"""
        k = self.nav._k(px, pz)
        if k is None or self.nav.grid[k] or self._wire_at(px, pz): return False
        return not any(self._in_fp(px, pz, vv[1], vv[2], vv[3], vv[4], vv[5], m) for vv in vs)
    def _squeeze(self, i, x, z, gx, gz, now, root, vs):
        """the same parked vehicle blocks the way for SQ_S: -> the next point of a way close past it, else None"""
        D = self.__dict__.setdefault("sq", {}); q = D.get(i)
        if self.nav is None or (not isinstance(root, tuple) and (self.veh.v.get(root) or {}).get("speed", 0.0) > VEH_MIN_SPD): D.pop(i, None); return None
        if ANYSQ_ON and q is not None and 0.0 <= now - q["last"] < SQ_GAP_S: q["root"] = root   # s8t490 ANYSQUEEZE: two hulls (or a hull and a fence) in turn = one place he does not get past
        if q is None or q["root"] != root or not 0.0 <= now - q["last"] < SQ_GAP_S: q = D[i] = dict(root=root, t0=now, last=now, at=-1e9, path=None)
        q["last"] = now
        if now - q["t0"] < SQ_S: return None
        if now - q["at"] > SQ_KEEP_S or (q["path"] and math.hypot(q["g"][0] - gx, q["g"][1] - gz) > 2.0):
            q["at"] = now; q["g"] = (gx, gz); had_ = bool(q["path"]); q["path"] = self._squeeze_path(x, z, gx, gz, vs); q["m"] = SOLDIER_R + SQ_M
            if ANYSQ_ON and not q["path"]: q["path"] = self._squeeze_path(x, z, gx, gz, vs, SQ_THIN_M); q["m"] = SQ_THIN_M   # s8t490: between two hulls 1.4 m apart
            if ANYSQ_ON and not q["path"]: q["at"] = now + SQ_KEEP_S   # nothing: the next look 3 s from now
            self.ctx.inc("haz_squeeze_path" if q["path"] else "haz_squeeze_none")
            if q["path"] and not had_: self._log(i, now, f"HAZARD bot{i} squeezes past {'the ' + self.wires[root[1]][5] if isinstance(root, tuple) else 'parked ' + str((self.veh.v.get(root) or {}).get('name'))} at ({x:.1f},{z:.1f}): {len(q['path'])} points to ({q['path'][-1][0]:.1f},{q['path'][-1][1]:.1f})")
        pth = q["path"]
        if not pth: return None
        n = min(range(len(pth)), key=lambda k: (pth[k][0] - x) ** 2 + (pth[k][1] - z) ** 2)
        del pth[:n]
        best = pth[min(1, len(pth) - 1)]
        for k in range(min(len(pth) - 1, 8), 1, -1):   # the farthest point in a straight, free line
            ax, az = pth[k]; d = math.hypot(ax - x, az - z); m = max(1, int(d / 0.25))
            if all(self._tight(x + (ax - x) * t / m, z + (az - z) * t / m, vs, q["m"]) for t in range(1, m + 1)): best = pth[k]; break
        if math.hypot(best[0] - x, best[1] - z) < 0.3: q["path"] = None; return None
        self.ctx.inc("haz_squeeze_ticks"); return best
    def _squeeze_path(self, x, z, gx, gz, vs, body=SOLDIER_R + SQ_M):
        import heapq
        n = int(SQ_WIN_M / SQ_CELL); ok = {}
        def free(c):
            r = ok.get(c)
            if r is None: r = ok[c] = self._tight(x + c[0] * SQ_CELL, z + c[1] * SQ_CELL, vs, body)
            return r
        G = {(0, 0): 0.0}; P = {}; H = [(0.0, (0, 0))]; done = set(); best = None; ex, ez = (gx - x) / SQ_CELL, (gz - z) / SQ_CELL
        near_ = math.hypot(ex, ez) - SQ_GAIN_M / SQ_CELL
        def clear(c):   # s8t490 ANYSQUEEZE: the straight line on from this cell to the goal is free: all of it in the window; from a cell nearer to the goal than the man LOOK_M of it (what comes later is the next look's)
            dx, dz = ex - c[0], ez - c[1]; m = max(1, int(math.hypot(dx, dz) + 0.999)); look = LOOK_M / SQ_CELL if m <= near_ else 1e9
            for t in range(1, m + 1):
                if t > look: return True
                e = (int(round(c[0] + dx * t / m)), int(round(c[1] + dz * t / m)))
                if abs(e[0]) > n or abs(e[1]) > n: return True
                if not free(e) and math.hypot(ex - e[0], ez - e[1]) > 1.0: return False   # the goal's own cell may lie close to the hull
            return True
        while H:
            g, c = heapq.heappop(H)
            if c in done: continue
            done.add(c); dg = math.hypot(gx - x - c[0] * SQ_CELL, gz - z - c[1] * SQ_CELL); f = g + 2.0 * dg
            if ANYSQ_ON:   # the shortest way to a spot with the goal in clear walk (the old measure, way + 2 x rest, took no way round longer than twice the straight line: a truck between the man and a point close behind it)
                if best is not None and g >= best[0]: break
                if c != (0, 0) and (best is None or g + dg < best[0]) and clear(c): best = (g + dg, c, dg)
            elif best is None or f < best[0]: best = (f, c, dg)
            if dg < SQ_CELL and (not ANYSQ_ON or best is not None): break
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                e = (c[0] + dx, c[1] + dz)
                if e in done or abs(e[0]) > n or abs(e[1]) > n or not free(e): continue
                if dx and dz and not (free((c[0] + dx, c[1])) and free((c[0], c[1] + dz))): continue
                ng = g + SQ_CELL * math.hypot(dx, dz)
                if ng < G.get(e, 1e9): G[e] = ng; P[e] = c; heapq.heappush(H, (ng, e))
        d0 = math.hypot(gx - x, gz - z)
        if best is None or (not ANYSQ_ON and best[2] > max(SQ_CELL, d0 - SQ_GAIN_M)): return None   # no nearer to the goal: no way past
        c = best[1]; out = []
        while c != (0, 0): out.append((x + c[0] * SQ_CELL, z + c[1] * SQ_CELL)); c = P[c]
        return out[::-1]
    # ---- the guard ----
    def guard(self, i, x, z, gx, gz, now, y=None, pl=None):
        """-> (gx, gz) unchanged, or a detour point for this tick (y = the bot's height: wires / vehicles far below it are ignored; pl = his plan)"""
        self.y = y
        if pl is not None and self.veh is not None:   # s8t490 HULLGOAL (rules in hullgoal.py)
            try: gx, gz = self.hgoal.fix(i, x, z, gx, gz, now, pl, self._vlist()[1])
            except Exception as e_:
                self.hgoal.foreign = (); self.hgoal.stand = None; self.ctx.inc("haz_hullgoal_exc"); self._log(i, now, f"HAZARD bot{i} hullgoal exception {e_!r}")
            if self.hgoal.stand == i: return x, z
        else: self.hgoal.foreign = (); self.hgoal.stand = None
        d = math.hypot(gx - x, gz - z)
        if d < 0.3: return gx, gz
        skip_w = self._wire_at(gx, gz)   # target inside wire: that wire is the destination
        if skip_w and hurts(self.wires[skip_w[1]][5]):   # s8t444 SPIKES: stakes too
            # v59z200 (USER Omaha test 3: 'Bots still routinely kill themselves on barbed wire'. FACT [V replay 155540 + log]: bot28's OBJHOLD slot
            # (970.9,1078.0) lay inside coil 37 - it walked in, stood and died of wire hits 2 s after arriving; a goal inside barbed wire was
            # 'the destination' and never avoided): the bot stops WIRE_STOP_M outside the coil on its own side - no goal is worth standing in wire
            w = self.wires[skip_w[1]]; c, s, fp = w[2], w[3], w[4]
            dx_, dz_ = x - w[0], z - w[1]; blx = c * dx_ - s * dz_; blz = s * dx_ + c * dz_
            tdx, tdz = gx - w[0], gz - w[1]; tlx = c * tdx - s * tdz; tlz = s * tdx + c * tdz
            olx = (fp[1] + SOLDIER_R + WIRE_STOP_M) if blx >= 0.5 * (fp[0] + fp[1]) else (fp[0] - SOLDIER_R - WIRE_STOP_M)
            ox, oz = w[0] + c * olx + s * tlz, w[1] - s * olx + c * tlz   # world = (c*lx + s*lz, -s*lx + c*lz)
            self.ctx.inc("haz_wire_goal_out"); self._log(i, now, f"HAZARD bot{i} goal ({gx:.1f},{gz:.1f}) inside barbed wire {w[5]} -> stops outside at ({ox:.1f},{oz:.1f})")
            if math.hypot(ox - x, oz - z) < 0.6: return x, z
            gx, gz, skip_w = ox, oz, None; d = math.hypot(gx - x, gz - z)
        here = self._wire_at(x, z)
        vs = self._vehs(i, x, z, gx, gz, now) if self.veh is not None else []
        L = min(d, LOOK_M); ux, uz = (gx - x) / d, (gz - z) / d
        if here and here != skip_w:   # standing on wire: shortest way out that is not away from the target
            w = self.wires[here[1]]; best = None
            for a in range(0, 360, 20):
                ax, az = math.sin(math.radians(a)), math.cos(math.radians(a))
                if ax * ux + az * uz < -0.2: continue
                for r in (1.0, 1.5, 2.0, 2.5, 3.0):
                    px, pz = x + ax * r, z + az * r
                    if not self._in_rect(px, pz, w[0], w[1], w[2], w[3], w[4], SOLDIER_R) and not self._wire_at(px, pz):
                        if best is None or r < best[0]: best = (r, px, pz)
                        break
            if best:
                self.ctx.inc("haz_wire_out"); self._log(i, now, f"HAZARD bot{i} standing on {'fence' if 'fence' in w[5] else ('stakes' if w[5].endswith(SPIKE_TAG) else 'barbed wire')} {w[5]} at ({x:.1f},{z:.1f}) -> out to ({best[1]:.1f},{best[2]:.1f})")
                return best[1] + (best[1] - x) * 0.5, best[2] + (best[2] - z) * 0.5
        # v54b (s7t20: haz_no_detour 15977 ticks - a bot standing within a hull + margin of a vehicle (spawned / dismounted next to it) found every
        # leg 'blocked' from its first sample and was told to stand, again every tick) -> such vehicles only forbid legs toward their centre
        inside = [vv for vv in vs if self._in_fp(x, z, vv[1], vv[2], vv[3], vv[4], vv[5], VEH_MARGIN_M)]
        if inside: vs = [vv for vv in vs if vv not in inside]; self.ctx.inc("haz_veh_inside")
        h = self._hit(x, z, x + ux * L, z + uz * L, vs, skip_w, inside)
        sq_ = h[1] if h is not None and h[0] == "v" else None
        # s8t490 ANYSQUEEZE. FACT [V same Omaha round, Foy 06:44-06:54]: 41 of 48 / 11 of 16 ORBITSTOP men steered at a detour point that jumped from side to side: before wire and fences the 4 m legs were the only way (7130 ticks on Omaha),
        # two trucks side by side started the 1.5 s of VEHSQUEEZE anew in turn, and its search refused a way round longer than twice the straight line (bot9 26 s behind an Opel Blitz, his point 0.9 m from its other side: wire2.py). RULE [D]: the small search also for wire / fences / stakes, the time runs on while any of them is in the way. Switch anysqueeze; counters haz_squeeze_*
        if ANYSQ_ON and h is not None and h[0] == "w" and skip_w is None: sq_ = h
        if h is None and SQUEEZE_ON and inside:   # half way past the hull the straight leg looks free: the way past is walked to its end
            o_ = self.__dict__.get("sq", {}).get(i)
            if o_ and o_["path"] and 0.0 <= now - o_["last"] < SQ_GAP_S and any(vv[0] == o_["root"] for vv in inside): sq_ = o_["root"]
        if h is None and sq_ is None: return gx, gz
        if SQUEEZE_ON and sq_ is not None:
            try: q_ = self._squeeze(i, x, z, gx, gz, now, sq_, vs + inside)
            except Exception as e_: q_ = None; self.ctx.inc("haz_squeeze_exc"); self._log(i, now, f"HAZARD bot{i} squeeze exception {e_!r}")
            if q_: return q_
            if h is None: return gx, gz
        base = math.degrees(math.atan2(ux, uz)); pref = self.side.get(i)
        sides = (pref[0],) if pref and now - pref[1] < SIDE_KEEP_S else (1, -1)
        for da in (20, 40, 60, 80, 100, 120):
            for sg in sides + ((-sides[0],) if len(sides) == 1 and da >= 80 else ()):
                a = math.radians(base + sg * da); L2 = min(DETOUR_M, max(d, 1.5))
                px, pz = x + math.sin(a) * L2, z + math.cos(a) * L2
                if self._hit(x, z, px, pz, vs, skip_w, inside) is None and self._open(x, z, px, pz) and not (self.nav is not None and legsight.under_line(self.nav, x, z, px, pz, self.y)):   # s8t493 LIPYIELD
                    self.side[i] = (sg, now); self.ctx.inc("haz_wire_detour" if h[0] == "w" else "haz_veh_detour")
                    what = self.wires[h[1]][5] if h[0] == "w" else ((self.veh.v.get(h[1]) or {}).get("name"))
                    self._log(i, now, f"HAZARD bot{i} {'obstacle ' if h[0] == 'w' else 'vehicle '}{what} on its way at ({x:.1f},{z:.1f}) -> detour {sg * da:+d} deg")
                    return px, pz
        # no way round: stand only for a MOVING vehicle coming at the bot; a parked one / wire -> keep the planner's move (v54b: never freeze)
        mv_ = h[0] == "v" and (self.veh.v.get(h[1]) or {}).get("speed", 0.0) > VEH_MIN_SPD
        self.ctx.inc("haz_no_detour_" + ("vmoving" if mv_ else "veh" if h[0] == "v" else "wire"))
        what = self.wires[h[1]][5] if h[0] == "w" else ((self.veh.v.get(h[1]) or {}).get("name"))
        self._log(i, now, f"HAZARD bot{i} no way round {what} at ({x:.1f},{z:.1f}) -> {'wait' if mv_ else 'keep course'}")
        return (x, z) if mv_ else (gx, gz)
    def _log(self, i, now, s):
        if self.n_log < 150 and now - self.log_t.get(i, -1e9) > 10.0: self.n_log += 1; self.log_t[i] = now; self.ctx.log(s)
    def mv_filter(self, i, gx, gz):
        """core.Ctx.send hook for 'mv i x z 1 ms' walk commands of bots on foot"""
        b = self.ctx.bots.get(i)
        if not b or b.get("veh") not in (None, "0x00000000", "0") or b.get("x") is None: return gx, gz
        import time as _t
        return self.guard(i, b["x"], b["z"], gx, gz, _t.time(), b.get("y"))
    # ---- v57 swimming (USER 2026-11-02: bots should sometimes swim; get out before the water damages them)
    def still_tick(self, now):
        """s8t444 SPIKES (rule at SPIKE_ON): a man on foot standing (moved less than STILL_M in STILL_S) in barbed wire / stakes -> a MOVE plan to the
        nearest spot outside every wire that is open on the walking map (counter haz_still_out)"""
        if now - self.__dict__.get("st_t", -1e9) < STILL_TICK_S: return
        self.st_t = now
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or person_row(i, b) or b.get("veh") not in (None, "0x00000000", "0") or b.get("x") is None: self.still.pop(i, None); continue
            self.y = b.get("y"); w_ = self._wire_at(b["x"], b["z"])
            if not w_ or not hurts(self.wires[w_[1]][5]) or self.wires[w_[1]][5].endswith("_wreck"): self.still.pop(i, None); continue   # (a blown coil's wreck: breach's lane rules)
            r_ = self.still.get(i)
            if r_ is None or math.hypot(b["x"] - r_[0], b["z"] - r_[1]) > STILL_M: self.still[i] = (b["x"], b["z"], now); continue
            if now - r_[2] < STILL_S: continue
            pl = self.ctx.plan.get(i)
            if pl and (pl.get("wire_out") or pl.get("state") == "BOARD"): continue
            out = self._out_pt(b["x"], b["z"])
            self.still[i] = (b["x"], b["z"], now)
            if out is None: self.ctx.inc("haz_still_noway"); continue
            self.ctx.plan[i] = dict(state="MOVE", target=out, t0=now, why=f"out of {self.wires[w_[1]][5]} (standing in it)", wire_out=True)
            self.ctx.inc("haz_still_out"); self._log(i, now, f"HAZARD bot{i} stands in {self.wires[w_[1]][5]} at ({b['x']:.1f},{b['z']:.1f}) {now - r_[2]:.1f} s -> out to ({out[0]:.1f},{out[1]:.1f})")
    def _out_pt(self, x, z):
        """s8t444: the nearest point (rings of 0.5 m, 20 deg steps, to 6 m) outside every wire footprint + SOLDIER_R, on an open walking-map cell"""
        nv = self.nav
        for r in [0.5 * k for k in range(1, 13)]:
            for a in range(0, 360, 20):
                px, pz = x + math.sin(math.radians(a)) * r, z + math.cos(math.radians(a)) * r
                if self._wire_at(px, pz): continue
                if nv is not None and getattr(nv, "grid", None) is not None:
                    k = nv._k(px, pz)
                    if k is None or nv.grid[k]: continue
                return (px, pz)
        return None
    def tick(self, now):
        """per brain loop: deep-water timer per soldier on foot; > SWIM_EXIT_S -> a MOVE plan to the nearest land (tools/navwater.py layer)"""
        if SPIKE_ON:   # s8t444 SPIKES: men standing in barbed wire / stakes walk out
            try: self.still_tick(now)
            except Exception: self.ctx.inc("haz_still_exc")
        nv = self.nav
        if nv is None or getattr(nv, "water", None) is None: return
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or person_row(i, b) or b.get("veh") not in (None, "0x00000000", "0") or b.get("x") is None: continue   # s8t347: no swim-exit plan for a human player
            inw = nv.swimming(b["x"], b["z"], b.get("y")) if hasattr(nv, "swimming") else nv.in_water(b["x"], b["z"]); rec = self.swim.get(i)   # v58d
            if inw:
                if rec is None or now - rec[1] > SWIM_GAP_S: rec = [now, now, False]; self.swim[i] = rec
                rec[1] = now
                dur = now - rec[0]
                if dur > self.ctx.stats.get("haz_swim_max_s", 0): self.ctx.stats["haz_swim_max_s"] = int(dur)
                pl = self.ctx.plan.get(i)
                if dur > SWIM_EXIT_S and pl and pl.get("state") == "BOARD" and pl.get("swimmer") and dur < SWIM_DMG_S:
                    self.ctx.inc("haz_swim_exit_boarding")   # v59z166: a swimmer on its way into a landing craft (crew.swim_board, sized to arrive before SWIM_DMG_S) keeps going
                elif dur > SWIM_EXIT_S and dur < SWIM_DMG_S - 5.0 and getattr(self.ctx, "pocket", None) is not None and self.ctx.pocket.swims(i, b, now):
                    self.ctx.inc("haz_swim_pocket")   # v59z219: swims round a dead end (brainlib/pocket.py) - the way was measured (SWIM_M)
                elif dur > SWIM_EXIT_S and pl and pl.get("trail") and dur < SWIM_DMG_S - 15.0: self.ctx.inc("haz_swim_trail")   # s8t436 FOLLOWSWIM: behind the player through the water
                elif dur > SWIM_EXIT_S and not (pl and pl.get("swim_exit")):
                    # v59z130 (USER 2026-11-18 pic 3: 'bots running in and out of the water'. FACT [V log 22:37:27-22:38:54 + replay]: bot29's
                    # HAZARD swim exit went to (369.5,525.5) 3 m away every 10 s for 90 s - JUMPSTUCK 'knee ray hit 0.95 m' (a step at the bank),
                    # the bot walked 2-3 m up the slope and slid back 30 times; only the SWIM logic (bf42brain) marked failed exits, this path never
                    # did): an exit that the last swim-exit plan of this bot aimed at, still within EXIT_FAIL_M after EXIT_FAIL_S, is a failed exit
                    sm_ = getattr(self.ctx, "swim_mem", None)
                    lx_ = self.__dict__.setdefault("exit_last", {}).get(i)
                    if sm_ is not None and lx_ and now - lx_[2] >= EXIT_FAIL_S and math.hypot(b["x"] - lx_[0], b["z"] - lx_[1]) <= EXIT_FAIL_M:
                        m_ = sm_.get(i)
                        if m_ is None: m_ = sm_[i] = dict(bad=[], o=(b["x"], b["z"]), t=now)
                        m_["bad"].append((lx_[0], lx_[1])); m_["t"] = now; self.ctx.inc("haz_swim_exit_failed")
                        self._log(i, now, f"HAZARD bot{i} swim exit ({lx_[0]:.1f},{lx_[1]:.1f}) failed ({now - lx_[2]:.0f} s, still {math.hypot(b['x'] - lx_[0], b['z'] - lx_[1]):.1f} m off) -> excluded")
                    ex_ = list(((getattr(self.ctx, "swim_mem", None) or {}).get(i) or {}).get("bad") or ()); tl_ = getattr(self.ctx, "swim_team_land", None)   # v59z225: and the spots his team stalled at lately (bf42brain TEAM STALL MEMORY / _swim_team_land)
                    try:
                        fd_ = lambda xx_: nv.nearest_land(b["x"], b["z"], exclude=xx_, learned=True, far=True)   # v59z186: learned exits; v59z192: far (nav.FAR_LAND_M)
                        land = tl_(i, b["x"], b["z"], now, ex_, fd_) if tl_ else fd_(ex_)
                    except TypeError: land = nv.nearest_land(b["x"], b["z"], exclude=ex_)   # v59z95: not an exit this swimmer just failed at
                    if land: self.exit_last[i] = (land[0], land[1], now)
                    if land:
                        self.ctx.plan[i] = dict(state="MOVE", target=land, land=land, t0=now, why=f"swim exit: {dur:.0f} s in deep water (damage from 90 s)", swim_exit=True)
                        self.ctx.inc("haz_swim_exit"); self._log(i, now, f"HAZARD bot{i} {dur:.0f} s in deep water at ({b['x']:.1f},{b['z']:.1f}) -> nearest land ({land[0]:.1f},{land[1]:.1f}) {math.hypot(land[0] - b['x'], land[1] - b['z']):.0f} m")
            elif rec is not None and now - rec[1] > SWIM_GAP_S:
                self.swim.pop(i, None)
