"""v59 offline (USER 2026-11-03 step 8: naval + air; "ships must not ground themselves"; "bots navigable on the decks of the ships ... similar
pathfinding that you custom made for buildings"; "infantry that spawn on the ships should navigate to the landing craft via the ropes").
Writes for one level (any mod - inputs from the game files only):
  Maps/<key>/naval.json  = water level, sea floor, world size; every ship spawner of the co-op (SinglePlayer/) and Conquest folders with the
      team that OWNS it (setTeam) -> the template that spawns (FACT: a spawner carries one template per team, the owner's one spawns; Iwo Jima
      co-op battleshipspawner / carrierspawner setTeam 2 -> princeow / enterprise only); per ship template: hull extents and keel (lowest
      point of the hull's LAST collision mesh, ship-local), climbing nets ('ropes', climbnet_* meshes: centre, yaw, top / bottom, outward
      normal), ladders (*lad_* meshes), child ObjectSpawners (landing craft / planes: per-team template, local position), SpawnPoints,
      SupplyDepots, seat entry points (vehicles_<mod>.json), deck graph size.
  Maps/<key>/deck_<tpl>.bin = zlib('BFDK1' + <i n, f grid, I nind> + f32 xyz*3n (SHIP-LOCAL) + u8 flags n + i32 ptr n+1 + i32 ind) - the same
      rules as the building nav (tools/worldnav.Zone: up-faces |ny| >= 0.64, 1.8 m headroom, link |dy| <= 0.10 + 1.19 d, clearance rays at
      +0.4 / +0.9 / +1.4 m) on every collision part of the ship (hull + turrets + nets + ladders, transforms composed down the template tree),
      grid GRID_DECK m [D]. flags: 1 = net / ladder foot or top within 1.5 m, 2 = seat entry within its radius, 4 = deck edge (a neighbour
      cell has no floor within 1 m) - boarding a landing craft starts there.
  Maps/<key>/sea.bin = zlib('BFSEA1' + <i side, f cell, f water> + f32 depth[side*side] (row = z)) depth = water level - terrain (negative = land).
  Maps/<key>/veh_obst.json = v59z232: per ship the vehicle deck (height, x / z extent) and the triangles of every collision part's FIRST collision mesh
      that reach above that deck - 0.5 m (ship-local) - what a plane on its take-off run meets; template files read as the co-op game does (tplres COOP).
SHIP-SAFE DEPTH is NOT a constant: the brain takes the ship's live root height (V rows) + keel_y -> keel depth, + margin [D] (spawn heights are
placements, not float heights: Midway co-op ships spawn 1 m above the water, Conquest Yamato 7 m below it - [V] files).
usage: python3 navalgen.py <level dir (extracted)> <out dir> <vehicles_<mod>.json>   (env BF_OBJ_RFAS / BF_MESH_RFAS as tplres / survey)"""
import sys, os, re, json, math, struct, zlib, collections, time
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__))); from conpos import pos3   # v59z137
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# v59z232 SHIP DATA AS THE CO-OP GAME LOADS IT (USER 2026-12-02 FH Iwo Jima 21:21: 'Planes were crashing during takeoff. Most notably, on the allied
# carrier.'). FACTS: [V r332 analysis, FH objects.rfa enterprise/geometries.con 6-11 + game.rfa is_coop.con] in co-op / single player (every game
# BF42AI runs) Bunker_Hill's hull is Enterprise_hull_SP_M1, not the Enterprise_hull_M1 this tool read; [V r332 wedge.py on the 14:02 + 21:21 replays]
# 4 of 11 bot Corsair carrier take-offs died where their right wing met a sloped blade in that hull's FIRST collision mesh (triangle (7.01,16.06,
# -15.82) (1.96,30.06,33.29) (7.01,16.06,33.29)), all 7 good runs cleared it by 3.4 m+; the non-co-op mesh and both LAST (walking) meshes have no
# blade, so the deck graph never showed it; [V tools/airframe.py note + the hits] planes meet the FIRST collision mesh. RULE [D]: tplres evaluates
# the 'if v_is_coop' blocks (tools/tplres.py COOP, opt-in for this tool only; switch navcoop = 0 reads the files as before) and every ship gets
# 'veh_obst' (see veh_obst below): what a vehicle - a plane on its take-off run - can hit
def _switch(name, default):
    """v59z232: a brain switch (switches.txt through brainlib/switches.py, loaded by its path: brainlib's module names must not shadow the tools')"""
    try:
        import importlib.util as _iu
        sp_ = _iu.spec_from_file_location('_bf_switches', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'brainlib', 'switches.py'))
        m_ = _iu.module_from_spec(sp_); sp_.loader.exec_module(m_); return bool(m_.flag(name, default))
    except Exception: return default
NAV_COOP = _switch('navcoop', True)
if NAV_COOP: os.environ['BF_TPL_COOP'] = '1'
import tplres, rfa, lzo, smparse, worldnav
GRID_DECK = 0.5                     # [D] ships are open decks; 0.25 (buildings) quadruples the cells for no gain on 40 x 280 m carriers
worldnav.GRID = GRID_DECK
lvl, outd, vjson = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(outd, exist_ok=True)

