"""bldlinks.py (v49a, 2026-10-31, USER: buildings in the bots' pathfinding - routes through buildings, upstairs routes) - offline.
Adds THROUGH-BUILDING LINKS to a map's 2D walking map and rebuilds its walking-cost fields with them.
- doorways = nav_bld 'entry' nodes (flag 2) mapped to their open 2D cell (nav.open_k r 2); per building piece (connected nav_bld component,
  bridges excluded) the doorway cells are clustered (cells within 1 cell of each other) into PORTALS; representative node = the portal's
  entry node nearest the cluster's busiest cell.
- per portal a Dijkstra over its piece (nav_bld links, bridge nodes never entered, weight = metre x (1 + W_NC x per-node cost) - tight /
  edge / drop terms of navgraph, softened [D]) up to MAX_M; every other portal of the piece reached -> link A <-> B, cost = path metres x
  BLD_MULT (x UP_MULT when the path climbs > UP_DY above the portal floors = upstairs route) [D].
- cost fields: buildnav2 model (10/14 per step, +20/+8 near blocked cells, no corner cutting) + links as extra edges (both ways).
- output: meta['links'] = [[cellA, cellB, cost10, nodeA, nodeB, up], ...] (cell = 2D index, node = nav_bld index), metric fields copied.
usage: python3 bldlinks.py nav_stalingrad.bin nav_bld.bin out.bin"""
import sys, os, json, struct, heapq, array, math, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'brainlib')); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navio   # s8t501: walking maps, packed or not
W_NC, MAX_M, BLD_MULT, UP_MULT, UP_DY, MIN_SEP_M = 0.1, 120.0, 1.5, 1.3, 2.5, 4.0
SWIM_M = 1.4   # [V REFERENCE: a man swims from 1.44 m of water]
MAX_CELL_NODE_M = 3.0   # [D] v49c
INF = 65535
def bad_shore(l, nv, shut):
    """s8t440: link l has one end in the water and the other on a 'shut' cell of shore_walls.json"""
    k = lambda q: f"{nv.x0 + q % nv.w},{nv.z0 + q // nv.w}"; wet = lambda q: bool((nv.water is not None and nv.water[q]) or (nv.wet is not None and nv.wet[q]))
    a, b = l[0], l[1]; return (wet(a) and not wet(b) and k(b) in shut) or (wet(b) and not wet(a) and k(a) in shut)
HIGH_M, POCKET_N = 1.0, 3000   # [D]
def high_links(L, nv, G):
    """s8t440 -> {indices}: links whose end in deep water belongs to a floor more than HIGH_M over the water's surface. FACT [V Essen, log 21:45-21:47 + t440 lk3.py]:
    the link (686,1039) <-> (680,1037) starts on top of a pillar of Berlinbridge_m1, 4.4 m over the river - bots 38 and 62 swam against the pillar's side; the same
    at (660,888). 183 such links on 8 maps [V t440 bad2.py]. Men drop off there by the open walking map. A link out of a pocket (fewer than POCKET_N open cells) stays"""
    wl = (nv.meta.get("water_info") or {}).get("level"); out = set(); seen = {}
    if wl is None or nv.water is None: return out
    def pocket(c):
        if c in seen: return seen[c]
        part = {c}; st = [c]; w = nv.w
        while st and len(part) < POCKET_N:
            q = st.pop()
            for e in ((q - 1) if q % w else -1, (q + 1) if (q + 1) % w else -1, q - w, q + w):
                if 0 <= e < w * nv.h and e not in part and not nv.grid[e]: part.add(e); st.append(e)
        seen[c] = len(part) < POCKET_N; return seen[c]
    for i, l in enumerate(L):
        for c, n, o in ((l[0], l[3], l[1]), (l[1], l[4], l[0])):
            if nv.water[c] and G.p(n)[1] > wl + HIGH_M and not pocket(o) and not pocket(c): out.add(i); break
    return out
