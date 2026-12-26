"""v59z212 GATE LANES (USER 2026-11-29: 'the sim/map generator should know what the routes will be before they see recorded evidence of the objects
being blown up to create new routes'). For every barbed-wire coil of the level (brainlib/hazards.wires_from_static: 'barb' templates, the same list the
brain's gates come from) the walkable surface around it AFTER it is blown is sampled from the level's own geometry, with no recorded evidence:
 - zone = the coil's footprint + LANE_SIDE_M across / LANE_END_M along, every static object's soldier collision mesh in it (worldnav: full yaw / pitch /
   roll - rotm's convention FACT [V session scratchpad rot_test.py, 7 FH Omaha replays 2026-11-29]: of 10221 on-foot samples inside the footprints of
   the 27 tilted rocks, 1 lies inside a rock with Ry.Rx(+pitch).Rz(+roll), 13-41 with the other signs / order, 65-148 with the axes swapped, 245 untilted;
   217 samples stand on a rock surface) EXCEPT barbed wire (the blown coil is gone; live coils and the wreck's strips are the brain's hazards);
 - worldnav.Zone.graph (0.25 m standable samples: heightmap + up-facing triangles with head room, links by step / slope / body-height rays);
 - flood from the samples in the blast gap (the coil's footprint; a template with a known wreck keeps its wreck strips, brainlib/breach
   WIRE_WRECK_FP, the gap between them is the way);
 - per world 1 m cell (x, z): reach = share of its 16 sample points with a node the flood reached, ground = share with a terrain node (no object
   over head). open = reach >= REACH_OPEN and the centre sample + its 4 neighbours reached (a soldier fits at the centre: FACT [V gl_eval.py]
   rock-lip cell (865,1161), 3 learned stuck events, reach 0.44-0.55 - its centre is the lip); rock = not open and a static object takes part of
   the cell (ground < GROUND_FULL: a body, a face, an overhang over the terrain - a not-open cell of bare terrain is a slope, the walking map's
   business). Written: the cells within OUT_SIDE_M / OUT_END_M of the footprint.
   [U] a building whose floor is a mesh and whose door lies outside the zone reads as rock (the brain only walls cells open as built).
Output Maps/<level>/gate_lanes.json {"_ver", "_source", "coils": [{"c": [x, z], "y", "tpl", "open": [[x, z], ...], "rock": [[x, z], ...],
"nodes", "reached", "tris"}]}; brainlib/breach.py opens the open cells of a gate coil when it is blown (walk evidence only adds cells), the sim
(tools/sim/fakedll.py) walls the rock cells and opens the open cells when the coil goes.
v59z218 (USER 2026-11-30 Omaha: 'Left flank had a huge bottleneck around this rock and bots were not able to pass' and 'Make sure that these pathfinding
findings are built into the map generator'): per coil also the LANES across it as if blown - through the gap and through the wreck's wire, which hurts
(~4.6 health a second, FACT [V replay_20261130-230234]: 5 health median, no slower than the gap) but stops nobody - each with its ways out on both
sides bending round rocks, and "width" / "width_gap" = how many men can walk across side by side with / without the wire cells (1 for the Omaha
flank gap: the queue of 2026-11-30). brainlib/breach.py reads them (gate_lanes_of) and checks every cell on the live map
usage: python gatelanes.py staticobjects.con colstore.pkl heightmap.raw out.json [--only x,z] [--map] [--nav nav_<level>_nolinks.bin]"""
import sys, os, math, json, time, pickle, collections
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
import tplres, worldnav
import navio   # s8t501: walking maps, packed or not
from brainlib.hazards import wires_from_static
from brainlib.breach import wreck_strips, WRECK_GAP_GROW_M   # v59z221: the strips as the coil lies (pitch / roll)
GL_VER = 2   # v59z218: 2 = lanes / width / width_gap per coil (+ the walking map as built)
LANE_SIDE_M, LANE_END_M = 7.0, 3.0      # [D] zone beyond the footprint across / along the coil (the brain's lane is GATE_LANE_M 4.5 / 1.0 inside it)
OBJ_PAD_M = 12.0                        # [D] objects whose position lies this far outside the zone still count (big meshes reach in)
REACH_OPEN, GROUND_FULL = 0.5, 0.99    # [D] shares of a cell's 16 samples (0.25 m raster)
OUT_SIDE_M, OUT_END_M = 5.0, 1.5        # [D] cells written: centre within this off the footprint across / along (the brain's lane is 4.5 / 1.0)
def is_wire(t): return "barb" in t.lower()
def local(w, x, z):
    dx, dz = x - w[0], z - w[1]; return w[2] * dx - w[3] * dz, w[3] * dx + w[2] * dz