def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)
def find(rel):
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if os.path.relpath(os.path.join(dp, f), lvl).replace('\\', '/').lower() == rel.lower(): return os.path.join(dp, f)
    return None

# ---- terrain / water ----
terr = {}
for l in open(find('Init/Terrain.con'), encoding='latin1'):
    p = l.split()
    if len(p) >= 2 and p[0].lower().startswith('geometrytemplate.'): terr[p[0].split('.', 1)[1].lower()] = fl(p[1])
WORLD = terr.get('worldsize', 1024.0); YS = terr.get('yscale', 0.7); WATER = terr.get('waterlevel', 0.0); FLOOR = terr.get('seafloorlevel', 0.0)
raw = open(find('Heightmap.raw'), 'rb').read(); side = int(round((len(raw) // 2) ** 0.5))
H = np.frombuffer(raw, '<u2').reshape(side, side).astype(np.float32) * (YS / 256.0)   # REFERENCE 7.4 [V]
depth = (WATER - H).astype(np.float32)
open(os.path.join(outd, 'sea.bin'), 'wb').write(zlib.compress(b'BFSEA1' + struct.pack('<iff', side, WORLD / side, WATER) + depth.tobytes(), 6))

# ---- object spawners per mode ----
def spawns(folder):
    tp = find(folder + '/ObjectSpawnTemplates.con'); sp = find(folder + '/ObjectSpawns.con')
    if not tp or not sp: return []
    S = {}; cur = None
    for l in open(tp, encoding='latin1'):
        p = l.split()
        if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur = S.setdefault(p[2].lower(), {})
        elif len(p) >= 3 and p[0].lower() == 'objecttemplate.setobjecttemplate' and cur is not None: cur[p[1]] = p[2].lower()
    out = []; cur = None
    for l in open(sp, encoding='latin1'):
        p = l.split()
        if len(p) < 2 or p[0].lower() == 'rem': continue   # s8t456 BARELINE (tools/tplres.py): a line with no value is skipped
        k = p[0].lower()
        if k == 'object.create': cur = {'spawner': p[1].lower(), 'tpls': S.get(p[1].lower(), {}), 'pos': None, 'rot': [0, 0, 0], 'team': None}; out.append(cur)
        elif cur and k == 'object.absoluteposition': cur['pos'] = pos3(p[1])   # v59z137 (tools/conpos.py); None = unreadable
        elif cur and k == 'object.rotation': cur['rot'] = [fl(v) for v in p[1].split('/')]
        elif cur and k == 'object.setteam': cur['team'] = p[1]
    return out
V = json.load(open(vjson))['vehicles']

# ---- spawner templates (setObjectTemplate inside Objects) ----
SPW = collections.defaultdict(dict); cur = None; CAT = {}; curT = None; ERAD = {}
for _f in tplres.RFAS:
    d = open(_f, 'rb').read()
    for e in rfa.entries(d):
        if not e[0].lower().endswith('.con'): continue
        for l in (lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]).decode('latin1').replace('\r', '').split('\n'):
            p = l.split()
            if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur = p[2].lower() if p[1].lower() == 'objectspawner' else None; curT = p[2].lower()
            elif len(p) >= 3 and p[0].lower() == 'objecttemplate.activesafe': curT = p[2].lower()
            elif curT and len(p) >= 2 and p[0].lower() == 'objecttemplate.setvehiclecategory': CAT[curT] = p[1].lower()
            elif curT and len(p) >= 2 and p[0].lower() == 'objecttemplate.setentryradius': ERAD[curT] = fl(p[1])
            elif cur and len(p) >= 3 and p[0].lower() == 'objecttemplate.setobjecttemplate': SPW[cur][p[1]] = p[2].lower()

SEA = {k for k, v in V.items() if v.get('category') in ('VCSea', 'Sea')} | {k for k, c in CAT.items() if c in ('vcsea', 'sea')}
ships_on_map = []
for mode, folder in (('coop', 'SinglePlayer'), ('conquest', 'Conquest')):
    for s in spawns(folder):
        if not any(t in SEA for t in s['tpls'].values()): continue
        ships_on_map.append({'mode': mode, 'spawner': s['spawner'], 'team': int(s['team']) if s['team'] else None,
                             'tpl': s['tpls'].get(s['team']) if s['team'] else None, 'tpls': s['tpls'], 'pos': s['pos'], 'rot': s['rot']})

# ---- meshes ----
arch = {}
A = '/mnt/user-data/uploads/Battlefield 1942/Mods/bf1942/Archives/'
for f in [p for p in os.environ.get('BF_MESH_RFAS', os.pathsep.join(A + n for n in ('standardMesh.rfa', 'StandardMesh_001.rfa'))).split(os.pathsep) if p]:
    d = open(f, 'rb').read()
    for e in rfa.entries(d):
        if e[0].lower().endswith('.sm'): arch[e[0].split('/')[-1][:-3].lower()] = (d, e)
_cm = {}
def colmesh(f):
    if f not in _cm:
        r = None
        if f in arch:
            d, e = arch[f]
            try: r = smparse.colmeshes(lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]])
            except Exception: r = None
        _cm[f] = r
    return _cm[f]
