"""droplinks.py (v49o, 2026-10-31, USER: 'unless a bot is making sure the building is empty, if it is running up the stairs of a building, it should
be doing that for a purpose i.e. taking position in one of the windows') - offline.
Removes the UPSTAIRS through-building links (meta['links'][i][5] == 1, tools/bldlinks.py) from a nav file and rebuilds its walking-cost fields
with the remaining links (same model as bldlinks/buildnav2: 10/14 per step, +20/+8 near blocked cells, no corner cutting, links both ways).
Travel then never climbs stairs; stairs are climbed only by window walks (fights, defensive / early windows, holders' window spots).
usage: python3 droplinks.py nav_stalingrad.bin out.bin"""
import sys, json, struct, heapq, array
import navio   # s8t501: walking maps, packed or not
def main():
    inp, outp = sys.argv[1:3]
    data = navio.read(inp); n = struct.unpack_from('<I', data, 0)[0]; meta = json.loads(data[4:4 + n]); p = 4 + n
    w, h, x0, z0 = meta['w'], meta['h'], meta['x0'], meta['z0']; sz = w * h
    grid = data[p:p + sz]; p += sz; order = meta['order']; p += 2 * sz * len(order); metric = data[p:p + 2 * sz * len(meta.get('dist_order', []))]
    old = meta.get('links', []); links = [l for l in old if not l[5]]
    adj = {}
    for a, b, c, na, nb_, up in links: adj.setdefault(a, []).append((b, c)); adj.setdefault(b, []).append((a, c))
    near = bytearray(sz)
    for z in range(h):
        for x in range(w):
            if grid[z*w+x]: continue
            for r in (1, 2):
                if any(not (0 <= x+ox < w and 0 <= z+oz < h) or grid[(z+oz)*w+x+ox] for oz in range(-r, r+1) for ox in range(-r, r+1) if max(abs(ox), abs(oz)) == r): near[z*w+x] = r; break
    PEN = {0: 0, 1: 20, 2: 8}; out = []
    for name in order:
        cx, cz, rad = meta['cps'][name]; d = array.array('I', [0xFFFFFFFF]) * sz; pq = []
        for z in range(int(cz-4), int(cz+5)):
            for x in range(int(cx-4), int(cx+5)):
                gx, gz = x - x0, z - z0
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
                nd2 = dd + cst + PEN[near[nn]]
                if nd2 < d[nn]: d[nn] = nd2; heapq.heappush(pq, (nd2, nn))
            for nn, c in adj.get(k, ()):
                nd2 = dd + c
                if nd2 < d[nn]: d[nn] = nd2; heapq.heappush(pq, (nd2, nn))
        out.append(array.array('H', [65535 if v == 0xFFFFFFFF else min(v, 65534) for v in d]).tobytes())
    meta['links'] = links; meta['src'] = meta.get('src', '') + f'; v49o droplinks: {len(old) - len(links)} upstairs links removed, {len(links)} kept'
    hdr = json.dumps(meta).encode()
    with navio.create(outp) as f:
        f.write(struct.pack('<I', len(hdr))); f.write(hdr); f.write(grid)
        for o in out: f.write(o)
        f.write(metric)
    print(f"{len(old)} links -> {len(links)} (removed {len(old) - len(links)} upstairs) -> {outp}")
if __name__ == '__main__': main()
