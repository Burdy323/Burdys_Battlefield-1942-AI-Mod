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
W_NC, MAX_M, BLD_MULT, UP_MULT, UP_DY, MIN_SEP_M = 0.1, 120.0, 1.5, 1.3, 2.5, 4.0
MAX_CELL_NODE_M = 3.0   # [D] v49c
INF = 65535
def main():
    navp, bldp, outp = sys.argv[1:4]; t0 = time.time()
    import nav as navmod, navgraph
    nv = navmod.Nav(navp); G = navgraph.NavGraph(bldp); F = G.flags; xyz = G.xyz; BR = G.bridge; NC = G.ncost
    w, h = nv.w, nv.h
    comp = array.array('i', [-1]) * G.n; nc = 0
    for s in range(G.n):
        if comp[s] >= 0 or BR[s]: continue
        st = [s]; comp[s] = nc
        while st:
            u = st.pop()
            for v in G.nbrs(u):
                if comp[v] < 0 and not BR[v]: comp[v] = nc; st.append(v)
        nc += 1
    bycomp = {}
    for k in range(G.n):
        if not F[k] & 2 or comp[k] < 0: continue
        c = nv.open_k(xyz[3 * k], xyz[3 * k + 2], 2)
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
            ks = [k for c in cl for k in cells[c]]; rk = min(ks, key=lambda k: (xyz[3 * k] - rx) ** 2 + (xyz[3 * k + 2] - rz) ** 2)
            portals.append((ci, rc, rk, xyz[3 * rk + 1]))
    print(f"{nc} pieces, {len(portals)} portals in {len(bycomp)} pieces ({time.time() - t0:.0f} s)")
    pin = {}
    for pi, p in enumerate(portals): pin.setdefault(p[0], []).append(pi)
    links = []; nd = 0
    for ci, pis in pin.items():
        if len(pis) < 2: continue
        targets = {portals[q][2]: q for q in pis}
        for pi in pis:
            s = portals[pi][2]; g = {s: 0.0}; m = {s: 0.0}; par = {s: -1}; pq = [(0.0, s)]; found = {}
            while pq:
                d, u = heapq.heappop(pq)
                if d > g.get(u, 1e18): continue
                if m[u] > MAX_M: break
                if u in targets and u != s: found[targets[u]] = u
                if len(found) == len(pis) - 1: break
                pu = (xyz[3 * u], xyz[3 * u + 1], xyz[3 * u + 2])
                for v in G.nbrs(u):
                    if BR[v] or comp[v] != ci: continue
                    pv = (xyz[3 * v], xyz[3 * v + 1], xyz[3 * v + 2]); L = math.dist(pu, pv); nd_ = d + L * (1 + W_NC * NC[v])
                    if nd_ < g.get(v, 1e18): g[v] = nd_; m[v] = m[u] + L; par[v] = u; heapq.heappush(pq, (nd_, v))
            nd += len(g)
            for q, u in found.items():
                if q < pi: continue
                ca, cb = portals[pi][1], portals[q][1]
                if math.hypot(ca % w - cb % w, ca // w - cb // w) < MIN_SEP_M: continue
                y0 = max(portals[pi][3], portals[q][3]); top = y0; x = u
                while x != -1: top = max(top, xyz[3 * x + 1]); x = par[x]
                up = 1 if top - y0 > UP_DY else 0
                # v49c (t96t: link 82 '1 m' between cells 4+ m apart): the walk includes cell -> entry node and entry node -> cell; a portal whose
                # node lies > MAX_CELL_NODE_M from its cell is not used
                def cn(c, k): return math.hypot(nv.x0 + c % w + 0.5 - xyz[3 * k], nv.z0 + c // w + 0.5 - xyz[3 * k + 2])
                ea, eb = cn(ca, portals[pi][2]), cn(cb, u)
                if ea > MAX_CELL_NODE_M or eb > MAX_CELL_NODE_M: continue
                c10 = int(round((ea + m[u] + eb) * BLD_MULT * (UP_MULT if up else 1.0) * 10))
                links.append([ca, cb, c10, portals[pi][2], u, up])
    print(f"{len(links)} links ({sum(l[5] for l in links)} upstairs), {nd} node visits ({time.time() - t0:.0f} s)")
    adj = {}
    for li, (a, b, c, na, nb_, up) in enumerate(links): adj.setdefault(a, []).append((b, c)); adj.setdefault(b, []).append((a, c))
    data = open(navp, 'rb').read(); n = struct.unpack_from('<I', data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n; sz = w * h
    grid = data[p:p + sz]; p += sz; order = meta['order']; p += 2 * sz * len(order); metric = data[p:p + 2 * sz * len(meta.get('dist_order', []))]
    near = bytearray(sz)
    for z in range(h):
        for x in range(w):
            if grid[z*w+x]: continue
            for r in (1, 2):
                if any(not (0 <= x+ox < w and 0 <= z+oz < h) or grid[(z+oz)*w+x+ox] for oz in range(-r, r+1) for ox in range(-r, r+1) if max(abs(ox), abs(oz)) == r): near[z*w+x] = r; break
    PEN = {0: 0, 1: 20, 2: 8}; out = []; used = 0
    import navwater as _nw; WAT = _nw.mask_of(meta); _SW = _nw.SWIM_MULT   # v57: the swim cost survives the rebuild
    WD = _nw.wade_of(meta) or bytes(sz)   # s8t366 WADE COST (tools/navwater.py) survives it too
    dk_ = _nw.deck_cells(meta, os.path.dirname(os.path.abspath(navp))) if meta.get("wade") else set()
    if dk_ and any(WD[q] for q in dk_ if 0 <= q < sz):   # s8t366 review: deck cells (deck_rim.json, made before this step since MAPGEN 28) are no wading ground
        WD = bytearray(WD)
        for q in dk_:
            if 0 <= q < sz: WD[q] = 0
        meta["wade"] = _nw.enc(WD)
    for name in order:
        cx, cz, rad = meta['cps'][name]; d = array.array('I', [0xFFFFFFFF]) * sz; pq = []
        for z in range(int(cz-4), int(cz+5)):
            for x in range(int(cx-4), int(cx+5)):
                gx, gz = x - nv.x0, z - nv.z0
                if 0 <= gx < w and 0 <= gz < h and not grid[gz*w+gx] and (x-cx)**2 + (z-cz)**2 <= 16: d[gz*w+gx] = 0; pq.append((0, gz*w+gx))
        heapq.heapify(pq)
        while pq:
            dd, k = heapq.heappop(pq)
            if dd > d[k]: continue
            gx, gz = k % w, k // w
            for ox, oz, cst in ((1,0,10),(-1,0,10),(0,1,10),(0,-1,10),(1,1,14),(1,-1,14),(-1,1,14),(-1,-1,14)):
                a, b = gx+ox, gz+oz
                if not (0 <= a < w and 0 <= b < h): continue
                nn = b*w+a
                if grid[nn] or (ox and oz and (grid[gz*w+a] or grid[b*w+gx])): continue
                nd2 = dd + (cst * _SW if WAT is not None and WAT[nn] else cst + PEN[near[nn]] + WD[nn])   # v57: deep water = swim cost (tools/navwater.py)
                if nd2 < d[nn]: d[nn] = nd2; heapq.heappush(pq, (nd2, nn))
            for nn, c in adj.get(k, ()):
                nd2 = dd + c
                if nd2 < d[nn]: d[nn] = nd2; heapq.heappush(pq, (nd2, nn)); used += 1
        out.append(array.array('H', [65535 if v == 0xFFFFFFFF else min(v, 65534) for v in d]).tobytes())
    meta['links'] = links; meta['src'] = meta.get('src', '') + f'; v49a bldlinks: {len(links)} through-building links (BLD_MULT {BLD_MULT}, UP_MULT {UP_MULT})'
    hdr = json.dumps(meta).encode()
    with open(outp, 'wb') as f:
        f.write(struct.pack('<I', len(hdr))); f.write(hdr); f.write(grid)
        for o in out: f.write(o)
        f.write(metric)
    print(f"fields rebuilt with links (link relaxations {used}) -> {outp} ({time.time() - t0:.0f} s)")
if __name__ == '__main__': main()