SKIP = ('soldier', 'spawnpoint', 'objectspawner', 'supplydepot', 'firearms', 'projectile', 'camera', 'sound', 'emitter', 'particlesystem',
        'effectbundle', 'entrypoint', 'seatobject')
def walk(name, P, R, depth, acc, coll_parent=None, owner=None):
    """template tree with composed transforms: acc = list of (kind, name, mesh file or None, P (3), R (3x3), coll, owning PCO)"""
    t = tplres.OT.get(name.lower())
    if t is None or depth > 8: return
    typ = t['type'].lower(); co = t['coll'] if t['coll'] is not None else coll_parent
    if typ == 'playercontrolobject': owner = name.lower()
    acc.append((typ, name.lower(), (tplres.GT[t['geom']]['file'] if t['geom'] in tplres.GT else None) if t['geom'] else None, P, R, co, owner))
    if typ in SKIP: return
    kids = t['kids'][:1] if typ == 'lodobject' else t['kids']   # [D] as BF_COLL_INHERIT: LodObject -> the first (near) child
    for k, pos, rot in kids:
        pos = (list(pos) + [0.0, 0.0, 0.0])[:3]; rot = tuple((list(rot) + [0.0, 0.0, 0.0])[:3])   # some templates give 1-2 components [V Midway run]
        walk(k, P + R @ np.array(pos, float), R @ (worldnav.rotm(*rot) if rot != (0, 0, 0) else np.eye(3)), depth + 1, acc, co, owner)

def ship(tpl):
    acc = []; walk(tpl, np.zeros(3), np.eye(3), 0, acc)
    tris = []; nets = []; ladders = []; spawners = []; spawnpts = []; depots = []; hull = None; seat_ent = []; pcos = []
    vob = []; hull0 = None   # v59z232: FIRST collision mesh of every collision geometry (ship-local triangles) + the hull's (see veh_obst)
    for typ, nm, f, P, R, co, owner in acc:
        if typ == 'playercontrolobject':
            fw_ = R @ np.array([0, 0, 1.0]); pcos.append({'pco': nm, 'pos': [round(float(v), 3) for v in P], 'yaw': round(math.degrees(math.atan2(fw_[0], fw_[2])), 1)})
        if typ == 'entrypoint': seat_ent.append({'pco': owner, 'pos': [round(float(v), 3) for v in P], 'radius': ERAD.get(nm)}); continue
        if typ == 'objectspawner': spawners.append({'name': nm, 'tpls': SPW.get(nm, {}), 'pos': [round(float(v), 3) for v in P]}); continue
        if typ == 'spawnpoint': spawnpts.append({'name': nm, 'pos': [round(float(v), 3) for v in P], 'group': (tplres.OT.get(nm.lower()) or {}).get('grp')}); continue   # s8t455: + its spawn group
        if typ == 'supplydepot': depots.append({'name': nm, 'pos': [round(float(v), 3) for v in P]}); continue
        if not f or co == '0': continue
        cm = colmesh(f)
        if not cm: continue
        Vt, Ft, _ = cm[-1]                      # [D, V buildings] soldiers stand on the LAST collision mesh
        L = np.array([v[:3] for v in Vt], float)
        if not len(L) or not len(Ft): continue
        W = (R @ L.T).T + P; t = W[np.array([q[:3] for q in Ft])]
        tris.append(t)
        V0, F0, _ = cm[0]; L0 = np.array([v[:3] for v in V0], float)   # v59z232: the mesh vehicles meet
        t0_ = ((R @ L0.T).T + P)[np.array([q[:3] for q in F0])] if (len(L0) and len(F0)) else None
        if t0_ is not None: vob.append(t0_)
        lo, hi = W.min(0), W.max(0)
        if hull is None or (hi - lo)[2] > (hull[1] - hull[0])[2]: hull = (lo, hi, f); hull0 = t0_
        fwd = R @ np.array([0, 0, 1.0])
        if f.startswith('climbnet'):
            nets.append({'mesh': f, 'centre': [round(float(v), 2) for v in (lo + hi) / 2], 'top_y': round(float(hi[1]), 2), 'bottom_y': round(float(lo[1]), 2),
                         'outward': [round(float(fwd[0]), 3), round(float(fwd[2]), 3)]})   # [U] which side of the net faces the water - checked below by hull x
        elif '_lad_' in f or f.startswith('ladder'):
            hn_ = math.hypot(fwd[0], fwd[2]) or 1.0   # v59x: face normal (the plane's local z) + width (local x), as tools/ladderaxis.py
            ladders.append({'mesh': f, 'centre': [round(float(v), 2) for v in (lo + hi) / 2], 'top_y': round(float(hi[1]), 2), 'bottom_y': round(float(lo[1]), 2),
                            'normal': [round(float(fwd[0] / hn_), 3), round(float(fwd[2] / hn_), 3)], 'width': round(float(L[:, 0].max() - L[:, 0].min()), 2)})
    tris = np.concatenate(tris) if tris else np.zeros((0, 3, 3))
    for n in nets:   # outward = away from the ship's centre line (x = 0) - nets hang on the sides [V: every net |x| >= 5 m]
        sx = 1.0 if n['centre'][0] > 0 else -1.0; n['outward'] = [sx, 0.0]
    return tris, hull, nets, ladders, spawners, spawnpts, depots, seat_ent, pcos, vob, hull0

