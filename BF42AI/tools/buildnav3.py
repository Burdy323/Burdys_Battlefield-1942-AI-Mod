"""v53 (2026-11-01, Tobruk): nav_<map>.bin for ANY level - same format and rules as buildnav.py (metric fields) + buildnav2.py (walking
COST with wall penalty), computed with scipy's Dijkstra instead of a Python heap. Facts: Pathfinding/Infantry1Level0Map.raw (pathmap.py,
1 m cells, bit 1 = blocked, x = column, z = row [V Stalingrad; Tobruk: open around every CP, the flag base cell blocked]); control points from
SinglePlayer/ControlPoints.con (co-op) with radius from ControlPointTemplates.con (s8t347: of every mode folder, tools/cpmodes.py, meta 'cp_modes'). Rules copied from buildnav2.py (DESIGN there): 10 / 14 per
straight / diagonal step, no corner cutting, +20 entering a cell that touches a blocked cell, +8 within 2 cells; seeds = open cells within 4 m
of the CP centre. Grid box = the CP bounding box + MARGIN_M [D] (Tobruk: the open area is 1750 x 930 m - fields for all of it = 45 MB);
v59z90: + every soldier / object spawn on walkable ground + SPAWN_MARGIN_M (meta box_ver 2).
usage: python3 buildnav3.py <level dir> <out nav_<level>.bin> [margin_m]"""
import sys, os, json, struct, array
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__))); from conpos import pos3   # v59z137
import numpy as np
import navio   # s8t501: walking maps, packed or not
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from pathmap import load
lvl, outp = sys.argv[1], sys.argv[2]; MARGIN_M = float(sys.argv[3]) if len(sys.argv) > 3 else 150.0
def con(*names):
    for n in names:
        for dp, _, fs in os.walk(lvl):
            for f in fs:
                if os.path.relpath(os.path.join(dp, f), lvl).replace('\\', '/').lower() == n.lower(): return os.path.join(dp, f)
    raise FileNotFoundError(names)
# s8t347 (rule at tools/cpmodes.py, switch cpmodes): the control points of EVERY game mode (co-op = SinglePlayer/, Conquest/, ...), one field each,
# tagged in meta 'cp_modes'; the brain keeps the ones the game reports (brainlib/level.active_cps). Radius from each point's own mode templates.
import cpmodes
_CPM = cpmodes.read(lvl)
if not _CPM['cps']: raise FileNotFoundError('no ControlPoints.con in any mode folder of ' + lvl)
cps = {n: (p[0], p[2], cpmodes.info(_CPM, n).get('radius') or 15.0) for n, p in _CPM['cps'].items()}
print('modes', list(_CPM['dirs']), 'points', {n: _CPM['modes'][n] for n in cps})
h, pr, tiles, s, nx = load(con('Pathfinding/Infantry1Level0Map.raw')); W = s * nx
g = np.zeros((W, W), np.uint8)
for ti, tile in enumerate(tiles):
    tz, tx = divmod(ti, nx)
    if isinstance(tile, bytes): g[tz*s:(tz+1)*s, tx*s:(tx+1)*s] = np.unpackbits(np.frombuffer(tile, np.uint8), bitorder='little').reshape(s, s)
    else: g[tz*s:(tz+1)*s, tx*s:(tx+1)*s] = 1 if tile == -1 else 0
