"""navlearn.py (v48x, 2026-10-31, USER: learn walls the 2D walking map misses) - bake learned blocked cells into a map's nav file.
Input: Maps/<Level>/nav_<level>.bin + Maps/<Level>/learned_blocks.json (written by the brain, nav.save_learned: 'x,z' world 1 m cell -> stuck events).
Cells with >= MIN_EVENTS events are set blocked; the walking-COST fields (steering) are rebuilt with buildnav2.py's model (seed = open cells within
4 m of each control point centre, 10/14 per step, +20 / +8 near blocked cells, no corner cutting). Metric 'dist_order' fields are copied unchanged
(objective picking only; slightly stale next to new blocks - [D]). The input is kept as nav_<level>_prelearn.bin (first run only).
usage: python3 navlearn.py nav_stalingrad.bin learned_blocks.json out.bin [min_events]"""
import sys, json, struct, heapq, array
import navio   # s8t501: walking maps, packed or not
MIN_EVENTS = 2   # [D] one stuck event can be another soldier / a vehicle; two independent events = a wall
def main():
    src, lj, dst = sys.argv[1:4]; mn = int(sys.argv[4]) if len(sys.argv) > 4 else MIN_EVENTS
    data = navio.read(src); n = struct.unpack_from('<I', data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n
    X0, Z0, w, hh = meta['x0'], meta['z0'], meta['w'], meta['h']; sz = w * hh
    grid = bytearray(data[p:p + sz]); p += sz
    order = meta['order']; p += 2 * sz * len(order)                    # old cost fields (rebuilt)
    metric = data[p:p + 2 * sz * len(meta.get('dist_order', []))]
    # v59z72: one rule with brainlib/navauto.py (brainlib/navrules.py): learned blocks win; a cell blocked on the map as first built (= the
    # source file of this bake) opens only as walked + rays clear, or as a jump cell
    import os as _os
    sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
    from brainlib import navrules
    ev = navrules.evidence(_os.path.dirname(lj)); cells = ev['learned']
    want, _soft, cnt = navrules.plan(bytes(grid), X0, Z0, w, hh, ev, mn); added = opened = 0
    for k, v in want.items():
        if v and not grid[k]: grid[k] = 1; added += 1
        elif not v and grid[k]: grid[k] = 0; opened += 1
    near = bytearray(sz)
    for z in range(hh):
        for x in range(w):
            if grid[z*w+x]: continue
            for r in (1, 2):
                if any(not (0 <= x+ox < w and 0 <= z+oz < hh) or grid[(z+oz)*w+x+ox]
                       for oz in range(-r, r+1) for ox in range(-r, r+1) if max(abs(ox), abs(oz)) == r): near[z*w+x] = r; break
    PEN = {0: 0, 1: 20, 2: 8}; out = []
    import navwater as _nw; WAT = _nw.mask_of(meta); _SW = _nw.SWIM_MULT   # v57
    WD = _nw.wade_of(meta) or bytes(sz)   # s8t366 WADE COST (tools/navwater.py) survives the bake
    adj = {}   # v49a: through-building links (tools/bldlinks.py) stay part of the cost fields
    for l in meta.get('links', []): adj.setdefault(l[0], []).append((l[1], l[2])); adj.setdefault(l[1], []).append((l[0], l[2]))
    for name in order:
        cx, cz, rad = meta['cps'][name]; d = array.array('I', [0xFFFFFFFF]) * sz; pq = []
        for z in range(int(cz-4), int(cz+5)):
            for x in range(int(cx-4), int(cx+5)):
                gx, gz = x - X0, z - Z0
                if 0 <= gx < w and 0 <= gz < hh and not grid[gz*w+gx] and (x-cx)**2 + (z-cz)**2 <= 16: d[gz*w+gx] = 0; pq.append((0, gz*w+gx))
        heapq.heapify(pq)
        while pq:
            dd, k = heapq.heappop(pq)
            if dd > d[k]: continue
            gx, gz = k % w, k // w
            for ox, oz, cst in ((1,0,10),(-1,0,10),(0,1,10),(0,-1,10),(1,1,14),(1,-1,14),(-1,1,14),(-1,-1,14)):
                a, b = gx+ox, gz+oz
                if not (0 <= a < w and 0 <= b < hh): continue
                nn = b*w+a
                if grid[nn] or (ox and oz and (grid[gz*w+a] or grid[b*w+gx])): continue
                nd = dd + (cst * _SW if WAT is not None and WAT[nn] else cst + PEN[near[nn]] + WD[nn])   # v57: deep water = swim cost (tools/navwater.py)
                if nd < d[nn]: d[nn] = nd; heapq.heappush(pq, (nd, nn))
            for nn, c in adj.get(k, ()):
                if grid[nn]: continue
                if dd + c < d[nn]: d[nn] = dd + c; heapq.heappush(pq, (dd + c, nn))
        out.append(array.array('H', [65535 if v == 0xFFFFFFFF else min(v, 65534) for v in d]).tobytes())
    meta['src'] = meta.get('src', '') + f'; v48x navlearn: +{added} learned blocked cells (>= {mn} stuck events), v59z72 {opened} cells opened (walked + rays clear / jump cells)'
    meta['learned'] = meta.get('learned', 0) + added
    hdr = json.dumps(meta).encode()
    with navio.create(dst) as f:
        f.write(struct.pack('<I', len(hdr))); f.write(hdr); f.write(bytes(grid))
        for o in out: f.write(o)
        f.write(metric)
    print(f"{added} cells blocked (of {len(cells)} learned, threshold {mn}), {opened} cells opened (walked + rays clear / jump cells) -> {dst}")
if __name__ == '__main__': main()
