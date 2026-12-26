"""doorcheck.py (s8t441) - which way-in points of the building map can really be reached from the street. One build step of tools/mapbuild.py, before bldlinks.
An 'entry' node (flag 2 of nav_bld.bin) is handed over to the walking map at the nearest open cell (Nav.open_k, 1-2 m). FACT [V Essen, simulated round t441essen + way9.py]: nobody looked
whether a wall stands between the two: at the Wasserfall bunker the open ground west of a low wall counted as the way in of the alcove behind it - 3 of 8 men sent to the gun stood at that wall
('all behind something') and gave up; the real way in is round the corner, 4 m further. The same choice feeds the paths through buildings (bldlinks.py), the rooms' street doors (brainlib/spots.py).
Here the straight walk node <-> cell is tested against the collision meshes at the walker's heights (worldnav.CLEAR); a node keeps the nearest open cell it can be walked to from, or none.
usage: python3 doorcheck.py StaticObjects.con store.pkl Heightmap.raw nav_<lk>_nolinks.bin nav_bld.bin out.json [nav_<lk>.bin: its links are counted, info 'bad_links']
output: {"_ver": 1, "n": nodes of nav_bld, "cell": {node: [x, z] (metre corner of the cell) or 0}} - only nodes whose nearest cell is behind something; read by brainlib/doorcells.py"""
import sys, os, json, time, pickle, math, struct
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "..", "brainlib"), os.path.join(HERE, "..")]
import numpy as np
import worldnav, geowalls, fastgeo
import navio   # s8t501: walking maps, packed or not
import nav as navmod, navgraph
R = 2                  # [D] cells looked at (as bldlinks)
DY_M = 1.0             # [D] a cell's ground this much over / under the node: tested level (bank, pit: the height says nothing about the wall)


def make(so, store, hm, navp, bldp, folder=None):
    objs = worldnav.objects(so); T = worldnav.Terrain(open(hm, "rb").read()); tris = geowalls.all_tris(objs, pickle.load(open(store, "rb")))[0]
    nv = navmod.Nav(navp); G = navgraph.NavGraph(bldp); F, BR = G.flags, G.bridge
    if folder:   # s8t510 OPENLINK
        try: from brainlib import navrules as nr_
        except ImportError: import navrules as nr_
        nr_.open_ground(nv, folder)
    E = [k for k in range(G.n) if F[k] & 2 and not BR[k]]; info = {"entry": len(E), "own": 0, "ok": 0, "moved": 0, "none": 0, "far": 0}; cell = {}
    if not E or not len(tris): return G.n, cell, info
    P = np.array([G.p(k) for k in E]); lo, hi = P.min(0) - 5, P.max(0) + 5; tris = np.asarray(tris, float); t0_, t1_ = tris.min(1), tris.max(1); Z = fastgeo.Tris(tris[(t1_[:, 0] >= lo[0]) & (t0_[:, 0] <= hi[0]) & (t1_[:, 2] >= lo[2]) & (t0_[:, 2] <= hi[2])]); W = []
    for k in E:
        x, y, z = G.p(k); c0 = nv._k(x, z)
        d0 = nv.open_k(x, z, R); own = c0 is not None and not nv.grid[c0]
        if d0 is None: info["far"] += 1; continue
        C = []
        for oz in range(-R, R + 1):
            for ox in range(-R, R + 1):
                c = nv._k(x + ox, z + oz)
                if c is not None and not nv.grid[c]: cx, cz = nv.x0 + c % nv.w, nv.z0 + c // nv.w; C.append((c != d0, math.hypot(cx + 0.5 - x, cz + 0.5 - z), c, cx, cz))
        W.append((k, (x, y, z), sorted(C), d0, own))
    res = [None] * len(W); left = list(range(len(W))); r = 0
    while left:   # every node's nearest cell, then the next one of those still without
        left = [i for i in left if r < len(W[i][2])]
        if not left: break
        A = np.array([W[i][1] for i in left], float); B = np.array([W[i][2][r][3:5] for i in left], float) + 0.5; ty = fastgeo.ground(T, B[:, 0], B[:, 1]); ty = np.where(np.abs(ty - A[:, 1]) <= DY_M, ty, A[:, 1])   # to the middle of the cell, where the walking map puts a man: the wall may run through the cell itself (Wasserfall: x 331.5 | 331.8)
        bad = Z.blocked(A, np.stack([B[:, 0], ty, B[:, 1]], 1), worldnav.CLEAR); q = np.flatnonzero(bad & (np.abs(ty - A[:, 1]) > 0.05))
        if len(q): bad[q] = Z.blocked(A[q], np.stack([B[q, 0], A[q, 1], B[q, 1]], 1), worldnav.CLEAR)   # FACT [V Broodseinde trenches]: their floor lies 0.3-0.6 m over the ground, a line down to the ground hits the floor itself - level at the man's height nothing stands there
        bad = bad.tolist()
        for i, b in zip(left, bad):
            if not b: res[i] = W[i][2][r][2:5]
        left = [i for i, b in zip(left, bad) if b]; r += 1
    for (k, _, _, d0, own), good in zip(W, res):
        if good is None: cell[k] = 0; info["none"] += 1
        elif good[0] != d0: cell[k] = [int(good[1]), int(good[2])]; info["moved"] += 1
        else: info["own" if own else "ok"] += 1
    return G.n, cell, info


def bad_links(linked, cell):
    """links of a finished walking map whose end uses a way-in point behind a wall"""
    if not os.path.exists(linked): return 0
    with navio.opened(linked) as f: m = json.loads(f.read(struct.unpack("<I", f.read(4))[0])); L = m.get("links") or []
    bad = lambda c, k: k in cell and (not cell[k] or cell[k] != [int(m["x0"] + c % m["w"]), int(m["z0"] + c // m["w"])])
    return sum(1 for l in L if bad(l[0], l[3]) or bad(l[1], l[4]))


if __name__ == "__main__":
    t0 = time.time(); n, cell, info = make(*sys.argv[1:6], os.path.dirname(os.path.abspath(sys.argv[6]))); info["bad_links"] = bad_links(sys.argv[7], cell) if len(sys.argv) > 7 else 0
    with open(sys.argv[6] + ".part", "w") as f: json.dump({"_ver": 1, "n": n, "info": info, "cell": {str(k): v for k, v in cell.items()}}, f)
    os.replace(sys.argv[6] + ".part", sys.argv[6]); print(f"wrote {sys.argv[6]}: {info} in {time.time() - t0:.0f} s")