xs = [c[0] for c in cps.values()]; zs = [c[1] for c in cps.values()]
X0 = max(0, int(min(xs) - MARGIN_M)); Z0 = max(0, int(min(zs) - MARGIN_M)); X1 = min(W, int(max(xs) + MARGIN_M)); Z1 = min(W, int(max(zs) + MARGIN_M))
# v59z90 (USER Market Garden test s8t161, screenshot: 'most of the axis troops sat like this in their spawn for the entire match'). FACTS [V
# s8t161 log + level files]: the co-op soldier spawns OpenSpawnPoint_redhouse (1279.0, 760.0) and axisSpawnPoint_3 (1275.5, 754.0) lie south of
# the box (z0 780 = the northernmost control point 930 - MARGIN_M 150); every bot spawned there had no cell: 'OBJNONE ... no objective reachable
# on the walking map' 2065 times, 74 of the 100 STILL lines 'plan None' at exactly those two points. The game's own infantry map is OPEN there.
# RULE: the box also holds every soldier spawn and every vehicle / gun spawner (SoldierSpawns.con / ObjectSpawns.con of every game mode of the
# level) that stands on ground the game's infantry map calls walkable (an open cell within SPAWN_OPEN_R cells: spawns on ships at sea stand on
# blocked water cells and do not stretch the box), with SPAWN_MARGIN_M around it [D].
SPAWN_MARGIN_M, SPAWN_OPEN_R = 40.0, 3
def _spawn_pts():
    out = []
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() not in ('soldierspawns.con', 'objectspawns.con'): continue
            cur_ = None
            for l in open(os.path.join(dp, f), encoding='latin1'):
                p = l.split()
                if len(p) >= 2 and p[0].lower() == 'object.create': cur_ = p[1]
                elif len(p) >= 2 and p[0].lower() == 'object.absoluteposition' and cur_:
                    v3 = pos3(p[1])   # v59z137: Mimoyecques Pak40 '907.196/56.1322.616.016' (tools/conpos.py)
                    if not v3: cur_ = None; continue
                    x, y, z = v3
                    out.append((cur_, x, z)); cur_ = None
    return out
_sp_all = _spawn_pts(); _sp_in = []
for _n, _x, _z in _sp_all:
    _cx, _cz = int(_x), int(_z)
    if not (SPAWN_OPEN_R <= _cx < W - SPAWN_OPEN_R and SPAWN_OPEN_R <= _cz < W - SPAWN_OPEN_R): continue
    if (g[_cz - SPAWN_OPEN_R:_cz + SPAWN_OPEN_R + 1, _cx - SPAWN_OPEN_R:_cx + SPAWN_OPEN_R + 1] == 0).any(): _sp_in.append((_n, _x, _z))
_box0 = (X0, Z0, X1, Z1)
if _sp_in:
    X0 = max(0, min(X0, int(min(p[1] for p in _sp_in) - SPAWN_MARGIN_M))); Z0 = max(0, min(Z0, int(min(p[2] for p in _sp_in) - SPAWN_MARGIN_M)))
    X1 = min(W, max(X1, int(max(p[1] for p in _sp_in) + SPAWN_MARGIN_M))); Z1 = min(W, max(Z1, int(max(p[2] for p in _sp_in) + SPAWN_MARGIN_M)))
print('spawns', len(_sp_all), 'on walkable ground', len(_sp_in), 'box by control points', _box0, '-> with spawns', (X0, Z0, X1, Z1),
      'outside the old box:', sorted({p[0] for p in _sp_in if not (_box0[0] <= p[1] < _box0[2] and _box0[1] <= p[2] < _box0[3])})[:12])
if os.environ.get('BF_BOX'): X0, Z0, bw, bh = (int(v) for v in os.environ['BF_BOX'].split(',')); X1, Z1 = X0 + bw, Z0 + bh   # check run: a given box
w, hh = X1 - X0, Z1 - Z0; grid = g[Z0:Z1, X0:X1].copy(); print('box', X0, Z0, w, hh, 'open', int((grid == 0).sum()), 'cps', cps)
pad = np.pad(grid, 2, constant_values=1)
near = np.zeros_like(grid)
for r in (2, 1):
    m = np.zeros_like(grid, bool)
    for oz in range(-r, r + 1):
        for ox in range(-r, r + 1):
            if max(abs(ox), abs(oz)) == r: m |= pad[2 + oz:2 + oz + hh, 2 + ox:2 + ox + w] == 1
    near[m] = r
near[grid == 1] = 0
PEN = np.array([0, 20, 8], np.int32)
idx = np.arange(w * hh).reshape(hh, w); openm = grid == 0
rows, cols, wc, wm = [], [], [], []
for ox, oz, c in ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14)):
    a = np.zeros_like(openm); zs0, zs1 = max(0, -oz), hh - max(0, oz); xs0, xs1 = max(0, -ox), w - max(0, ox)
    src = openm[zs0:zs1, xs0:xs1] & openm[zs0 + oz:zs1 + oz, xs0 + ox:xs1 + ox]
    if ox and oz: src &= openm[zs0:zs1, xs0 + ox:xs1 + ox] & openm[zs0 + oz:zs1 + oz, xs0:xs1]   # no corner cutting
    si = idx[zs0:zs1, xs0:xs1][src]; di = idx[zs0 + oz:zs1 + oz, xs0 + ox:xs1 + ox][src]
    rows.append(si); cols.append(di); wm.append(np.full(len(si), c, np.int32)); wc.append(c + PEN[near.ravel()[di]])
