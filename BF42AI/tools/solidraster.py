"""s8t337: the level's static objects as solid height spans on a 0.25 m grid - shared by tools/trapaudit.py (map build: where a soldier's body fits)
and tools/sim/simsolid.py (the dev simulator's real collision shapes, s8t320). Moved here from simsolid.py unchanged (build) + window() / terrain_y().
Every static object's soldier collision mesh (the last one) with its full rotation (tools/geowalls.all_tris: worldnav.rotm, parts of templates placed)
is sampled every SPACING metres; each 0.25 m cell gets the height spans its surfaces take (gaps under GAP_M closed). Left out: what is no static
obstacle (barbed wire, doors, flags, spawn objects). Result: TI (tile table), TR (tile rows), R0 / R1 (span bottoms / tops, K per cell)."""
import time, pickle
import numpy as np
CELL, SPACING, GAP_M, TILE, K, YB = 0.25, 0.10, 0.22, 32, 8, 0.1
SKIP = ("barb", "door", "flag", "spawn")


_J = None
def _pinit(tris, world): global _J; _J = (tris, world)
def _join(L):
    key, y0, y1 = (np.concatenate([p[q] for p in L]) for q in range(3)); o = np.argsort(key); key, y0, y1 = key[o], y0[o], y1[o]; s = np.flatnonzero(np.r_[True, key[1:] != key[:-1]]) if len(key) else np.zeros(0, int)
    return (key[s], np.minimum.reduceat(y0, s), np.maximum.reduceat(y1, s)) if len(s) else (key, y0, y1)
def _part(idx):
    """the surfaces of these triangles as (cell and 0.1 m height, lowest, highest point), number of points"""
    import fastgeo
    tris, world = _J; n = int(world / CELL); L = [(np.zeros(0, np.int64), np.zeros(0, np.float32), np.zeros(0, np.float32))]; tot = 0
    for _, P in fastgeo.samples(tris[idx], SPACING, 1200, 150_000):
        ix, iz, y = np.floor(P[:, :, 0] / CELL).astype(np.int64).ravel(), np.floor(P[:, :, 2] / CELL).astype(np.int64).ravel(), P[:, :, 1].ravel(); tot += len(y); ok = (ix >= 0) & (iz >= 0) & (ix < n) & (iz < n)
        if not ok.all(): ix, iz, y = ix[ok], iz[ok], y[ok]
        L.append(_join([((ix << 27) | (iz << 13) | np.clip(np.floor(y / YB).astype(np.int64) + 2000, 0, 8191), y, y)])); L[-1] = (L[-1][0], L[-1][1].astype(np.float32), L[-1][2].astype(np.float32))
    return _join(L), tot
