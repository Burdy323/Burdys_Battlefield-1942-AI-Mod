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
        if not p or p[0].lower() == 'rem': continue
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
        if typ == 'spawnpoint': spawnpts.append({'name': nm, 'pos': [round(float(v), 3) for v in P]}); continue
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
    if not len(tris): return [], {}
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
    return (N, fl_), E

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
    (dk, E) = deck(tris, entries, nets, ladders)
    nn = 0
    if dk:
        N, fl_ = dk; write_deck(os.path.join(outd, 'deck_%s.bin' % t), N, fl_, E); nn = len(N)
    ne = sum(len(x) for x in E.values()) // 2 if E else 0
    out['ships'][t] = {'vtype': v.get('vtype'), 'hp': v.get('hp'), 'critical': v.get('critical'),
                       'seats': [{'role': s_.get('role'), 'pco': s_.get('pco')} for s_ in v.get('seats', [])], 'entry_pts': entries,
                       'hull_mesh': hull[2] if hull else None,
                       'extent': {'x': [round(float(hull[0][0]), 2), round(float(hull[1][0]), 2)], 'y': [round(float(hull[0][1]), 2), round(float(hull[1][1]), 2)],
                                  'z': [round(float(hull[0][2]), 2), round(float(hull[1][2]), 2)]} if hull else None,
                       'keel_y': round(float(hull[0][1]), 2) if hull else None,
                       'seat_entries': seat_ent, 'pcos': pcos,   # v59b: SHIP-LOCAL entry points per seat PCO (vehicles json entries are relative to the seat)
                       'nets': nets, 'ladders': ladders, 'spawners': spawners, 'spawnpoints': spawnpts, 'supply': depots,
                       'deck': {'file': 'deck_%s.bin' % t if nn else None, 'nodes': nn, 'links': ne,
                                'flag_counts': {k: int(((dk[1] & b) > 0).sum()) for k, b in (('net_or_ladder', 1), ('entry', 2), ('edge', 4))} if nn else {}},
                       'veh_obst': ({'file': 'veh_obst.json', 'deck_y': vo_['deck_y'], 'deck_x': vo_['deck_x'], 'deck_z': vo_['deck_z'], 'tris': len(vo_['tris'])}
                                    if vo_ is not None else None)}   # v59z232
    print('%-12s tris %5d nodes %6d links %7d nets %d ladders %d spawners %s  %.1f s' % (t, len(tris), nn, ne, len(nets), len(ladders),
          [(s_['name'], s_['tpls']) for s_ in spawners], time.time() - t0), flush=True)
    if vo_ is not None: print('%-12s vehicle deck y %.2f x %s z %s, %d obstacle triangles (first collision meshes)' % (t, vo_['deck_y'], vo_['deck_x'], vo_['deck_z'], len(vo_['tris'])), flush=True)
out['tpl_coop'] = bool(tplres.COOP)   # v59z232: the template files were read as the co-op game does (if v_is_coop == True)
out['notes']['veh_obst'] = ('v59z232: FIRST collision mesh triangles (what vehicles meet) above the vehicle deck - 0.5 m within its z range, ship-local, in veh_obst.json;'
                            ' deck_x / deck_z = the vehicle deck (hull first mesh)')
json.dump({'ver': 1, 'ships': VOB}, open(os.path.join(outd, 'veh_obst.json'), 'w'), separators=(',', ':'))   # v59z232
if tplres.COOP: print('co-op template branches: skipped lines', dict(tplres.COND_SKIPPED.most_common(8)))
json.dump(out, open(os.path.join(outd, 'naval.json'), 'w'), indent=1)
print('ships on map', [(s['mode'], s['team'], s['tpl']) for s in ships_on_map])
print('sea: side %d cell %.1f water %.1f depth min %.1f max %.1f' % (side, WORLD / side, WATER, float(depth.min()), float(depth.max())))
