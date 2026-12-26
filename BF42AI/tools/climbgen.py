"""s8t500 HILLSPEED (MAPGEN 58): the level's true terrain heights and the steepest climb of every step of the route planner -> Maps/<level>/climb.bin
(why, and what the brain does with it: brainlib/hillspeed.py). vnav.bin has one height per 4 m cell, taken at its centre between the terrain's own points: a
crater wall of 27 degrees reads 0-19 there.
usage: py climbgen.py <level init folder> <heightmap.raw> <vnav.bin> <out>
climb.bin = zlib("BFCL1", u32 n, json {x0, z0, s, nx, nz, q, w, h, c, bins}, nx * nz uint16 heights (x q = metres; point i, j at x0 + i * s, z0 + j * s), then per
planner cell 8 bytes: the climb bin (brainlib/hillspeed.BINS) of a step in each of vnav.EDGE_DIRS)."""
import sys, os, json, struct, zlib
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [H, os.path.join(H, "pylib"), os.path.join(H, "tools")]
import numpy as np
CG_VER, PAD_M = 1, 12.0


def scale(lvl):
    """(worldSize, yScale) of a level's Init/Terrain.con"""
    ws = ys = None
    for dp, _, fs in os.walk(lvl):
        for f in fs:
            if f.lower() != "terrain.con" or os.path.basename(dp).lower() != "init" or ws is not None: continue
            for l in open(os.path.join(dp, f), encoding="latin1"):
                p = l.split()
                if len(p) < 2: continue
                k = p[0].lower()
                if k == "geometrytemplate.worldsize": ws = float(p[1])
                elif k == "geometrytemplate.yscale": ys = float(p[1])
    return ws, ys


def heights(raw, ws, ys):
    """(heights [z][x] in metres, metres between two points) of a Heightmap.raw"""
    n = int(round((len(raw) // 2) ** 0.5)); return np.frombuffer(raw, "<u2")[:n * n].reshape(n, n) * (float(ys) / 256.0), float(ws) / n


def ground(A, s, x, z):
    """bilinear terrain height at arrays x, z"""
    n = A.shape[0]; u, v = np.clip(x / s, 0.0, n - 1.0), np.clip(z / s, 0.0, n - 1.0); i, j = u.astype(int), v.astype(int); fu, fv = u - i, v - j; i1, j1 = np.minimum(i + 1, n - 1), np.minimum(j + 1, n - 1)
    return A[j, i] * (1 - fu) * (1 - fv) + A[j, i1] * fu * (1 - fv) + A[j1, i] * (1 - fu) * fv + A[j1, i1] * fu * fv


def steps(A, s, x0, z0, c, w, h):
    """per planner cell and step direction the bin of the steepest climb over SPAN_M met on the way (h, w, 8) uint8"""
    from brainlib.hillspeed import RISE, SPAN_M
    from brainlib.vnav import EDGE_DIRS
    zz, xx = np.mgrid[0:h, 0:w]; X, Z = x0 + (xx + 0.5) * c, z0 + (zz + 0.5) * c; out = np.zeros((h, w, 8), np.uint8)
    for d, (ox, oz) in enumerate(EDGE_DIRS):
        L = c * float(np.hypot(ox, oz)); ux, uz = ox * c / L, oz * c / L; n = max(1, int(round(L))); top = np.full((h, w), -9.0)
        for t in range(n + 1):
            a = L * t / n; f, b = a + SPAN_M / 2, a - SPAN_M / 2; top = np.maximum(top, (ground(A, s, X + ux * f, Z + uz * f) - ground(A, s, X + ux * b, Z + uz * b)) / SPAN_M)
        out[:, :, d] = np.searchsorted(np.array(RISE[1:]), top, side="right")
    return out


def main():
    lvl, hm, vnp, outp = sys.argv[1:5]; ws, ys = scale(lvl)
    if not ws or not ys: print("climbgen: no worldSize / yScale in Init/Terrain.con"); sys.exit(1)
    from brainlib.hillspeed import BINS
    from brainlib.vnav import VNav
    V = VNav(vnp); A, s = heights(open(hm, "rb").read(), ws, ys); B = steps(A, s, V.x0, V.z0, V.c, V.w, V.h); n = A.shape[0]
    i0, j0 = max(0, int((V.x0 - PAD_M) // s)), max(0, int((V.z0 - PAD_M) // s)); i1, j1 = min(n, int((V.x0 + V.w * V.c + PAD_M) // s) + 2), min(n, int((V.z0 + V.h * V.c + PAD_M) // s) + 2)
    C = A[j0:j1, i0:i1]; q = max(float(C.max()), 1.0) / 65535.0; m = json.dumps(dict(ver=CG_VER, x0=i0 * s, z0=j0 * s, s=s, nx=i1 - i0, nz=j1 - j0, q=q, w=V.w, h=V.h, c=V.c, bins=list(BINS))).encode()
    raw = b"BFCL1" + struct.pack("<I", len(m)) + m + np.round(C / q).astype("<u2").tobytes() + B.tobytes()
    with open(outp, "wb") as f: f.write(zlib.compress(raw, 6))
    g = np.frombuffer(bytes(V.grid), np.uint8).reshape(V.h, V.w) == 0; k = np.bincount(B[g].max(1), minlength=len(BINS)) if g.any() else []
    print(f"climbgen: {i1 - i0} x {j1 - j0} terrain points {s:g} m apart; open cells by their steepest step (from {'/'.join('%d' % b for b in BINS)} deg): {[int(v) for v in k]}; {os.path.getsize(outp)} bytes")


if __name__ == "__main__": main()