# v59z232 VEHICLE OBSTACLES (rule and facts at NAV_COOP above): the vehicle deck = the hull's FIRST collision mesh faces within DECK_TOL_M of its
# deck height (the highest flat level holding at least DECK_AREA_FRAC of the largest flat level's area - a hull bottom can be as large as the deck
# [D]; face winding is not trusted, as worldnav's |ny|); obstacles = every triangle of the FIRST collision mesh of every collision geometry in the
# ship's template tree that reaches above deck - OBST_BELOW_M within the deck's z range, ship-local [D]. Bunker_Hill co-op [V scratchpad w332 sp.py]:
# mesh 0 = 30 vertices / 45 faces, x -16.36..17.08 (the walking deck: -22.0..21.73)
OBST_BELOW_M = 0.5      # [D] an obstacle triangle reaches above the deck height - this
DECK_UP_NY = 0.9        # [D] a deck face: |unit normal y| at least this
DECK_BIN_M = 0.1        # [D] deck height histogram bin
DECK_TOL_M = 0.3        # [D] flat faces this close to the deck height are the vehicle deck
DECK_AREA_FRAC = 0.25   # [D] the deck = the highest flat level with at least this share of the largest flat level's area
def veh_obst(vob, hull0):
    """-> {'deck_y', 'deck_x': [x0, x1], 'deck_z': [z0, z1], 'tris': [[9 floats]]} or None (no hull first mesh / no flat face)"""
    if hull0 is None or not len(hull0) or not vob: return None
    n_ = np.cross(hull0[:, 1] - hull0[:, 0], hull0[:, 2] - hull0[:, 0]); a2 = np.linalg.norm(n_, axis=1); ok = a2 > 1e-9
    ny = np.zeros(len(hull0)); ny[ok] = n_[ok, 1] / a2[ok]
    up = ok & (np.abs(ny) >= DECK_UP_NY)
    if not up.any(): return None
    yc = hull0[up][:, :, 1].mean(1); ar = a2[up] / 2.0; acc_ = collections.defaultdict(float)
    for b_, a_ in zip(np.round(yc / DECK_BIN_M).astype(int), ar): acc_[int(b_)] += float(a_)
    amax = max(acc_.values()); bk = max(b_ for b_, a_ in acc_.items() if a_ >= DECK_AREA_FRAC * amax)
    sel = np.abs(yc - bk * DECK_BIN_M) <= DECK_TOL_M; dy = float((yc[sel] * ar[sel]).sum() / ar[sel].sum()); D = hull0[up][sel]
    dx = [float(D[:, :, 0].min()), float(D[:, :, 0].max())]; dz = [float(D[:, :, 2].min()), float(D[:, :, 2].max())]
    T = np.concatenate(vob); keep = (T[:, :, 1].max(1) > dy - OBST_BELOW_M) & (T[:, :, 2].max(1) >= dz[0]) & (T[:, :, 2].min(1) <= dz[1])
    return {'deck_y': round(dy, 2), 'deck_x': [round(dx[0], 2), round(dx[1], 2)], 'deck_z': [round(dz[0], 2), round(dz[1], 2)],
            'tris': [[round(float(v), 2) for v in t.reshape(-1)] for t in T[keep]]}

class Water:   # deck graph: no terrain under a ship; a far-down dummy surface, its nodes dropped afterwards
    def y(self, x, z): return -1000.0

def deck(tris, entries, nets, ladders):
    if not len(tris): return [], {}, None
    lo = tris.reshape(-1, 3).min(0); hi = tris.reshape(-1, 3).max(0)
    Z = worldnav.Zone(tris, [lo[0] - 1, lo[2] - 1, hi[0] + 1, hi[2] + 1], Water()); nodes, adj = Z.graph()
    keep = [i for i, n in enumerate(nodes) if n[3] == 0]; idx = {o: i for i, o in enumerate(keep)}
    N = np.array([nodes[o][:3] for o in keep], np.float32)
    E = {idx[a]: sorted(idx[b] for b in bs if b in idx) for a, bs in adj.items() if a in idx}
    fl_ = np.zeros(len(N), np.uint8)
    if len(N):
        cells = collections.defaultdict(list)
        for i, (x, y, z) in enumerate(N): cells[(round(x / GRID_DECK), round(z / GRID_DECK))].append(y)
        for i, (x, y, z) in enumerate(N):
            ci, cj = round(x / GRID_DECK), round(z / GRID_DECK)
            if any(not any(abs(y2 - y) < 1.0 for y2 in cells.get((ci + di, cj + dj), [])) for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))): fl_[i] |= 4
        for c in nets + ladders:
            for yy in (c['top_y'], c['bottom_y']):
                d2 = (N[:, 0] - c['centre'][0]) ** 2 + (N[:, 2] - c['centre'][2]) ** 2
                fl_[(d2 < 1.5 ** 2) & (np.abs(N[:, 1] - yy) < 1.5)] |= 1
        for e in entries:
            p = e['pos']; r = max(1.0, e.get('radius', 1.5))
            fl_[((N[:, 0] - p[0]) ** 2 + (N[:, 1] - p[1]) ** 2 + (N[:, 2] - p[2]) ** 2) < r * r] |= 2
        if DECKTIGHT:   # s8t457 DECKTIGHT (facts / rule: tools/decktight.py): flag 32 = a pinch a man's body does not pass
            try: fl_[decktight.tight_nodes(N, Z, sel=decktight.near_walls(len(N), E), touch=decktight.DT_TOUCH_M if DECKTOUCH else 0.0)] |= 32   # s8t457 part 2: + DECKTOUCH
            except Exception as e_: print('DECKTIGHT failed', repr(e_))
    return (N, fl_), E, Z

