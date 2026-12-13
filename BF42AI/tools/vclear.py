"""v59z216 VEHICLE CLEARANCE (USER 2026-11-30: 'Pile-ups still happen in the 4 m sandbag gap near o_bunker - is there any way to fix this?'). FACTS [V
session scratchpad sand310.py / grow310.py / pass310.py / canal310.py]: the game's tank map is grown round every object - the Anzio sandbag wall
(Skyttevern2) ends at x 1153, the map is blocked to 1156; replays: hulls drove that 'gap' at x 1154-1165; its 4 m are ~10 m of real ground. A blocked
4 m cell a player's jeep was sampled in is opened WHOLE, the sandbags in it too. East of it the ground falls into the canal: 17 vehicles of one
10-minute round slid into the canal / off the quay and were lost (8 while 'facing', 8 on a route, 1 in a duel turn).
Output Maps/<level>/vclear.bin, 1 m bit layers over vnav.bin's fine box (brainlib/vnav.py load_clear; vdrive.py / crew.edge_guard):
 mesh  a static object's collision mesh (no floors / decks: faces within 37 deg of level) 0.35-1.8 m over the terrain in the cell
 hard  blocked cell whose centre lies within HARD_M of such a mesh: no hull centre, whatever a player's recorded cell says
 free  blocked cell (within FREE_IN_M of an open one) blocked ONLY by the map's growth: a mesh within WHY_M explains it, none within FREE_M of its centre
       (widest hull 1.9 m half + 0.1), no slope above FREE_SLOPE within 2 m, nothing wet within 3 m, no slip cell within 4 m
 slip  blocked cell on a slope >= SLIP_DEG whose steepest way down reaches water within SLIP_MAX_M: a hull that gets its middle there slides in (not under /
       on a deck: a mesh more than 1.8 m over the terrain in the cell)
File: zlib( b'BFVC1' + u32 header length + JSON header + mesh + hard + free + slip (packbits little, row-major) + mesh5 = mesh at 0.5 m (2 fw x 2 fh) ).
usage: python vclear.py <level dir> staticobjects.con colstore.pkl heightmap.raw vnav.bin out.bin"""
import sys, os, json, math, struct, time, zlib, pickle
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
VC_VER = 1
BAND = (0.35, 1.8)                                        # [D] over the terrain: what a hull's metal meets
HARD_M, FREE_M, FREE_IN_M, WHY_M, FREE_SLOPE = 1.0, 2.0, 2.0, 4.5, 24.0   # [D]
FLAT_NY = 0.8                                             # [D]
SLIP_DEG, SLIP_MAX_M, WET_M = 26.0, 30, 0.2               # [D] [V the 17 slides: they began on 28-32 deg]
def shifts(r):
    R = int(math.ceil(r)); return [(dx, dz) for dx in range(-R, R + 1) for dz in range(-R, R + 1) if (dx or dz) and dx * dx + dz * dz <= r * r + 1e-6]
def roll(m, dx, dz):
    """m moved by (dx, dz) cells, False from outside"""
    o = np.zeros_like(m); h, w = m.shape
    o[max(0, dz):h + min(0, dz), max(0, dx):w + min(0, dx)] = m[max(0, -dz):h + min(0, -dz), max(0, -dx):w + min(0, -dx)]
    return o
def grow(m, r):
    o = m.copy()
    for dx, dz in shifts(r): o |= roll(m, dx, dz)
    return o
