"""s8t499 VEHICLE LEDGES (USER 2026-12-22 'Fix the bridges'). FACTS [V server round 05:49-06:01 bf1918 Amiens + collision meshes, scratchpad meshmap.py]: two
bg_smallbridge1_m1 stand end to end at (1484-1526,1070-1083), their road at y 78.8, the ground beside them at 74-76. The game's own tank map calls the road AND the
ground beside it open and has one layer, the planner's 4 m cells know no heights: routes from the low ground led up the bridge's side ((1506,1082) -> (1502,1082)),
one FT17 rammed it for 6 min (22 VSTUCK), a Mark IV on the road drove off its side. tools/vdeck.py had found the bridge ('100 % on the tank map') and left it out:
the map drives over it already.
RULE [D], from what vehicles meet alone (every static object's FIRST collision mesh, no template names):
  surface = per 0.5 m point the terrain or the highest flat face over it (tools/vdeck.py)
  road    = a raised surface of ROAD_MIN_M2 and more that is reached from the ground over small steps (no roof, sandbag, crate); a trench up to 3 m wide is driven over
  ledge   = the surface falls more than LEDGE_M from such a road to the neighbouring point and both 1 m cells are open on the tank map
  closed  = the 1 m cells on the ledge's LOWER side (8 neighbours): no hull gets nearer to it than half its width anyway. The planner's steps (FINEWALL), its
            smoothing and the driver's look ahead read those cells
  under   = the ledge's upper side has CLEAR_M of air under it (a road may pass under the bridge): listed apart - brainlib/vnav.py set_ledges decides
  strip   = 1 m cells the tank map blocks on such a road that runs from one end to the other (END_*: a bridge) where it runs on level and bare, STRIP_M wide at most from open road to open road. FACT [V round 11:05 Amiens
            + cellbits.py]: the end wall UNDER the bridge at (1516,1073-1087) is a blocked line and 'metal' (tools/vclear.py measures from the terrain) right across
            the road 3 m above it: Mark4_beute and a Daimler stood before it ('cell ahead blocked'), routes squeezed round its end
  road    = the runs of level, bare road cells: metal of the terrain's layers there lies under the road
  top     = open cells with something standing on a bridge's road (s8t500; sandbags on the Amiens bridge at (1490,1079): unknown to the drivers, a truck stood before them)
Output Maps/<level>/vledge.json {cells ["x,z"], under ["x,z"], strip ["x,z"], top ["x,z"], road [[z, x0, x1]]}. Build switch vledge.
usage: python vledge.py <level dir> staticobjects.con colstore.pkl heightmap.raw vnav.bin out.json"""
import sys, os, json, math, time, pickle
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
VL_VER = 3
TOP_R, TOP_M, RAIL_M = 8, 0.7, 4   # [D] s8t500 points: things up to 8 m wide on a bridge's road; higher than this over the road = no vehicle rolls over it
STRIP_M, SEAM_R, SEAM_M2, BAND = 4, 2, 5.0, (0.5, 2.5)   # [D] SEAM_R (points): gaps up to 2 m wide and SEAM_M2 large; a blocked strip across a road; the heights over the road a hull fills
LEDGE_M, CLEAR_M, RES, FLAT_COS, FACE_MIN_M2 = 1.0, 3.0, 0.5, math.cos(math.radians(30.0)), 0.05   # [D] LEDGE_M: over what tracks climb; CLEAR_M: a tank's height and a hand (no limit upwards: the roads of Husky and the Bulge lie 33-35 m over their gorges)
RAISED_M, ROAD_MIN_M2, GAP_R, STEP_M, SEED_MIN = 0.35, 30.0, 3, 0.45, 4
END_MIN, END_F, ENDS_F, LONG_F = 10, 0.3, 0.8, 1.3   # [V dbgends.py, 21 maps] bridges: 24-98 ground contacts in the first and in the last fifth of the length (37-52 % each), 0-3 between, 1.4-14 times as long as wide; roofs, watermills: one side or under 26 % at the lesser end
# [D] SEED_MIN: ground meets it over at least 2 m; [D] GAP_R (points): a gap up to 3 m wide - a trench - is driven over