# s8t453 SHIP WALK CHECK (USER 2026-12-16, an FHSW player on release 0.1: 'the US troops tend to get stuck inside the aircraft carrier' - 'stuck in
# the carrier object i.e. clipping'; 'you wouldn't know what those carrier/unique vehicle objects pathfinding is without testing, so I was asking if
# there was anyway for the map generator to find out in cases such as this with a new mod it's never been tested on'). FACTS [V code]: this tool
# built every ship's deck graph and listed its SpawnPoints, nets, ladders and child spawners, but never asked whether a man on a spawn point can
# walk to a way off; the brain met a trapped man only in play (naval DECKSTALL: stalls, then over the side only with a point within 350 m - the
# tester's men left once a human drove the carrier to the beach); naval.spawn_node notes its biggest piece near a spawn can be the hull bottom
# (Fletcher bow) or a lower interior deck (Hatsuzuki stern). RULES [D] (switch shipwalk; 0 = no check, no flag 8):
#  WAYS OFF - a net's top nodes; a ladder's top nodes when no floor lies at its foot (else its top and foot nodes link both ways); deck nodes within
#             WC_CRAFT_R of a landing craft hanging on the ship (its deck edge: boarding starts there); a deck edge (flag 4) with no wall at
#             WC_BODY_Y over the edge (lower rails are jumped), open air WC_OPEN_M outward at that height (not an enclosed space) and nothing under
#             head height at one of WC_OUT_M beyond it = over the side into the water.
#  DROPS    - a deck edge with a lower floor WC_DROP_M or less under it links down one way (a man walks off a ledge, not up it).
#  TRAPPED  - a node from which no way off is reached (walk links + ladders + drops) gets flag 8 in deck_<tpl>.bin (the brain: naval TRAPFIX).
#  SPAWNS   - each SpawnPoint lands on the highest floor within WC_SP_XZ across and WC_SP_UP over / WC_SP_DOWN under it (else a floor up to WC_SP_FALL
#             lower: he falls); verdict ok / trapped / no floor ('inside the geometry, or over the water'); fix = the nearest node with a way off.
#  A ship where no way off is found at all gets no flag 8 (the check, not the ship, is the likely fault) and verdict 'unknown'.
SHIPWALK = _switch('shipwalk', True)
DECKTIGHT = _switch('decktight', True); import decktight   # s8t457
DECKTOUCH = _switch('decktouch', True)   # s8t457 part 2 (rule at tools/decktight.DT_TOUCH_M)
# s8t457 part 2 RAMPFULL (USER 2026-12-17 19:40 round: 'it doesn't drop it's ramp fully so tanks were taking damage trying to leave the LCT5'). FACTS [V replay_20261217-194055 joint
# 'LCT_MK5_Ramp' + FH objects.con LCT_MK5_Ramp: setMaxRotation 0/60/0, setMaxSpeed 0/12/0, setAcceleration 0/30/0, setInputToPitch c_PIPitch]: the ferry held the ramp key 2.5 s
# (RAMP_S, made for the LCVP); the ramp went 0 -> 42.2 deg at 12 deg/s and stayed there; both Shermans rolled off its raised tip (100 -> 43 and 100 -> 0 hp, attacker none).
# RULE [D] (switch rampfull): every ship / craft gets 'ramp' = the rotational bundle driven by the DRIVER's pitch input (c_PIPitch) under its root PCO: travel (deg, the largest
# max - min of its three axes), max speed, acceleration and the full travel time; the ferry holds the ramp key that long (+ a margin), never less than before.
RAMPFULL = _switch('rampfull', True)
WC_BODY_Y, WC_DROP_M, WC_OUT_M, WC_CRAFT_R, WC_OPEN_M = 1.5, 5.0, (1.0, 2.5, 4.0), 12.0, 25.0
WC_SP_XZ, WC_SP_UP, WC_SP_DOWN, WC_SP_FALL, WC_FIX_M = 1.0, 0.3, 3.0, 20.0, 80.0   # UP / DOWN [V 30 spawn points of 8 ship types stand 0.15-1.83 m over their floor]
def walk_check(N, fl_, E, Z, nets, ladders, craft, spawnpts):
    """-> (trapped mask or None, report dict)"""
    n = len(N); g = GRID_DECK; cells = collections.defaultdict(list)
    for i in range(n): cells[(int(round(N[i, 0] / g)), int(round(N[i, 2] / g)))].append(i)
    def col(x, z, r):
        ci, cj = int(round(x / g)), int(round(z / g)); o = []
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1): o += cells.get((ci + di, cj + dj), [])
        return o
    fwd = [list(E.get(i, ())) for i in range(n)]; way = {}; kinds = collections.Counter()
    for c in nets:
        for i in col(c['centre'][0], c['centre'][2], 3):
            if abs(N[i, 1] - c['top_y']) < 1.5: way.setdefault(i, 'net')
    for c in ladders:
        cc = col(c['centre'][0], c['centre'][2], 3)
        T = [i for i in cc if abs(N[i, 1] - c['top_y']) < 1.5]; B = [i for i in cc if abs(N[i, 1] - c['bottom_y']) < 1.5 and i not in T]
        if T and B: fwd[T[0]].append(B[0]); fwd[B[0]].append(T[0])
        for i in (T if not B else ()): way.setdefault(i, 'ladder')
    for p in craft:
        d2 = (N[:, 0] - p[0]) ** 2 + (N[:, 2] - p[2]) ** 2
        for i in np.nonzero((d2 < WC_CRAFT_R ** 2) & (N[:, 1] > p[1] - 2.0) & ((fl_ & 4) > 0))[0]: way.setdefault(int(i), 'craft')
    for i in np.nonzero(fl_ & 4)[0]:
        x, y, z = (float(v) for v in N[i]); ci, cj = int(round(x / g)), int(round(z / g)); p0 = np.array([x, y + WC_BODY_Y, z])
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if any(abs(N[j, 1] - y) < 1.0 for j in cells.get((ci + dx, cj + dz), ())): continue   # floor on this side
            if Z.blocked(p0, p0 + np.array([dx * 1.0, 0.0, dz * 1.0])): continue   # a wall over the edge
            land = None
            for o in (0.5, 1.0, 1.5):
                lo_ = [j for j in col(x + dx * o, z + dz * o, 1) if y - WC_DROP_M <= N[j, 1] < y - 0.5]
                if lo_: land = max(lo_, key=lambda j: N[j, 1]); break
            if land is not None: fwd[i].append(land); continue
            if Z.blocked(p0, p0 + np.array([dx * WC_OPEN_M, 0.0, dz * WC_OPEN_M])): continue   # an enclosed space [V Wake run: the Shokaku's hull bottom
            for o in WC_OUT_M:                                                                  # (y -9) 'left over the side' at the bow, inside the hull]
                qx, qz = x + dx * o, z + dz * o
                if o > 1.0 and Z.blocked(p0, np.array([qx, y + WC_BODY_Y, qz])): break
                ks = Z.cand(qx - 0.01, qz - 0.01, qx + 0.01, qz + 0.01)
                hs = Z.vhits(qx, qz, ks)[0] if len(ks) else np.zeros(0)
                if not np.any(hs < y + WC_BODY_Y): way.setdefault(int(i), 'side'); break   # nothing in that column under head height [V Wake run: the
                # hull bottom inside the Shokaku (y -9) read 'over the side' with 'nothing under the feet' - the V-hull's wall 1 m out lies ABOVE them]
    for k in way.values(): kinds[k] += 1
    if os.environ.get('WC_DEBUG'):   # s8t453: offline look at the check (ways off + the links it added)
        json.dump({'way': {str(k): v for k, v in way.items()}, 'extra': {str(a_): [b_ for b_ in fwd[a_] if b_ not in E.get(a_, ())] for a_ in range(n) if len(fwd[a_]) > len(E.get(a_, ()))}},
                  open(os.environ['WC_DEBUG'] + '_%d.json' % n, 'w'))
    rep = {'nodes': n, 'ways_off': dict(kinds)}
    if not way:
        rep['verdict'] = 'unknown: no way off found anywhere on the ship (the check, not the ship, is the likely fault)'
        rep['spawns'] = [{'name': s_['name'], 'pos': s_['pos'], 'verdict': 'unknown'} for s_ in spawnpts]; return None, rep
    radj = [[] for _ in range(n)]
    for a_ in range(n):
        for b_ in fwd[a_]: radj[b_].append(a_)
    ok = np.zeros(n, bool); dq = collections.deque(way)
    for i in way: ok[i] = True
    while dq:
        b_ = dq.popleft()
        for a_ in radj[b_]:
            if not ok[a_]: ok[a_] = True; dq.append(a_)
    okI = np.nonzero(ok)[0]; sp = []
    for s_ in spawnpts:
        px, py, pz = s_['pos']; cc = [j for j in col(px, pz, 2) if (N[j, 0] - px) ** 2 + (N[j, 2] - pz) ** 2 <= WC_SP_XZ ** 2]
        on = [j for j in cc if py - WC_SP_DOWN <= N[j, 1] <= py + WC_SP_UP]; why = None
        if on:   # the highest floor under him; a split level (a wall through it) counts as ok when part of it leads off [V FH Tarawa Fletcher
            top = max(float(N[q, 1]) for q in on); lv_ = [q for q in on if N[q, 1] >= top - 0.3]   # spawn (0,5,-40): y 3.69 both trapped and free]
            j = next((q for q in lv_ if ok[q]), lv_[0])
        else:
            lw = [q for q in cc if py - WC_SP_FALL <= N[q, 1] < py - WC_SP_DOWN]
            j = max(lw, key=lambda q: N[q, 1]) if lw else None
            why = (f'falls {py - float(N[j, 1]):.1f} m to a lower floor' if j is not None else "no floor under it (inside the ship's geometry, or over the water)")
        v_ = 'no floor' if j is None else ('ok' if ok[j] else 'trapped')
        if v_ == 'trapped': why = (why + '; ' if why else '') + 'no way off from that floor'
        e = {'name': s_['name'], 'pos': s_['pos'], 'verdict': v_}
        if why: e['why'] = why
        if j is not None: e['node'] = [round(float(v), 2) for v in N[j]]
        if v_ != 'ok' and len(okI):
            d3 = (N[okI, 0] - px) ** 2 + (N[okI, 2] - pz) ** 2 + 4.0 * (N[okI, 1] - (py - 1.0)) ** 2; k = int(okI[int(np.argmin(d3))])
            if math.sqrt(float(d3.min())) <= WC_FIX_M: e['fix'] = [round(float(v), 2) for v in N[k]]
        sp.append(e)
    rep.update(trapped_nodes=int((~ok).sum()), spawns=sp, verdict=('%d of %d spawn points trapped / without floor' % (sum(1 for e in sp if e['verdict'] != 'ok'), len(sp))))
    return ~ok, rep

