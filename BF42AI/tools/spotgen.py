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
import worldnav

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
    for i, k in enumerate(cand):
        x, y, z = xyz[k]; D[i] = np.minimum(np.round(C.cast(float(x), float(y), float(z)) / UNIT), 255).astype('u1')
        if i % 1000 == 0: print(f"  {i}/{len(cand)} {time.time() - t1:.0f} s", flush=True)
    body = (b'BFSP1' + struct.pack('<IBBff', len(cand), NB, len(HEIGHTS), MAXD, UNIT) + np.array(HEIGHTS, '<f4').tobytes()
            + xyz[cand].astype('<f4').tobytes() + cand.astype('<i4').tobytes() + D.tobytes())
    open(outfile, 'wb').write(zlib.compress(body, 9)); print(f"wrote {outfile} {os.path.getsize(outfile)} bytes, total {time.time() - t0:.0f} s")


if __name__ == '__main__':
    main()