def tris_near(objs, colstore, box):
    x0, z0, x1, z1 = box; out = []
    for o in objs:
        px, _, pz = o["pos"]
        if is_wire(o["t"]) or not (x0 - OBJ_PAD_M <= px <= x1 + OBJ_PAD_M and z0 - OBJ_PAD_M <= pz <= z1 + OBJ_PAD_M): continue
        R = worldnav.rotm(*o["rot"]) @ np.diag(o["scale"]); P = np.array(o["pos"])
        for f, off, rot, coll in tplres.meshes(o["t"]):
            if coll != "1" or f not in colstore or not colstore[f] or isinstance(off[0], str): continue
            V, F, _ = colstore[f][-1]
            if len(V) == 0 or len(F) == 0: continue   # s8t450 (Tarawa build 2026-12-15: 'matmul: Input operand 1 has a mismatch in its core dimension 0' killed worldnav / vclear / wayout / shoregen -> no deck rim for the pier): a collision mesh without vertices or faces adds nothing
            L = np.array([v[:3] for v in V]); Rk = worldnav.rotm(*rot) if rot != (0, 0, 0) else np.eye(3)
            W = (R @ (Rk @ L.T + np.array(off)[:, None])).T + P
            t = W[np.array([f_[:3] for f_ in F])]
            lo, hi = t.min(1), t.max(1); sel = (hi[:, 0] >= x0) & (lo[:, 0] <= x1) & (hi[:, 2] >= z0) & (lo[:, 2] <= z1)
            if sel.any(): out.append(t[sel])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))
WIDTH_CAP = 6   # [D] 'wide enough': six abreast and more are not counted further (Omaha's 141 coils took 238 s uncapped, 71 s without the width)
def max_lanes(cells, src, dst):
    """v59z218: the most men that can walk side by side from any cell of src to any cell of dst (8 neighbours, no corner cutting): the number of
    vertex-disjoint paths = max flow with one unit per cell (Edmonds-Karp on the split graph; small graphs, flows of a few units)"""
    cells = set(cells); src, dst = set(src) & cells, set(dst) & cells
    if not src or not dst: return 0
    cap = collections.defaultdict(dict)
    def edge(u, v, c): cap[u][v] = cap[u].get(v, 0) + c; cap[v].setdefault(u, 0)
    for c in cells:
        edge((c, 0), (c, 1), 1)
        for ox in (-1, 0, 1):
            for oz in (-1, 0, 1):
                d = (c[0] + ox, c[1] + oz)
                if (ox or oz) and d in cells and not (ox and oz and ((c[0] + ox, c[1]) not in cells or (c[0], c[1] + oz) not in cells)): edge((c, 1), (d, 0), 1)
    for c in src: edge("S", (c, 0), 1)
    for c in dst: edge((c, 1), "T", 1)
    n = 0
    while n < WIDTH_CAP:
        par = {"S": None}; q = collections.deque(["S"])
        while q and "T" not in par:
            u = q.popleft()
            for v, c in cap[u].items():
                if c > 0 and v not in par: par[v] = u; q.append(v)
        if "T" not in par: return n
        v = "T"
        while par[v] is not None: u = par[v]; cap[u][v] -= 1; cap[v][u] += 1; v = u
        n += 1
    return n
