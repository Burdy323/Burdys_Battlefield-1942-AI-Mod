"""s8t440 SHORE WALLS (USER 2026-12-13 Essen: 'I noticed bots getting stuck trying to cross the river on the concrete ... they were trying to get on land by
swimming into a wall, which is not possible'). FACTS [V bf42brain.log 21:39-21:49 + scratchpad t440 prof.py on Essen's StaticObjects / Heightmap.raw]: the city
bank x 619-622, z 850-960 is Berlin_waterwall(2)_M1, top 33.1, water 29.0 - a face 4 m high; the walking map is open on both sides of it (wet cells up to
x 622, the street from x 620), so every walking field led swimmers straight at it, the land search took the street cell behind it ((618.5,874.5), 5 m) and the
next one 3 m along when that failed (bot15: 9 stalls in 70 s), and geowalls.py leaves steps beside open water alone (its 'quay / bank' rule: men drop off there).
RULE [D]: from the water a man gets out where the standable ground rises from his swimming height (feet FLOAT_M under the water level) in steps no steeper than
SLOPE, with room for his body: a flood over 0.5 m samples (terrain + the static objects' collision meshes) from all swim-deep water near land, CAP_M long. An
open walking-map cell next to flooded ground that the flood did not reach (with REST_M of its length left) is a SHORE WALL: blocked (brainlib/navrules.py 'shore';
a player's walk / jump or a real swim exit there opens it). Cells on a deck over water are listed as 'rims' only (the land search keeps out, the map stays).
[V t440 shore0.py, learned real exits (swim_exits.json, spots with 2+) within 3 m of flooded cells: Mimoyecques 915 of 976, Anzio 942 of 950, Battle_of_Britain
118 of 124, Stalingrad 27 of 43]. Shallow banks (Wake, Foy, Omaha: feet on the ground long before the land) need no rule. Output Maps/<level>/shore_walls.json {"_ver", "cells": {"x,z": rise m}, "rims": {...}, "shut": {...}, "info"}.
usage: python shoregen.py staticobjects.con store.pkl heightmap.raw nav_<level>_nolinks.bin out.json [nav_<level>.bin: its links are checked]"""
import sys, os, math, json, time, struct, pickle, collections, heapq
import numpy as np
HERE_T = os.path.dirname(os.path.abspath(__file__)); BF42AI = os.path.dirname(HERE_T)
sys.path.insert(0, HERE_T); sys.path.insert(0, BF42AI)
import worldnav, geowalls
import navio   # s8t501: walking maps, packed or not
SHORE_VER = 1
G = 0.5                       # sample spacing [m]
FLOAT_M = 1.35                # [V v59z225 CLIMB POINTS: a swimmer is lifted where the floor is about 1.35 m under the water]
CAP_M, REST_M = 8.0, 2.5      # [D] longest walk from the water the flood follows / length it must have left beside a cell it did not reach
SLOPE, STEP = 1.19, 0.15      # SLOPE = worldnav.py's (50 deg) + a small step [D]
BODY = (0.7, 1.5)             # [D] over the feet: nothing solid here (lower = stepped onto)
UPNY, BAND_M, DECK_M = 0.64, 12, 2
POCKET_N = 3000               # [D] open ground smaller than this shut in by the walls is a pocket
SHUT_N = 4; SHUT = {}         # [D] cells behind a shore wall listed as 'shut' / the last run's
def band(T, wl, box, tris):
    """-> terrain height per 1 m cell, swim-deep cells, the cells looked at (near deep water and near land or an object standing in it)"""
    x0, z0, w, h = box
    X, Z = np.meshgrid(np.arange(w) + x0 + 0.5, np.arange(h) + z0 + 0.5); Y = geowalls._tyv(T, X, Z)
    def grow(m, n):
        for _ in range(n):
            q = m.copy(); q[1:] |= m[:-1]; q[:-1] |= m[1:]; q[:, 1:] |= m[:, :-1]; q[:, :-1] |= m[:, 1:]; m = q
        return m
    deep = Y < wl - FLOAT_M; obj = np.zeros((h, w), bool)
    if len(tris):   # (s8t441: the triangles' boxes all at once)
        f = lambda v, o: np.floor(v - o).astype(int); i0, i1, j0, j1 = f(tris[:, :, 0].min(1), x0), f(tris[:, :, 0].max(1), x0) + 1, f(tris[:, :, 2].min(1), z0), f(tris[:, :, 2].max(1), z0) + 1; m = (i1 > 0) & (j1 > 0) & (i0 < w) & (j0 < h)
        i0, i1, j0, j1 = np.maximum(0, i0[m]), np.minimum(w, i1[m]), np.maximum(0, j0[m]), np.minimum(h, j1[m]); D = np.zeros((h + 1, w + 1), int); np.add.at(D, (j0, i0), 1); np.add.at(D, (j1, i1), 1); np.add.at(D, (j0, i1), -1); np.add.at(D, (j1, i0), -1); obj = D.cumsum(0).cumsum(1)[:h, :w] > 0
    return Y, deep, grow(deep, BAND_M) & (grow(~deep, 3) | grow(obj & deep, DECK_M))
