"""spotgen.py (2026-10-30, step 4 tactical spots) - per-map spot attributes from the game's own collision meshes.

For every candidate standing node of the precomputed building map (Maps/<level>/nav_bld.bin) near the level's control points:
horizontal rays in NB bearings at four heights above the floor -> free distance (first collision-mesh triangle or terrain), capped MAXD.
Heights [V/U/D]: eye standing 1.65 (position point ~1.0 above the floor [V REFERENCE 3.3] + camera 0.65 [V game data]), torso standing 1.30
(position point + chest 0.3 [V core.py]), eye crouched 1.12 (camera 0.12 [V game data], position point assumed unchanged [U]), torso crouched 0.77
(torso standing minus the camera drop 0.53 [D]). Bearing b -> direction (sin b, 0, cos b) (heading = atan2(fx, fz), REFERENCE 3.2).
Validated against in-game ray sweeps (rear Stalingrad1_m1, floor 44.27) by the 'check' rows printed at the end.

usage: python3 spotgen.py staticobjects.con colstore.pkl heightmap.raw controlpoints.con[|controlpoints.con ...] nav_bld.bin out.bin
output BFSP1: zlib( 'BFSP1' + <I n, B nb, B nh, f maxd, f unit> + f32 heights[nh] + f32 xyz*n + i32 node[n] + u8 dist[n][nh][nb] (unit m) )
"""
import sys, os, math, struct, zlib, pickle, time, array
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if __name__ != '__mp_main__': import worldnav   # (a worker process of the pool in main() needs only the geometry)

NB = 16                                  # [D] bearings (22.5 deg)
HEIGHTS = (1.65, 1.30, 1.12, 0.77)       # eye stand, torso stand, eye crouch, torso crouch (see docstring)
MAXD, UNIT = 60.0, 0.25                  # [D] free distance cap / stored unit (u8: 240 = 60 m)
CP_R = 120.0                             # [D] candidates within this xz distance of a control point; v59z81: 45 -> 120
GUN_R = 30.0                             # [D] v59z81 (USER Iwo test s8t150: the bunkers overlooking the beach are not used. FACT [V spots.bin]: no spot within 8 m of the
# MGs at (880,966), (938,977), (773,1244), (714,1342), (961,847) - those bunkers lie 97-171 m from the nearest flag, the building map has 485-2067
# nodes in each): + candidates within GUN_R of every stationary gun of the level (guns.json of the map build, in the working directory)
GRID = 0.5                               # [D] candidate spacing (nav_bld is 0.25 m)
TSTEP = 1.0                              # terrain sampling step along a ray (4 m heightmap cells, bilinear)


def load_nav(path):
    raw = zlib.decompress(open(path, 'rb').read()); assert raw[:5] == b'BFNV1'
    n, g, ni = struct.unpack_from('<ifI', raw, 5); o = 17
    xyz = np.frombuffer(raw[o:o + 12 * n], '<f4').reshape(n, 3); o += 12 * n
    flags = np.frombuffer(raw[o:o + n], 'u1')
    return xyz, flags


def cps_from(path):
    """s8t347: path may name several ControlPoints.con files joined by '|' (tools/mapbuild.py: every game mode's) - the points of all, a point
    within 3 m of one already listed counted once; keywords compared case-blind (FH files write 'Object.Create' too, see v59z199)"""
    out = []
    for path_ in [p_ for p_ in path.split('|') if p_]:
        cur = None
        for l in open(path_, encoding='latin1'):
            p = l.strip().split()
            if len(p) >= 2 and p[0].lower() == 'object.create': cur = p[1]
            elif len(p) >= 2 and p[0].lower() == 'object.absoluteposition' and cur:
                x, y, z = (worldnav.fl(v) for v in p[1].split('/')[:3]); cur_ = cur; cur = None
                if not any((x - q[1]) ** 2 + (z - q[3]) ** 2 <= 9.0 for q in out): out.append((cur_, x, y, z))
    return out