def ramp_info(tpl):
    """s8t457 RAMPFULL -> {'bundle', 'deg', 'speed', 'accel', 'full_s'} of the bundle the driver's pitch input turns (c_PIPitch, under the root PCO), or None"""
    acc = []; walk(tpl, np.zeros(3), np.eye(3), 0, acc); best = None
    for typ, nm, f, P, R, co, owner in acc:
        if typ != 'rotationalbundle' or owner != tpl.lower(): continue
        r = (tplres.OT.get(nm) or {}).get('rot') or {}
        if r.get('inp') != 'c_pipitch': continue
        mx = r.get('maxrotation', (0.0, 0.0, 0.0)); mn = r.get('minrotation', (0.0, 0.0, 0.0)); sp = r.get('maxspeed', (0.0, 0.0, 0.0)); ac = r.get('acceleration', (0.0, 0.0, 0.0))
        ax = max(range(3), key=lambda a: abs(mx[a] - mn[a])); deg = abs(mx[ax] - mn[ax]); v = abs(sp[ax]); a = abs(ac[ax])
        if deg <= 0.0 or v <= 0.0: continue
        full = deg / v + (v / a if a > 0 else 0.0)
        if best is None or full > best['full_s']: best = {'bundle': nm, 'deg': round(deg, 1), 'speed': round(v, 2), 'accel': round(a, 2), 'full_s': round(full, 2)}
    return best