def columns(tris, near, box):
    """{0.5 m sample: {(height, faces up)}} of the object triangles in the band"""
    x0, z0, w, h = box; out = collections.defaultdict(set)
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]); up = np.abs(n[:, 1]) / np.maximum(np.linalg.norm(n, axis=1), 1e-9) >= UPNY
    import fastgeo; R = []
    for idx, P in fastgeo.samples(tris, 0.2, 400):
        ci, cj = np.floor(P[:, :, 0] - x0).astype(int), np.floor(P[:, :, 2] - z0).astype(int); ok = (ci >= 0) & (cj >= 0) & (ci < w) & (cj < h); ok[ok] = near[cj[ok], ci[ok]]; r, c = np.nonzero(ok)
        if len(r): Q = P[r, c]; R.append(fastgeo.uniq((((np.floor(Q[:, 0] / G).astype(np.int64) - 2 * x0 + 2) << 47) | ((np.floor(Q[:, 2] / G).astype(np.int64) - 2 * z0 + 2) << 31) | ((np.rint(Q[:, 1] * 10).astype(np.int64) + (1 << 28)) << 1) | up[idx[r]])))   # one number per (sample, height, faces up)
    if R:
        v = fastgeo.uniq(np.concatenate(R))
        for a, b, y, u in zip(((v >> 47) + 2 * x0 - 2).tolist(), (((v >> 31) & 0xFFFF) + 2 * z0 - 2).tolist(), (((v >> 1) & ((1 << 30) - 1)) - (1 << 28)).tolist(), (v & 1).tolist()): out[(a, b)].add((y / 10, bool(u)))
    return out