def surface(tris, ground, x0, z0, w, h):
    """-> (S surface height, G terrain, U underside of what lies over the terrain (inf: nothing / it stands on the ground)) at RES points, w x h points from (x0, z0)"""
    X = x0 + (np.arange(w) + 0.5) * RES; Z = z0 + (np.arange(h) + 0.5) * RES
    G = np.concatenate([np.asarray(ground(*np.meshgrid(X, Z[a:a + 256])), np.float32) for a in range(0, h, 256)]); S = G.copy(); U = np.full_like(G, np.inf)
    if not len(tris): return S, G, U
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]); ln = np.linalg.norm(n, axis=1) + 1e-12
    for t in tris[(np.abs(n[:, 1]) / ln >= FLAT_COS) & (ln / 2.0 >= FACE_MIN_M2)]:
        i0, i1 = max(0, int((t[:, 0].min() - x0) / RES)), min(w, int((t[:, 0].max() - x0) / RES) + 1); j0, j1 = max(0, int((t[:, 2].min() - z0) / RES)), min(h, int((t[:, 2].max() - z0) / RES) + 1)
        if i0 >= i1 or j0 >= j1: continue
        a, b, c = t; d = (b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0])
        if abs(d) < 1e-9: continue
        g = G[j0:j1, i0:i1]
        if t[:, 1].max() < g.min(): continue
        x, z = X[None, i0:i1] - a[0], Z[j0:j1, None] - a[2]; u = (x * (c[2] - a[2]) - z * (c[0] - a[0])) / d; v = ((b[0] - a[0]) * z - (b[2] - a[2]) * x) / d
        y = a[1] + u * (b[1] - a[1]) + v * (c[1] - a[1]); m = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (y > g + 0.05)
        if not m.any(): continue
        s = S[j0:j1, i0:i1]; q = m & (y > s); s[q] = y[q]; k = U[j0:j1, i0:i1]; q = m & (y < k); k[q] = y[q]
    return S, G, U


def driven(S, G, road, op, span=False):
    """the raised points (road) reached from open ground over steps of at most STEP_M between neighbouring points: a roof nobody drives up to is no road. span: only roads from one end to
    the other - they meet the ground at both ends of their length and hardly between (a bridge); a roof does so on one side, trench works everywhere"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    h, w = S.shape; ix = np.full((h, w), -1, np.int32); zz, xx = np.nonzero(road); ix[zz, xx] = np.arange(len(zz)); A, B = [], []; seed = np.zeros(len(zz), bool); gnd = op & ~road
    for dz, dx in ((0, 1), (1, 0), (0, 2), (2, 0), (0, 3), (3, 0)):   # (2, 3 points: over the seam between two pieces of a bridge)
        a, b = (slice(0, h - dz), slice(0, w - dx)), (slice(dz, h), slice(dx, w)); st = np.abs(S[a] - S[b]) <= STEP_M
        m = road[a] & road[b] & st; A.append(ix[a][m]); B.append(ix[b][m])
        for p, q in ((a, b), (b, a)): seed[ix[p][road[p] & gnd[q] & st]] = True
    A, B = np.concatenate(A), np.concatenate(B); n, cl = connected_components(coo_matrix((np.ones(len(A), np.int8), (A, B)), shape=(len(zz), len(zz))), directed=False)
    c = np.bincount(cl, weights=seed, minlength=n)
    if span:
        good = np.zeros(n, bool)
        for k in np.flatnonzero((c >= 2 * END_MIN) & (np.bincount(cl, minlength=n) * RES * RES >= ROAD_MIN_M2)).tolist():
            q = np.flatnonzero(cl == k); P = np.stack([xx[q], zz[q]], 1) * RES; P -= P.mean(0); v = np.linalg.eigh(np.cov(P.T))[1]; t, t2 = P @ v[:, 1], P @ v[:, 0]; f = ((t - t.min()) / (np.ptp(t) + 1e-9))[seed[q]]; a, b = (f < 0.2).sum(), (f > 0.8).sum()
            good[k] = min(a, b) >= max(END_MIN, END_F * len(f)) and a + b >= ENDS_F * len(f) and np.ptp(t) >= LONG_F * np.ptp(t2)
        c = np.where(good, c, 0)
    out = np.zeros((h, w), bool); ok = c[cl] >= SEED_MIN; out[zz[ok], xx[ok]] = True; return out


def ledges(S, G, U, blk):
    """blk = the tank map's 1 m cells (True = blocked), S / G / U at 0.5 m over the same ground -> (closed cells, cells under a high deck) as bool arrays like blk"""
    from scipy import ndimage
    fh, fw = blk.shape; h, w = S.shape; op = np.repeat(np.repeat(~blk, 2, 0), 2, 1); low = np.zeros((h, w), bool); lowu = np.zeros((h, w), bool)
    road = (S > G + RAISED_M) & op; core = ndimage.binary_opening(road, np.ones((5, 5), bool)); lab, n = ndimage.label(core)   # a raised surface at least 2.5 m wide ...
    if n: a = np.bincount(lab.ravel()); a[0] = 0; core = (a * RES * RES >= ROAD_MIN_M2)[lab]   # ... and ROAD_MIN_M2 large: a sandbag, a wall, a crate is none
    if core.any(): road &= driven(S, G, road, op); core &= road
    if not core.any(): return np.zeros_like(blk), np.zeros_like(blk)
    zz, xx = np.nonzero(ndimage.binary_dilation(core, iterations=3) & road); z0, z1, x0, x1 = max(0, zz.min() - 12), zz.max() + 13, max(0, xx.min() - 12), xx.max() + 13   # (the part of the map with such surfaces)
    W = (slice(z0, z1), slice(x0, x1)); S_, op_ = S[W], op[W]; up = (ndimage.binary_dilation(core, iterations=3) & road)[W]; air = (U[W] - G[W] >= CLEAR_M) & up   # (woodbrdg, bridge_big: no flat underside in their mesh, only the road's own face - they count as open below)
    yy, xk = np.ogrid[-GAP_R:GAP_R + 1, -GAP_R:GAP_R + 1]; F = S_ if not GAP_R else ndimage.minimum_filter(ndimage.maximum_filter(S_, footprint=yy * yy + xk * xk <= GAP_R * GAP_R + 1), footprint=yy * yy + xk * xk <= GAP_R * GAP_R + 1)   # a gap (trench) a tank drives over is none
    hh, ww = S_.shape
    for dz, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        A = (slice(0, hh - dz), slice(0, ww - dx) if dx >= 0 else slice(-dx, ww)); B = (slice(dz, hh), slice(dx, ww) if dx >= 0 else slice(0, ww + dx)); ok = op_[A] & op_[B]
        for P, Q in ((A, B), (B, A)):   # P the upper point, Q the lower one
            m = ok & up[P] & (S_[P] - S_[Q] > LEDGE_M) & (S_[P] - F[Q] > LEDGE_M); low[W][Q] |= m & ~air[P]; lowu[W][Q] |= m & air[P]
    f = lambda a: a.reshape(fh, 2, fw, 2).any((1, 3))
    c = f(low); u = f(lowu) & ~c; return c & ~blk, u & ~blk