def build(so, store, world, log=print, par=False):
    """so = StaticObjects.con path, store = the mesh store (tools/survey.py pickle path, or the loaded dict), world = Terrain.con worldSize"""
    import worldnav, geowalls
    t0 = time.time(); objs = worldnav.objects(so); geowalls.SKIP_WORDS = SKIP
    st = store if isinstance(store, dict) else pickle.load(open(store, "rb"))
    tris, own = geowalls.all_tris(objs, st); tris = tris.astype(np.float64)
    log(f"objects {len(objs)} triangles {len(tris)} ({time.time() - t0:.0f} s)")
    import fastgeo
    J = fastgeo.shares(tris, SPACING, 1200, 1_500_000) if par else [np.arange(len(tris))]
    if par: import workers; R = workers.run(_part, J, workers.count(len(J)), _pinit, (tris, world))   # s8t441: several processes (the map build; the simulator does it alone)
    else: _pinit(tris, world); R = map(_part, J)
    parts = []; tot = 0
    for r in R:
        parts += r[:1] if len(r[0][0]) else []; tot += r[1]
    if not parts: raise RuntimeError("no static-object surfaces inside the world")
    key = np.concatenate([p[0] for p in parts]); y0 = np.concatenate([p[1] for p in parts]); y1 = np.concatenate([p[2] for p in parts]); o = np.argsort(key, kind="stable"); key, y0, y1 = key[o], y0[o], y1[o]
    s = np.flatnonzero(np.r_[True, key[1:] != key[:-1]]); key = key[s]; y0 = np.minimum.reduceat(y0, s); y1 = np.maximum.reduceat(y1, s)
    cell = key >> 13; new = np.r_[True, (cell[1:] != cell[:-1]) | (y0[1:] - y1[:-1] > GAP_M)]; s = np.flatnonzero(new); c = cell[s]; a = y0[s]; b = np.maximum.reduceat(y1, s)
    log(f"samples {tot / 1e6:.1f} M, cell / height pieces {len(key)}, spans {len(c)} ({time.time() - t0:.0f} s)")
    cs = np.flatnonzero(np.r_[True, c[1:] != c[:-1]]); cnt = np.diff(np.r_[cs, len(c)]); n = len(cs); R0 = np.full((n, K), np.inf, np.float32); R1 = np.full((n, K), -np.inf, np.float32); over = 0
    for q in range(K):
        m = cnt > q; R0[m, q] = a[cs[m] + q]; R1[m, q] = b[cs[m] + q]
    for r in np.flatnonzero(cnt > K):   # too many: the nearest spans joined
        v = [[float(x), float(y)] for x, y in zip(a[cs[r]:cs[r] + cnt[r]], b[cs[r]:cs[r] + cnt[r]])]; over += 1
        while len(v) > K: g = min(range(len(v) - 1), key=lambda i: v[i + 1][0] - v[i][1]); v[g][1] = v[g + 1][1]; del v[g + 1]
        R0[r] = [q[0] for q in v]; R1[r] = [q[1] for q in v]
    ix, iz = (c[cs] >> 14).astype(int), (c[cs] & 16383).astype(int); N = int(world / CELL) // TILE + 1; TI = np.full((N, N), -1, np.int32); tk = (ix // TILE) * N + iz // TILE; ut, inv = np.unique(tk, return_inverse=True); TI[ut // N, ut % N] = np.arange(len(ut))
    TR = np.full((len(ut), TILE, TILE), -1, np.int32); TR[inv, ix % TILE, iz % TILE] = np.arange(n)
    log(f"cells with solid {n} ({n * CELL * CELL:.0f} m2), tiles {len(ut)}, cells over {K} spans {over}, {(R0.nbytes + R1.nbytes + TR.nbytes + TI.nbytes) / 1e6:.0f} MB ({time.time() - t0:.0f} s)")
    return dict(TI=TI, TR=TR, R0=R0, R1=R1)


def window(D, i0, j0, nx, nz):
    """-> (A, B) float32 (nx, nz, K): span bottoms / tops of the 0.25 m cells ix in [i0, i0 + nx), iz in [j0, j0 + nz) (A = inf, B = -inf: no span;
    spans of a cell in rising order)"""
    TI, TR, R0, R1 = D["TI"], D["TR"], D["R0"], D["R1"]; tl = TR.shape[1]
    IX, IZ = np.meshgrid(np.arange(i0, i0 + nx), np.arange(j0, j0 + nz), indexing="ij"); N = TI.shape[0]
    ok = (IX >= 0) & (IZ >= 0) & (IX // tl < N) & (IZ // tl < N)
    t = np.full(IX.shape, -1, np.int64); t[ok] = TI[IX[ok] // tl, IZ[ok] // tl]
    r = np.full(IX.shape, -1, np.int64); m = t >= 0; r[m] = TR[t[m], IX[m] % tl, IZ[m] % tl]
    k = R0.shape[1]; A = np.full(IX.shape + (k,), np.inf, np.float32); B = np.full(IX.shape + (k,), -np.inf, np.float32)
    m = r >= 0; A[m] = R0[r[m]]; B[m] = R1[r[m]]
    return A, B


def terrain_y(T, X, Z):
    """worldnav.Terrain.y for arrays (bilinear, clamped to the grid)"""
    u = np.clip(np.asarray(X, float) / T.cell, 0.0, T.n - 1.0); v = np.clip(np.asarray(Z, float) / T.cell, 0.0, T.n - 1.0)
    i0 = u.astype(np.int64); j0 = v.astype(np.int64); fu = u - i0; fv = v - j0; i1 = np.minimum(i0 + 1, T.n - 1); j1 = np.minimum(j0 + 1, T.n - 1); H = T.h
    return H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv
