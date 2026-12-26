"""hops.py - s8t510 HOPLINK at map build (USER 2026-12-23 'Let's work on the trenches now'): the low steps a man jumps to reach a gun, a spawn or a kit
FACTS [V Broodseinde nav_bld.bin, scratch gunpcs3.py / steps.py; server rounds w560-w563]: five German trench MGs had 'no way in known' (17 to 40 walks a round given up). Their floors are pieces of 8 to 1137
nodes; the MG bay of gun 6 lies 0.42 m over the trench floor beside it. The building map has no link for a single step over 0.35 m (navgraph.STEEP_DY), but a man jumps 0.92 m from a stand [V REFERENCE, jump measured].
RULE [D] (switch hoplink, read by the brain: brainlib/navgraph.add_hops, walked by brainlib/climb.py): OPEN GROUND = the biggest part of the walking map (fences closed) with everything its links, the way-in points
and the ladders join. For every place (guns, spawns, kits: trapaudit.places) whose floor is not part of it: the chain of floors to it with the lowest highest step, HOP_UP at most, HOP_ACROSS at most across; the
upper end not 'tight' (flag 32: something within 0.3 m of the body) counts TIGHT_M less; between the two ends nothing may stand higher than the jump (the level's collision meshes, from JUMP_M over the lower
floor up to a man's height over the upper one: two floors on the same level that are not linked often have a thin wall between them). Used by tools/bldseal.py -> bldseal.json 'hops' [[lower node, upper node], ...]."""
import collections, heapq, math, os
import numpy as np
HOP_UP, HOP_ACROSS, TIGHT_M, PIECE_N, MAX_PIECES = 0.9, 0.6, 0.5, 60000, 60   # [D]
SPECK_N, SPECK_M = 20, 2.0   # [D] floors of fewer points (20 = 1.2 m2) count this much more [V Broodseinde guns 11, 12: the jump began on a single point beside the trench, which the map in play closes]
JUMP_M, BODY_H, TRY_N = 0.92, (1.1, 1.6), 80   # [V REFERENCE: jump measured] / over the upper floor / jumps looked at between two floors

def _comps(n, a, b):
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    return connected_components(csr_matrix((np.ones(len(a), np.int8), (a, b)), shape=(n, n)), directed=False)[1]

