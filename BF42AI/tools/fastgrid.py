"""fastgrid.py (s8t441, USER 2026-12-14 'apply this to every aspect of the map generator') - the cell-by-cell loops of the walking-map steps (navwater, navslope, bldlinks, ..) as array code.
Every function gives exactly what the loop it replaced gave (tools/stepbench.py compares whole steps byte for byte); the distance fields come from scipy's Dijkstra on integer costs, which are exact in
a double, so the cheapest cost of a cell is the same number whatever the order of the search."""
import numpy as np

DIRS = ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))   # dx, dz, cost (0.1 m)


def arr(b, w, h, dtype=np.uint8): return np.frombuffer(bytes(b), dtype).reshape(h, w)


def shift(a, dx, dz, fill):
    """b[z][x] = a[z + dz][x + dx], fill outside"""
    h, w = a.shape; b = np.full_like(a, fill); x0, x1, z0, z1 = max(0, -dx), min(w, w - dx), max(0, -dz), min(h, h - dz)
    if x1 > x0 and z1 > z0: b[z0:z1, x0:x1] = a[z0 + dz:z1 + dz, x0 + dx:x1 + dx]
    return b


def ring_any(a, r, fill):
    """any cell of a (bool) at exactly r cells (square ring); outside the map = fill"""
    o = np.zeros_like(a)
    for dz in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if max(abs(dx), abs(dz)) == r: o |= shift(a, dx, dz, fill)
    return o


def near_blocked(blk):
    """1 = a blocked cell (or the map's end) touches, 2 = within two cells, 0 = neither / blocked itself"""
    a, b = ring_any(blk, 1, True), ring_any(blk, 2, True); return np.where(blk, 0, np.where(a, 1, np.where(b, 2, 0))).astype(np.uint8)


def height_grid(H, nh, cell, k, X, Z):
    """bilinear terrain height for arrays X, Z (the height() of navwater / navslope, same operations in the same order)"""
    u, v = X / cell, Z / cell; i0 = np.maximum(0, np.minimum(nh - 1, np.trunc(u).astype(np.int64))); j0 = np.maximum(0, np.minimum(nh - 1, np.trunc(v).astype(np.int64)))
    i1, j1 = np.minimum(nh - 1, i0 + 1), np.minimum(nh - 1, j0 + 1); fu, fv = np.maximum(0.0, np.minimum(1.0, u - i0)), np.maximum(0.0, np.minimum(1.0, v - j0)); H = H.reshape(nh, nh)
    return k * (H[j0, i0] * (1 - fu) * (1 - fv) + H[j0, i1] * fu * (1 - fv) + H[j1, i0] * (1 - fu) * fv + H[j1, i1] * fu * fv)


def heightmap(lw):
    """(H float64, side, cell, k) of navwater.level_water's answer"""
    hm = lw["hm"]; nh = int(round((len(hm) // 2) ** 0.5)); return np.frombuffer(hm[:2 * nh * nh], "<u2").astype(np.float64), nh, lw["ws"] / nh, lw["ys"] / 256.0


def centres(meta): return np.meshgrid(meta["x0"] + np.arange(meta["w"]) + 0.5, meta["z0"] + np.arange(meta["h"]) + 0.5)


class Field:
    """the walking graph of a map: free cells, 8 neighbours, no corner cutting; step (cost array of the cell entered, or None = plain metres), links [(a, b, cost)] both ways"""
    def __init__(self, free, enter=None, mult=None, links=(), shut_ends=False):
        from scipy.sparse import csr_matrix
        h, w = free.shape; self.w, self.h = w, h; use = free.copy(); lk = {}
        for a, b, c in links:
            for p, q in ((a, b), (b, a)):
                if shut_ends or (free.flat[q] and free.flat[p]): lk[(p, q)] = min(c, lk.get((p, q), 1 << 40))
        for p, q in lk: use.flat[p] = use.flat[q] = True
        self.ids = np.flatnonzero(use); n = len(self.ids); no = np.full(w * h, -1, np.int32); no[self.ids] = np.arange(n, dtype=np.int32); self.no = no; self.free = free
        V = np.zeros((n, 8), bool); N = np.zeros((n, 8), np.int32); C = np.zeros((n, 8), np.float64)
        for d, (dx, dz, cst) in enumerate(DIRS):
            ok = shift(free, dx, dz, False)
            if dx and dz: ok = ok & shift(free, dx, 0, False) & shift(free, 0, dz, False)
            v = ok.ravel()[self.ids]; V[:, d] = v; t = self.ids[v] + dz * w + dx; N[v, d] = no[t]; C[v, d] = cst if enter is None else np.where(mult.ravel()[t] > 1, cst * mult.ravel()[t].astype(np.int64), cst + enter.ravel()[t].astype(np.int64))
        ptr = np.concatenate([[0], np.cumsum(V.sum(1))]).astype(np.int64)
        if lk:   # a link between two touching cells: the cheaper of the two ways
            for (p, q), c in list(lk.items()):
                e = np.flatnonzero(V[no[p]] & (N[no[p]] == no[q]))
                if len(e): C[no[p], e[0]] = min(C[no[p], e[0]], c); del lk[(p, q)]
        A = csr_matrix((C[V], N[V], ptr), shape=(n, n)); del C, N, V
        if lk: P = np.array(list(lk)); A = A + csr_matrix((np.array(list(lk.values()), float), (no[P[:, 0]], no[P[:, 1]])), shape=(n, n))
        self.A = A

    def seeds(self, meta, name):
        cx, cz = meta["cps"][name][:2]; o = []
        for z in range(int(cz - 4), int(cz + 5)):
            for x in range(int(cx - 4), int(cx + 5)):
                gx, gz = x - meta["x0"], z - meta["z0"]
                if 0 <= gx < self.w and 0 <= gz < self.h and self.free[gz, gx] and (x - cx) ** 2 + (z - cz) ** 2 <= 16: o.append(int(self.no[gz * self.w + gx]))
        return o

    def to(self, meta, name):
        """bytes (uint16 per cell, 65535 = no way) of the cost to point name"""
        from scipy.sparse.csgraph import dijkstra
        out = np.full(self.w * self.h, 65535, np.uint16); s = self.seeds(meta, name)
        if s: d = dijkstra(self.A, directed=True, indices=s, min_only=True); ok = np.isfinite(d); out[self.ids[ok]] = np.minimum(d[ok], 65534).astype(np.uint16)
        return out.astype("<u2").tobytes()


def cost_fields(meta, grid, water, wade, links, swim, pen, shut_ends=False):
    """the walking-cost fields of meta['order']: near walls + pen, deep water x swim, wading ground + wade"""
    w, h = meta["w"], meta["h"]; blk = arr(grid, w, h) != 0; near = near_blocked(blk); ent = np.array([pen[0], pen[1], pen[2]], np.int64)[near] + (arr(wade, w, h).astype(np.int64) if wade is not None else 0)
    mul = np.where(arr(water, w, h) != 0, swim, 1) if water is not None else np.ones((h, w), np.int64)
    F = Field(~blk, ent, mul, links, shut_ends); return [F.to(meta, n) for n in meta["order"]]


def metric_fields(meta, grid, water, links):
    """plain walking metres (0.1 m) to the points of meta['dist_order'], not through deep water"""
    w, h = meta["w"], meta["h"]; blk = arr(grid, w, h) != 0
    if water is not None: blk = blk | (arr(water, w, h) != 0)
    F = Field(~blk, None, None, links); return [F.to(meta, n) for n in meta.get("dist_order", [])]