def write_deck(path, N, fl_, E):
    n = len(N); ptr = [0]; ind = []
    for i in range(n): ind += E.get(i, []); ptr.append(len(ind))
    b = b'BFDK1' + struct.pack('<ifI', n, GRID_DECK, len(ind)) + N.astype('<f4').tobytes() + fl_.tobytes() + np.array(ptr, '<i4').tobytes() + np.array(ind, '<i4').tobytes()
    open(path, 'wb').write(zlib.compress(b, 6))

out = {'ver': 1, 'water_level': WATER, 'sea_floor': FLOOR, 'world': WORLD, 'yscale': YS, 'heightmap_side': side, 'ships_on_map': ships_on_map,
       'ships': {}, 'deck_grid': GRID_DECK,
       'notes': {'keel_y': 'lowest hull point, ship-local (LAST collision mesh); keel depth live = water - (root y + keel_y) [V files; float height live]',
                 'nets': "climbnet_* meshes = the ropes the user named (USER: climbed like ladders; or jump into the boat and press E mid-air)",
                 'spawners': 'child ObjectSpawners - landing craft spawn attached to the ship (USER: accelerate to detach), planes on carrier decks'}}
todo = []
for s in ships_on_map:
    for t in s['tpls'].values():
        if t in SEA and t not in todo: todo.append(t)
i = 0
while i < len(todo):   # child spawners' sea templates too (landing craft)
    t = todo[i]; i += 1
    acc = []; walk(t, np.zeros(3), np.eye(3), 0, acc)
    for typ, nm, *_ in acc:
        if typ == 'objectspawner':
            for c in SPW.get(nm, {}).values():
                if c in SEA and c not in todo: todo.append(c)