rows = np.concatenate(rows); cols = np.concatenate(cols)
Gc = csr_matrix((np.concatenate(wc).astype(np.float64), (rows, cols)), shape=(w * hh, w * hh))
Gm = csr_matrix((np.concatenate(wm).astype(np.float64), (rows, cols)), shape=(w * hh, w * hh))
order = list(cps); fc = {}; fm = {}
for name in order:
    cx, cz, cr = cps[name]; seeds = [int((z - Z0) * w + (x - X0)) for z in range(int(cz - 4), int(cz + 5)) for x in range(int(cx - 4), int(cx + 5))
                                    if 0 <= x - X0 < w and 0 <= z - Z0 < hh and not grid[z - Z0, x - X0] and (x - cx) ** 2 + (z - cz) ** 2 <= 16]
    # 2026-11-28 (FH Omaha Charlie co-op build: 'zero-size array' crash. FACT [V Infantry1Level0Map.raw made by the game's ai.createAllMaps]: the
    # east_bunker CP (1059.7, 1131.4, radius 8) stands on the bunker - every cell within 4 m is blocked, 0 seeds, and the whole build stopped).
    # No open cell within 4 m -> the open cells inside the CP radius, then rings of +2 m up to 30 m; a CP with no open cell even then gets an
    # unreachable field (65535) instead of a crash. Maps with seeds within 4 m are unchanged.
    if not seeds:
        for rr in [max(cr, 5.0)] + list(range(int(max(cr, 5.0)) + 2, 31, 2)):
            R = int(rr) + 1
            seeds = [int((z - Z0) * w + (x - X0)) for z in range(int(cz - R), int(cz + R + 1)) for x in range(int(cx - R), int(cx + R + 1))
                     if 0 <= x - X0 < w and 0 <= z - Z0 < hh and not grid[z - Z0, x - X0] and (x - cx) ** 2 + (z - cz) ** 2 <= rr * rr]
            if seeds: print(name, 'no open cell within 4 m - seeds within', rr, 'm'); break
    if not seeds:
        print(name, 'NO open cell within 30 m - field unreachable')
        fc[name] = np.full(w * hh, 65535, np.uint16); fm[name] = np.full(w * hh, 65535, np.uint16); continue
    dc = dijkstra(Gc, directed=True, indices=seeds, min_only=True); dm = dijkstra(Gm, directed=True, indices=seeds, min_only=True)
    # the fields are 'distance FROM the cell TO the CP': edges are symmetric in the metric, the cost edge penalty is on the entered cell ->
    # walking cost from cell u toward the CP enters the cells on the way; buildnav2 grows the field from the CP over entered cells too (same).
    fc[name] = np.where(np.isinf(dc), 65535, np.minimum(dc, 65534)).astype(np.uint16); fm[name] = np.where(np.isinf(dm), 65535, np.minimum(dm, 65534)).astype(np.uint16)
    print(name, 'seeds', len(seeds), 'reached', int((dm < 1e9).sum()), 'max m', float(dm[dm < 1e9].max()) / 10)
meta = {'x0': X0, 'z0': Z0, 'w': w, 'h': hh, 'box_ver': 2, 'cps': {k: [v[0], v[1], v[2]] for k, v in cps.items()}, 'order': order, 'dist_order': order,
        'cp_modes': {k: _CPM['modes'][k] for k in order},   # s8t347
        'src': 'tools/buildnav3.py (v53) Infantry1Level0Map.raw, ControlPoints of every mode (s8t347 cp_modes); fields = walking COST with wall penalty, dist_order = metric'}
hdr = json.dumps(meta).encode()
with navio.create(outp) as f:
    f.write(struct.pack('<I', len(hdr))); f.write(hdr); f.write(grid.tobytes())
    for name in order: f.write(fc[name].tobytes())
    for name in order: f.write(fm[name].tobytes())
print('wrote', outp, os.path.getsize(outp))
