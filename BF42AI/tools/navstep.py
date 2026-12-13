# Vertical-step post-pass [D]: a link with |dy| > 0.1 is a STEP (not a ramp) when a horizontal probe at lower-node + PROBE_H toward
# the higher node hits a near-vertical collision face (|ny| < 0.3). pre4/pre5: bots stalled / fell at a 0.31 m step flight -> landing.
# Appends 'STEP' + u32 n + n x (i32 a, i32 b) to nav_bld.bin (navgraph >= v48e reads it; older readers ignore trailing data).
import sys, os, math, time, struct, zlib, pickle, collections
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import worldnav, navgraph
PROBE_H = 0.10
objfile, store, hm, binf = sys.argv[1:5]
objs, tris, owner, zones, T = worldnav.build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read())
A, B, C = tris[:, 0], tris[:, 1], tris[:, 2]; N = np.cross(B - A, C - A); N /= np.linalg.norm(N, axis=1)[:, None] + 1e-12
vert = np.abs(N[:, 1]) < 0.3; lo = tris.min(1); hi = tris.max(1); bk = collections.defaultdict(list)
for k in np.nonzero(vert)[0]:
    for i in range(int(math.floor(lo[k, 0])), int(math.floor(hi[k, 0])) + 1):
        for j in range(int(math.floor(lo[k, 2])), int(math.floor(hi[k, 2])) + 1): bk[(i, j)].append(k)
bk = {k: np.array(v) for k, v in bk.items()}
def hit(p, q):
    ks = set()
    for i in range(int(math.floor(min(p[0], q[0]))), int(math.floor(max(p[0], q[0]))) + 1):
        for j in range(int(math.floor(min(p[2], q[2]))), int(math.floor(max(p[2], q[2]))) + 1): ks.update(bk.get((i, j), ()))
    if not ks: return False
    ks = np.fromiter(ks, int); a, b, c = A[ks], B[ks], C[ks]; d = q - p; e1 = b - a; e2 = c - a; h = np.cross(d, e2); det = (e1 * h).sum(1)
    ok = np.abs(det) > 1e-9; f = np.where(ok, 1 / np.where(ok, det, 1), 0); s = p - a; u = f * (s * h).sum(1); qq = np.cross(s, e1)
    v = f * (qq * d).sum(1); t = f * (e2 * qq).sum(1)
    return bool(np.any(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4) & (t < 1 - 1e-4)))
G = navgraph.NavGraph(binf); steps = []; t0 = time.time(); cand = 0
for a in range(G.n):
    pa = G.p(a)
    for b in G.nbrs(a):
        if b <= a: continue
        pb = G.p(b)
        if abs(pb[1] - pa[1]) <= 0.10: continue
        cand += 1; l, h = (pa, pb) if pa[1] < pb[1] else (pb, pa)
        if hit(np.array([l[0], l[1] + PROBE_H, l[2]]), np.array([h[0], l[1] + PROBE_H, h[2]])): steps.append((a, b))
print('links with |dy| > 0.1:', cand, '| vertical steps:', len(steps), '%.0f s' % (time.time() - t0))
raw = zlib.decompress(open(binf, 'rb').read())
ni = struct.unpack_from('<I', raw, 13)[0]   # v53: the FILE's link count - NavGraph (v49w _steep) drops links in memory, len(G.ind) != ni (Tobruk: corrupt file)
o = 17 + 12 * G.n + G.n + 4 * (G.n + 1) + 4 * ni; raw = raw[:o]   # drop an older STEP section
raw += b'STEP' + struct.pack('<I', len(steps)) + b''.join(struct.pack('<ii', a, b) for a, b in steps)
open(binf, 'wb').write(zlib.compress(raw, 6))
