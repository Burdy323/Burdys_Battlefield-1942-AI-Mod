"""s8t498 FENCES: borders between two open cells of the walking map that nobody can cross on foot (called by tools/geowalls.py after its walls -> geo_walls.json 'fences').

FACTS [V Broodseinde server round 2026-12-22 05:15, 2773 stuck events in 11 min (Fall Weiss the same night: 34); scratch wall3.py = the real walls at body height beside the walking map, geodbg.py]: the trenches are
corridors 1-1.5 m wide with walls 0.5 m thick, many of them diagonal. A 1 m map that knows only open and closed cells cannot show them: close the cell and the trench is gone, leave it open and the wall is gone.
geowalls.py closes the upper side where that cuts nothing off, but keeps 'the only way' (166 edges here), link ends (313) and every ditch whose floor lies under deep water (882: the floor at 73.6 m, the water level
75.0 - its nodes are left out as 'wet'); a cell that is half floor and half bank counts as joined to both. 12 men in 5 min swam in such ditches and could not get out, others walked against the bank for up to 118 s.
RULE [D]: the cells stay open, the BORDER between them is closed. Every cell has its ground: the largest piece of the standable surface in it that the flood reached (the lower one when that is at least LOW_N samples;
dry ground before drowned ground). Two open neighbours whose grounds no link joins have a fence between them when the step is CLIFF_DY or more (lower ones are jumped), or when both lie on one level (a thin wall).
In a cell with ground on two storeys every storey counts (parapets are hollow: 7815 cells here). Not at a quay (open water wider than DITCH_CELLS: men drop off it to the boats), not at the end cells of building links when these have more than one ground (s8t500: with one ground they get theirs;
every joint of two trench pieces is such a cell, Broodseinde (1137,941), (1159,821): the men pressed on the bank exactly there). A cell that two neighbours need for
passing takes the ground that joins them. What the fences would cut off from the rest of the map keeps its lowest border open. brainlib/nav.py (switch fences) steps and looks across no fence."""
import collections, math, os
LOW_N, DITCH_CELLS, SPLIT_DY, OVER = 5, 6, 0.6, 0.25   # [D]
N4 = ((1, 0), (-1, 0), (0, 1), (0, -1))
SKIP1 = os.environ.get("BF_FENCE_ENDS", "1") != "0"
HOLES = {}   # s8t500: the borders make() left open only because a piece would be cut off, {(x, z, dir): step}: men press on them all the same (Broodseinde x = 962-965) -> geo_walls.json 'fence_holes', brain switch fencewhole


def key(c, d):
    """(x, z, dir): dir 0 = between (x, z) and (x + 1, z), 1 = between (x, z) and (x, z + 1)"""
    if c > d: c, d = d, c
    return c[0], c[1], 0 if d[0] != c[0] else 1


