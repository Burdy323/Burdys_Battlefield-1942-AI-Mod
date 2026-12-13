# Body-clearance post-pass [D]: node flag 32 = some collision triangle closer than BODY_R to the soldier's axis at knee/waist/chest
# height above the node (soldier half width 0.29 m, REFERENCE 3.3). Reads nav_bld.bin, rewrites it with the flag.
import sys, os, math, time, struct, zlib, array, pickle, collections
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import worldnav, navgraph
BODY_R = 0.30; HS = (0.5, 1.0, 1.5)
def closest_pt(p, A, B, C):
    """Ericson closest point on triangles (vectorized) -> distances."""
    ab, ac, ap = B - A, C - A, p - A; d1 = (ab * ap).sum(1); d2 = (ac * ap).sum(1)
    bp = p - B; d3 = (ab * bp).sum(1); d4 = (ac * bp).sum(1); cp = p - C; d5 = (ab * cp).sum(1); d6 = (ac * cp).sum(1)
    va = d3 * d6 - d5 * d4; vb = d5 * d2 - d1 * d6; vc = d1 * d4 - d3 * d2
    den = va + vb + vc; den = np.where(np.abs(den) < 1e-12, 1e-12, den); v = vb / den; w = vc / den
    res = A + ab * v[:, None] + ac * w[:, None]
    def put(m, val):
        nonlocal res; res = np.where(m[:, None], val, res)
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0); t = d1 / np.where(np.abs(d1 - d3) < 1e-12, 1e-12, d1 - d3); put(m, A + ab * t[:, None])
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0); t = d2 / np.where(np.abs(d2 - d6) < 1e-12, 1e-12, d2 - d6); put(m, A + ac * t[:, None])
    m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0); t = (d4 - d3) / np.where(np.abs((d4 - d3) + (d5 - d6)) < 1e-12, 1e-12, (d4 - d3) + (d5 - d6)); put(m, B + (C - B) * t[:, None])
    put((d1 <= 0) & (d2 <= 0), A); put((d3 >= 0) & (d4 <= d3), B); put((d6 >= 0) & (d5 <= d6), C)
    return np.linalg.norm(res - p, axis=1)
objfile, store, hm, binf = sys.argv[1:5]
objs, tris, owner, zones, T = worldnav.build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read())
lo = tris.min(1); hi = tris.max(1); bk = collections.defaultdict(list)
for k in range(len(tris)):
    for i in range(int(math.floor(lo[k, 0] - BODY_R)), int(math.floor(hi[k, 0] + BODY_R)) + 1):
        for j in range(int(math.floor(lo[k, 2] - BODY_R)), int(math.floor(hi[k, 2] + BODY_R)) + 1): bk[(i, j)].append(k)
bk = {k: np.array(v) for k, v in bk.items()}
G = navgraph.NavGraph(binf); flags = bytearray(G.flags); n32 = 0; t0 = time.time()
for k in range(G.n):
    x, y, z = G.p(k); ks = bk.get((int(math.floor(x)), int(math.floor(z))))
    if ks is None: continue
    sel = ks[(lo[ks, 1] < y + max(HS) + BODY_R) & (hi[ks, 1] > y + min(HS) - BODY_R)]
    if not len(sel): continue
    A, B, C = tris[sel, 0], tris[sel, 1], tris[sel, 2]
    if any((closest_pt(np.array([x, y + h, z]), A, B, C) < BODY_R).any() for h in HS): flags[k] |= 32; n32 += 1
print('nodes', G.n, 'body-tight (flag 32)', n32, '%.0f s' % (time.time() - t0))
raw = zlib.decompress(open(binf, 'rb').read()); n = G.n; off = 17 + 12 * n
raw = raw[:off] + bytes(flags) + raw[off + n:]; open(binf, 'wb').write(zlib.compress(raw, 6))
