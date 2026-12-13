# Groove bridges [D]: link two nodes 2 grid cells apart (straight or diagonal) when the cell between them only has nodes LOWER than
# both ends by > 0.15 m (a seam / groove narrower than the soldier, e.g. ramp end -> landing slab on Stalingrad1_m1, 44.21 -> 43.90
# -> 44.27), the ends pass the normal slope rule and the +0.4/+0.9/+1.4 m clearance segments are clear. Rewrites the CSR links;
# run tools\navstep.py AFTER this (it appends the STEP section).
import sys, os, math, time, struct, zlib, pickle, collections
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import worldnav, navgraph
objfile, store, hm, binf = sys.argv[1:5]
objs, tris, owner, zones, T = worldnav.build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read())
A, B, C = tris[:, 0], tris[:, 1], tris[:, 2]; lo = tris.min(1); hi = tris.max(1); bk = collections.defaultdict(list)
for k in range(len(tris)):
    for i in range(int(math.floor(lo[k, 0])), int(math.floor(hi[k, 0])) + 1):
        for j in range(int(math.floor(lo[k, 2])), int(math.floor(hi[k, 2])) + 1): bk[(i, j)].append(k)
bk = {k: np.array(v) for k, v in bk.items()}
def blocked(p, q):
    ks = set()
    for i in range(int(math.floor(min(p[0], q[0]))), int(math.floor(max(p[0], q[0]))) + 1):
        for j in range(int(math.floor(min(p[2], q[2]))), int(math.floor(max(p[2], q[2]))) + 1): ks.update(bk.get((i, j), ()))
    if not ks: return False
    ks = np.fromiter(ks, int); a, b, c = A[ks], B[ks], C[ks]; d = q - p; e1 = b - a; e2 = c - a; h = np.cross(d, e2); det = (e1 * h).sum(1)
    ok = np.abs(det) > 1e-9; f = np.where(ok, 1 / np.where(ok, det, 1), 0); s = p - a; u = f * (s * h).sum(1); qq = np.cross(s, e1)
    v = f * (qq * d).sum(1); t = f * (e2 * qq).sum(1)
    return bool(np.any(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4) & (t < 1 - 1e-4)))
G = navgraph.NavGraph(binf); g = G.g; adj = [set(G.nbrs(k)) for k in range(G.n)]; add = 0; t0 = time.time()
for a in range(G.n):
    x, y, z = G.p(a); i0, j0 = round(x / g), round(z / g)
    for di, dj in ((2, 0), (0, 2)):   # v48j: square-on only (pre9a: a diagonal 'bridge' over the ramp edge led bots into the 0.31 m landing lip)
        mid = G.cell.get((i0 + di // 2, j0 + dj // 2), ())
        for b in G.cell.get((i0 + di, j0 + dj), ()):
            if b in adj[a]: continue
            x2, y2, z2 = G.p(b); L = math.hypot(x2 - x, z2 - z)
            if abs(y2 - y) > 0.10 + 1.19 * L: continue
            near = [G.p(m)[1] for m in mid if abs(G.p(m)[1] - (y + y2) / 2) < 0.8]
            if not near or not all(h < min(y, y2) - 0.15 for h in near): continue
            mh = max(near); pi_, pj_ = (0, 1) if di else (1, 0)   # v48j: a SEAM is flat along its length - a neighbour of the middle cell along
            mi, mj = i0 + di // 2, j0 + dj // 2                    # the seam must be at the middle's height (+-0.05); a sloping ramp edge is not
            if not any(abs(G.p(m)[1] - mh) < 0.05 for d in (1, -1) for m in G.cell.get((mi + pi_ * d, mj + pj_ * d), ())): continue
            if any(blocked(np.array([x, y + hh, z]), np.array([x2, y2 + hh, z2])) for hh in (0.4, 0.9, 1.4)): continue
            adj[a].add(b); adj[b].add(a); add += 1
print('bridge links added', add, '%.0f s' % (time.time() - t0))
raw = zlib.decompress(open(binf, 'rb').read()); n = G.n; o = 17 + 12 * n + n
ptr = [0]; ind = []
for k in range(n): ind += sorted(adj[k]); ptr.append(len(ind))
import array
out = raw[:5] + struct.pack('<ifI', n, g, len(ind)) + raw[17:o] + array.array('i', ptr).tobytes() + array.array('i', ind).tobytes()
open(binf, 'wb').write(zlib.compress(out, 6))