def make(cells, ring, nodes, cnodes, comps, seen, blk, skip, wl, wet_dy, cliff_dy, q, log=print, grid=None, opened=None):
    """cells = the candidate cells, ring = the cells round them, nodes[k] = (x, y, z, terrain, ...), cnodes(c) = the nodes of a cell, comps(cells) = the pieces they form [{cell: [nodes]}], seen[k] = reached by the
    flood, blk(c) = closed on the walking map, skip = cells to leave alone, grid = (open cells as bytes, x0, z0, w, h, [(cell, cell) of the building links]) of the whole map, opened = cells geowalls opened -> ({key: rise}, counts, {cell: height of its ground})"""
    why = collections.Counter(); allc = set(cells) | set(ring); G = {}; alt = {}; LV = {}; BL = set(); HOLES.clear()
    wet = (lambda k: nodes[k][1] < wl - wet_dy) if wl is not None else (lambda k: False)
    lev = lambda ks: sorted(nodes[k][1] for k in ks)[len(ks) // 2]
    col = lambda ks: {(int(math.floor(nodes[k][0] * q)), int(math.floor(nodes[k][2] * q))) for k in ks}
    def ground(c):
        """-> the nodes a man in the cell stands on, None = no fence at this cell"""
        ks = [k for k in cnodes(c) if seen[k]]; dry = [k for k in ks if not wet(k)]; use = set(dry if len(dry) >= 3 else ks)
        if len(use) < 3: return None
        lo = min(nodes[k][1] for k in use) - 1.0
        if sum(1 for k in ks if nodes[k][1] < lo) >= LOW_N: BL.add(c)   # (drowned ground under it: a plank over a flooded trench)
        if c in ring: return use   # (no links inside a ring cell)
        ps = sorted((sorted(use & set(p[c])) for p in comps((c,)) if c in p), key=len, reverse=True); ps = [p for p in ps if len(p) >= 3]
        if not ps: return None
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                if abs(lev(a) - lev(b)) >= SPLIT_DY and len(col(a) & col(b)) >= OVER * min(len(col(a)), len(col(b))): why["cells with two storeys"] += 1; LV[c] = [lev(p) for p in ps]; return use   # (the hollow inside a parapet, a dugout: every storey counts)
        lows = [p for p in ps if len(p) >= LOW_N] or ps[:1]; m = min(lows, key=lev); alt[c] = [set(p) for p in ps if p is not m]; return set(m)
    for c in allc:
        if not blk(c):
            g = ground(c)
            if g is not None and c in skip and (not SKIP1 or c in LV or alt.get(c)): g = None; LV.pop(c, None); alt.pop(c, None)   # (s8t500: the end cell of a link with one ground only is no riddle)
            if g is not None: G[c] = g
    def ditch(d, dx, dz, y):
        """the low side d is a narrow one: its other bank within DITCH_CELLS - or it runs on that way between two banks as near (s8t500: at every corner of a slanting trench under the water level
        the look went along the trench, 'quay left open' 79 times at Broodseinde, and the men below walked at the bank there)"""
        def bank(ux, uz):
            for i in range(1, DITCH_CELLS + 1):
                e = (d[0] + ux * i, d[1] + uz * i); ks = [k for k in cnodes(e) if seen[k]] if e in allc else []
                if len(ks) >= 3 and max(nodes[k][1] for k in ks) >= y - 1.0: return i
            return None
        if bank(dx, dz) is not None: return True
        a = bank(dz, dx); b = bank(-dz, -dx) if a is not None else None
        return b is not None and a + b <= DITCH_CELLS + 1
    def border(c, d):
        """the step between the grounds of two neighbours that no link joins, None = crossed on foot / to be left open"""
        a, b = G[c], G[d]; na, nb = (1 if c in ring else 2), (1 if d in ring else 2)
        for p in comps((c, d)):
            if len(a.intersection(p.get(c, ()))) >= na and len(b.intersection(p.get(d, ()))) >= nb: return None
        rise, ya, yb = min((abs(u - v), u, v) for u in LV.get(c) or (lev(a),) for v in LV.get(d) or (lev(b),))
        if SPLIT_DY <= rise < cliff_dy: return None   # jumped
        if rise >= cliff_dy and wl is not None and min(ya, yb) < wl + 0.3:
            lo, hi = (c, d) if ya < yb else (d, c)
            if not ditch(lo, lo[0] - hi[0], lo[1] - hi[1], max(ya, yb)): why["quay left open"] += 1; return None
        return rise
    def pairs():
        for c in G:
            for dx, dz in ((1, 0), (0, 1)):
                d = (c[0] + dx, c[1] + dz)
                if d in G and not (c in ring and d in ring): yield c, d
    F = {}
    for c, d in pairs():
        r = border(c, d)
        if r is not None: F[key(c, d)] = round(r, 2)
    def way(a, b, lim=10):
        dq = collections.deque([(a, 0)]); sn = {a}
        while dq:
            c, n = dq.popleft()
            if c == b: return True
            if n >= lim: continue
            for dx, dz in N4:
                e = (c[0] + dx, c[1] + dz)
                if e not in sn and not blk(e) and key(c, e) not in F: sn.add(e); dq.append((e, n + 1))
        return False
    for c in sorted(alt):   # a cell with two grounds: does somebody need the other one?
        if not alt[c]: continue
        nb = [(c[0] + dx, c[1] + dz) for dx, dz in N4]; nb = [e for e in nb if e in G]
        if not any(key(c, e) in F for e in nb): continue
        def need(g):
            J = [e for e in nb if any(len(g & set(p.get(c, ()))) >= 2 and len(G[e] & set(p.get(e, ()))) >= 1 for p in comps((c, e)))]
            return any(not way(a, b) for i, a in enumerate(J) for b in J[i + 1:])
        up = max(alt[c], key=len)
        if not need(up): continue
        old = G[c]
        for e in nb: F.pop(key(c, e), None)   # (his own ground may be needed as well: then the cell keeps both ways)
        if need(old): why["both grounds needed - left open"] += 1; continue
        G[c] = up; why["took the other ground"] += 1
        for e in nb:
            r = border(*sorted((c, e)))
            if r is not None: F[key(c, e)] = round(r, 2)
    # what is cut off keeps its lowest border: the pieces of the whole walking map (scipy), then the fences from the lowest up as a spanning tree over them
    if grid is not None and F:
        import numpy as np
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        g, x0, z0, w, h, links = grid; op = np.frombuffer(bytes(g), np.uint8).reshape(h, w) != 0   # True = open
        for c in allc | set(opened or ()):
            if 0 <= c[0] - x0 < w and 0 <= c[1] - z0 < h: op[c[1] - z0, c[0] - x0] = not blk(c)
        ea = op[:, :-1] & op[:, 1:]; eb = op[:-1, :] & op[1:, :]
        for x, z, d in F:
            if d == 0: ea[z - z0, x - x0] = False
            else: eb[z - z0, x - x0] = False
        ix = np.arange(w * h).reshape(h, w); A = [ix[:, :-1][ea], ix[:-1, :][eb]]; B = [ix[:, 1:][ea], ix[1:, :][eb]]
        lk = [(a, b) for a, b in links if 0 <= a < w * h and 0 <= b < w * h and op.flat[a] and op.flat[b]]
        if lk: A.append(np.array([a for a, _ in lk])); B.append(np.array([b for _, b in lk]))
        A = np.concatenate(A); B = np.concatenate(B); n, lab = connected_components(coo_matrix((np.ones(len(A), np.int8), (A, B)), shape=(w * h, w * h)), directed=False)
        size = np.bincount(lab); at = lambda x, z: int(lab[(z - z0) * w + x - x0]); par = {}
        def find(i):
            while par.setdefault(i, i) != i: par[i] = par[par[i]]; i = par[i]
            return i
        cut = []
        for r, k in sorted((r, k) for k, r in F.items()):
            a, b = at(k[0], k[1]), at(k[0] + 1, k[1]) if k[2] == 0 else at(k[0], k[1] + 1); fa, fb = find(a), find(b)
            if fa == fb: continue
            par[fa] = fb; HOLES[k] = F.pop(k); why["lowest border of a cut-off piece left open"] += 1; cut.append((int(min(size[a], size[b])), k, r))
        log("FENCES cut-off pieces (cells, border, step): " + str(sorted(cut, reverse=True)[:12]))
    why["fences"] = len(F); why["fences: thin walls"] = sum(1 for r in F.values() if r < SPLIT_DY)
    gy = {c: round(lev(G[c]), 2) for c in BL | {c for c in alt if alt[c]} if c in G and c not in LV}   # the height of the ground in the cells a man can stand below (s8t500), and beside the fences and round them (one storey only)
    why["cells with a lower ground"] = len(gy)
    for x, z, d in [*F, *HOLES]:
        for a, b in ((x, z), (x + 1, z) if d == 0 else (x, z + 1)):
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    c = (a + i, b + j)
                    if c not in gy and c in G and c not in LV: gy[c] = round(lev(G[c]), 2)
    return F, dict(why), gy