def main():
    navp, bldp, outp = sys.argv[1:4]; t0 = time.time()
    import nav as navmod, navgraph
    nv = navmod.Nav(navp); G = navgraph.NavGraph(bldp); F = G.flags; xyz = G.xyz; BR = G.bridge; NC = G.ncost
    w, h = nv.w, nv.h; ld_ = G.add_ladders(os.path.join(os.path.dirname(os.path.abspath(outp)), "ladders.json")) if hasattr(G, "add_ladders") else 0   # s8t510 LADDERLINK (rule in brainlib/navgraph.py)
    if ld_: print(f"{ld_} ladders link two floors")
    try: from brainlib import navrules as nr_
    except ImportError: import navrules as nr_
    og_ = nr_.open_ground(nv, os.path.dirname(os.path.abspath(outp)))   # s8t510 OPENLINK
    if og_: print(f"{og_} cells of ground the geometry opened count as open")
    import numpy as np   # s8t441: pieces and paths with scipy instead of one node at a time
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra
    br_ = np.frombuffer(bytes(BR), np.uint8) != 0; U_ = np.repeat(np.arange(G.n), np.diff(np.frombuffer(G.ptr, np.int32))); V_ = np.frombuffer(G.ind, np.int32).astype(np.int64); m_ = ~br_[U_] & ~br_[V_]; U_, V_ = U_[m_], V_[m_]   # (no way over a bridge node)
    nc, comp_ = connected_components(csr_matrix((np.ones(len(U_), np.int8), (U_, V_)), shape=(G.n, G.n)), directed=False); comp_[br_] = -1; nc -= int(br_.sum()); comp = comp_.tolist()
    bycomp = {}
    try:   # s8t441 DOORCHECK (tools/doorcheck.py): a way-in point behind a wall is no portal
        from brainlib import doorcells
    except ImportError: import doorcells
    dc_ = doorcells.load(os.path.dirname(os.path.abspath(outp)), G.n, print)
    for k in range(G.n):
        if not F[k] & 2 or comp[k] < 0: continue
        c = doorcells.cell(dc_, nv, k, xyz[3 * k], xyz[3 * k + 2], 2)
        if c is None: continue
        bycomp.setdefault(comp[k], {}).setdefault(c, []).append(k)
    portals = []   # (comp, rep cell, rep node, floor y)
    for ci, cells in bycomp.items():
        left = set(cells)
        while left:
            c0 = left.pop(); cl = [c0]; st = [c0]
            while st:
                c = st.pop(); cx, cz = c % w, c // w
                for ox in (-1, 0, 1):
                    for oz in (-1, 0, 1):
                        q = (cz + oz) * w + cx + ox
                        if q in left: left.discard(q); cl.append(q); st.append(q)
            rc = max(cl, key=lambda c: len(cells[c])); rx, rz = nv.x0 + rc % w + 0.5, nv.z0 + rc // w + 0.5
            ks = cells[rc] if dc_ else [k for c in cl for k in cells[c]]; rk = min(ks, key=lambda k: (xyz[3 * k] - rx) ** 2 + (xyz[3 * k + 2] - rz) ** 2)
            portals.append((ci, rc, rk, xyz[3 * rk + 1]))
    print(f"{nc} pieces, {len(portals)} portals in {len(bycomp)} pieces ({time.time() - t0:.0f} s)")
    pin = {}
    for pi, p in enumerate(portals): pin.setdefault(p[0], []).append(pi)
    links = []; nd = 0; byl_ = set()   # s8t510: the links that go over a ladder
    X_ = np.frombuffer(xyz, np.float32).reshape(-1, 3).astype(float); NC_ = np.frombuffer(NC, np.float32).astype(float); O_ = np.argsort(comp_, kind="stable"); pos = np.empty(G.n, np.int64); pos[O_] = np.arange(G.n); C0 = np.searchsorted(comp_[O_], np.arange(comp_.max() + 2) if G.n else [0])
    LN = np.sqrt(((X_[U_] - X_[V_]) ** 2).sum(1)); M_ = csr_matrix((LN * (1 + W_NC * NC_[V_]), (pos[U_], pos[V_])), shape=(G.n, G.n)); dist3 = lambda a, b: math.dist((xyz[3 * a], xyz[3 * a + 1], xyz[3 * a + 2]), (xyz[3 * b], xyz[3 * b + 1], xyz[3 * b + 2]))
    cn = lambda c, k: math.hypot(nv.x0 + c % w + 0.5 - xyz[3 * k], nv.z0 + c // w + 0.5 - xyz[3 * k + 2])
    for ci, pis in pin.items():
        if len(pis) < 2: continue
        a0, b0 = int(C0[ci]), int(C0[ci + 1]); N = b0 - a0; ip = M_.indptr[a0:b0 + 1]; S_ = csr_matrix((M_.data[ip[0]:ip[-1]], M_.indices[ip[0]:ip[-1]] - a0, ip - ip[0]), shape=(N, N)); node = O_[a0:b0]; loc = {q: int(pos[portals[q][2]]) - a0 for q in pis}; tg = np.array([loc[q] for q in pis])
        for s0 in range(0, len(pis), max(1, 6_000_000 // N)):
            todo = pis[s0:s0 + max(1, 6_000_000 // N)]; lim = MAX_M * 1.25
            while todo:
                D, P = dijkstra(S_, directed=True, indices=[loc[q] for q in todo], limit=lim, return_predecessors=True); again = []
                for r, pi in enumerate(todo):   # what a search in rising cost finds before it meets the first node more than MAX_M of walking away
                    d, par = D[r], P[r]; ok = np.isfinite(d); end = math.inf; far = ok & (d > MAX_M)
                    if far.any():   # (the cost is never less than the length) the length of every node's way: pointers doubled
                        k = np.flatnonzero(ok); ix = np.full(N, 0); ix[k] = np.arange(len(k)); q_ = par[k] < 0; up = np.where(q_, np.arange(len(k)), ix[np.maximum(par[k], 0)]); ln = np.where(q_, 0.0, np.sqrt(((X_[node[k]] - X_[node[np.where(q_, k, par[k])]]) ** 2).sum(1)))
                        while True:
                            u2 = up[up]
                            ln = ln + np.where(u2 == up, 0.0, ln[up])
                            if np.array_equal(u2, up): break
                            up = u2
                        f_ = ln > MAX_M + 1e-9; end = float(d[k][f_].min()) if f_.any() else end
                    if end == math.inf and not ok[tg].all() and not ok.all() and lim < 1e5: again.append(pi); continue
                    nd += int((d <= end).sum()); dt = d[tg]; i_ = np.flatnonzero(dt < end); src = portals[pi][2]
                    for i in i_[np.lexsort((node[tg[i_]], dt[i_]))].tolist():
                        q = pis[i]
                        if q <= pi: continue
                        u = portals[q][2]; ca, cb = portals[pi][1], portals[q][1]
                        if math.hypot(ca % w - cb % w, ca // w - cb // w) < MIN_SEP_M: continue
                        # v49c (t96t: link 82 '1 m' between cells 4+ m apart): the walk includes cell -> entry node and entry node -> cell; a portal whose node lies > MAX_CELL_NODE_M from its cell is not used
                        ea, eb = cn(ca, src), cn(cb, u)
                        if ea > MAX_CELL_NODE_M or eb > MAX_CELL_NODE_M: continue
                        y0 = max(portals[pi][3], portals[q][3]); top = y0; x = int(tg[i]); way = []
                        while x >= 0: way.append(int(node[x])); x = int(par[x])
                        way.reverse(); top = max(top, max(xyz[3 * k + 1] for k in way)); ln = 0.0
                        for a, b in zip(way, way[1:]): ln += dist3(a, b)
                        if ld_ and any((min(a, b), max(a, b)) in G.lad for a, b in zip(way, way[1:])): byl_.add((ca, cb, src, u))
                        up = 1 if top - y0 > UP_DY else 0; links.append([ca, cb, int(round((ea + ln + eb) * BLD_MULT * (UP_MULT if up else 1.0) * 10)), src, u, up])
                todo = again; lim *= 2
    # s8t440 (FACT [V Essen nav_xpack2_essen.bin + t440 np.py]: Berlin_waterwall's shell is open at the back and the terrain runs on inside it, so the building map has
    # ground at (620.5,30.2,933.3) behind a 4 m wall: links (622,932) in the river <-> (618,933) in the street, 11 of them - 'objective factory' sent bots 18, 31, 49
    # against the wall at (621.2,934.0)): a link between the water and land that no swimmer can climb to (tools/shoregen.py 'shut') is dropped [D]
    try: shut_ = json.load(open(os.path.join(os.path.dirname(os.path.abspath(outp)), "shore_walls.json"))).get("shut") or {}
    except (OSError, ValueError): shut_ = {}
    if shut_:
        # s8t510: a ladder does lead up such a bank - its links stay when the man in the water stands there (SWIM_M deep at most)
        wl_ = (nv.meta.get("water_info") or {}).get("level"); stands = lambda l: (l[0], l[1], l[3], l[4]) in byl_ and wl_ is not None and all(xyz[3 * k + 1] > wl_ - SWIM_M for k in (l[3], l[4]))
        n0_ = len(links); links = [l for l in links if not bad_shore(l, nv, shut_) or stands(l)]; print(f"{n0_ - len(links)} links between the water and a bank no swimmer can climb dropped")
    links = deck_level(links, nv, G, os.path.dirname(os.path.abspath(outp)))   # s8t454
    hi_ = high_links(links, nv, G)
    if hi_: links = [l for i, l in enumerate(links) if i not in hi_]; print(f"{len(hi_)} links that start in the water on a floor high over it dropped")
    if ld_: print(f"{sum((l[0], l[1], l[3], l[4]) in byl_ for l in links)} of {len(byl_)} links over a ladder stay")
    print(f"{len(links)} links ({sum(l[5] for l in links)} upstairs), {nd} node visits ({time.time() - t0:.0f} s)")
    data = navio.read(navp); n = struct.unpack_from('<I', data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n; sz = w * h
    grid = data[p:p + sz]; p += sz; order = meta['order']; p += 2 * sz * len(order); metric = data[p:p + 2 * sz * len(meta.get('dist_order', []))]
    if _switch("rimfield", True):   # s8t458 RIMFIELD (USER 2026-12-17 'fix the pier stuff'). FACT [V Maps/FH_Tarawa-1943, scratchpad t458 fld.py]: the work copy of the walking map has
        # 130 of the pier's 303 deck-rim cells open (the player walked the deck's edge), navrules blocks every rim cell when the brain loads the map, but these fields were made on the
        # open copy: the Pier point's field ran from the water beside the pier through a rim cell straight 'up' onto the deck - a step of 3 m, under the deck for a man at the water's
        # level. RULE [D] (build switch rimfield): deck-rim cells (deck_rim.json 'cells') are blocked in the grid the fields are made on and written with - as navrules does at load
        try:
            rim_ = (json.load(open(os.path.join(os.path.dirname(os.path.abspath(outp)), "deck_rim.json"))).get("cells") or {})
            g_ = bytearray(grid); nr_ = 0
            for k_ in rim_:
                x_, z_ = (int(v_) for v_ in k_.split(",")); c_ = (z_ - int(meta['z0'])) * w + (x_ - int(meta['x0']))
                if 0 <= x_ - int(meta['x0']) < w and 0 <= c_ < sz and not g_[c_]: g_[c_] = 1; nr_ += 1
            grid = bytes(g_); print(f"{nr_} deck-rim cells blocked for the fields (open in the work copy)")
        except (OSError, ValueError) as e_: print(f"rimfield: no deck_rim.json ({e_!r})")
    PEN = {0: 0, 1: 20, 2: 8}
    import navwater as _nw; WAT = _nw.mask_of(meta); _SW = _nw.SWIM_MULT   # v57: the swim cost survives the rebuild
    WD = _nw.wade_of(meta) or bytes(sz)   # s8t366 WADE COST (tools/navwater.py) survives it too
    dk_ = _nw.deck_cells(meta, os.path.dirname(os.path.abspath(navp))) if meta.get("wade") else set()
    if dk_ and any(WD[q] for q in dk_ if 0 <= q < sz):   # s8t366 review: deck cells (deck_rim.json, made before this step since MAPGEN 28) are no wading ground
        WD = bytearray(WD)
        for q in dk_:
            if 0 <= q < sz: WD[q] = 0
        meta["wade"] = _nw.enc(WD)
    import fastgrid as fg; out = fg.cost_fields(meta, grid, WAT, WD, [l[:3] for l in links], _SW, PEN, shut_ends=True)   # s8t441
    meta['links'] = links; meta['src'] = meta.get('src', '') + f'; v49a bldlinks: {len(links)} through-building links (BLD_MULT {BLD_MULT}, UP_MULT {UP_MULT})'
    hdr = json.dumps(meta).encode()
    with navio.create(outp) as f:
        f.write(struct.pack('<I', len(hdr))); f.write(hdr); f.write(grid)
        for o in out: f.write(o)
        f.write(metric)
    print(f"fields rebuilt with links -> {outp} ({time.time() - t0:.0f} s)")
def deck_level(links, nv, G, folder):
    """s8t454 DECKLINK (USER 2026-12-17 FH Tarawa pic 4). FACT [V bf42brain.log 00:13:09-00:13:20]: bot18 on the pier's deck (y 64.8) entered link 924 at deck cell (1405,1129) -
    its building node lies on the sand under the deck - 'fail after 0.7 s', then he stood under the pier; bots 20 / 39 / 62 the same. RULE [D]: a link end in a cell that means
    a deck (deck_rim.json 'deck' / 'tail') whose node lies DECKLINK_M or more under that surface is no way in from there - the link is dropped. Build switch decklink"""
    try: dj = json.load(open(os.path.join(folder, "deck_rim.json")))
    except (OSError, ValueError): return links
    D = {**(dj.get("deck") or {}), **(dj.get("tail") or {})}
    if not D or not _switch("decklink", True): return links
    def low(c, k):
        t = D.get(f"{nv.x0 + c % nv.w},{nv.z0 + c // nv.w}"); return t is not None and G.xyz[3 * k + 1] < t - DECKLINK_M
    out = [l for l in links if not (low(l[0], l[3]) or low(l[1], l[4]))]; print(f"{len(links) - len(out)} links that start on a deck but lead off from under it dropped")
    if _switch("underpass", True):   # s8t458 UNDERPASS (USER 2026-12-17 'Bots are still getting stuck under the pier ... fix the pier stuff')
        # FACTS [V Maps/FH_Tarawa-1943 nav_bld.bin + links, scratchpad t458 links.py / fld.py / piles.py]: 42 links (762-803) join the two water sides of the Tarawa pier THROUGH the
        # space under its deck (both building nodes at y 59.6-60.8 under the 63.8 m deck, x 1400.5 / 1408.5); that space is cut every ~7 m by cross-frames of piles and diagonal
        # braces a body passes only at a few gaps, which the 2D route does not know: the Pier point's field ran 'west water -> link 791 -> east water -> south along x 1408 under the
        # deck's edge' and men stalled at the frames (56 stops of 4 s+, 2009 s under the deck in one round). RULE [D] (build switch underpass): a link whose BOTH building nodes lie
        # UNDERPASS_M or more under a deck surface within 3 m of them, and whose middle lies under the deck, is no way through - dropped (men round the deck; a man under it leaves by the building map's own way out)
        def surf(x, z, r):   # the highest deck surface within r m of (x, z)
            best = None
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    t = D.get(f"{int(math.floor(x)) + dx},{int(math.floor(z)) + dz}")
                    if t is not None and (best is None or t > best): best = t
            return best
        def roof(x, z, y, r=0.75):   # a building-map floor UNDERPASS_M or more over (x, y, z) within r m (the deck itself - wider than the walking map's deck cells)
            gi, gj = round(x / G.g), round(z / G.g); rr = int(math.ceil(r / G.g))
            for di in range(-rr, rr + 1):
                for dj in range(-rr, rr + 1):
                    for q in G.cell.get((gi + di, gj + dj), ()):
                        if G.xyz[3 * q + 1] >= y + UNDERPASS_M and G.xyz[3 * q + 1] < y + 8.0 and deckish(G.xyz[3 * q], G.xyz[3 * q + 2]): return True
            return False
        RIM = dj.get("cells") or {}
        def deckish(x, z):   # that floor is part of a deck of the walking map (its deck / tail / rim cells within 2 m) - not a building's upper floor or roof
            for dx in range(-2, 3):
                for dz in range(-2, 3):
                    k_ = f"{int(math.floor(x)) + dx},{int(math.floor(z)) + dz}"
                    if k_ in D or k_ in RIM: return True
            return False
        def under(k):
            x, y, z = G.xyz[3 * k], G.xyz[3 * k + 1], G.xyz[3 * k + 2]; t = surf(x, z, 3); return (t is not None and y < t - UNDERPASS_M) or roof(x, z, y)
        def across(l):   # its middle lies under the deck: from one side to the other
            a_, b_ = l[3], l[4]; mx, mz = (G.xyz[3 * a_] + G.xyz[3 * b_]) / 2.0, (G.xyz[3 * a_ + 2] + G.xyz[3 * b_ + 2]) / 2.0; my = min(G.xyz[3 * a_ + 1], G.xyz[3 * b_ + 1])
            t = surf(mx, mz, 1); return (t is not None and my < t - UNDERPASS_M) or roof(mx, mz, my, 1.0)
        o2 = [l for l in out if not (under(l[3]) and under(l[4]) and across(l))]; print(f"{len(out) - len(o2)} links that run under a deck from side to side dropped"); out = o2
    return out
DECKLINK_M = 1.0   # [D] s8t454
UNDERPASS_M = 2.0   # [D] s8t458: under a deck = this far below its surface (the Tarawa pier: 3.2-4.2 m)
from bsw import switch as _switch
if __name__ == '__main__': main()
