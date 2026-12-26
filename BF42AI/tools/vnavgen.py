"""v53 offline (cloud, 2026-11-01, step 7 vehicle AI): Maps/<level>/vnav.bin = the vehicle planning map for brainlib/vnav.py.
Facts [V data]: Pathfinding/Tank0Level0Map.raw (pathmap.py loader; 1 m cells, bit 1 = blocked, x = column, z = row; AIpathFinding.con
'ai.addSearchMap Tank0 0 0 30 3.0 ...' = maxSlope 30, brush 3.0 - the vehicle width is already in the map); every land vehicle's AI Mobile
plug-in has vehicleNumber 0 (= search type 'Tank' -> map 0 [U meaning of vehicleNumber]); Heightmap.raw (u16, side n, cell = worldSize / n,
height = raw * yScale / 256: Terrain.con worldSize / yScale; Stalingrad fit median error 0.02 m, REFERENCE 7.4).
Layout [D]: COARSE cells of C m (default 4) over the open bounding box of the map's main component (+ 8 m); a coarse cell is OPEN when at least
OPEN_FRAC of its 1 m cells are open; FINE = the 1 m bits of the same box (for straight-line checks); H = terrain height at each coarse cell
centre (bilinear), float16 metres.
File: zlib( b'BFVN1' + u32 header length + JSON header + coarse u8 (w*h) + fine bits (packbits little, row-major, W*H) + heights f16 (w*h) ).
s8t340 (USER 2026-12-04 'Yes fix the notes you'd change and apply them for every map's vehicles/emplacements'; FACTS [V Broodseinde: the tank map's only
open part is x 502-1206, z 633-1049 - box 492 624 724 436 - while the German Ger77er spawns stand at x ~1300, the Ger150er_Batterie at (1416,852), the L24
at (1325,777), German_HQ at (1335,907)]): with --pts <json> ... the box also holds every vehicle spawn / control point / repair point (vehicles.json) and
every stationary gun (guns.json) of those files, + PTS_PAD_M, still on the C m lattice (the coarse cell centres - the keys of vnav_learned.json - stay where
they were); cells there keep the tank map's own bits (blocked ground stays blocked) - the heights there serve terrain cover and the gun walkers' ground test
(brainlib/gunuse.py TRENCH), and the planner's start / goal searches see real cells instead of 'outside the box'. Header 'pts_box' 1. Files that are
missing / unreadable are skipped. Review s8t340: spawners never placed (x, z within 1 m of 0) and points over the sea (ground PTS_SEA_M under the level's
waterLevel) are not taken, and only points OUTSIDE the main box move it - a box that holds every point already stays as it was (its vclear.bin kept).
s8t340 BRIDGE CELLS (same USER message; 'the Mark IV stuck at (722,797)'). FACTS [V Broodseinde vnav.bin, scratchpad t340 vcomp.py / bridgeproto.py]: the tank
map's main part is ONE 1 m component (87581 cells, x 502-1206), but the coarse cells (open when >= half of their 1 m cells are) fall into 45 parts - the
largest 2940 / 1064 / 795 / 469 / 292 cells: the crater field's lanes are 1-3 m of open centre line between blocked craters, too narrow to make a 4 m cell
half open, so the planner had NO route from the British side to Broodseinde, Tyne Cottage or the east ('VPLAN Mark4 go: no path after 3867 expansions ...
to (1052,752)' - the tank sat with no route for the rest of the round; the routes to (928,982) / (948,852) ended 54 / 27 m short). Other maps: one
dominant part (Anzio 63124 of 63154 open cells) with a few small ones. NOW [D]: after the open test, the coarse parts (the planner's 8 steps, no corner
cutting) are joined to the largest one through BLOCKED coarse cells that hold BRIDGE_MIN_N+ 1 m cells of the tank map's main component: a 0-1 search
from the largest part over 4-neighbour steps (open cell 0, such a cell 1; a step into / out of such a cell needs an open main-part 1 m cell on both
sides of the shared edge, side by side or diagonal), at most BRIDGE_MAX_N such cells on one join; every other part of BRIDGE_PART_MIN+ cells is joined
along its cheapest chain - those cells are opened (Broodseinde: 13 cells, 9 parts joined, 5627 of 5681 open cells in one part). Each opened cell's route
point = its open main-part 1 m cell nearest the cell centre (header 'bridge': [[cell, x, z], ...]; brainlib/vnav.py wp() puts it on routes instead of
the cell centre, which may lie in a blocked crater). They are NEAR cells for the planner (blocked 1 m cells inside: NEAR_EXTRA), so a route takes them
only where no open way exists. brainlib switch vbridge 0 = the brain blocks them again.
s8t437 SHORE PARTS (USER XP2 Essen: 'all the allied bots sat idle at the main spawn' / '... use the amphibious vehicles'). FACTS [V Essen level files]: the
tank map was made from one start point on the city's island; the Allied main base across the river, with its LVT4 spawner, has no open cell - no amphibious
route could start there. The game's AMPHIBIOUS map (brush 4 m, the tank map's is 3 m) holds that bank. RULE [D]: a vehicle spawn / control point with no
open tank-map cell within SHORE_R_M takes the piece of dry ground it stands on (at most SHORE_R_M off) from the amphibious map (closed holes shrunk by 1 m = the tank brush), when
the tank map reaches nothing of that piece. Land vehicles there stay on it (another part), amphibious ones cross the water. Header 'shore'.
usage: python3 vnavgen.py <level dir> <out vnav.bin> [cell_m 4] [open_frac 0.5] [--pts vehicles.json [guns.json ...]]"""
import sys, os, json, struct, zlib
from collections import deque
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from pathmap import load
from scipy import ndimage
PTS_PAD_M = 40   # [D] s8t340
SHORE_R_M, SHORE_MIN = 16, 400   # [D] s8t437 shore parts (docstring): m round a point, 1 m cells of a piece
PTS_SEA_M = 1.5  # [D] review s8t340: a point whose ground lies this far under the water level is a sea spawn (navwater's infantry depth)
BRIDGE_MIN_N, BRIDGE_PART_MIN, BRIDGE_MAX_N = 2, 8, 12   # [D] s8t340 bridge cells (rules in the docstring)
def bridges(coarse, mainb, w, hh, C):
    """s8t340: blocked coarse cells (1 in coarse) that join the coarse open parts to the largest one through the tank map's main 1 m part (mainb, the
    box's 1 m cells, True = open and in the main component) -> {cell: (i, j) 1 m offset in the box of its route point}; coarse is not changed"""
    co = coarse.ravel(); mcnt = mainb.reshape(hh, C, w, C).sum(axis=(1, 3)).ravel(); ca = (co == 1) & (mcnt >= BRIDGE_MIN_N)
    L = np.zeros(hh * w, np.int64); sz = {}; m = 0
    for s0 in range(hh * w):   # the planner's parts: 8 steps, no corner cutting past a blocked cell
        if co[s0] or L[s0]: continue
        m += 1; L[s0] = m; st = [s0]; c = 0
        while st:
            k = st.pop(); c += 1; kx, kz = k % w, k // w
            for ox, oz in ((1, 0), (0, 1), (1, 1), (1, -1), (-1, 0), (0, -1), (-1, -1), (-1, 1)):
                a, b = kx + ox, kz + oz
                if not (0 <= a < w and 0 <= b < hh): continue
                nk = b * w + a
                if co[nk] or L[nk]: continue
                if ox and oz and (co[kz * w + a] or co[b * w + kx]): continue
                L[nk] = m; st.append(nk)
        sz[m] = c
    if len(sz) < 2: return {}, len(sz), 0
    def edge_ok(k, nk):
        kx, kz = k % w, k // w; ax, az = nk % w, nk // w
        if ax != kx:
            xa = kx * C + (C - 1 if ax > kx else 0); xb = ax * C + (0 if ax > kx else C - 1); r0 = kz * C; A = mainb[r0:r0 + C, xa]; Bv = mainb[r0:r0 + C, xb]
        else:
            za = kz * C + (C - 1 if az > kz else 0); zb = az * C + (0 if az > kz else C - 1); c0 = kx * C; A = mainb[za, c0:c0 + C]; Bv = mainb[zb, c0:c0 + C]
        return bool((A & Bv).any() or (A[:-1] & Bv[1:]).any() or (A[1:] & Bv[:-1]).any())
    main_ = max(sz, key=sz.get)
    if SHORE: main_ = max(sz, key=lambda p_: int(mcnt[L == p_].sum()))   # s8t437: the tank map's own main part, not a bigger shore part
    INF = 1 << 40; dist = np.full(hh * w, INF, np.int64); prev = np.full(hh * w, -1, np.int64); dq = deque()
    for k in np.nonzero(L == main_)[0]: dist[k] = 0; dq.append(int(k))
    while dq:
        k = dq.popleft(); kx, kz = k % w, k // w; dk = int(dist[k])
        for ox, oz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = kx + ox, kz + oz
            if not (0 <= a < w and 0 <= b < hh): continue
            nk = b * w + a
            if co[nk] == 0: c_ = 0
            elif ca[nk]: c_ = 1
            else: continue
            if (ca[k] or ca[nk]) and not edge_ok(k, nk): continue
            if dk + c_ < dist[nk] and dk + c_ <= BRIDGE_MAX_N:
                dist[nk] = dk + c_; prev[nk] = k
                if c_ == 0: dq.appendleft(nk)
                else: dq.append(nk)
    opened = set(); joined = 0
    for p, s_ in sz.items():
        if p == main_ or s_ < BRIDGE_PART_MIN: continue
        ks = np.nonzero(L == p)[0]; k = int(ks[int(np.argmin(dist[ks]))])
        if dist[k] >= INF: continue
        joined += 1
        while k >= 0 and dist[k] > 0:
            if co[k]: opened.add(k)
            k = int(prev[k])
    out = {}
    for k in opened:   # the route point: the cell's open main-part 1 m cell nearest its centre
        a, b = k % w, k // w; blk = mainb[b * C:(b + 1) * C, a * C:(a + 1) * C]; jj, ii = np.nonzero(blk)
        if not len(ii): continue
        q = int(np.argmin((ii + 0.5 - C / 2.0) ** 2 + (jj + 0.5 - C / 2.0) ** 2)); out[k] = (a * C + int(ii[q]), b * C + int(jj[q]))
    return out, len(sz), joined