def terrain_y(T, x, z):
    m = T.n - 1   # v53: heightmap side from the file (Stalingrad 256, Tobruk 1024)
    u, v = x / T.cell, z / T.cell; i0 = np.clip(u.astype(int), 0, m); j0 = np.clip(v.astype(int), 0, m)
    fu, fv = u - i0, v - j0; i1 = np.minimum(i0 + 1, m); j1 = np.minimum(j0 + 1, m); H = T.h
    return H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv


BLK, MANY = 8.0, 48   # s8t441: blocks of triangles (m), most spots of one 4 m square worked on together
class Caster:
    def __init__(self, tris, T):
        self.t = tris; self.T = T; self.bmin = tris.min(1); self.bmax = tris.max(1)
        self.dirs = np.array([[math.sin(2 * math.pi * k / NB), 0.0, math.cos(2 * math.pi * k / NB)] for k in range(NB)])

    def cast(self, x, fy, z):
        """free distance per (height, bearing) from floor point (x, fy, z)"""
        hs = np.array(HEIGHTS) + fy
        sel = (self.bmax[:, 0] >= x - MAXD) & (self.bmin[:, 0] <= x + MAXD) & (self.bmax[:, 2] >= z - MAXD) & (self.bmin[:, 2] <= z + MAXD) \
            & (self.bmax[:, 1] >= hs.min()) & (self.bmin[:, 1] <= hs.max())
        t = self.t[sel]; out = np.full((len(HEIGHTS), NB), MAXD)
        if len(t):
            A, B, C = t[:, 0], t[:, 1], t[:, 2]; e1, e2 = B - A, C - A
            for hi, h in enumerate(hs):
                ok = (self.bmax[sel][:, 1] >= h) & (self.bmin[sel][:, 1] <= h)
                if not ok.any(): continue
                a_, e1_, e2_ = A[ok], e1[ok], e2[ok]; o = np.array([x, h, z])
                for k, d in enumerate(self.dirs):   # Moller-Trumbore, both faces
                    p = np.cross(d, e2_); det = (e1_ * p).sum(1); good = np.abs(det) > 1e-9
                    inv = np.where(good, 1.0 / np.where(good, det, 1.0), 0.0); s = o - a_
                    u = (s * p).sum(1) * inv; q = np.cross(s, e1_); v = (q * d).sum(1) * inv; tt = (e2_ * q).sum(1) * inv
                    hit = good & (u >= 0) & (v >= 0) & (u + v <= 1) & (tt > 1e-4) & (tt < out[hi, k])
                    if hit.any(): out[hi, k] = tt[hit].min()
        # terrain: first sample where the ground is above the ray height
        r = np.arange(TSTEP, MAXD + 1e-6, TSTEP)
        for k, d in enumerate(self.dirs):
            gy = terrain_y(self.T, x + d[0] * r, z + d[2] * r)
            for hi, h in enumerate(hs):
                above = np.nonzero(gy > h)[0]
                if len(above) and r[above[0]] < out[hi, k]: out[hi, k] = r[above[0]]
        return out


    def cast_fast(self, x, fy, z):
        """s8t441: cast() with the 16 bearings of a height in one go - the same operations, so the same numbers"""
        hs = np.array(HEIGHTS) + fy
        sel = np.nonzero((self.bmax[:, 0] >= x - MAXD) & (self.bmin[:, 0] <= x + MAXD) & (self.bmax[:, 2] >= z - MAXD) & (self.bmin[:, 2] <= z + MAXD)
            & (self.bmax[:, 1] >= hs.min()) & (self.bmin[:, 1] <= hs.max()))[0]; out = np.full((len(HEIGHTS), NB), MAXD); d0, d1, d2 = (self.dirs[:, k][:, None] for k in range(3))
        hi_, lo_ = self.bmax[sel, 1], self.bmin[sel, 1]
        for hi, h in enumerate(hs):
            ks = sel[(hi_ >= h) & (lo_ <= h)]
            if not len(ks): continue
            a = self.Af[:, ks]; e1 = self.E1[:, ks]; e2 = self.E2[:, ks]; px = d1 * e2[2] - d2 * e2[1]; py = d2 * e2[0] - d0 * e2[2]; pz = d0 * e2[1] - d1 * e2[0]
            det = e1[0] * px + e1[1] * py + e1[2] * pz; good = np.abs(det) > 1e-9; inv = np.where(good, 1.0 / np.where(good, det, 1.0), 0.0); s0, s1, s2 = x - a[0], h - a[1], z - a[2]
            u = (s0 * px + s1 * py + s2 * pz) * inv; q0 = s1 * e1[2] - s2 * e1[1]; q1 = s2 * e1[0] - s0 * e1[2]; q2 = s0 * e1[1] - s1 * e1[0]
            v = (q0 * d0 + q1 * d1 + q2 * d2) * inv; tt = (e2[0] * q0 + e2[1] * q1 + e2[2] * q2) * inv
            hit = good & (u >= 0) & (v >= 0) & (u + v <= 1) & (tt > 1e-4) & (tt < MAXD); out[hi] = np.minimum(out[hi], np.where(hit, tt, MAXD).min(1))
        r = np.arange(TSTEP, MAXD + 1e-6, TSTEP); gy = terrain_y(self.T, x + d0 * r, z + d2 * r)
        for hi, h in enumerate(hs):
            ab = gy > h; f = np.where(ab.any(1), r[ab.argmax(1)], MAXD); out[hi] = np.minimum(out[hi], f)
        return out
    def cast_many(self, P):
        """s8t441: cast() for neighbouring spots P (n, 3) together, in the plane: a triangle that crosses a height is a straight line on the ground plan (the cut through it), a ray meets it where the
        line's ends lie on different sides of the ray. -> (n, heights, bearings), the same distances (t441 sp2.py: 0 of 96000 stored values differ)"""
        n, nh, hb = len(P), len(HEIGHTS), NB // 2; hs = (P[:, 1][:, None] + np.array(HEIGHTS)).ravel(); xs, zs = np.repeat(P[:, 0], nh), np.repeat(P[:, 2], nh); out = np.full(n * nh * NB, MAXD); lo, hi = self.bmin, self.bmax
        B = [self.bk[(i, j)] for i in range(int((P[:, 0].min() - MAXD) // BLK), int((P[:, 0].max() + MAXD) // BLK) + 1) for j in range(int((P[:, 2].min() - MAXD) // BLK), int((P[:, 2].max() + MAXD) // BLK) + 1) if (i, j) in self.bk]
        one_ = np.zeros(len(lo), bool)
        for q in B: one_[q] = True
        ks = np.flatnonzero(one_); ks = ks[(hi[ks, 0] >= xs.min() - MAXD) & (lo[ks, 0] <= xs.max() + MAXD) & (hi[ks, 2] >= zs.min() - MAXD) & (lo[ks, 2] <= zs.max() + MAXD)]; ks = ks[(hi[ks, 1] >= hs.min()) & (lo[ks, 1] <= hs.max())]; ds, dc = self.dirs[:hb, 0], self.dirs[:hb, 2]
        sb = (ds[:, None] * P[:, 2] - dc[:, None] * P[:, 0])[:, :, None]; hq = np.array(HEIGHTS); L, U = self.side0[:, ks][:, None], self.side1[:, ks][:, None]; hi_, lo_ = hi[:, 1], lo[:, 1]
        for s0 in range(0, len(ks), 400):   # (short runs stay in the processor's cache)
            i, q, k = np.nonzero((L[:, :, s0:s0 + 400] <= sb) & (U[:, :, s0:s0 + 400] >= sb))   # bearing, spot, triangle: the triangle lies on both sides of the line through the spot
            if not len(q): continue
            k = ks[s0 + k]; h = P[q, 1][:, None] + hq; e, f = np.nonzero((hi_[k][:, None] >= h) & (lo_[k][:, None] <= h))
            if not len(e): continue
            i, k = i[e], k[e]; h = h[e, f]; q = q[e] * nh + f; x, z = xs[q], zs[q]; a = self.Af[:, k]; e1 = self.E1[:, k]; e2 = self.E2[:, k]; ya = a[1] - h; yb, yc = ya + e1[1], ya + e2[1]; ax, az = a[0] - x, a[2] - z
            A = ya > 0; B_ = yb > 0; C = yc > 0; one = np.where(A != B_, np.where(A != C, 0, 1), 2)   # the corner that lies alone on its side; the cut runs between its two sides
            X = np.stack([ax, ax + e1[0], ax + e2[0]]); Z = np.stack([az, az + e1[2], az + e2[2]]); Y = np.stack([ya, yb, yc]); c = np.flatnonzero((A != B_) | (A != C)); one = one[c]; r1, r2 = (one + 1) % 3, (one + 2) % 3
            x0, z0, y0 = X[one, c], Z[one, c], Y[one, c]; w = y0 / (y0 - Y[r1, c]); px, pz = x0 + (X[r1, c] - x0) * w, z0 + (Z[r1, c] - z0) * w; w = y0 / (y0 - Y[r2, c]); qx, qz = x0 + (X[r2, c] - x0) * w, z0 + (Z[r2, c] - z0) * w; q, i = q[c], i[c]
            s_, c_ = ds[i], dc[i]; u, v = s_ * pz - c_ * px, s_ * qz - c_ * qx; j = np.flatnonzero(((u <= 0) & (v >= 0) | (u >= 0) & (v <= 0)) & (u != v))
            if not len(j): continue
            u, v, s_, c_, i = u[j], v[j], s_[j], c_[j], i[j]; p = s_ * px[j] + c_ * pz[j]; t = p + (s_ * qx[j] + c_ * qz[j] - p) * (u / (u - v)); b = np.where(t > 0, i, i + hb); t = np.abs(t); g = (t > 1e-4) & (t < MAXD); np.minimum.at(out, (q[j] * NB + b)[g], t[g])
        r = np.arange(TSTEP, MAXD + 1e-6, TSTEP); gy = terrain_y(self.T, P[:, 0][:, None, None] + self.dirs[:, 0][None, :, None] * r, P[:, 2][:, None, None] + self.dirs[:, 2][None, :, None] * r); out = out.reshape(n, nh, NB)
        for q in range(nh): ab = gy > (P[:, 1] + HEIGHTS[q])[:, None, None]; out[:, q] = np.minimum(out[:, q], np.where(ab.any(2), r[ab.argmax(2)], MAXD))
        return out
    def flat(self):
        import collections
        bk = collections.defaultdict(list); f = lambda v: np.floor(v / BLK).astype(int).tolist()
        for k, (a, b, c, d) in enumerate(zip(f(self.bmin[:, 0]), f(self.bmax[:, 0]), f(self.bmin[:, 2]), f(self.bmax[:, 2]))):
            for i in range(a, b + 1):
                for j in range(c, d + 1): bk[(i, j)].append(k)
        self.bk = {k: np.array(v) for k, v in bk.items()}
        self.Af = self.t[:, 0].T.copy(); self.E1 = (self.t[:, 1] - self.t[:, 0]).T.copy(); self.E2 = (self.t[:, 2] - self.t[:, 0]).T.copy()
        s = self.dirs[:NB // 2, 0][:, None, None] * self.t[:, :, 2] - self.dirs[:NB // 2, 2][:, None, None] * self.t[:, :, 0]; self.side0, self.side1 = s.min(2) - 1e-6, s.max(2) + 1e-6   # (bearing, triangle): how far the triangle lies to the side of the line through (0, 0)
        return self


_C = None
def _cinit(tris, T): global _C; _C = Caster(tris, T).flat()
def _spots(P): return np.minimum(np.round(_C.cast_many(P) / UNIT), 255).astype('u1')

def _group(L): return np.concatenate([_spots(P) for P in L])


def main():
    objfile, store, hm, cpfile, navfile, outfile = sys.argv[1:7]
    t0 = time.time(); colstore = pickle.load(open(store, 'rb'))
    objs, tris, owner, zones, T = worldnav.build(objfile, colstore, open(hm, 'rb').read())
    print(f"{len(objs)} objects, {len(tris)} collision triangles ({time.time() - t0:.0f} s)")
    C = Caster(tris, T)
    # checks vs the in-game sweeps (REFERENCE 7.3b, g0-g4 / x01-x08): (point, bearing deg, expectation)
    checks = [((585.0, 44.27, 402.0), 180, 'window: torso-crouch 0.77 blocked ~0.3, eyes + torso-stand open'),
              ((586.5, 44.27, 406.0), 90, 'east wall: all blocked ~0.32'),
              ((583.75, 44.27, 409.0), 270, 'west wall: all blocked ~0.46'),
              ((586.5, 44.27, 402.5), 90, 'east wall z 402.5: all blocked ~0.33')]
    for (x, fy, z), b, txt in checks:
        r = C.cast(x, fy, z); k = int(round(b / (360 / NB))) % NB
        print('check', (x, fy, z), b, txt, '->', ' '.join(f"{h:.2f}:{r[i, k]:.2f}" for i, h in enumerate(HEIGHTS)))
    xyz, flags = load_nav(navfile); cps = cps_from(cpfile)
    print('control points:', [(c[0], round(c[1], 1), round(c[3], 1)) for c in cps])
    near = np.zeros(len(xyz), bool)
    for _, cx, cy, cz in cps: near |= np.hypot(xyz[:, 0] - cx, xyz[:, 2] - cz) <= CP_R
    try:
        import json
        gl = json.load(open('guns.json')).get('guns', [])
    except (OSError, ValueError): gl = []
    for g in gl:
        try: near |= np.hypot(xyz[:, 0] - g['pos'][0], xyz[:, 2] - g['pos'][2]) <= GUN_R
        except (KeyError, IndexError, TypeError): pass
    print(f"{len(gl)} stationary guns (+ {GUN_R:.0f} m around each)")
    ongrid = (np.abs(xyz[:, 0] / GRID - np.round(xyz[:, 0] / GRID)) < 1e-3) & (np.abs(xyz[:, 2] / GRID - np.round(xyz[:, 2] / GRID)) < 1e-3)
    cand = np.nonzero(near & ongrid & ((flags & 1) == 0) | (near & ongrid & ((flags & 4) != 0)))[0]
    cand = cand[(flags[cand] & 32) == 0]
    print(f"{len(cand)} candidate nodes")
    D = np.zeros((len(cand), len(HEIGHTS), NB), 'u1'); t1 = time.time()
    if len(cand) and os.environ.get('BF_WN_SLOW') != '1':   # s8t441: several processes (workers.py); BF_WN_SLOW=1 = the old way (same result)
        import workers
        PC = xyz[cand].astype(float); sq = np.floor(PC[:, 0] / 4).astype(np.int64) * 100000 + np.floor(PC[:, 2] / 4).astype(np.int64); o = np.lexsort((PC[:, 1], sq)); J = [q[a:a + MANY] for q in np.split(o, np.flatnonzero(np.diff(sq[o])) + 1) for a in range(0, len(q), MANY)]
        G = [J[q:q + 8] for q in range(0, len(J), 8)]; nw = workers.count(len(G)); print('processes', nw, flush=True); i = 0
        for g, r in zip(G, workers.run(_group, ([PC[q] for q in g] for g in G), nw, _cinit, (tris, T))):
            D[np.concatenate(g)] = r; i += len(r)
            if i // 20000 != (i - len(r)) // 20000: print(f"  {i}/{len(cand)} {time.time() - t1:.0f} s", flush=True)
        cand_ = []
    else: cand_ = cand
    for i, k in enumerate(cand_):
        x, y, z = xyz[k]; D[i] = np.minimum(np.round(C.cast(float(x), float(y), float(z)) / UNIT), 255).astype('u1')
        if i % 1000 == 0: print(f"  {i}/{len(cand)} {time.time() - t1:.0f} s", flush=True)
    body = (b'BFSP1' + struct.pack('<IBBff', len(cand), NB, len(HEIGHTS), MAXD, UNIT) + np.array(HEIGHTS, '<f4').tobytes()
            + xyz[cand].astype('<f4').tobytes() + cand.astype('<i4').tobytes() + D.tobytes())
    open(outfile, 'wb').write(zlib.compress(body, 6)); print(f"wrote {outfile} {os.path.getsize(outfile)} bytes, total {time.time() - t0:.0f} s")


if __name__ == '__main__':
    main()