def main():
    lvl, so, store, hm, vnp, outp = sys.argv[1:7]; t0 = time.time()
    ws = ys = wl = None
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() == "terrain.con" and os.path.basename(dp).lower() == "init" and ws is None:
                for l in open(os.path.join(dp, f), encoding="latin1"):
                    p = l.split()
                    if len(p) < 2: continue
                    k = p[0].lower()
                    if k == "geometrytemplate.worldsize": ws = float(p[1])
                    elif k == "geometrytemplate.yscale": ys = float(p[1])
                    elif k == "geometrytemplate.waterlevel": wl = float(p[1])
    os.environ.setdefault("BF_WORLD", str(ws)); os.environ.setdefault("BF_YSCALE", str(ys))
    import worldnav, geowalls
    from brainlib.vnav import VNav
    V = VNav(vnp); fw, fh, x0, z0 = V.fw, V.fh, V.x0, V.z0
    blk = np.unpackbits(np.frombuffer(V.fine, dtype=np.uint8), bitorder="little")[:fw * fh].reshape(fh, fw).astype(bool)
    T = worldnav.Terrain(open(hm, "rb").read()); H, cell, n = T.h, T.cell, T.n
    def ty(x, z):
        u, v = np.clip(x / cell, 0, n - 1.001), np.clip(z / cell, 0, n - 1.001); i0, j0 = u.astype(int), v.astype(int); fu, fv = u - i0, v - j0
        return H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i0 + 1] * fu * (1 - fv) + H[j0 + 1, i0] * (1 - fu) * fv + H[j0 + 1, i0 + 1] * fu * fv
    XX, ZZ = np.meshgrid(x0 + np.arange(fw + 1.0), z0 + np.arange(fh + 1.0)); G = ty(XX, ZZ); del XX, ZZ
    gc = (G[:-1, :-1] + G[1:, :-1] + G[:-1, 1:] + G[1:, 1:]) / 4.0
    sl = np.degrees(np.arctan(np.hypot((G[:-1, 1:] + G[1:, 1:] - G[:-1, :-1] - G[1:, :-1]) / 2.0, (G[1:, :-1] + G[1:, 1:] - G[:-1, :-1] - G[:-1, 1:]) / 2.0)))
    # ---- meshes: 0.5 m raster of their points in the hull band, 1 m raster of what lies higher (decks, roofs)
    objs = worldnav.objects(so); col = pickle.load(open(store, "rb")); tris, _own = geowalls.all_tris(objs, col)
    m5 = np.zeros((fh * 2, fw * 2), bool); over = np.zeros((fh, fw), bool)
    if len(tris):
        lo, hi = tris.min(1), tris.max(1); q = (hi[:, 0] > x0) & (lo[:, 0] < x0 + fw) & (hi[:, 2] > z0) & (lo[:, 2] < z0 + fh)
        for a, b, c in tris[q]:
            nv = np.cross(b - a, c - a); flat = abs(nv[1]) > FLAT_NY * (np.linalg.norm(nv) + 1e-12)   # a floor, a deck, a ramp: driven ON (a box's top: its sides are there)
            L = max(np.linalg.norm(b - a), np.linalg.norm(c - b), np.linalg.norm(a - c)); k = max(1, min(400, int(math.ceil(L / 0.2))))
            uu, ww = np.meshgrid(np.arange(k + 1), np.arange(k + 1)); mm = uu + ww <= k; t1 = uu[mm] / k; t2 = ww[mm] / k
            P = (1 - t1 - t2)[:, None] * a + t1[:, None] * b + t2[:, None] * c; h_ = P[:, 1] - ty(P[:, 0], P[:, 2])
            fx = np.floor((P[:, 0] - x0) * 2).astype(int); fz = np.floor((P[:, 2] - z0) * 2).astype(int); ok = (fx >= 0) & (fx < fw * 2) & (fz >= 0) & (fz < fh * 2)
            s = ok & (h_ > BAND[0]) & (h_ < BAND[1]) & (not flat); m5[fz[s], fx[s]] = True
            s = ok & (h_ >= BAND[1]); over[fz[s] // 2, fx[s] // 2] = True
    mesh = m5.reshape(fh, 2, fw, 2).any(axis=(1, 3))
    def near5(r):   # cells whose centre lies within r m of a 0.5 m mesh square (square centres at +-0.25 of the cell centre)
        o = np.zeros((fh, fw), bool); R = int(math.ceil(r)) + 1
        for dx in range(-2 * R, 2 * R):
            for dz in range(-2 * R, 2 * R):
                ex, ez = (dx + 0.5) * 0.5, (dz + 0.5) * 0.5   # 0.5 m square (2i+1+dx, 2j+1+dz) seen from the centre of cell (i, j)
                if math.hypot(max(0.0, abs(ex) - 0.25), max(0.0, abs(ez) - 0.25)) >= r: continue
                a = np.zeros((fh, fw), bool); ix = 1 + dx; iz = 1 + dz
                jx = np.arange(fw) * 2 + ix; jz = np.arange(fh) * 2 + iz; gx = (jx >= 0) & (jx < fw * 2); gz = (jz >= 0) & (jz < fh * 2)
                a[np.ix_(gz, gx)] = m5[np.ix_(jz[gz], jx[gx])]; o |= a
        return o
    wet = (gc < wl - WET_M) if wl is not None else np.zeros((fh, fw), bool)
    # ---- slip: steep cells whose steepest way down ends in water
    slip = np.zeros((fh, fw), bool)
    if wet.any():
        pad = np.pad(gc, 1, mode="edge"); best = np.zeros((fh, fw)); bi = np.zeros((fh, fw), int); D8 = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
        for k, (dx, dz) in enumerate(D8):
            dr = (gc - pad[1 + dz:1 + dz + fh, 1 + dx:1 + dx + fw]) / math.hypot(dx, dz); u = dr > best; best[u] = dr[u]; bi[u] = k
        st = sl >= SLIP_DEG - 4.0; cur = wet.copy()
        for _ in range(SLIP_MAX_M):
            nx = np.zeros_like(cur)
            for k, (dx, dz) in enumerate(D8): nx |= (bi == k) & roll(cur, -dx, -dz)
            new = st & nx & ~cur
            if not new.any(): break
            cur |= new
        deck = grow(over, 1.0)
        slip = cur & ~wet & (sl >= SLIP_DEG) & blk & ~deck
    hard = blk & near5(HARD_M)
    opn = grow(~blk, FREE_IN_M)
    free = blk & opn & ~near5(FREE_M) & near5(WHY_M) & ~grow(sl > FREE_SLOPE, 2.0) & ~grow(wet, 3.0) & ~grow(slip, 4.0) & ~over
    hdr = {"ver": VC_VER, "x0": x0, "z0": z0, "fw": fw, "fh": fh, "n": {"mesh": int(mesh.sum()), "hard": int(hard.sum()), "free": int(free.sum()), "slip": int(slip.sum()), "wet": int(wet.sum())}, "src": "tools/vclear.py (v59z216)"}
    hb = json.dumps(hdr).encode(); pk = lambda m: np.packbits(m.ravel(), bitorder="little").tobytes()
    open(outp, "wb").write(zlib.compress(b"BFVC1" + struct.pack("<I", len(hb)) + hb + pk(mesh) + pk(hard) + pk(free) + pk(slip) + pk(m5), 9))
    print("box", x0, z0, fw, fh, "water level", wl, hdr["n"], f"{time.time() - t0:.0f} s", os.path.getsize(outp), "bytes")
if __name__ == "__main__": main()
