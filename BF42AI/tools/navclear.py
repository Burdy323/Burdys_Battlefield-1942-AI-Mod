# Body-clearance post-pass [D]: node flag 32 = some collision triangle closer than BODY_R to the soldier's axis at knee/waist/chest
# height above the node (soldier half width 0.29 m, REFERENCE 3.3). Reads nav_bld.bin, rewrites it with the flag. s8t441: in batches on several processes (305 s -> seconds, same flags).
import sys, os, time, struct, zlib, pickle
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import fastgeo, workers
BODY_R = 0.30; HS = (0.5, 1.0, 1.5)
_G = None
def _init(tris): global _G; _G = fastgeo.Tris(tris, BODY_R)
def _tight(P):
    """bool per node (x, y, z)"""
    G = _G; bad = np.zeros(len(P), bool); f = lambda v: np.floor(v).astype(np.int64)
    for s in range(0, len(P), 4000):
        p = P[s:s + 4000]; q, t = G.at(f(p[:, 0]), f(p[:, 2])); m = (G.lo[t, 1] < p[q, 1] + max(HS) + BODY_R) & (G.hi[t, 1] > p[q, 1] + min(HS) - BODY_R); e = BODY_R + 1e-6
        for a in (0, 2): m &= (G.lo[t, a] < p[q, a] + e) & (G.hi[t, a] > p[q, a] - e)   # its box farther away than BODY_R: the triangle is too
        q, t = q[m], t[m]; b = np.zeros(len(p), bool)
        for h in HS:
            m = (G.lo[t, 1] < p[q, 1] + h + e) & (G.hi[t, 1] > p[q, 1] + h - e); qq, tt = q[m], t[m]
            if len(qq): w = p[qq]; w[:, 1] = w[:, 1] + h; b[qq[fastgeo.point_tri(w, G.A[tt], G.B[tt], G.C[tt]) < BODY_R]] = True
            m = ~b[q]; q, t = q[m], t[m]
        bad[s:s + 4000] = b
    return bad
if __name__ == "__main__":
    import worldnav
    objfile, store, hm, binf = sys.argv[1:5]; t0 = time.time(); objs, tris, owner, zones, T = worldnav.build(objfile, pickle.load(open(store, 'rb')), open(hm, 'rb').read())
    raw = zlib.decompress(open(binf, 'rb').read()); assert raw[:5] == b'BFNV1'; n = struct.unpack_from('<i', raw, 5)[0]; P = np.frombuffer(raw, '<f4', 3 * n, 17).reshape(n, 3).astype(float); off = 17 + 12 * n
    J = [P[k:k + 20000] for k in range(0, n, 20000)]; nw = workers.count(len(J)); bad = np.concatenate(list(workers.run(_tight, J, nw, _init, (np.asarray(tris, float),)))) if n and len(tris) else np.zeros(n, bool)
    flags = np.frombuffer(raw, np.uint8, n, off) | (bad * np.uint8(32)); print('nodes', n, 'body-tight (flag 32)', int(bad.sum()), '%.0f s' % (time.time() - t0), 'processes', nw)
    fastgeo.passing(binf).write(zlib.compress(raw[:off] + flags.tobytes() + raw[off + n:], 1))   # level 1: navstep, the last of the three, packs it tight