"""fastgeo.py (s8t441) - the collision triangles of a map in 1 m blocks, and the tests of many segments / points against them at once (array code instead of one numpy call per question).
The arithmetic is worldnav.Zone.blocked's / navclear.closest_pt's, operation for operation, so every answer is the same (tools/stepbench.py)."""
import math
import numpy as np


def passing(path):
    """a file only the next build step reads, opened for writing: marked as temporary, so Windows keeps it in memory instead of pushing it to the disk at once.
    FACT [V this PC, map folder on a hard disk]: 284 MB of building graph held up the next steps' small files for seconds (navclear 6 s or 20 s). Never for a file that stays"""
    import os
    return os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_BINARY", 0) | getattr(os, "O_SHORT_LIVED", 0), 0o666), "wb")


def pack(L):
    """whole-number arrays packed small and fast: the differences between neighbours, in the smallest type that holds them (most are 0 or 1), zlib level 1 -> bytes"""
    import json, struct, zlib
    H, B = [], []
    for a in L:
        d = np.diff(np.asarray(a, np.int64), prepend=0); t = next((t for t in ("<i1", "<i2", "<i4") if not len(d) or (d[1:].min(initial=0) >= np.iinfo(t).min and d[1:].max(initial=0) <= np.iinfo(t).max)), "<i8"); f = int(d[0]) if len(d) else 0
        if len(d): d[0] = 0
        b = zlib.compress(d.astype(t).tobytes(), 1); H.append([t, len(d), f, len(b)]); B.append(b)
    h = json.dumps(H).encode(); return struct.pack("<I", len(h)) + h + b"".join(B)


def unpack(b, o=0):
    import json, struct, zlib
    n = struct.unpack_from("<I", b, o)[0]; R = []; p = o + 4 + n
    for t, k, f, m in json.loads(b[o + 4:p]):
        d = np.frombuffer(zlib.decompress(b[p:p + m]), t).astype(np.int64); p += m
        if k: d[0] = f
        R.append(np.cumsum(d))
    return R


def spread(start, count):
    """index list of many runs start[i] .. start[i] + count[i] - 1 -> (run number, index)"""
    count = np.asarray(count, np.int64); r = np.repeat(np.arange(len(count)), count)
    if not len(r): return r, r
    e = np.cumsum(count); return r, np.arange(int(e[-1])) - np.repeat(e - count, count) + np.repeat(np.asarray(start, np.int64), count)


def uniq(a):
    """np.unique of whole numbers by sorting (FACT [V numpy 2.x here]: its own hash table took 43 s for 5 million regular numbers, sorting 0.4 s)"""
    a = np.sort(a); return a[np.r_[True, a[1:] != a[:-1]]] if len(a) else a


def among(a, s):
    """bool: a[i] occurs in the sorted array s"""
    if not len(s): return np.zeros(len(a), bool)
    return s[np.minimum(np.searchsorted(s, a), len(s) - 1)] == a


class Columns:
    """points in grid columns (integer i, j): which points stand in column (i, j)"""
    def __init__(self, i, j):
        self.i0, self.j0 = int(i.min()), int(j.min()); self.w = int(j.max()) - self.j0 + 3; code = (i - self.i0) * self.w + j - self.j0 + 1; self.order = np.argsort(code, kind="stable")
        self.codes, self.st, self.cn = np.unique(code[self.order], return_index=True, return_counts=True); self.i1, self.j1 = int(i.max()), int(j.max())

    def find(self, i, j):
        """-> (question number, point) for every point in the asked columns, points of a column in rising order"""
        ok = (i >= self.i0) & (i <= self.i1) & (j >= self.j0) & (j <= self.j1); code = (i - self.i0) * self.w + j - self.j0 + 1
        p = np.minimum(np.searchsorted(self.codes, code), len(self.codes) - 1); ok &= self.codes[p] == code; q, k = spread(np.where(ok, self.st[p], 0), np.where(ok, self.cn[p], 0)); return q, self.order[k]