def ways(w, opset, base_open, strips, gap_cells=()):
    """v59z218 the lanes across the coil w as if blown (the gap and its wreck's wire): [{"lz", "c" [x, z], "wire", "a" [[x, z]..], "b" [..]}], width with /
    without the wire cells. opset = geometry-open 1 m cells (x, z) round the coil; base_open = open as built in the walking map (None = not known)"""
    fp = w[4]; gap = None
    ss = sorted(strips, key=lambda r: r[2]); gaps = [(a_[3], b_[2]) for a_, b_ in zip(ss, ss[1:]) if b_[2] > a_[3]] if ss else [(fp[2], fp[3])]
    inside = {c for c in opset if base_open is None or c in base_open} | {c for c in gap_cells if base_open is None or c in base_open}   # the blast hole's own cells stay open (brainlib/breach: 113 of 148 crossers of 2026-11-30 used (866,1160), part rock)
    wires_ = {c for c in inside if fp[0] <= local(w, c[0] + 0.5, c[1] + 0.5)[0] <= fp[1]
              and not any(g0 - WRECK_GAP_GROW_M <= local(w, c[0] + 0.5, c[1] + 0.5)[1] <= g1 + WRECK_GAP_GROW_M for g0, g1 in gaps)}
    if not strips: wires_ = set()
    best = {}
    for c in inside:
        lx, lz = local(w, c[0] + 0.5, c[1] + 0.5)
        if abs(lx) > 1.1 or not fp[2] - 0.5 <= lz <= fp[3] + 0.5: continue
        q = int(math.floor(lz))
        if q not in best or abs(lx) < abs(best[q][1]): best[q] = (c, lx, lz)
    def way(c0, sg):
        prev = {c0: None}; q = [c0]
        for _ in range(14):
            nx = []
            for c in q:
                for ox in (-1, 0, 1):
                    for oz in (-1, 0, 1):
                        d = (c[0] + ox, c[1] + oz)
                        if (not ox and not oz) or d not in inside or d in prev or (ox and oz and ((c[0] + ox, c[1]) not in inside or (c[0], c[1] + oz) not in inside)): continue
                        prev[d] = c; nx.append(d); lx, lz = local(w, d[0] + 0.5, d[1] + 0.5)
                        if lx * sg >= 1.8 and abs(lz) < 7.0:
                            out = []
                            while d is not None: out.append([d[0], d[1]]); d = prev[d]
                            return out[::-1]
            q = nx
            if not q: break
        return None
    lanes = []
    for q in sorted(best, reverse=True):
        c, lx, lz = best[q]; a_, b_ = way(c, -1), way(c, 1)
        if a_ and b_: lanes.append(dict(lz=round(lz, 2), c=[c[0], c[1]], wire=c in wires_, a=a_, b=b_))
    side = lambda sg: {c for c in inside if local(w, c[0] + 0.5, c[1] + 0.5)[0] * sg >= fp[1] + 2.0 and abs(local(w, c[0] + 0.5, c[1] + 0.5)[1]) < 7.0}
    width = max_lanes(inside, side(-1), side(1)); wgap = max_lanes(inside - wires_, side(-1), side(1))
    return lanes, width, wgap
def lane(w, objs, colstore, T, base_open=None):
    fp = w[4]; corners = [(fp[0] - LANE_SIDE_M, fp[2] - LANE_END_M), (fp[1] + LANE_SIDE_M, fp[2] - LANE_END_M), (fp[0] - LANE_SIDE_M, fp[3] + LANE_END_M), (fp[1] + LANE_SIDE_M, fp[3] + LANE_END_M)]
    wc = [(w[0] + w[2] * lx + w[3] * lz, w[1] - w[3] * lx + w[2] * lz) for lx, lz in corners]
    box = (math.floor(min(p[0] for p in wc)), math.floor(min(p[1] for p in wc)), math.ceil(max(p[0] for p in wc)), math.ceil(max(p[1] for p in wc)))
    tris = tris_near(objs, colstore, box)
    if len(tris): Z = worldnav.Zone(tris, list(box), T); nodes, adj = Z.graph()
    else:   # bare ground: terrain samples only (Zone needs triangles)
        nodes = []; adj = collections.defaultdict(set); cell_ = {}
        for i, x in enumerate(np.arange(box[0], box[2], worldnav.GRID)):
            for j, z in enumerate(np.arange(box[1], box[3], worldnav.GRID)): cell_[(i, j)] = len(nodes); nodes.append((float(x), T.y(x, z), float(z), 1))
        for (i, j), k in cell_.items():
            for di, dj in ((1, 0), (0, 1), (1, 1), (1, -1)):
                m = cell_.get((i + di, j + dj))
                if m is not None and abs(nodes[m][1] - nodes[k][1]) <= worldnav.STEP0 + math.hypot(nodes[m][0] - nodes[k][0], nodes[m][2] - nodes[k][2]) * worldnav.SLOPE: adj[k].add(m); adj[m].add(k)
    strips = sorted(wreck_strips(w), key=lambda r: r[2])
    gaps = [(a[3], b[2]) for a, b in zip(strips, strips[1:]) if b[2] > a[3]] if strips else [(fp[2], fp[3])]
    seeds = []
    for k, (x, y, z, g) in enumerate(nodes):
        lx, lz = local(w, x, z)
        if fp[0] <= lx <= fp[1] and any(g0 - WRECK_GAP_GROW_M <= lz <= g1 + WRECK_GAP_GROW_M for g0, g1 in gaps) and abs(y - T.y(x, z)) < 0.6: seeds.append(k)
    seen = set(seeds); st = list(seeds)
    while st:
        u = st.pop()
        for v in adj.get(u, ()):
            if v not in seen: seen.add(v); st.append(v)
    pts = collections.defaultdict(set); reach = collections.defaultdict(set); gnd = collections.defaultdict(set)
    for k, (x, y, z, g) in enumerate(nodes):
        c = (math.floor(x + 1e-6), math.floor(z + 1e-6)); p = (round(x / worldnav.GRID), round(z / worldnav.GRID)); pts[c].add(p)
        if k in seen: reach[c].add(p)
        if g == 1: gnd[c].add(p)
    n_ = (1.0 / worldnav.GRID) ** 2; op = []; rk = []; cells = {}; q = int(round(1.0 / worldnav.GRID))
    for c in sorted(set(pts) | {(x, z) for x in range(box[0], box[2]) for z in range(box[1], box[3])}):
        r_, g_ = len(reach.get(c, ())) / n_, len(gnd.get(c, ())) / n_; cells[c] = (r_, g_)
        mx, mz = c[0] * q + q // 2, c[1] * q + q // 2   # the cell centre and its 4 neighbours one sample out: a body (0.29 m) standing at the centre
        core = all(p in reach.get(c, ()) for p in ((mx, mz), (mx - 1, mz), (mx + 1, mz), (mx, mz - 1), (mx, mz + 1)))
        lx, lz = local(w, c[0] + 0.5, c[1] + 0.5)
        if not (fp[0] - OUT_SIDE_M <= lx <= fp[1] + OUT_SIDE_M and fp[2] - OUT_END_M <= lz <= fp[3] + OUT_END_M): continue
        if r_ >= REACH_OPEN and core: op.append(list(c))
        elif g_ < GROUND_FULL: rk.append(list(c))
    gapc_ = set(); lx_ = fp[0] - 0.3   # the cells the coil touches whose centre lies in the hole (breach._coil_cells, WRECK_GAP_GROW_M)
    while lx_ <= fp[1] + 0.3 + 1e-6:
        lz_ = fp[2] - 0.3
        while lz_ <= fp[3] + 0.3 + 1e-6:
            c_ = (math.floor(w[0] + w[2] * lx_ + w[3] * lz_), math.floor(w[1] - w[3] * lx_ + w[2] * lz_)); czl_ = local(w, c_[0] + 0.5, c_[1] + 0.5)[1]
            if any(g0 - WRECK_GAP_GROW_M <= czl_ <= g1 + WRECK_GAP_GROW_M for g0, g1 in gaps): gapc_.add((int(c_[0]), int(c_[1])))
            lz_ += 0.25
        lx_ += 0.25
    lanes_, wd_, wg_ = ways(w, {tuple(c) for c in op}, base_open, wreck_strips(w), gapc_)
    return dict(c=[round(w[0], 2), round(w[1], 2)], y=round(w[6], 2) if len(w) > 6 else None, tpl=w[5], open=op, rock=rk, nodes=len(nodes), reached=len(seen), seeds=len(seeds),
                tris=int(len(tris)), box=list(box), lanes=lanes_, width=wd_, width_gap=wg_), cells