_av = sys.argv[1:]; _pf = []
if "--pts" in _av: _i = _av.index("--pts"); _pf = _av[_i + 1:]; _av = _av[:_i]
lvl, outp = _av[0], _av[1]; C = int(_av[2]) if len(_av) > 2 else 4; OPEN_FRAC = float(_av[3]) if len(_av) > 3 else 0.5
def _pts(files):
    """s8t340: (x, z) of the vehicle spawns, control points, repair points and stationary guns in the given vehicles.json / guns.json files"""
    out = []
    for f in files:
        try: d = json.load(open(f))
        except (OSError, ValueError): continue
        if not isinstance(d, dict): continue
        for k in ("vehicle_spawns", "vehicle_spawns_conquest", "repair_points", "guns"):
            for e in d.get(k) or ():
                p = e.get("pos") if isinstance(e, dict) else None
                if isinstance(p, (list, tuple)) and len(p) >= 3: out.append((float(p[0]), float(p[2])))
        for p in (d.get("cps") or {}).values():
            if isinstance(p, (list, tuple)) and len(p) >= 3: out.append((float(p[0]), float(p[2])))
    return out
def find(rel):
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if os.path.relpath(os.path.join(dp, f), lvl).replace('\\', '/').lower() == rel.lower(): return os.path.join(dp, f)
    raise FileNotFoundError(rel)