class Ground:
    """which floors of the building map are joined to the open ground"""
    def __init__(self, G, nv, dc=None, geo=None):
        self.geo = geo   # fastgeo.Tris of the level's collision triangles (None: not checked)
        from brainlib import doorcells
        from brainlib.nav import FBIT
        self.G, self.nv = G, nv; w, h = nv.w, nv.h; n2 = w * h; op = np.frombuffer(bytes(nv.grid), np.uint8)[:n2] == 0
        r = op.copy(); r[w - 1::w] = False; r[:-1] &= op[1:]; d = op.copy(); d[n2 - w:] = False; d[:n2 - w] &= op[w:]
        for k, m in nv.fdrop.items():
            if m & FBIT[(1, 0)]: r[k] = False
            if m & FBIT[(0, 1)]: d[k] = False
        r_, d_ = np.flatnonzero(r), np.flatnonzero(d); a, b = [r_, d_], [r_ + 1, d_ + w]
        L = np.array([(l[0], l[1]) for l in nv.links] or np.zeros((0, 2)), np.int64).reshape(-1, 2); a.append(L[:, 0]); b.append(L[:, 1])
        c2 = _comps(n2, np.concatenate(a), np.concatenate(b))
        br = np.frombuffer(bytes(G.bridge), np.uint8) != 0; ptr = np.frombuffer(G.ptr, np.int32); u = np.repeat(np.arange(G.n), np.diff(ptr)); v = np.frombuffer(G.ind, np.int32).astype(np.int64); m = ~br[u] & ~br[v]
        self.pc = pc = _comps(G.n, u[m], v[m]); self.size = np.bincount(pc); np_ = len(self.size); ea, eb = [], []; F = np.frombuffer(G.flags, np.uint8); X = self.X = np.frombuffer(G.xyz, np.float32).reshape(-1, 3)
        for k in np.flatnonzero((F & 2 > 0) & ~br).tolist():
            c = doorcells.cell(dc or {}, nv, k, float(X[k, 0]), float(X[k, 2]), 2)
            if c is not None: ea.append(int(pc[k])); eb.append(np_ + int(c2[c]))
        j = _comps(np_ + int(c2.max()) + 1, np.array(ea, np.int64), np.array(eb, np.int64)); big = np.bincount(c2[op]); self.main = j[np_ + int(np.argmax(big))]; self.open = j[:np_] == self.main; self.br = br
        order = np.argsort(pc, kind="stable"); self.order, self.st = order, np.searchsorted(pc[order], np.arange(np_ + 1)); self.nb = {}
        self.I, self.J = np.rint(X[:, 0] / G.g).astype(int), np.rint(X[:, 2] / G.g).astype(int)
    def steps(self, c):
        """piece c -> {other piece: (cost, node of c, node of the other)}: the easiest jump between the two"""
        if c in self.nb: return self.nb[c]
        G, X, F = self.G, self.X, self.G.flags; r = int(HOP_ACROSS / G.g); o = {}
        for v in self.order[self.st[c]:self.st[c + 1]].tolist():
            if self.br[v]: continue
            y = float(X[v, 1])
            for di in range(-r, r + 1):
                for dj in range(-r, r + 1):
                    e = G.g * math.hypot(di, dj)
                    if e > HOP_ACROSS: continue
                    for k in G.cell.get((int(self.I[v]) + di, int(self.J[v]) + dj), ()):
                        q = int(self.pc[k])
                        if q == c or self.br[k]: continue
                        dy = float(X[k, 1]) - y
                        if abs(dy) > HOP_UP: continue
                        s = max(0.2, abs(dy)) + 0.2 * e + (TIGHT_M if F[k if dy >= 0 else v] & 32 else 0.0)
                        o.setdefault(q, []).append((s, v, k))
        L = [(q, t) for q, w in o.items() for t in sorted(w)[:TRY_N]]; bad = self.shut([(t[1], t[2]) for _, t in L]); out = {}
        for (q, t), b in zip(L, bad):
            if not b and (q not in out or t < out[q]): out[q] = t
        self.nb[c] = out; return out
    def shut(self, E):
        """[(node, node)] -> [True: something higher than a jump stands between them]"""
        if self.geo is None or not E: return [False] * len(E)
        a, b = self.X[[e[0] for e in E]].astype(float), self.X[[e[1] for e in E]].astype(float); hi, lo = np.maximum(a[:, 1], b[:, 1]), np.minimum(a[:, 1], b[:, 1]); a[:, 1] = b[:, 1] = hi; r = self.geo.blocked(a, b, BODY_H)
        a[:, 1] = b[:, 1] = np.maximum(lo + JUMP_M, hi + 0.05); return (r | self.geo.blocked(a, b, (0.0,))).tolist()
    def chain(self, node):
        """-> [(node, node), ...] the jumps from the open ground to this node's floor, [] when it is part of it, None: none"""
        c0 = int(self.pc[node])
        if self.open[c0]: return []
        D = {c0: (0.0, None, None)}; Q = [(0.0, c0)]; done = set()
        while Q and len(done) < MAX_PIECES:
            d, c = heapq.heappop(Q)
            if c in done: continue
            done.add(c)
            if self.open[c]:
                out = []
                while D[c][1] is not None: out.append(D[c][2]); c = D[c][1]
                return out
            if self.size[c] > PIECE_N: continue
            for q, (s, v, k) in self.steps(c).items():
                nd = d + s + 1.0 + (SPECK_M if self.size[q] < SPECK_N else 0.0)   # every jump counts a metre: few of them, low ones, and not by way of a speck of floor
                if nd < D.get(q, (1e9,))[0]: D[q] = (nd, c, (k, v)); heapq.heappush(Q, (nd, q))
        return None

def find(G, nv, places, node_at, dc=None, geo=None):
    """places [{kind, name, x, y, z}] -> (hops {(lower, upper)}, [(place, 'open' / 'hop' / 'closed' / 'ground', jumps)])"""
    T = Ground(G, nv, dc, geo); H = set(); res = []
    for p in places:
        k = node_at(p)
        if k is None: res.append((p, "ground", 0)); continue
        c = T.chain(k)
        if c is None: res.append((p, "closed", 0)); continue
        for a, b in c: H.add((a, b) if T.X[a, 1] <= T.X[b, 1] else (b, a))
        res.append((p, "hop" if c else "open", len(c)))
    return H, res
