"""s8t441 WAYS OUT OF CLOSED GROUND (USER 2026-12-13 Essen: 'One bot parachuted behind a military fence and was stuck there for about 100 seconds ... address and
make sure the fixes apply to all future map generations'). FACTS [V bf42brain.log 21:41:36-21:43 + StaticObjects.con]: bot2 left its burning Spitfire over (335,858)
and came down at (205,834), outside the factory compound (a ring of milifence_large_xp2_m1, 6 m high, x 216-350, z 780-950); the walking map is closed there (the game's
own map never reached it), the nearest open cell lay 3 m behind the fence, so every route led him into it for 100 s.
RULE [D]: for every closed cell of the walking map (and every small open patch no point lies on) the shortest real walk to the open ground: 8 neighbours, uphill to
UP_T, downhill to DOWN_T, deep water at swimming height (SWIM_F), ground outside the game's border OUT_F, never through a cell with an object between STEP_H and HEAD_H
over the ground (a man jumps what is lower). What no walk reaches is SHUT: nobody is dropped there (brainlib/wayout.py).
Output Maps/<level>/wayout.bin: zlib(uint32 n, json meta, uint16 distance in 0.5 m per cell (0 = open ground, 65535 = shut), packed bits 'covered' (an object over the cell)).
usage: python wayout.py staticobjects.con store.pkl heightmap.raw nav_<level>_nolinks.bin out.bin [Maps/<level> folder: its bounds.bin]"""
import sys, os, math, json, time, struct, pickle, zlib
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
WAYOUT_VER = 1
STEP_H, HEAD_H, COVER_H = 1.15, 1.8, 30.0   # [D] as trapaudit.py's soldier body (jump_h, head)
UP_T, DOWN_T = math.tan(math.radians(42.0)), math.tan(math.radians(55.0))   # [D] pocket.py CLIMB
FLOAT_M, SWIM_F, OUT_F, JUMP_F = 1.35, 2.2, 4.0, 1.5
MAIN_N = 3000        # [D] open ground of this many cells counts as the open map even without a point on it
def objects_grid(T, tris, box, chunk=200000):
    """-> (tall: an object at body height, low: something to jump over, cover: an object anywhere over the ground) per 1 m cell"""
    import geowalls
    x0, z0, w, h = box; tall, low, cover = (np.zeros(w * h, bool) for _ in range(3))
    mn, mx = tris.min(1), tris.max(1); t = tris[(mx[:, 0] > x0) & (mn[:, 0] < x0 + w) & (mx[:, 2] > z0) & (mn[:, 2] < z0 + h)]
    e = np.maximum(np.maximum(np.linalg.norm(t[:, 1] - t[:, 0], axis=1), np.linalg.norm(t[:, 2] - t[:, 1], axis=1)), np.linalg.norm(t[:, 0] - t[:, 2], axis=1))
    k = np.clip(np.ceil(e / 0.35).astype(int), 1, 300)
    for n in np.unique(k):
        q = t[k == n]; u, v = np.meshgrid(np.arange(n + 1), np.arange(n + 1)); ok = u + v <= n; a, b = (u[ok] / n)[None, :, None], (v[ok] / n)[None, :, None]
        step = max(1, chunk // a.shape[1])
        for s in range(0, len(q), step):
            r = q[s:s + step]; P = ((1 - a - b) * r[:, None, 0] + a * r[:, None, 1] + b * r[:, None, 2]).reshape(-1, 3)
            i, j = np.floor(P[:, 0] - x0).astype(int), np.floor(P[:, 2] - z0).astype(int); m = (i >= 0) & (j >= 0) & (i < w) & (j < h); P, i, j = P[m], i[m], j[m]
            if not len(P): continue
            rel = P[:, 1] - geowalls._tyv(T, P[:, 0], P[:, 2]); c = j * w + i
            tall[c[(rel > STEP_H) & (rel < HEAD_H)]] = True; low[c[(rel > 0.45) & (rel <= STEP_H)]] = True; cover[c[(rel >= HEAD_H) & (rel < COVER_H)]] = True
    return tall.reshape(h, w), low.reshape(h, w), cover.reshape(h, w)
def ways(grid, H, tall, low, deep, out, seeds):
    """-> distance [m] per cell to the open ground (0 there), inf where no walk leads (see RULE)"""
    from scipy import ndimage as nd
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    h, w = grid.shape; op = ~grid; lab, n = nd.label(op); size = np.bincount(lab.ravel(), minlength=n + 1); main = size >= MAIN_N; main[0] = False
    for i, j in seeds:
        if 0 <= i < w and 0 <= j < h and lab[j, i]: main[lab[j, i]] = True
    if not main.any() and n: main[1 + int(size[1:].argmax())] = True
    home = main[lab]; free = home | ~tall
    idx = np.arange(w * h).reshape(h, w); fac = np.where(deep, SWIM_F, 1.0) * np.where(out, OUT_F, 1.0) * np.where(low, JUMP_F, 1.0); R, C, V = [], [], []
    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        zs, ze, xs, xe = max(0, -dz), h - max(0, dz), max(0, -dx), w - max(0, dx); A = (slice(zs, ze), slice(xs, xe)); B = (slice(zs + dz, ze + dz), slice(xs + dx, xe + dx))
        L = math.hypot(dx, dz); up = H[B] - H[A]   # a man walks A -> B (toward the open ground); the search runs B -> A
        ok = free[A] & free[B] & ~home[A] & (up <= UP_T * L + 0.15) & (-up <= DOWN_T * L + 0.3)
        if dx and dz: ok &= free[zs:ze, xs + dx:xe + dx] & free[zs + dz:ze + dz, xs:xe]   # no squeezing between two corners
        R.append(idx[B][ok]); C.append(idx[A][ok]); V.append((L * 0.5 * (fac[A] + fac[B]))[ok])
    src = w * h; e = idx[home]; g = nd.binary_dilation(~home, np.ones((3, 3), bool))[home]; e = e[g]
    R.append(np.full(len(e), src)); C.append(e); V.append(np.full(len(e), 1e-3))
    M = coo_matrix((np.concatenate(V), (np.concatenate(R), np.concatenate(C))), shape=(src + 1, src + 1)).tocsr()
    D = dijkstra(M, directed=True, indices=src)[:src].reshape(h, w); D[home] = 0.0
    return D, home
def make(so, store, hm, navf, lvl=None):
    import worldnav, geowalls, shoregen
    m, g, wl = shoregen.nav_read(navf); box = (int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"])); x0, z0, w, h = box
    objs = worldnav.objects(so); T = worldnav.Terrain(open(hm, "rb").read()); tris, own = geowalls.all_tris(objs, pickle.load(open(store, "rb")))
    X, Z = np.meshgrid(np.arange(w) + x0 + 0.5, np.arange(h) + z0 + 0.5); Y = geowalls._tyv(T, X, Z); deep = np.zeros((h, w), bool); H = Y
    if wl is not None: deep = Y < float(wl) - FLOAT_M; H = np.maximum(Y, float(wl) - FLOAT_M)
    tall, low, cover = objects_grid(T, tris, box) if len(tris) else (np.zeros((h, w), bool),) * 3
    out = np.zeros((h, w), bool)
    if lvl:
        try:
            from brainlib import bounds
            B = bounds.load(BF42AI, os.path.basename(os.path.normpath(lvl)), lambda *_: None)
            if B is not None: n = B.n; o = np.unpackbits(np.frombuffer(B.mb, np.uint8))[:n * n].reshape(n, n) > 0; out = o[np.clip((Z / B.c).astype(int), 0, n - 1), np.clip((X / B.c).astype(int), 0, n - 1)]
        except Exception as e: print("border not used:", repr(e))
    seeds = [(int(p[0] - x0), int(p[1] - z0)) for p in (m.get("cps") or {}).values()]
    D, home = ways(g > 0, H, tall, low, deep, out, seeds); shut = ~np.isfinite(D)
    q = np.where(shut, 65535, np.minimum(np.ceil(np.where(shut, 0, D) * 2.0), 65000)).astype("<u2")
    info = {"_ver": WAYOUT_VER, "x0": x0, "z0": z0, "w": w, "h": h, "open": int(home.sum()), "closed": int((~home).sum()), "shut": int(shut.sum()), "ways": int((~home & ~shut).sum()),
            "far": int((np.where(shut, 0, D) > 100.0).sum()), "tall": int(tall.sum())}
    return info, q, cover
def write(fp, info, q, cover):
    b = json.dumps(info).encode(); tmp = fp + ".tmp"
    with open(tmp, "wb") as f: f.write(zlib.compress(struct.pack("<I", len(b)) + b + q.tobytes() + np.packbits(cover).tobytes(), 6))
    os.replace(tmp, fp)
if __name__ == "__main__":
    t0 = time.time(); info, q, cover = make(*sys.argv[1:5], sys.argv[6] if len(sys.argv) > 6 else None); write(sys.argv[5], info, q, cover)
    print(f"wrote {sys.argv[5]}: {info} in {time.time() - t0:.0f} s")