def metal(S, R, tris):
    """the cells of R (1 m, bool) with metal in a hull's height over the surface S (0.5 m): walls too thin to be a surface of their own"""
    fh, fw = R.shape; out = np.zeros_like(R); I = np.zeros((fh + 1, fw + 1), np.int64); I[1:, 1:] = R.cumsum(0).cumsum(1); lo, hi = tris.min(1), tris.max(1)
    a, b = np.clip(np.floor(lo[:, 0]).astype(int), 0, fw), np.clip(np.floor(hi[:, 0]).astype(int) + 1, 0, fw); c, d = np.clip(np.floor(lo[:, 2]).astype(int), 0, fh), np.clip(np.floor(hi[:, 2]).astype(int) + 1, 0, fh)
    for t in tris[(a < b) & (c < d) & (I[d, b] - I[c, b] - I[d, a] + I[c, a] > 0)]:
        n = int(min(400, max(np.linalg.norm(t[1] - t[0]), np.linalg.norm(t[2] - t[0]), np.linalg.norm(t[2] - t[1])) / 0.2 + 2)); u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n)); m = u + v <= 1.0 + 1e-9; u, v = u[m][:, None], v[m][:, None]
        p = t[0] + u * (t[1] - t[0]) + v * (t[2] - t[0]); i, j = np.floor(p[:, 0]).astype(int), np.floor(p[:, 2]).astype(int); m = (i >= 0) & (j >= 0) & (i < fw) & (j < fh); p, i, j = p[m], i[m], j[m]
        dy = p[:, 1] - S[np.minimum((p[:, 2] * 2).astype(int), 2 * fh - 1), np.minimum((p[:, 0] * 2).astype(int), 2 * fw - 1)]; m = (dy > BAND[0]) & (dy < BAND[1]); out[j[m], i[m]] = True
    return out & R