if __name__ == "__main__":
    a = [v for v in sys.argv[1:] if not v.startswith("--")]; so, store, hm, out = a[:4]
    only = None
    if "--only" in sys.argv: only = tuple(float(v) for v in sys.argv[sys.argv.index("--only") + 1].split(","))
    t0 = time.time(); text = open(so, encoding="latin1").read(); objs = worldnav.objects(so); colstore = pickle.load(open(store, "rb"))
    T = worldnav.Terrain(open(hm, "rb").read()); base_open = None
    if "--nav" in sys.argv:
        import struct
        with navio.opened(sys.argv[sys.argv.index("--nav") + 1]) as fh: n_ = struct.unpack("<I", fh.read(4))[0]; m_ = json.loads(fh.read(n_)); gr_ = fh.read(m_["w"] * m_["h"])
        class _Open:   # (x, z) in open as built, without building a set of the whole map
            def __contains__(self, c):
                gx, gz = c[0] - int(m_["x0"]), c[1] - int(m_["z0"])
                return 0 <= gx < m_["w"] and 0 <= gz < m_["h"] and not gr_[gz * m_["w"] + gx]
        base_open = _Open()
    wires = [w for w in wires_from_static(text) if "fence" not in w[5]]
    print(f"objects {len(objs)} wire coils {len(wires)} (rocks with pitch / roll: {sum(1 for o in objs if (abs(o['rot'][1]) > 0.5 or abs(o['rot'][2]) > 0.5) and any(s in o['t'].lower() for s in ('stone', 'rock')))})", flush=True)
    res = []
    for wi, w in enumerate(wires):
        if only and math.hypot(w[0] - only[0], w[1] - only[1]) > 1.0: continue
        t1 = time.time(); r, cells = lane(w, objs, colstore, T, base_open); res.append(r)
        print(f"coil {wi} {w[5]} at ({w[0]:.1f},{w[1]:.1f}): tris {r['tris']} nodes {r['nodes']} seeds {r['seeds']} reached {r['reached']} -> open {len(r['open'])} rock {len(r['rock'])} cells, lanes {len(r['lanes'])} (width {r['width']}, gap only {r['width_gap']}) {time.time() - t1:.1f} s", flush=True)
        if "--map" in sys.argv:
            b = r["box"]
            for z in range(b[3] - 1, b[1] - 1, -1):
                print(f"   z {z} " + " ".join(("O" if cells.get((x, z), (0, 0))[0] >= REACH_OPEN else "#" if [x, z] in r["rock"] else "." if cells.get((x, z), (0, 0))[0] > 0 else "-") + f"{int(cells.get((x, z), (0, 0))[0] * 9):d}{int(cells.get((x, z), (0, 0))[1] * 9):d}" for x in range(b[0], b[2])))
            print("   x from", b[0])
    if not only or "--write" in sys.argv:
        json.dump({"_ver": GL_VER, "_source": "tools/gatelanes.py (v59z212) from the level's StaticObjects + collision meshes + heightmap", "coils": res}, open(out, "w"))
        print(f"wrote {out}: {len(res)} coils, {sum(len(r['open']) for r in res)} open / {sum(len(r['rock']) for r in res)} rock cells in {time.time() - t0:.0f} s")