VOB = {}   # v59z232: tpl -> veh_obst() (written to veh_obst.json, compact; naval.json keeps a summary per ship)
for t in todo:
    t0 = time.time(); tris, hull, nets, ladders, spawners, spawnpts, depots, seat_ent, pcos, vob, hull0 = ship(t)
    vo_ = veh_obst(vob, hull0)
    if vo_ is not None: VOB[t] = vo_
    v = V.get(t, {}); entries = v.get('entry_pts') or []
    (dk, E, Zd) = deck(tris, entries, nets, ladders)
    nn = 0; wc_ = None
    if dk:
        N, fl_ = dk
        if SHIPWALK:   # s8t453 SHIP WALK CHECK (see walk_check)
            try:
                craft_ = [s_['pos'] for s_ in spawners if any(c_ in SEA for c_ in (s_.get('tpls') or {}).values())]
                tw0_ = time.time(); trap_, wc_ = walk_check(N, fl_, E, Zd, nets, ladders, craft_, spawnpts); wc_['seconds'] = round(time.time() - tw0_, 1)
                if trap_ is not None: fl_[trap_] |= 8
            except Exception as e_: wc_ = {'verdict': 'check failed: %r' % (e_,)}
        write_deck(os.path.join(outd, 'deck_%s.bin' % t), N, fl_, E); nn = len(N)
    ne = sum(len(x) for x in E.values()) // 2 if E else 0
    out['ships'][t] = {'vtype': v.get('vtype'), 'hp': v.get('hp'), 'critical': v.get('critical'),
                       'seats': [{'role': s_.get('role'), 'pco': s_.get('pco')} for s_ in v.get('seats', [])], 'entry_pts': entries,
                       'hull_mesh': hull[2] if hull else None,
                       'extent': {'x': [round(float(hull[0][0]), 2), round(float(hull[1][0]), 2)], 'y': [round(float(hull[0][1]), 2), round(float(hull[1][1]), 2)],
                                  'z': [round(float(hull[0][2]), 2), round(float(hull[1][2]), 2)]} if hull else None,
                       'keel_y': round(float(hull[0][1]), 2) if hull else None,
                       'seat_entries': seat_ent, 'pcos': pcos,   # v59b: SHIP-LOCAL entry points per seat PCO (vehicles json entries are relative to the seat)
                       'nets': nets, 'ladders': ladders, 'spawners': spawners, 'spawnpoints': spawnpts, 'supply': depots,
                       'walk_check': wc_,   # s8t453 SHIP WALK CHECK
                       'ramp': ramp_info(t) if RAMPFULL else None,   # s8t457 part 2 RAMPFULL
                       'deck': {'file': 'deck_%s.bin' % t if nn else None, 'nodes': nn, 'links': ne,
                                'flag_counts': {k: int(((dk[1] & b) > 0).sum()) for k, b in (('net_or_ladder', 1), ('entry', 2), ('edge', 4), ('trapped', 8))} if nn else {}},
                       'veh_obst': ({'file': 'veh_obst.json', 'deck_y': vo_['deck_y'], 'deck_x': vo_['deck_x'], 'deck_z': vo_['deck_z'], 'tris': len(vo_['tris'])}
                                    if vo_ is not None else None)}   # v59z232
    print('%-12s tris %5d nodes %6d links %7d nets %d ladders %d spawners %s  %.1f s' % (t, len(tris), nn, ne, len(nets), len(ladders),
          [(s_['name'], s_['tpls']) for s_ in spawners], time.time() - t0), flush=True)
    if vo_ is not None: print('%-12s vehicle deck y %.2f x %s z %s, %d obstacle triangles (first collision meshes)' % (t, vo_['deck_y'], vo_['deck_x'], vo_['deck_z'], len(vo_['tris'])), flush=True)
    if wc_ is not None:   # s8t453
        print('%-12s SHIPWALK %s; ways off %s, trapped nodes %s of %s (%.1f s)' % (t, wc_.get('verdict'), wc_.get('ways_off'), wc_.get('trapped_nodes'), wc_.get('nodes'), wc_.get('seconds', 0.0)), flush=True)
        for e_ in (wc_.get('spawns') or []):
            if e_.get('verdict') != 'ok': print('%-12s SHIPWALK spawn %s at %s: %s - %s%s' % (t, e_['name'], e_['pos'], e_['verdict'], e_.get('why', ''), (' -> fix node %s' % (e_['fix'],)) if e_.get('fix') else ''), flush=True)
out['tpl_coop'] = bool(tplres.COOP)   # v59z232: the template files were read as the co-op game does (if v_is_coop == True)
out['notes']['veh_obst'] = ('v59z232: FIRST collision mesh triangles (what vehicles meet) above the vehicle deck - 0.5 m within its z range, ship-local, in veh_obst.json;'
                            ' deck_x / deck_z = the vehicle deck (hull first mesh)')
json.dump({'ver': 1, 'ships': VOB}, open(os.path.join(outd, 'veh_obst.json'), 'w'), separators=(',', ':'))   # v59z232
if tplres.COOP: print('co-op template branches: skipped lines', dict(tplres.COND_SKIPPED.most_common(8)))
out['water_dmg'] = {t_: tplres.OT[t_]['wdmg'] for t_ in sorted(V) if t_ in tplres.OT and tplres.OT[t_].get('wdmg') is not None}   # s8t455 FORD: ObjectTemplate.damageFromWater of every vehicle template (0 = it may wade)
print('water damage off for %d of %d vehicle templates' % (sum(1 for v_ in out['water_dmg'].values() if v_ == 0), len(out['water_dmg'])))
json.dump(out, open(os.path.join(outd, 'naval.json'), 'w'), indent=1)
print('ships on map', [(s['mode'], s['team'], s['tpl']) for s in ships_on_map])
print('sea: side %d cell %.1f water %.1f depth min %.1f max %.1f' % (side, WORLD / side, WATER, float(depth.min()), float(depth.max())))