def tops(S, G, rd, blk, tris):
    """rd = the road points of bridges (0.5 m) -> the open cells (1 m) with something standing on the road (sandbags, crates, a wreck): the metal layers and the building layers measure from
    the terrain, up to about 2.5 m - they know nothing of what stands on a high road. The road's outermost metre belongs to its railings"""
    from scipy import ndimage
    fh, fw = blk.shape; no = np.zeros_like(blk); zz, xx = np.nonzero(rd)
    if not len(zz): return no
    m = 2 * TOP_R + 4; z0, z1, x0, x1 = max(0, zz.min() - m) // 2 * 2, min(2 * fh, (zz.max() + m) // 2 * 2), max(0, xx.min() - m) // 2 * 2, min(2 * fw, (xx.max() + m) // 2 * 2); W = (slice(z0, z1), slice(x0, x1)); w = (slice(z0 // 2, z1 // 2), slice(x0 // 2, x1 // 2))
    r, s, g = rd[W], S[W], G[W]
    near = ndimage.distance_transform_edt(~r); fp = ndimage.distance_transform_edt(near <= TOP_R) > TOP_R   # the road with its holes up to 2 x TOP_R points closed
    fp &= s > g + LEDGE_M; i = ndimage.distance_transform_edt(~r, return_distances=False, return_indices=True); y = s[i[0], i[1]]; q = lambda a: a.reshape((z1 - z0) // 2, 2, (x1 - x0) // 2, 2)
    ins = ndimage.binary_erosion(q(fp).all((1, 3)), np.ones((3, 3), bool)); out = no.copy()
    if not ins.any(): return out
    big = q((s - y > TOP_M) & fp).any((1, 3)); t = tris - np.array([x0 // 2, 0.0, z0 // 2]); me = metal(ndimage.maximum_filter(y, 3), ins, t); hit = ins & (big | me) & ~blk[w]
    way = q(fp).all((1, 3)) & ~blk[w]; rim = ~ndimage.binary_erosion(ins, np.ones((5, 5), bool)); lab, n = ndimage.label(hit, np.ones((3, 3), int)); e = np.ones((3, 3), bool)
    for k, (a, b) in enumerate(ndimage.find_objects(lab), 1):
        c = lab[a, b] == k
        if max(c.shape) >= RAIL_M and rim[a, b][c].all(): continue   # a railing a metre further in
        v = (slice(max(0, a.start - 8), a.stop + 8), slice(max(0, b.start - 8), b.stop + 8)); c = lab[v] == k; l0, n0 = ndimage.label(ndimage.binary_erosion(way[v], e)); l1, n1 = ndimage.label(ndimage.binary_erosion(way[v] & ~c, e))
        lost = (l0 > 0) & (l1 == 0) & ~ndimage.binary_dilation(c, np.ones((5, 5), bool))
        if n1 and not lost.any() and all(len(np.unique(l1[(l0 == i) & (l1 > 0)])) == 1 for i in range(1, n0 + 1)): out[w][v] |= c   # (never right across the road: a beam, a gate - whoever comes there finds out)
    return out


def strips(S, G, blk, tris):
    """tris in map cells (x - x0, y, z - z0) -> (blocked cells to open, level and bare road cells, open cells with something on the road) as bool arrays like blk"""
    from scipy import ndimage
    fh, fw = blk.shape; op = np.repeat(np.repeat(~blk, 2, 0), 2, 1); no = np.zeros_like(blk); yy, xk = np.ogrid[-SEAM_R:SEAM_R + 1, -SEAM_R:SEAM_R + 1]; fo = yy * yy + xk * xk <= SEAM_R * SEAM_R + 1
    F = ndimage.minimum_filter(ndimage.maximum_filter(S, footprint=fo), footprint=fo); lab, n = ndimage.label(F - S > STEP_M, np.ones((3, 3), int)); a = np.bincount(lab.ravel(), minlength=n + 1); a[0] = 1 << 30
    S = np.where((a * RES * RES <= SEAM_M2)[lab], F, S)   # the wedge-shaped seams between a bridge's pieces are no holes and their ends no walls; a trench is long and stays one
    rd = S > G + RAISED_M; core = ndimage.binary_opening(rd & op & (S > G + LEDGE_M), np.ones((5, 5), bool)); lab, n = ndimage.label(core)   # a road the tank map drives on, on both sides
    if n: a = np.bincount(lab.ravel()); a[0] = 0; core = (a * RES * RES >= ROAD_MIN_M2)[lab]
    if not core.any(): return no, no, no
    rd = driven(S, G, rd & ndimage.binary_dilation(core, iterations=3 + 2 * STRIP_M), op, span=True); top = tops(S, G, rd, blk, tris); core = ndimage.binary_dilation(core, iterations=3).reshape(fh, 2, fw, 2).all((1, 3)); q = S.reshape(fh, 2, fw, 2); R = rd.reshape(fh, 2, fw, 2).all((1, 3)) & (q.max((1, 3)) - q.min((1, 3)) <= STEP_M)
    if not R.any(): return no, no, top
    me = metal(ndimage.maximum_filter(S, 5), ndimage.binary_dilation(R, iterations=2), tris)   # over the highest surface within 1 m: at the road's edge its own side is no wall
    R &= ~me; H = q.max((1, 3)); Y = q.mean((1, 3)); D = (S - G).reshape(fh, 2, fw, 2).min((1, 3))
    R &= D > LEDGE_M   # what the terrain's layers call blocked lies UNDER the road; a floor of half a metre has nothing under it, the wall beside it is real
    if not R.any(): return no, no, top
    free = R & ~ndimage.binary_dilation(me, np.ones((3, 3), bool)) & (ndimage.maximum_filter(H, 3) - Y <= STEP_M)   # nothing stands on the road within a hull's half width
    ok = R & ~blk & core; out = no.copy(); zz, xx = np.nonzero(R & blk)
    for z, x in zip(zz.tolist(), xx.tolist()):
        for dz, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
            L = []
            for s in (1, -1):   # to the first open road cell on either side, over level bare road only
                y = Y[z, x]
                for i in range(1, STRIP_M + 1):
                    a, b = z + s * i * dz, x + s * i * dx
                    if not (0 <= a < fh and 0 <= b < fw) or not R[a, b] or abs(Y[a, b] - y) > STEP_M: break
                    y = Y[a, b]
                    if ok[a, b]: L.append((i, free[a, b])); break
            if len(L) == 2 and L[0][0] + L[1][0] <= STRIP_M + 1 and (free[z, x] or not (L[0][1] or L[1][1])): out[z, x] = True; break   # (beside a railing where the open road on both sides runs beside it too)
    return out, (ok | out) & ~top, top


def main():
    lvl, so, store, hm, vnp, outp = sys.argv[1:7]; t0 = time.time(); ws = ys = None
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() == "terrain.con" and os.path.basename(dp).lower() == "init" and ws is None:
                for l in open(os.path.join(dp, f), encoding="latin1"):
                    p = l.split()
                    if len(p) < 2: continue
                    k = p[0].lower()
                    if k == "geometrytemplate.worldsize": ws = float(p[1])
                    elif k == "geometrytemplate.yscale": ys = float(p[1])
    os.environ.setdefault("BF_WORLD", str(ws)); os.environ.setdefault("BF_YSCALE", str(ys))
    import worldnav, fastgeo, vdeck
    from bsw import switch
    from brainlib.vnav import VNav
    out = {"_ver": VL_VER, "_source": "tools/vledge.py (s8t499): 1 m cells of the tank map at the foot of a ledge no vehicle climbs", "cells": [], "under": [], "strip": [], "top": [], "road": []}
    if switch("vledge", True):
        V = VNav(vnp); blk = np.unpackbits(np.frombuffer(V.fine, dtype=np.uint8), bitorder="little")[:V.fw * V.fh].reshape(V.fh, V.fw).astype(bool); T = worldnav.Terrain(open(hm, "rb").read()); t1 = time.time()
        tris, own = vdeck.first_tris(worldnav.objects(so), pickle.load(open(store, "rb"))); t2 = time.time()
        def ground(x, z): return np.asarray(fastgeo.ground(T, x.ravel(), z.ravel())).reshape(x.shape)
        S, G, U = surface(tris, ground, int(V.x0), int(V.z0), V.fw * 2, V.fh * 2); t3 = time.time(); c, u = ledges(S, G, U, blk); t4 = time.time(); st, rc, tp = strips(S, G, blk, tris - np.array([int(V.x0), 0.0, int(V.z0)]))
        for n_, m in (("cells", c), ("under", u), ("strip", st), ("top", tp)): zz, xx = np.nonzero(m); out[n_] = [f"{int(V.x0) + a},{int(V.z0) + b}" for b, a in zip(zz.tolist(), xx.tolist())]
        for z in np.nonzero(rc.any(1))[0].tolist():
            e = np.flatnonzero(np.diff(np.concatenate([[0], rc[z].astype(np.int8), [0]]))).tolist(); out["road"] += [[int(V.z0) + z, int(V.x0) + a, int(V.x0) + b - 1] for a, b in zip(e[::2], e[1::2])]
        print(f"vledge: load {t1 - t0:.0f} s, meshes {t2 - t1:.0f} s, surface {t3 - t2:.0f} s ({len(tris)} triangles), ledges {t4 - t3:.0f} s, strips {time.time() - t4:.0f} s", flush=True)
    json.dump(out, open(outp, "w")); print(f"vledge: {len(out['cells'])} cells at the foot of a ledge, {len(out['under'])} under high decks, {len(out['strip'])} blocked cells across a level road, {len(out['top'])} with something standing on a bridge's road, {sum(b - a + 1 for _, a, b in out['road'])} m2 of raised road -> {outp} ({time.time() - t0:.0f} s)")


if __name__ == "__main__": main()