def flood(T, wl, box, tris, near, deep):
    """-> ({1 m cell: shortest way from the water [m]}, {1 m cell: highest ground reached})"""
    x0, z0, w, h = box; hf = wl - FLOAT_M
    lo, hi = tris[:, :, 1].min(1), tris[:, :, 1].max(1); cols = columns(tris[(hi > wl - 3) & (lo < wl + 9)], near, box)
    jj, ii = np.nonzero(near); c2 = np.concatenate([np.stack([2 * (ii + x0) + a, 2 * (jj + z0) + b], 1) for a in (0, 1) for b in (0, 1)]) if len(ii) else np.zeros((0, 2), int)
    # s8t441: samples as whole numbers (x * W + z: sorted as the pairs were) and what a man can stand on there worked out once, not again for each neighbour - the same flood
    ox, oz, W = 2 * x0 - 2, 2 * z0 - 2, 2 * h + 8; TY = dict(zip(((c2[:, 0] - ox) * W + c2[:, 1] - oz).tolist(), geowalls._tyv(T, (c2[:, 0] + 0.5) * G, (c2[:, 1] + 0.5) * G).tolist())) if len(c2) else {}
    cols = {(c[0] - ox) * W + c[1] - oz: v for c, v in cols.items()}; LV = {}
    def clear(c, y):
        s = cols.get(c)
        if s:
            for q in s:
                if y + BODY[0] < q[0] < y + BODY[1]: return False
        return True
    def levels(e):   # the heights over the water a man can stand at there
        t = TY.get(e); r = () if t is None else [(y2, (e, round(y2, 1))) for y2 in {t} | {q_[0] for q_ in cols.get(e, ()) if q_[1] and q_[0] > t - 0.05} if not (y2 <= hf or t > y2 + 0.3) and clear(e, y2)]
        LV[e] = r; return r
    best = {}; pq = []; R, Yr = {}, {}; N8 = [(dx * W + dz, G * math.hypot(dx, dz), STEP + G * math.hypot(dx, dz) * SLOPE) for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))]
    for c, t in TY.items():
        if t <= hf and clear(c, hf): best[(c, round(hf, 1))] = 0.0; pq.append((0.0, c, hf))
    heapq.heapify(pq); pop, push = heapq.heappop, heapq.heappush
    while pq:
        d, c, y = pop(pq)
        if d > best[(c, round(y, 1))] + 1e-9: continue
        q = ((c // W + ox) >> 1, (c % W + oz) >> 1)
        if q not in R or d < R[q]: R[q] = d
        if y > Yr.get(q, -1e9): Yr[q] = y
        for o, L, u in N8:
            nd = d + L
            if nd > CAP_M: continue
            e = c + o; lv = LV.get(e)
            if lv is None: lv = levels(e)
            for y2, k in lv:
                if y - 2.5 <= y2 <= y + u and nd < best.get(k, 1e9) - 1e-9: best[k] = nd; push(pq, (nd, e, y2))
    return R, Yr
def nav_read(navf):
    with navio.opened(navf) as fh:
        n = struct.unpack("<I", fh.read(4))[0]; m = json.loads(fh.read(n)); g = np.frombuffer(fh.read(int(m["w"]) * int(m["h"])), np.uint8).reshape(int(m["h"]), int(m["w"]))
    return m, g, (m.get("water_info") or {}).get("level")
def shore(T, wl, box, tris, grid, deck=()):
    """-> (walls {(x, z): rise over the ground beside}, rims {(x, z)}, info)"""
    x0, z0, w, h = box; Y, deep, near = band(T, wl, box, tris)
    if not deep.any() or not near.any(): return {}, {}, {"deep": int(deep.sum())}
    R, Yr = flood(T, wl, box, tris, near, deep); walls, rims = {}, {}; N8 = [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
    for (ax, az), d in R.items():
        if d > CAP_M - REST_M: continue
        for dx, dz in N8:
            c = (ax + dx, az + dz); i, j = c[0] - x0, c[1] - z0
            if c in R or c in walls or c in rims or not (0 <= i < w and 0 <= j < h) or grid[j, i] or not near[j, i]: continue
            (rims if c in deck else walls)[c] = round(float(max(Y[j, i], wl)) - Yr.get((ax, az), wl), 1)
    # a narrow walkway stays: a wall whose open dry neighbours (no walls, not at the water) would be cut apart
    op = lambda c: 0 <= c[0] - x0 < w and 0 <= c[1] - z0 < h and not grid[c[1] - z0, c[0] - x0] and c not in walls and c not in rims and R.get(c, 9.0) > 0.0
    ring = [(-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0)]; kept = 0
    for c in sorted(walls):
        o = [op((c[0] + a, c[1] + b)) for a, b in ring]
        if sum(1 for k in range(8) if o[k] and not o[k - 1]) >= 2: rims[c] = walls.pop(c); kept += 1
    # no pocket: ground the walls would shut in (a crater with water at its bottom, Broodseinde: 23 such spots) keeps its ways out - those walls become rims
    N4 = ((1, 0), (-1, 0), (0, 1), (0, -1)); opn = lambda c: 0 <= c[0] - x0 < w and 0 <= c[1] - z0 < h and not grid[c[1] - z0, c[0] - x0] and c not in walls
    big = set(); freed = 0
    for c0 in [(c[0] + a, c[1] + b) for c in sorted(walls) for a, b in N4]:
        if c0 in big or not opn(c0): continue
        part = {c0}; st = [c0]; edge = set(); is_big = False
        while st:
            c = st.pop()
            for a, b in N4:
                e = (c[0] + a, c[1] + b)
                if e in big: is_big = True; st = []; break
                if e in walls: edge.add(e)
                elif e not in part and opn(e): part.add(e); st.append(e)
            if len(part) >= POCKET_N: is_big = True; break
        if is_big: big |= part
        else:
            for e in edge: rims[e] = walls.pop(e); freed += 1
    # the ground behind: cells the flood did not reach, next to a place it could have gone on from, and up to SHUT_N cells farther (tools/bldlinks.py: no link there from the water)
    far = {c for c, d in R.items() if d > CAP_M - REST_M}; shut = {}; st = []
    ok = lambda c: 0 <= c[0] - x0 < w and 0 <= c[1] - z0 < h and c not in R and not deep[c[1] - z0, c[0] - x0] and not any((c[0] + a, c[1] + b) in far for a, b in N8)
    for (ax, az), d in R.items():
        if d <= CAP_M - REST_M: st += [(ax + a, az + b) for a, b in N8]
    for n in range(SHUT_N + 1):
        nx = []
        for c in st:
            if c not in shut and ok(c): shut[c] = n; nx += [(c[0] + a, c[1] + b) for a, b in N8]
        st = nx
    SHUT.clear(); SHUT.update(shut)
    return walls, rims, {"deep": int(deep.sum()), "band": int(near.sum()), "reached": len(R), "walls": len(walls), "rims": len(rims), "walkway_kept": kept, "pocket_kept": freed}
if __name__ == "__main__":
    so, store, hm, navf, outp = sys.argv[1:6]; t0 = time.time()
    m, g, wl = nav_read(navf); box = (int(m["x0"]), int(m["z0"]), int(m["w"]), int(m["h"])); deck = set()
    try: deck = {tuple(int(v) for v in k.split(",")) for k in json.load(open(os.path.join(os.path.dirname(os.path.abspath(outp)), "deck_rim.json"))).get("deck") or {}}
    except (OSError, ValueError): pass
    W, R_, info = {}, {}, {"water": wl}
    if wl is not None:
        objs = worldnav.objects(so); T = worldnav.Terrain(open(hm, "rb").read()); tris, own = geowalls.all_tris(objs, pickle.load(open(store, "rb")))
        W, R_, info = shore(T, float(wl), box, tris, g, deck); info["water"] = wl
    if len(sys.argv) > 6:   # the links of the map as it is (tools/bldlinks.py bad_shore, high_links)
        try:
            sys.path.insert(0, os.path.join(BF42AI, "brainlib")); import nav as navmod, bldlinks
            nv = navmod.Nav(sys.argv[6]); sh_ = {f"{c[0]},{c[1]}" for c in SHUT}; L_ = nv.meta.get("links") or []; bf_ = os.path.join(os.path.dirname(os.path.abspath(outp)), "nav_bld.bin")
            info["bad_links"] = sum(1 for l in L_ if bldlinks.bad_shore(l, nv, sh_))
            if L_ and os.path.exists(bf_): import navgraph; info["high_links"] = len(bldlinks.high_links(L_, nv, navgraph.NavGraph(bf_)))
        except Exception as e: print("links not looked at:", repr(e))
    key = lambda d: {f"{c[0]},{c[1]}": v for c, v in sorted(d.items())}
    json.dump({"_ver": SHORE_VER, "_source": "tools/shoregen.py (s8t440): open cells beside the water a swimmer cannot climb up to -> brainlib/navrules.py 'shore'; rims: kept open on the map, no way out of the water; shut: land behind such a bank (tools/bldlinks.py)",
               "cells": key(W), "rims": key(R_), "shut": key(SHUT), "info": info}, open(outp, "w"))
    print(f"wrote {outp}: {len(W)} shore walls, {len(R_)} rims {info} in {time.time() - t0:.0f} s")
