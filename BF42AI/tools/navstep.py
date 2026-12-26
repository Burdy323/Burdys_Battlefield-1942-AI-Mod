# Vertical-step post-pass [D]: a link with |dy| > 0.1 is a STEP (not a ramp) when a horizontal probe at lower-node + PROBE_H toward
# the higher node hits a near-vertical collision face (|ny| < 0.3). pre4/pre5: bots stalled / fell at a 0.31 m step flight -> landing.
# Appends 'STEP' + u32 n + n x (i32 a, i32 b) to nav_bld.bin (navgraph >= v48e reads it; older readers ignore trailing data). s8t441: array code, same steps.
import sys, os, time, struct, zlib, pickle
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import worldnav, navgraph, fastgeo
PROBE_H = 0.10
objfile, store, hm, binf = sys.argv[1:5]; t0 = time.time()
objs, tris, owner, zones, T = worldnav.build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read()); tris = np.asarray(tris, float)
A, B, C = tris[:, 0], tris[:, 1], tris[:, 2]; N = np.cross(B - A, C - A); N /= np.linalg.norm(N, axis=1)[:, None] + 1e-12; W = fastgeo.Tris(tris, 0.0, np.abs(N[:, 1]) < 0.3)
G = navgraph.NavGraph(binf); n = G.n; X = np.array(G.xyz, float).reshape(n, 3); a = np.repeat(np.arange(n), np.diff(np.array(G.ptr, np.int64))); b = np.array(G.ind, np.int64); m = (b > a) & (np.abs(X[b, 1] - X[a, 1]) > 0.10); a, b = a[m], b[m]
up = X[a, 1] < X[b, 1]; l, h = np.where(up[:, None], X[a], X[b]), np.where(up[:, None], X[b], X[a]); y = l[:, 1] + PROBE_H; m = W.blocked(np.stack([l[:, 0], y, l[:, 2]], 1), np.stack([h[:, 0], y, h[:, 2]], 1)); steps = np.stack([a[m], b[m]], 1)
print('links with |dy| > 0.1:', len(a), '| vertical steps:', len(steps), '%.0f s' % (time.time() - t0))
raw = zlib.decompress(open(binf, 'rb').read())
ni = struct.unpack_from('<I', raw, 13)[0]   # v53: the FILE's link count - NavGraph (v49w _steep) drops links in memory, len(G.ind) != ni (Tobruk: corrupt file)
o = 17 + 12 * n + n + 4 * (n + 1) + 4 * ni; raw = raw[:o]   # drop an older STEP section
open(binf, 'wb').write(zlib.compress(raw + b'STEP' + struct.pack('<I', len(steps)) + steps.astype('<i4').tobytes(), 6))