h, pr, tiles, s, nx = load(find('Pathfinding/Tank0Level0Map.raw')); W = s * nx
g = np.zeros((W, W), np.uint8)
for ti, tile in enumerate(tiles):
    tz, tx = divmod(ti, nx)
    if isinstance(tile, bytes): g[tz*s:(tz+1)*s, tx*s:(tx+1)*s] = np.unpackbits(np.frombuffer(tile, np.uint8), bitorder='little').reshape(s, s)
    else: g[tz*s:(tz+1)*s, tx*s:(tx+1)*s] = 1 if tile == -1 else 0
lab, n = ndimage.label(g == 0, structure=np.ones((3, 3))); sizes = ndimage.sum(np.ones_like(lab), lab, range(1, n + 1)); big = int(np.argmax(sizes)) + 1
zz, xx = np.nonzero(lab == big)
X0 = max(0, (int(xx.min()) - 8) // C * C); Z0 = max(0, (int(zz.min()) - 8) // C * C); X1 = min(W, (int(xx.max()) + 8 + C) // C * C); Z1 = min(W, (int(zz.max()) + 8 + C) // C * C)
ws = ys = wl = None
for l in open(find('Init/Terrain.con'), encoding='latin1'):
    p = l.split()
    if len(p) >= 2 and p[0].lower() == 'geometrytemplate.worldsize': ws = float(p[1])
    if len(p) >= 2 and p[0].lower() == 'geometrytemplate.yscale': ys = float(p[1])
    if len(p) >= 2 and p[0].lower() == 'geometrytemplate.waterlevel':   # review s8t340: the sea test of the --pts points (navwater reads the same key)
        try: wl = float(p[1])
        except ValueError: pass
raw = open(find('Heightmap.raw'), 'rb').read(); nh = int(round((len(raw) // 2) ** 0.5)); H = np.frombuffer(raw, '<u2').reshape(nh, nh).astype(np.float64) * ys / 256.0
cell = ws / nh
def _sea(px, pz):
    """review s8t340: the ground at (px, pz) lies more than PTS_SEA_M under the level's water - a ship / boat spawn, no land vehicle's place"""
    if wl is None: return False
    return float(H[min(nh - 1, max(0, int(pz / cell))), min(nh - 1, max(0, int(px / cell)))]) < wl - PTS_SEA_M
# s8t340: the spawns / points / guns outside the main box; review s8t340 (FACTS [V in-memory runs over this PC's maps]: FH Omaha Charlie lists 6 spawners never
# placed, at (0, 0) - box (0,0,1184,1876) instead of (700,1140,476,736); Midway's ship spawns at x 3174-3781 made it 27x larger; the 40 m pad alone grew the
# box on 11 of 15 maps, throwing their vclear.bin away): unplaced points (x, z within 1 m of 0) and sea points are skipped, and only points OUTSIDE the main box
# grow it (+ PTS_PAD_M)
P_ = [(px, pz) for px, pz in _pts(_pf) if 0.0 <= px < W and 0.0 <= pz < W and not (abs(px) < 1.0 and abs(pz) < 1.0) and not _sea(px, pz)]
n_out = 0; MAIN = [X0, Z0, X1, Z1]   # the main component's box (brainlib/vnav.nearest_open: a point outside it is snapped onto it as before)
PO_ = [(px, pz) for px, pz in P_ if not (X0 <= px < X1 and Z0 <= pz < Z1)]
if PO_:
    n_out = len(PO_)
    X0 = max(0, min(X0, (int(min(p[0] for p in PO_)) - PTS_PAD_M) // C * C)); Z0 = max(0, min(Z0, (int(min(p[1] for p in PO_)) - PTS_PAD_M) // C * C))
    X1 = min(W // C * C, max(X1, (int(max(p[0] for p in PO_)) + PTS_PAD_M + C) // C * C)); Z1 = min(W // C * C, max(Z1, (int(max(p[1] for p in PO_)) + PTS_PAD_M + C) // C * C))
def shore_parts():
    """s8t437 SHORE PARTS (docstring): opens the dry pieces of the amphibious map the points without a tank-map cell stand on in g -> [[x, z, cells], ...]"""
    if wl is None: return []
    Q_ = [(px, pz) for px, pz in P_ if not (g[max(0, int(pz) - SHORE_R_M):int(pz) + SHORE_R_M + 1, max(0, int(px) - SHORE_R_M):int(px) + SHORE_R_M + 1] == 0).any()]
    if not Q_: return []
    am = None
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower().startswith('amphibius') and f.lower().endswith('level0map.raw') and am is None: am = os.path.join(dp, f)
    if am is None: return []
    _, _, tl, s_, nx_ = load(am); W_ = s_ * nx_; a = np.ones((W_, W_), bool)
    for ti, t in enumerate(tl):
        tz, tx = divmod(ti, nx_)
        a[tz*s_:(tz+1)*s_, tx*s_:(tx+1)*s_] = np.unpackbits(np.frombuffer(t, np.uint8), bitorder='little').reshape(s_, s_).astype(bool) if isinstance(t, bytes) else t == -1
    if W_ != W or not (~a).any(): return []
    bl, _n = ndimage.label(a, structure=np.ones((3, 3))); hole = a & (bl != int(np.argmax(np.bincount(bl.ravel())[1:])) + 1)
    try:   # s8t437: invisible ammo pads are no obstacles
        import ghostobj
        sh_ = ghostobj.solid_holes(hole, ghostobj.names(open(find('StaticObjects.con'), encoding='latin1').read())); a = a & ~(hole & ~sh_); hole = sh_
    except (OSError, ImportError): pass
    op = ~a | (hole & (ndimage.distance_transform_edt(hole) <= 1.0))   # 4 m round an object -> 3 m
    qx = (np.arange(W) + 0.5) / cell; i_ = np.clip(qx.astype(int), 0, nh - 1); i1_ = np.minimum(i_ + 1, nh - 1); f_ = (qx - i_)
    hx = H[:, i_] * (1 - f_) + H[:, i1_] * f_; hh_ = hx[i_] * (1 - f_)[:, None] + hx[i1_] * f_[:, None]
    dl, dn = ndimage.label(op & (hh_ > wl), structure=np.ones((3, 3))); out = []; done = set()
    for px, pz in Q_:
        z0_, x0_ = max(0, int(pz) - SHORE_R_M), max(0, int(px) - SHORE_R_M); b = dl[z0_:int(pz) + SHORE_R_M + 1, x0_:int(px) + SHORE_R_M + 1]; jj, ii = np.nonzero(b)
        if not len(ii): continue
        q = int(np.argmin((ii + x0_ + 0.5 - px) ** 2 + (jj + z0_ + 0.5 - pz) ** 2)); L_ = int(b[jj[q], ii[q]])
        if L_ in done: continue
        done.add(L_); m_ = dl == L_; n_ = int(m_.sum())
        if n_ < SHORE_MIN or (m_ & (g == 0)).any(): continue
        g[m_] = 0; out.append([round(px, 1), round(pz, 1), n_])
    return out
import ghostobj as _go437
SHORE = shore_parts() if _go437.shore_on() else []
fine = g[Z0:Z1, X0:X1]; FH, FW = fine.shape; w, hh = FW // C, FH // C
openfrac = (fine[:hh * C, :w * C] == 0).reshape(hh, C, w, C).mean(axis=(1, 3)); coarse = (openfrac < OPEN_FRAC).astype(np.uint8)
BR, n_parts, n_joined = bridges(coarse, (lab[Z0:Z1, X0:X1] == big)[:hh * C, :w * C], w, hh, C)   # s8t340 bridge cells (docstring)
for k_ in BR: coarse[k_ // w, k_ % w] = 0
BRL = [[int(k_), X0 + i_ + 0.5, Z0 + j_ + 0.5] for k_, (i_, j_) in sorted(BR.items())]
cx = X0 + (np.arange(w) + 0.5) * C; cz = Z0 + (np.arange(hh) + 0.5) * C
U, V = np.meshgrid(cx / cell, cz / cell); i0 = np.clip(U.astype(int), 0, nh - 1); j0 = np.clip(V.astype(int), 0, nh - 1); i1 = np.minimum(i0 + 1, nh - 1); j1 = np.minimum(j0 + 1, nh - 1)
fu, fv = U - i0, V - j0
hc = H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv
hdr = {'x0': X0, 'z0': Z0, 'cell': C, 'w': w, 'h': hh, 'fw': FW, 'fh': FH, 'open_frac': OPEN_FRAC, 'world': ws, 'yscale': ys,
       'src': 'tools/vnavgen.py (v53) Tank0Level0Map.raw main component + Heightmap.raw', 'pts_box': 1, 'pts': len(P_), 'pts_outside_main': n_out, 'main': MAIN,   # s8t340
       'bridge': BRL, 'parts_before': n_parts, 'parts_joined': n_joined, 'shore': SHORE}   # s8t340 bridge cells
hb = json.dumps(hdr).encode()
body = b'BFVN1' + struct.pack('<I', len(hb)) + hb + coarse.tobytes() + np.packbits(fine.ravel(), bitorder='little').tobytes() + hc.astype(np.float16).tobytes()
open(outp, 'wb').write(zlib.compress(body, 9))
print('shore parts', SHORE)
print('points', len(P_), 'outside the main box', n_out, '| coarse parts', n_parts, 'joined', n_joined, 'through', len(BRL), 'bridge cells')
print('box', X0, Z0, FW, FH, 'coarse', w, hh, 'open coarse', int((coarse == 0).sum()), 'of', w * hh, 'height range', round(float(hc.min()), 1), round(float(hc.max()), 1), 'bytes', os.path.getsize(outp))
