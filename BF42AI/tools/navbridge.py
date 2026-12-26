# Groove bridges [D]: link two nodes 2 grid cells apart when the cell between them only has nodes LOWER than
# both ends by > 0.15 m (a seam / groove narrower than the soldier, e.g. ramp end -> landing slab on Stalingrad1_m1, 44.21 -> 43.90
# -> 44.27), the ends pass the normal slope rule and the +0.4/+0.9/+1.4 m clearance segments are clear. Rewrites the CSR links;
# run tools\navstep.py AFTER this (it appends the STEP section). s8t441: array code, same links.
import sys, os, time, struct, zlib, pickle
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import worldnav, navgraph, fastgeo
objfile, store, hm, binf = sys.argv[1:5]; t0 = time.time()
objs, tris, owner, zones, T = worldnav.build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read()); B = fastgeo.Tris(np.asarray(tris, float))
G = navgraph.NavGraph(binf); g, n = G.g, G.n; X = np.array(G.xyz, float).reshape(n, 3); ptr, ind = np.array(G.ptr, np.int64), np.array(G.ind, np.int64); I, J = np.rint(X[:, 0] / g).astype(np.int64), np.rint(X[:, 2] / g).astype(np.int64)
src = np.repeat(np.arange(n), np.diff(ptr)); have = fastgeo.uniq(src * n + ind); col = fastgeo.Columns(I, J); Y = X[:, 1]; A_, B_ = [], []
for di, dj in ((2, 0), (0, 2)):   # v48j: square-on only (pre9a: a diagonal 'bridge' over the ramp edge led bots into the 0.31 m landing lip)
    a, b = col.find(I + di, J + dj); m = ~fastgeo.among(a * n + b, have); a, b = a[m], b[m]; m = np.abs(Y[b] - Y[a]) <= 0.10 + 1.19 * np.hypot(X[b, 0] - X[a, 0], X[b, 2] - X[a, 2]); a, b = a[m], b[m]
    mi, mj = I[a] + di // 2, J[a] + dj // 2; q, k = col.find(mi, mj); m = np.abs(Y[k] - (Y[a[q]] + Y[b[q]]) / 2) < 0.8; q, h = q[m], Y[k[m]]; low = np.minimum(Y[a], Y[b]) - 0.15
    ok = np.bincount(q, minlength=len(a)) > 0; ok &= np.bincount(q, weights=~(h < low[q]), minlength=len(a)) == 0; mh = np.full(len(a), -np.inf); np.maximum.at(mh, q, h); flat = np.zeros(len(a), bool)
    for s in (1, -1):   # v48j: a SEAM is flat along its length - a neighbour of the middle cell along the seam must be at the middle's height (+-0.05); a sloping ramp edge is not
        q, k = col.find(mi + (0 if di else s), mj + (s if di else 0)); flat[q[np.abs(Y[k] - mh[q]) < 0.05]] = True
    a, b = a[ok & flat], b[ok & flat]; m = ~B.blocked(X[a], X[b], (0.4, 0.9, 1.4)); A_.append(a[m]); B_.append(b[m])
a, b = np.concatenate(A_), np.concatenate(B_); print('bridge links added', len(a), '%.0f s' % (time.time() - t0))
e = fastgeo.uniq(np.concatenate([have, a * n + b, b * n + a])); ptr = np.r_[0, np.cumsum(np.bincount(e // n, minlength=n))] if n else np.zeros(1, int)
raw = zlib.decompress(open(binf, 'rb').read()); o = 17 + 12 * n + n
fastgeo.passing(binf).write(zlib.compress(raw[:5] + struct.pack('<ifI', n, g, len(e)) + raw[17:o] + ptr.astype('<i4').tobytes() + (e % max(n, 1)).astype('<i4').tobytes(), 1))