class Tris:
    def __init__(self, T, pad=0.0, sel=None):
        self.T = T; self.A, self.B, self.C = T[:, 0], T[:, 1], T[:, 2]; self.lo, self.hi = T.min(1), T.max(1); k = np.arange(len(T)) if sel is None else np.flatnonzero(sel)
        f = lambda v: np.floor(v).astype(np.int64); i0, i1, j0, j1 = f(self.lo[k, 0] - pad), f(self.hi[k, 0] + pad), f(self.lo[k, 2] - pad), f(self.hi[k, 2] + pad); ni, nj = i1 - i0 + 1, j1 - j0 + 1
        r, n = spread(np.zeros(len(k)), ni * nj); self.tri = k[r]; self.col = Columns(i0[r] + n // nj[r], j0[r] + n % nj[r]) if len(r) else None

    def at(self, i, j):
        """(question, triangle) for the blocks (i, j)"""
        if self.col is None or not len(i): return np.zeros(0, np.int64), np.zeros(0, np.int64)
        q, e = self.col.find(i, j); return q, self.tri[e]

    def pairs(self, P, Q):
        """(segment, triangle): the triangles in the blocks between the ends of each segment (Zone.cand)"""
        f = lambda v: np.floor(v).astype(np.int64); i0, i1 = f(np.minimum(P[:, 0], Q[:, 0])), f(np.maximum(P[:, 0], Q[:, 0])); j0, j1 = f(np.minimum(P[:, 2], Q[:, 2])), f(np.maximum(P[:, 2], Q[:, 2]))
        nj = j1 - j0 + 1; s, n = spread(np.zeros(len(P)), (i1 - i0 + 1) * nj); q, t = self.at(i0[s] + n // nj[s], j0[s] + n % nj[s]); return s[q], t

    def blocked(self, P, Q, heights=(0.0,), chunk=20000):
        """bool per segment P -> Q: a triangle crosses it at one of the heights over both ends"""
        bad = np.zeros(len(P), bool); up = (min(heights), max(heights))
        for s0 in range(0, len(P), chunk):
            p, q = P[s0:s0 + chunk], Q[s0:s0 + chunk]; s, t = self.pairs(p, q); b = np.zeros(len(p), bool)
            for k in (0, 2, 1):   # only triangles whose box the segment's box touches (1 cm to spare)
                a0, a1 = np.minimum(p[:, k], q[:, k]) - 0.01, np.maximum(p[:, k], q[:, k]) + 0.01; a0, a1 = (a0 + up[0], a1 + up[1]) if k == 1 else (a0, a1); m = (self.hi[:, k][t] >= a0[s]) & (self.lo[:, k][t] <= a1[s]); s, t = s[m], t[m]
            for h in heights:
                for c in range(0, len(s), 60000): b[s[c:c + 60000][self.hit(p + (0.0, h, 0.0), q + (0.0, h, 0.0), s[c:c + 60000], t[c:c + 60000])]] = True
                m = ~b[s]; s, t = s[m], t[m]
            bad[s0:s0 + chunk] = b
        return bad

    def hit(self, P, Q, s, k):
        p = P[s]; d = (Q[s] - p).T; p = p.T; a0 = self.A[k]; e1 = (self.B[k] - a0).T; e2 = (self.C[k] - a0).T; a0 = a0.T; dx, dy, dz = d
        hx = dy * e2[2] - dz * e2[1]; hy = dz * e2[0] - dx * e2[2]; hz = dx * e2[1] - dy * e2[0]; a = e1[0] * hx + e1[1] * hy + e1[2] * hz; ok = np.abs(a) > 1e-9; f = np.where(ok, 1 / np.where(ok, a, 1), 0)
        sx, sy, sz = p[0] - a0[0], p[1] - a0[1], p[2] - a0[2]; u = f * (sx * hx + sy * hy + sz * hz); qx = sy * e1[2] - sz * e1[1]; qy = sz * e1[0] - sx * e1[2]; qz = sx * e1[1] - sy * e1[0]
        v = f * (qx * dx + qy * dy + qz * dz); t = f * (e2[0] * qx + e2[1] * qy + e2[2] * qz); return ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4) & (t < 1 - 1e-4)


def ground(T, X, Z):
    """worldnav.Terrain.y for arrays (the same operations)"""
    u = np.minimum(np.maximum(X / T.cell, 0.0), T.n - 1.0); v = np.minimum(np.maximum(Z / T.cell, 0.0), T.n - 1.0); i0 = u.astype(int); j0 = v.astype(int); fu = u - i0; fv = v - j0; i1 = np.minimum(i0 + 1, T.n - 1); j1 = np.minimum(j0 + 1, T.n - 1); H = T.h
    return H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv


def shares(tris, step, kmax, most):
    """the triangles in lots of about 'most' sample points each (for several processes) -> [triangle numbers], the biggest triangles first"""
    if not len(tris): return []
    L2 = np.max([((tris[:, (i + 1) % 3] - tris[:, i]) ** 2).sum(1) for i in range(3)], axis=0); k = np.clip(np.ceil(np.sqrt(L2) / step), 1, kmax); n = (k + 1) * (k + 2) / 2 + 20; o = np.argsort(-n, kind="stable"); c = (np.cumsum(n[o]) // most).astype(np.int64)
    return np.split(o, np.flatnonzero(np.diff(c)) + 1)


def samples(tris, step, kmax, most=200_000):
    """points on triangles, at most step m apart (kmax steps a side): triangles with the same number of steps together -> (triangle numbers, points (triangles, points each, 3)), points of a triangle always in the same order"""
    if not len(tris): return
    L2 = np.max([((tris[:, (i + 1) % 3] - tris[:, i]) ** 2).sum(1) for i in range(3)], axis=0); ks = np.clip(np.ceil(np.sqrt(L2) / step).astype(int), 1, kmax); o = np.argsort(ks, kind="stable")
    for idx in np.split(o, np.flatnonzero(np.diff(ks[o])) + 1):
        k = int(ks[idx[0]]); uu, ww = np.meshgrid(np.arange(k + 1), np.arange(k + 1)); m = uu + ww <= k; t1 = (uu[m] / k)[None, :, None]; t2 = (ww[m] / k)[None, :, None]; t0 = 1 - t1 - t2; n = max(1, most // t1.shape[1])
        for a in range(0, len(idx), n): T = tris[idx[a:a + n]]; yield idx[a:a + n], t0 * T[:, None, 0] + t1 * T[:, None, 1] + t2 * T[:, None, 2]


def lattice(F, C, g, n):
    """where the upright lines through the n x n points (g apart) of the 1 m blocks C (k, 2) meet the triangles F (Tris) -> (block * n * n + point, height, triangle), the triangles of a point in rising order (worldnav.Zone.vhits for all at once)"""
    li, lj = np.repeat(np.arange(n), n), np.tile(np.arange(n), n); c_, t_ = F.at(C[:, 0], C[:, 1]); H = []; v = lambda w: w[:, None]
    for s in range(0, len(c_), 4000):   # (short runs stay in the processor's cache)
        c, k = c_[s:s + 4000], t_[s:s + 4000]; a, b, d = F.A[k], F.B[k], F.C[k]; den = (b[:, 2] - d[:, 2]) * (a[:, 0] - d[:, 0]) + (d[:, 0] - b[:, 0]) * (a[:, 2] - d[:, 2]); ok = np.abs(den) > 1e-9; den = np.where(ok, den, 1)
        x, z = C[c, 0][:, None] + li * g - d[:, 0][:, None], C[c, 1][:, None] + lj * g - d[:, 2][:, None]
        l1 = (v(b[:, 2] - d[:, 2]) * x + v(d[:, 0] - b[:, 0]) * z) / v(den); l2 = (v(d[:, 2] - a[:, 2]) * x + v(a[:, 0] - d[:, 0]) * z) / v(den); l3 = 1 - l1 - l2
        r, j = np.nonzero(v(ok) & (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)); kr = k[r]; H.append((c[r] * (n * n) + j, l1[r, j] * F.A[kr, 1] + l2[r, j] * F.B[kr, 1] + l3[r, j] * F.C[kr, 1], kr))
    if not H: return np.zeros(0, np.int64), np.zeros(0), np.zeros(0, np.int64)
    hs, hy, hk = (np.concatenate([h[i] for h in H]) for i in range(3)); o = np.argsort(hs, kind="stable"); return hs[o], hy[o], hk[o]


def round3(y):
    """[round(v, 3) for v in y]: numpy's rounding, the rare values next to a half by Python itself"""
    f = y * 1000; r = np.rint(f) / 1000; i = np.flatnonzero(np.abs(np.abs(f - np.floor(f)) - 0.5) < 1e-5)
    if len(i): r[i] = [round(v, 3) for v in y[i].tolist()]
    return r


def standing(hs, hy, hk, up, TY, head):
    """the heights a man can stand at on every point (worldnav.Zone.graph_slow's rule): the terrain TY and the up-facing (up) triangles over it, with 'head' metres free above ->
    (point, height, 1 = terrain, triangle or -1, the height before rounding), by point, then height; hs / hy / hk from lattice(), sorted by point"""
    n = len(TY); hn = np.bincount(hs, minlength=n); h0 = np.cumsum(hn) - hn; m = up[hk] & (hy > TY[hs] + 0.05); s, y, k = hs[m], hy[m], hk[m]; n0 = np.arange(n)
    S = np.concatenate([n0, s]); Y = np.concatenate([np.round(TY, 3), round3(y)]); R = np.concatenate([TY, y]); g = np.concatenate([np.ones(n, np.int64), np.zeros(len(s), np.int64)]); K = np.concatenate([np.full(n, -1), k]); ok = np.ones(len(S), bool)
    i = np.flatnonzero(np.bincount(s, minlength=n)[S] > 0); i = i[np.lexsort((i, g[i], Y[i], S[i]))]; ok[i[1:]] = ~((S[i][1:] == S[i][:-1]) & (Y[i][1:] == Y[i][:-1]) & (g[i][1:] == g[i][:-1]))   # one node per height: the first triangle's
    e = np.flatnonzero(ok & (hn[S] > 0)); r, h = spread(h0[S[e]], hn[S[e]]); low = (hy[h] > Y[e][r] + 0.05) & (hy[h] < Y[e][r] + head); ok[e[r[low]]] = False; ok &= (g == 1) | (Y >= TY[S] - 0.05)
    e = np.flatnonzero(ok); e = e[np.lexsort((g[e], Y[e], S[e]))]; return S[e], Y[e], g[e], K[e], R[e]


def point_tri(p, A, B, C):
    """distance of point p[i] to triangle (A[i], B[i], C[i]) (Ericson's closest point), all arrays (n, 3)"""
    p, A, B, C = p.T, A.T, B.T, C.T; dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; z = lambda v: np.where(np.abs(v) < 1e-12, 1e-12, v)
    ab, ac, ap = B - A, C - A, p - A; d1, d2 = dot(ab, ap), dot(ac, ap); bp = p - B; d3, d4 = dot(ab, bp), dot(ac, bp); cp = p - C; d5, d6 = dot(ab, cp), dot(ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2; den = z(va + vb + vc); r = A + ab * (vb / den) + ac * (vc / den)
    r = np.where((vc <= 0) & (d1 >= 0) & (d3 <= 0), A + ab * (d1 / z(d1 - d3)), r); r = np.where((vb <= 0) & (d2 >= 0) & (d6 <= 0), A + ac * (d2 / z(d2 - d6)), r)
    r = np.where((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), B + (C - B) * ((d4 - d3) / z((d4 - d3) + (d5 - d6))), r)
    r = np.where((d1 <= 0) & (d2 <= 0), A, r); r = np.where((d3 >= 0) & (d4 <= d3), B, r); r = np.where((d6 >= 0) & (d5 <= d6), C, r); q = r - p; return np.sqrt(dot(q, q))