"""Precomputed building navigation (BF42AI\\Maps\\<level>\\nav_bld.bin, built offline by tools\\worldnav.py + navpack.py from the
game's own collision meshes + StaticObjects.con + Heightmap.raw; REFERENCE 7.2b). Pure standard library.
Nodes = standable FLOOR points (y = floor height; the bot position point is ~1.0 m higher, REFERENCE 3.3).
flags: 1 terrain, 2 entry (hand-over to the 2D nav), 4 indoor terrain, 8 edge (wall/drop beside it), 16 within 2 cells of one,
32 body-tight (geometry < 0.30 m from the soldier's axis).
Learning layer: self.blocked = set of (a, b) links (a < b) that A* skips."""
import heapq, json, math, struct, zlib, array
EDGE_COST = 1.0   # [D] extra cost per metre on edge nodes (soldier half width 0.29 m, REFERENCE 3.3)
EDGE2_COST = 0.3  # [D] second ring
try:
    from . import switches as _sw498; PIECEONCE_ON = _sw498.flag("pieceonce", True); FASTBLD_ON = _sw498.flag("fastbld", True)   # s8t498 (rules at NavGraph.EDGE_KEEP)
except Exception: FASTBLD_ON = PIECEONCE_ON = True
# s8t498 PULLNEAR. FACT [V Broodseinde server round 12-22 06:12-06:13, SLOWSTACK]: bot54's walks through the trench system took 2.7-2.9 s each, 35 of 61 looks in pull -> _line_clear: from every kept point it tried the straight
# line to EVERY later point of the path, from the far end (hundreds of points, a line in a trench ends at the first bend). The brain stood still for that long, four times.
# RULE [D] (switch pullnear): only points within PULL_M are tried; a straight hall gets a point every PULL_M (same line, no corner). 0 = as before
PULL_M = 12.0
try: PULLNEAR_ON = _sw498.flag("pullnear", True)
except Exception: PULLNEAR_ON = True
STEP_COST = 10.0  # [D] v48e: link that is a vertical step (tools\navstep.py; pre4/pre5 stalls at a 0.31 m step)
TIGHT_COST = 10.0 # [D] v48b: node closer than 0.30 m to geometry at knee/waist/chest height (flag 32, tools\navclear.py)
DROP_COST, DROP2_COST = 5.0, 2.0   # [D] v48z4: node with a DROP beside it (no same-level node 0.25 m away, a node > DROP_M lower there) / 0.5 m away
BRIDGE_COST = 30.0   # [D] v48z10: drop on BOTH opposite sides within 0.5 m (a plank / rubble ramp 0.5-0.75 m wide - t96q bot55 fell off one twice)
MID_SIDE_COST = 3.0   # [D] s8t498 STAIRMID (rule at NavGraph._middle)
try:
    from . import switches as _sw498m; STAIRMID_ON = _sw498m.flag("stairmid", True)
except Exception: STAIRMID_ON = True
LEDGE_DY = 0.3   # [D] v49t (t97k bot10: the pulled line ran the stair's west column (481.5) beside a 0.43-0.62 m drop that DROP_M 1.0 / same-level
#   +-0.5 m did not flag; the bot slid off and stalled 7x): a node with a 4-neighbour cell holding only nodes > 0.3 m lower is a LEDGE node - no
#   straight line (pull) runs over it; A* costs / bridges unchanged (stair steps between 0.25 m neighbours are <= 0.2 m)
STEEP_DY, MID_DY = 0.35, 0.15   # [D] v49w: links rising more than 0.35 m need a node half way (+-0.15 m of the mid height); 0.31 m lips already stall (REFERENCE 10)
DROP_M = 1.0                       # [D] height difference that makes a missing same-level neighbour a drop (stair steps are ~0.25 m)
# s8t510 LADDERLINK (USER 2026-12-23 'Let's work on the trenches now'). FACTS [V Broodseinde, tools/laddergen.py 'climbs', scratch ladg.py]: 80 ladders lead out of the trenches, all of them with floor of this map at
# the foot and at the head, and 76 of 82 looked at join two pieces that nothing else joins: the 2 m trench walls are too high to jump (best measured jump 1.54 m), so Thames_Farm (a ring of trenches) could not be
# reached on foot and five guns had 'no way in'. RULE [D] (switch ladderlink): a ladder up to LAD_RISE_M high links the floor before its foot with the floor behind its head (add_ladders: called by the brain and by
# tools/bldlinks.py, never stored in nav_bld.bin). A* pays LAD_COST metres for it; no straight line (pull) or rounded corner runs over it; brainlib/climb.py walks it.
LAD_RISE_M, LAD_RISE_MIN, LAD_COST, LAD_WIRE_M = 5.0, 0.8, 4.0, 25.0
try: LADDERLINK_ON = _sw498.flag("ladderlink", True); HOPLINK_ON = _sw498.flag("hoplink", True)
except Exception: LADDERLINK_ON = HOPLINK_ON = True
FAST = True   # s8t441: numpy tables (False = the loops: the yardstick of t441 ng.py)
class NavGraph:
    lad_all = []   # s8t510: [(foot x, y, z, head x, y, z)] every ladder of the map, linked or not
    lad_x = {}   # s8t510: {(a, b): metres more} ladders that come up in barbed wire (wire_ladders)
    lad = {}   # s8t510: {(a, b): (foot node, head node, nx, nz)} the ladders, a jump: + 'hop' (add_ladders, add_hops)
    def __init__(self, path):
        raw = zlib.decompress(open(path, 'rb').read())
        if raw[:5] != b'BFNV1': raise ValueError('not a BFNV1 file')
        n, self.g, ni = struct.unpack_from('<ifI', raw, 5); o = 17
        self.xyz = array.array('f'); self.xyz.frombytes(raw[o:o + 12 * n]); o += 12 * n
        self.flags = raw[o:o + n]; o += n
        self.ptr = array.array('i'); self.ptr.frombytes(raw[o:o + 4 * (n + 1)]); o += 4 * (n + 1)
        self.ind = array.array('i'); self.ind.frombytes(raw[o:o + 4 * ni]); self.n = n
        o += 4 * ni; self.step = set()   # v48e: optional STEP section
        if raw[o:o + 4] == b'STEP':
            ns = struct.unpack_from('<I', raw, o + 4)[0]; o += 8
            for q in range(ns): a, b = struct.unpack_from('<ii', raw, o + 8 * q); self.step.add((min(a, b), max(a, b)))
        self.cell = {}; self.blocked = set()
        if FAST:   # s8t441: the same tables with numpy (Essen 450k nodes: 9 s -> under 1 s), the loops below stay for a PC without it
            try: self._tables(); self._middle(); return
            except ImportError: self.cell = {}
        for k in range(n): self.cell.setdefault((round(self.xyz[3 * k] / self.g), round(self.xyz[3 * k + 2] / self.g)), []).append(k)
        self.blocked = set()
        self._steep()   # v49w: before _drops (drop / ledge / bridge terms then see the cleaned links)
        self._drops(); self._middle()
    # s8t498 STAIRMID. FACTS [V Battle of Hue server round 12-22 03:34-03:47; nav_bld.bin]: 200 falls inside buildings, 82 of them on the stair x 382.50 / 382.75 / 383.00 (three cells, 0.75 m) of the gun tower at (383,279):
    # its middle column has a drop 0.5 m away on both sides = a "bridge", which A* never enters; the two edge columns have it on one side only - every route ran along the edge, two men slid off 28 and 52 times in
    # 124 and 190 s, walked round and climbed again. RULE [D] (switch stairmid): a cell with floor on both sides and drops beyond them is the MIDDLE of a narrow stair: A* may enter it, at the cost its edges had; the
    # edges cost MID_SIDE_COST more. Strips of one or two cells stay bridges. 0 = as before.
    def _middle(self):
        self.nmid = 0
        if not STAIRMID_ON: return
        g, cell, xyz, br = self.g, self.cell, self.xyz, self.bridge; mid = []; sides = set()
        def at(k, dx, dz):   # -> (node at this level or None, a drop there)
            y = xyz[3 * k + 1]; s_ = None; low = False
            for j in cell.get((round(xyz[3 * k] / g + dx), round(xyz[3 * k + 2] / g + dz)), ()):
                dy = xyz[3 * j + 1] - y
                if abs(dy) <= 0.5 and (s_ is None or abs(dy) < abs(xyz[3 * s_ + 1] - y)): s_ = j
                elif dy < -DROP_M: low = True
            return s_, s_ is None and low
        k = br.find(1)
        while k >= 0:
            ok = 0; nb = []
            for dx, dz in ((1, 0), (0, 1)):
                a, b = at(k, dx, dz), at(k, -dx, -dz); da = a[1] or (a[0] is not None and at(k, 2 * dx, 2 * dz)[1]); db = b[1] or (b[0] is not None and at(k, -2 * dx, -2 * dz)[1])
                if not (da and db): continue
                if a[0] is None or b[0] is None: ok = -1; break
                ok = 1; nb += [a[0], b[0]]
            if ok == 1: mid.append(k); sides.update(nb)
            k = br.find(1, k + 1)
        for k in mid: br[k] = 0; self.ncost[k] += DROP_COST - DROP2_COST - BRIDGE_COST; sides.discard(k)
        for k in sides: self.ncost[k] += MID_SIDE_COST
        self.nmid = len(mid)
    def ladder_ends(self, c):
        """s8t510: a ladder of ladders.json 'climbs' -> (foot node, head node, nx, nz) or None. Leaning: up along n; upright: the side with floor before the foot and behind the head"""
        (fx, lo, fz), (hx, hi, hz), n = c["foot"], c["head"], c["n"]; best = None
        if not LAD_RISE_MIN <= hi - lo <= LAD_RISE_M: return None
        def at(x, y, z, sx, sz, ry):   # the floor nearest to the ladder, 0 - 1 m along (sx, sz)
            for m in (0.25, 0.5, 0.0, 0.75, 1.0):
                k = self.nearest(x + sx * m, y, z + sz * m, 0.3, ry)
                if k is not None and not self.bridge[k]: return k, m
            return None
        for s in (1,) if c.get("lean") else (1, -1):
            nx, nz = s * n[0], s * n[1]; f, h = at(fx, lo, fz, -nx, -nz, 1.3), at(hx, hi, hz, nx, nz, 0.8)
            if f is None or h is None or f[0] == h[0] or not LAD_RISE_MIN <= self.xyz[3 * h[0] + 1] - self.xyz[3 * f[0] + 1] <= LAD_RISE_M + 1.0: continue
            if (self.xyz[3 * h[0]] - self.xyz[3 * f[0]]) * nx + (self.xyz[3 * h[0] + 2] - self.xyz[3 * f[0] + 2]) * nz < 0.1: continue   # (the head must lie ahead of the foot)
            if best is None or f[1] + h[1] < best[0]: best = (f[1] + h[1], (f[0], h[0], nx, nz))
        return best[1] if best else None
    def add_ladders(self, src):
        """s8t510 LADDERLINK: src = the path of ladders.json or its 'climbs' -> number of links added (before live() / component(): they are worked out anew)"""
        if not LADDERLINK_ON or self.lad: return 0
        if not isinstance(src, (list, tuple)):
            try: src = json.load(open(src)).get("climbs") or ()
            except (OSError, ValueError, AttributeError): return 0
        L = {}; self.lad_all = [(*map(float, c["foot"]), *map(float, c["head"])) for c in src]   # (all of them: brainlib/climb.grabbed)
        for c in src:
            e = self.ladder_ends(c)
            if e and e[1] not in self.nbrs(e[0]): L.setdefault((min(e[0], e[1]), max(e[0], e[1])), e)
        return self._link_in(L)
    def wire_ladders(self, cells):
        """s8t510 [V w565 bot49: a ladder at (1219,855) comes up beside barbed wire; the way round the wire led him over the trench's edge again, 13 climbs in 26 s]: a ladder (or jump) whose upper end or the metre
        behind it lies in one of the cells {'x,z'} counts LAD_WIRE_M metres more -> how many"""
        self.lad_x = {}
        for k, e in self.lad.items():
            h = self.p(e[1])
            if any(f"{math.floor(h[0] + e[2] * d)},{math.floor(h[2] + e[3] * d)}" in cells for d in (0.0, 0.5, 1.0)): self.lad_x[k] = LAD_WIRE_M
        self.__dict__.pop("_ec", None); return len(self.lad_x)
    def add_hops(self, H):
        """s8t510 HOPLINK (tools/hops.py: facts and rule): [[lower node, upper node], ...] of bldseal.json -> number of links added: a step a man jumps"""
        L = {}
        for q in H or () if HOPLINK_ON else ():
            a, b = int(q[0]), int(q[1])
            if not (0 <= a < self.n and 0 <= b < self.n) or a == b or b in self.nbrs(a) or (min(a, b), max(a, b)) in self.lad: continue
            dx, dz = self.xyz[3 * b] - self.xyz[3 * a], self.xyz[3 * b + 2] - self.xyz[3 * a + 2]; d = math.hypot(dx, dz)
            if d > 0.1: L[(min(a, b), max(a, b))] = (a, b, dx / d, dz / d, "hop")
        return self._link_in(L)
    def _link_in(self, L):
        """the links L ((a, b): ends) become part of the graph; what was worked out from its links is made anew"""
        new = {}; self.lad = {**self.lad, **L}
        for a, b in L: new.setdefault(a, []).append(b); new.setdefault(b, []).append(a)
        if not new: return 0
        ptr, ind = self.ptr, self.ind; ni = array.array('i'); at = 0
        for k in sorted(new): ni.extend(ind[at:ptr[k + 1]]); ni.extend(new[k]); at = ptr[k + 1]
        ni.extend(ind[at:]); add = 0; ks = sorted(new) + [self.n]
        for k, q in zip(ks, ks[1:]):
            add += len(new[k]); np_ = array.array('i', [v + add for v in ptr[k + 1:q + 1]]); ptr[k + 1:q + 1] = np_
        self.ind = ni; self.__dict__.pop("_live", None); self.__dict__.pop("_pieces", None); self.__dict__.pop("_ec", None); return len(L)
    def corners(self, raw):
        """s8t510: the walking points of a path: pull + round_corners between its ladders, both ends of a ladder kept"""
        L = self.lad
        if not L or not raw: return self.round_corners(self.pull(raw))
        out = []; a = 0
        for i in range(1, len(raw) + 1):
            if i == len(raw) or (min(raw[i - 1], raw[i]), max(raw[i - 1], raw[i])) in L: out += self.round_corners(self.pull(raw[a:i])); a = i
        return out
    def _tables(self):
        """cell, the cleaned links (_steep) and the per-node costs (_drops) in one go - exactly what the two loops give"""
        import numpy as np
        n, g = self.n, self.g; X = np.frombuffer(self.xyz, np.float32).reshape(n, 3).astype(np.float64) if n else np.zeros((0, 3)); F = np.frombuffer(self.flags, np.uint8); x, Y, z = X[:, 0], X[:, 1], X[:, 2]
        I, J = np.rint(x / g).astype(np.int64), np.rint(z / g).astype(np.int64); i0, j0, i1, j1 = (int(I.min()), int(J.min()), int(I.max()), int(J.max())) if n else (0, 0, 0, 0); w = j1 - j0 + 1
        code = (I - i0) * w + J - j0; o = np.argsort(code, kind="stable"); cs, st, cn = np.unique(code[o], return_index=True, return_counts=True); ol = o.tolist()
        self.cell = {(i, j): ol[a:b] for i, j, a, b in zip((cs // w + i0).tolist(), (cs % w + j0).tolist(), st.tolist(), (st + cn).tolist())}
        def col(i, j):   # (question, node) for every node in the asked cells
            ok = (i >= i0) & (i <= i1) & (j >= j0) & (j <= j1); c = (i - i0) * w + j - j0; p = np.minimum(np.searchsorted(cs, c), len(cs) - 1); ok &= cs[p] == c; m = np.where(ok, cn[p], 0)
            q = np.repeat(np.arange(len(i)), m); e = np.cumsum(m); return q, o[np.arange(int(e[-1]) if len(e) else 0) - np.repeat(e - m, m) + np.repeat(np.where(ok, st[p], 0), m)]
        rint = lambda v: np.rint(v).astype(np.int64)
        # _steep
        ptr, ind = np.frombuffer(self.ptr, np.int32).astype(np.int64), np.frombuffer(self.ind, np.int32).astype(np.int64); u = np.repeat(np.arange(n), np.diff(ptr)); keep = np.ones(len(ind), bool)
        s = np.flatnonzero(np.abs(Y[ind] - Y[u]) > STEEP_DY); a, b = u[s], ind[s]; mi, mj = (x[a] + x[b]) / 2 / g, (z[a] + z[b]) / 2 / g; ri, rj = rint(mi), rint(mj)
        mid = (np.abs(mi - ri) < 0.01) & (np.abs(mj - rj) < 0.01) & ~((ri == I[a]) & (rj == J[a])) & ~((ri == I[b]) & (rj == J[b])); my = Y[a] + (Y[b] - Y[a]) / 2
        q, k = col(ri, rj); ok = np.zeros(len(s), bool); ok[q[np.abs(Y[k] - my[q]) <= MID_DY]] = True; keep[s[~(ok & mid)]] = False
        self.nsteep = int((~keep).sum()); self.ind = array.array('i', ind[keep].astype(np.int32).tobytes()); self.ptr = array.array('i', np.r_[0, np.cumsum(np.bincount(u[keep], minlength=n))].astype(np.int32).tobytes())
        # _drops
        s = np.flatnonzero((F & 1) == 0); ys = Y[s]; any_ = lambda q, m: np.bincount(q[m], minlength=len(s)) > 0; D = {}
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for m_ in (1, 2):
                q, k = col(rint((x[s] + dx * m_ * g) / g), rint((z[s] + dz * m_ * g) / g)); dy = Y[k] - ys[q]; D[(dx, dz, m_)] = (any_(q, np.abs(dy) <= 0.5), any_(q, dy < -DROP_M)) + ((any_(q, np.abs(dy) <= LEDGE_DY), any_(q, dy < -LEDGE_DY)) if m_ == 1 else ())
        four = ((1, 0), (-1, 0), (0, 1), (0, -1)); no = np.zeros(len(s), bool); side = lambda m_: np.logical_or.reduce([~D[d + (m_,)][0] & D[d + (m_,)][1] for d in four]); drop = lambda d: np.where(~D[d + (1,)][0], D[d + (1,)][1], ~D[d + (2,)][0] & D[d + (2,)][1])
        ledge = np.logical_or.reduce([~D[d + (1,)][2] & (D[d + (1,)][3] | ((F[s] & 32) == 0)) for d in four]) if len(s) else no; s1, s2 = side(1), side(2); br = (drop((1, 0)) & drop((-1, 0))) | (drop((0, 1)) & drop((0, -1)))
        c = np.where(F & 32, TIGHT_COST, 0.0) + np.where(F & 8, EDGE_COST, np.where(F & 16, EDGE2_COST, 0.0)); c[s] = c[s] + np.where(s1, DROP_COST, np.where(s2, DROP2_COST, 0.0)) + np.where(br, BRIDGE_COST, 0.0)
        def mask(v): m = np.zeros(n, np.uint8); m[s[v]] = 1; return bytearray(m.tobytes())
        self.ncost = array.array('f', c.astype(np.float32).tobytes()); self.ndrop = int(s1.sum()); self.nbridge = int(br.sum()); self.dropk = mask(s1 | br); self.ledge = mask(ledge); self.bridge = mask(br)
    def _drops(self):
        """v48z4 (German_city_HQ stair x 533.75-535.25: A* ran along the edge column 535.25 beside an open drop, the bot was shoved and fell):
        per-node cost term = tight + edge + edge2 + drop, ADDITIVE (before v48z4 TIGHT replaced EDGE, so on an all-tight stair the edge column
        cost the same as the centre). drop: in one of the 4 directions no node at the same level (+-0.5 m) 0.25 m away but one more than DROP_M
        lower -> DROP_COST; the same 0.5 m away -> DROP2_COST. Terrain nodes (flag 1) get no drop term."""
        n, g, F, xyz, cell = self.n, self.g, self.flags, self.xyz, self.cell
        def side(k, d):
            x, y, z = xyz[3 * k], xyz[3 * k + 1], xyz[3 * k + 2]
            for dx, dz in ((d, 0), (-d, 0), (0, d), (0, -d)):
                same = low = False
                for j in cell.get((round((x + dx) / g), round((z + dz) / g)), ()):
                    dy = xyz[3 * j + 1] - y
                    if abs(dy) <= 0.5: same = True; break
                    if dy < -DROP_M: low = True
                if not same and low: return True
            return False
        def dropdir(k, dx, dz):   # drop within 0.5 m in direction (dx, dz)?
            x, y, z = xyz[3 * k], xyz[3 * k + 1], xyz[3 * k + 2]
            for m in (1, 2):
                same = low = False
                for j in cell.get((round((x + dx * m * g) / g), round((z + dz * m * g) / g)), ()):
                    dy = xyz[3 * j + 1] - y
                    if abs(dy) <= 0.5: same = True; break
                    if dy < -DROP_M: low = True
                if not same: return low
            return False
        def ledge(k):   # v49t: in one of the 4 directions the neighbour cell (0.25 m) has nodes only more than LEDGE_DY lower (an open stair / ledge side)
            x, y, z = xyz[3 * k], xyz[3 * k + 1], xyz[3 * k + 2]
            for dx, dz in ((g, 0), (-g, 0), (0, g), (0, -g)):
                same = low = False
                for j in cell.get((round((x + dx) / g), round((z + dz) / g)), ()):
                    dy = xyz[3 * j + 1] - y
                    if abs(dy) <= LEDGE_DY: same = True; break
                    if dy < -LEDGE_DY: low = True
                if not same and (low or not F[k] & 32): return True   # v49t: nothing at this level there and no geometry within 0.3 m (not tight) = open side
            return False
        cost = array.array('f', [0.0]) * n; nd = nb_ = 0; dk = bytearray(n); br = bytearray(n); lk = bytearray(n)
        for k in range(n):
            f = F[k]; c = (TIGHT_COST if f & 32 else 0.0) + (EDGE_COST if f & 8 else EDGE2_COST if f & 16 else 0.0)
            if not f & 1:
                if ledge(k): lk[k] = 1
                if side(k, g): c += DROP_COST; nd += 1; dk[k] = 1
                elif side(k, 2 * g): c += DROP2_COST
                if (dropdir(k, 1, 0) and dropdir(k, -1, 0)) or (dropdir(k, 0, 1) and dropdir(k, 0, -1)): c += BRIDGE_COST; nb_ += 1; dk[k] = 1; br[k] = 1
            cost[k] = c
        self.ncost = cost; self.ndrop = nd; self.nbridge = nb_; self.dropk = dk   # v48z10: string pulling may not run over drop-edge / bridge nodes
        self.ledge = lk   # v49t: string pulling may not run over ledge-edge nodes (raw A* points still may)
        self.bridge = br   # v48z12 (t96s: bot45 fell off the same 0.5-0.75 m ramp following its nodes): A* never ENTERS a bridge node (start / goal on one ok)
    def slab_links(self, c, n, w, hw, foot_y, sn=0.7, sw=0.4, dn=0.8, up=1.2):
        """s8t459 DOORBLD: links (u, w) of the nodes in a door's slab: c = its centre (x, y, z), n / w = its normal / width unit vectors (x, z), hw its
        half width; nodes within sn across, hw + sw along, from dn under to up over foot_y (the door's foot)"""
        r = hw + sw + sn; gi, gj = round(c[0] / self.g), round(c[2] / self.g); rr = int(math.ceil(r / self.g)); out = set()
        for di in range(-rr, rr + 1):
            for dj in range(-rr, rr + 1):
                for k in self.cell.get((gi + di, gj + dj), ()):
                    p = self.p(k); dx, dz = p[0] - c[0], p[2] - c[2]
                    if abs(dx * n[0] + dz * n[1]) <= sn and abs(dx * w[0] + dz * w[1]) <= hw + sw and foot_y - dn <= p[1] <= foot_y + up:
                        for q in self.nbrs(k): out.add((min(k, q), max(k, q)))
        return out
    def seal_fix(self, seeds, doors=(), learned=(), min_n=5, rounds=8, piece_max=80000, want=None):
        """s8t459 SEALFIX (FH Tarawa command bunker: the only way from its floors to the open map not through a standing door was a narrow stair
        hatch to the roof = 'bridge' nodes A* never enters, and learned blocks shut the rest). For the pieces (undirected reach, < piece_max nodes)
        of the seed nodes: the nodes that reach an exit (flag 2) as a body can - shut doors' links ('doors') blocked, bridges walked - but not
        under the planning rules (+ 'learned' links blocked, bridge nodes never entered) are SEALED. Repeats (rounds): the learned links touching
        the sealed part are dropped and the bridge nodes on its edge lifted, until fewer than min_n are sealed. Changes nothing itself.
        -> dict(pieces, nodes, sealed0, sealed, lift = bridge nodes, drop = learned links, shut = nodes that reach no exit even as a body can,
        want = {node: 'ok' (a planned way out) / 'narrow' (one after the lifts) / 'sealed' (learned blocks still) / 'door' (only through a shut
        door) / 'shut' (none: a building-map gap) / 'big' (piece too big to check)} for the nodes in want)"""
        W_ = {} if want is None else {k: "big" for k in want if k is not None}
        F = self.flags; BR = self.bridge; D = set(doors); Lr = set(learned); out = dict(pieces=0, nodes=0, sealed0=0, sealed=0, lift=[], drop=[], shut=0); seen = set()
        for s0 in seeds:
            if s0 is None or s0 in seen or not (0 <= s0 < self.n): continue
            P = {s0}; q = [s0]
            while q and len(P) < piece_max:
                u = q.pop()
                for w in self.nbrs(u):
                    if w not in P: P.add(w); q.append(w)
            seen |= P
            if len(P) >= piece_max: continue
            ex = [k for k in P if F[k] & 2]; out["pieces"] += 1; out["nodes"] += len(P)
            if not ex: out["shut"] += len(P); continue
            def reach(B, lift_, rule):   # reverse reach from the exits: u -> w (w reached) must be a link u can walk
                R = set(ex); q2 = list(ex)
                while q2:
                    w = q2.pop()
                    for u in self.nbrs(w):
                        if u in R or (min(u, w), max(u, w)) in B: continue
                        if rule and BR[w] and not BR[u] and w not in lift_: continue
                        if w not in self.nbrs(u): continue
                        R.add(u); q2.append(u)
                return R
            Rb = reach(D, (), False); out["shut"] += len(P) - len(Rb); lift = set(); drop = set(); first = None; R0 = None
            for _ in range(rounds):
                Rp = reach(D | (Lr - drop), lift, True); sealed = Rb - Rp
                if first is None: first = len(sealed); R0 = Rp
                if len(sealed) < min_n: break
                d_ = {e for e in Lr - drop if e[0] in sealed or e[1] in sealed}
                l_ = {w for k in sealed for w in self.nbrs(k) if w in Rp and BR[w] and w not in lift}   # the bridge nodes a sealed node would step on to
                if not d_ and not l_: break
                drop |= d_; lift |= l_
            out["sealed0"] += first or 0; out["sealed"] += len(sealed) if first is not None else 0; out["lift"] += sorted(lift); out["drop"] += sorted(drop)
            if W_:
                Ro = None
                for k in W_:
                    if k not in P: continue
                    if k in R0: W_[k] = "ok"
                    elif k in Rp: W_[k] = "narrow"
                    elif k in Rb: W_[k] = "sealed"
                    else:
                        if Ro is None: Ro = reach(set(), (), False)
                        W_[k] = "door" if k in Ro else "shut"
        if want is not None: out["want"] = W_
        return out
    def p(self, k): return (self.xyz[3 * k], self.xyz[3 * k + 1], self.xyz[3 * k + 2])
    def nbrs(self, k): return self.ind[self.ptr[k]:self.ptr[k + 1]]
    def _steep(self):
        """v49w (t97o bot4: 6 falls at (513.25,41.09,355.5) = the top step of a stair going DOWN east (41.29 -> 41.09 -> 40.90 -> 40.76), linked to
        the floor beside the stairwell 0.48-0.52 m HIGHER ((513.0,41.57,355.25), (513.5,41.60,355.25), (513.75,41.61,355.5)); the path ran
        41.29 -> 41.09 -> 41.61 across the stairwell edge and bots dropped to ~40.0): a link rising more than STEEP_DY is removed unless it is a
        real flight - the cell half way holds a node within MID_DY of the mid height (a straight stair 0.25 per 0.25 m keeps its 2-cell links);
        1-cell links (no cell half way) rising more than STEEP_DY are removed. All users (A*, exits, pieces, line checks) see the cleaned links."""
        xyz, ptr, ind, g = self.xyz, self.ptr, self.ind, self.g; cell = {}
        for k in range(self.n): cell.setdefault((round(xyz[3 * k] / g), round(xyz[3 * k + 2] / g)), []).append(k)
        bad = 0; nptr = array.array('i', [0]) * (self.n + 1); nind = array.array('i')
        for u in range(self.n):
            ux, uy, uz = xyz[3 * u], xyz[3 * u + 1], xyz[3 * u + 2]
            for w in ind[ptr[u]:ptr[u + 1]]:
                dy = xyz[3 * w + 1] - uy
                if abs(dy) > STEEP_DY:
                    mi, mj = (ux + xyz[3 * w]) / 2 / g, (uz + xyz[3 * w + 2]) / 2 / g
                    ok = False
                    if abs(mi - round(mi)) < 0.01 and abs(mj - round(mj)) < 0.01 and (round(mi), round(mj)) not in ((round(ux / g), round(uz / g)), (round(xyz[3 * w] / g), round(xyz[3 * w + 2] / g))):
                        my = uy + dy / 2; ok = any(abs(xyz[3 * c + 1] - my) <= MID_DY for c in cell.get((round(mi), round(mj)), ()))
                    if not ok: bad += 1; continue
                nind.append(w)
            nptr[u + 1] = len(nind)
        self.ptr, self.ind, self.nsteep = nptr, nind, bad
    def nearest(self, x, floor_y, z, rxz=0.6, ry=0.6, mask=0, allow=None):
        best = None; r = int(math.ceil(rxz / self.g)); i0, j0 = round(x / self.g), round(z / self.g)
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                for k in self.cell.get((i0 + di, j0 + dj), ()):
                    if (mask and not self.flags[k] & mask) or (allow is not None and k not in allow): continue
                    px, py, pz = self.p(k); dy = abs(py - floor_y)
                    if dy > ry: continue
                    d = math.hypot(px - x, pz - z) + 2 * dy
                    if best is None or d < best[0]: best = (d, k)
        return best[1] if best else None
    # s8t498 FASTBLD. FACTS [V Bocage soak 2026-12-22 01:43-01:46]: 11 of the 17 calls over 0.1 s were this search (102-159 ms, a walk across the bridge's 9566 nodes), each a loop of
    # 0.22-0.25 s in which no bot got an order. Per neighbour it decoded two positions, built an edge pair and worked out the length again, and a node reached twice was expanded
    # twice. RULE [D] (switch fastbld): the costs of a node's links are kept (EDGE_KEEP nodes at most, dropped when the graph's tables change), the straight distance to the goal is
    # worked out once a node, an outdated heap entry is skipped (offline, routes of 15-70 m: Bocage 22 -> 7 ms, Kharkov 23 -> 8, Stalingrad 104 -> ~55). Same costs, same order, same route (tests/test_fastbld.py compares both on a real map).
    EDGE_KEEP = 150000   # ~45 MB at most
    def _edges(self):
        """node -> its links' costs as astar / to_exit count them (without blocked links), filled as nodes are visited"""
        sig = (id(self.ind), id(self.ptr), id(self.ncost), len(self.step), len(self.ind)); E = self.__dict__.get("_ec")
        if E is None or self._ecs != sig or len(E) > self.EDGE_KEEP: E = self._ec = {}; self._ecs = sig
        return E
    def _edge(self, E, u):
        pu = self.p(u); NC = self.ncost; ST = self.step; X = self.xyz; o = []
        for w in self.ind[self.ptr[u]:self.ptr[u + 1]]:
            o.append(math.dist(pu, (X[3 * w], X[3 * w + 1], X[3 * w + 2])) * (1 + NC[w] + (STEP_COST if ST and (min(u, w), max(u, w)) in ST else 0)))
        if self.lad:   # s8t510 LADDERLINK
            for j, w in enumerate(self.ind[self.ptr[u]:self.ptr[u + 1]]):
                if (min(u, w), max(u, w)) in self.lad: o[j] += LAD_COST + self.lad_x.get((min(u, w), max(u, w)), 0.0)
        E[u] = o = tuple(o); return o
    def _search(self, s, t, max_exp, blocked, exits):
        """t: A* to node t; None: the nearest exit (to_exit)"""
        B = self.blocked if blocked is None else blocked; E = self._edges(); g = {s: 0.0}; par = {s: None}; n = 0; BR = self.bridge; X = self.xyz; I = self.ind; Q = self.ptr; F = self.flags
        pop, push, dist = heapq.heappop, heapq.heappush, math.dist; inf = 1e18; H = {}; T = None
        if t is not None: T = self.p(t); H[s] = dist(self.p(s), T); fb = {s: H[s]}; pq = [(H[s], s)]
        else: fb = g; pq = [(0.0, s)]
        while pq:
            f, u = pop(pq)
            if f > fb[u]: continue
            if u == t or (t is None and F[u] & 2 and (exits is None or u in exits)):
                out = []
                while u is not None: out.append(u); u = par[u]
                return out[::-1]
            n += 1
            if n > max_exp: return None
            gu = g[u]; bu = BR[u]; ec = E.get(u)
            if ec is None: ec = self._edge(E, u)
            for w, c in zip(I[Q[u]:Q[u + 1]], ec):
                c += gu
                if c < g.get(w, inf):
                    if BR[w] and not bu and w != t: continue
                    if B and ((u, w) if u < w else (w, u)) in B: continue
                    g[w] = c; par[w] = u
                    if T is not None:
                        h = H.get(w)
                        if h is None: k = 3 * w; h = H[w] = dist((X[k], X[k + 1], X[k + 2]), T)
                        fb[w] = c = c + h
                    push(pq, (c, w))
        return None
    def astar(self, s, t, max_exp=200000, blocked=None):
        if FASTBLD_ON: return self._search(s, t, max_exp, blocked, None)
        B = self.blocked if blocked is None else blocked; T = self.p(t); g = {s: 0.0}; par = {s: None}; pq = [(math.dist(self.p(s), T), s)]; n = 0; F = self.flags; NC = self.ncost; BR = self.bridge
        while pq:
            f, u = heapq.heappop(pq)
            if u == t:
                out = []
                while u is not None: out.append(u); u = par[u]
                return out[::-1]
            n += 1
            if n > max_exp: return None
            pu = self.p(u)
            for w in self.nbrs(u):
                e = (min(u, w), max(u, w))
                if e in B or (BR[w] and not BR[u] and w != t): continue
                pw = self.p(w); c = g[u] + math.dist(pu, pw) * (1 + NC[w] + (STEP_COST if e in self.step else 0))
                if c < g.get(w, 1e18): g[w] = c; par[w] = u; heapq.heappush(pq, (c + math.dist(pw, T), w))
        return None
    def simplify(self, path, max_dev=0.15, max_dy=0.15):
        """Keep corners: drop a point when the line from the last kept point to the next stays within max_dev (xz) and max_dy
        (height) of every skipped point - stair flights keep their ends. [D]"""
        if not path or len(path) < 3: return list(path or [])
        out = [path[0]]; a = 0
        for i in range(2, len(path)):
            A, B = self.p(path[a]), self.p(path[i]); L = math.hypot(B[0] - A[0], B[2] - A[2]) or 1e-9; ok = True
            for j in range(a + 1, i):
                P = self.p(path[j]); t = ((P[0] - A[0]) * (B[0] - A[0]) + (P[2] - A[2]) * (B[2] - A[2])) / (L * L)
                dev = abs((P[0] - A[0]) * (B[2] - A[2]) - (P[2] - A[2]) * (B[0] - A[0])) / L
                if dev > max_dev or abs(P[1] - (A[1] + t * (B[1] - A[1]))) > max_dy: ok = False; break
            if ok: ok = self._line_clear(path[a], path[i])
            if not ok: out.append(path[i - 1]); a = i - 1
        out.append(path[-1]); return out
    def to_exit(self, s, max_exp=60000, blocked=None, exits=None):
        """v48k: cheapest path (same costs as astar) from s to the nearest EXIT node = terrain node flagged 'entry' (flag 2: the 2D
        pathmap takes over there). Dijkstra, stops at the first exit popped. None if no exit within max_exp nodes."""
        if FASTBLD_ON: return self._search(s, None, max_exp, blocked, exits)
        B = self.blocked if blocked is None else blocked; F = self.flags; g = {s: 0.0}; par = {s: None}; pq = [(0.0, s)]; n = 0; NC = self.ncost; BR = self.bridge
        while pq:
            c0, u = heapq.heappop(pq)
            if c0 > g.get(u, 1e18): continue
            if F[u] & 2 and (exits is None or u in exits):   # v49r: exits = street doors only (entry nodes with an open 2D cell)
                out = []
                while u is not None: out.append(u); u = par[u]
                return out[::-1]
            n += 1
            if n > max_exp: return None
            pu = self.p(u)
            for w in self.nbrs(u):
                e = (min(u, w), max(u, w))
                if e in B or (BR[w] and not BR[u]): continue
                pw = self.p(w); c = c0 + math.dist(pu, pw) * (1 + NC[w] + (STEP_COST if e in self.step else 0))
                if c < g.get(w, 1e18): g[w] = c; par[w] = u; heapq.heappush(pq, (c, w))
        return None

    def pull(self, path):
        """v48c: string pulling - from each kept point jump to the FARTHEST later path point whose straight line stands, every
        0.125 m, on a non-tight node at the line's own height (+-0.3 m, _line_clear). Height is linear along any straight line on
        a planar floor or ramp; lines across banisters / walls / between storeys find no such node. Corners only where geometry
        forces them. [D]"""
        if not path or len(path) < 3: return list(path or [])
        out = [path[0]]; a = 0; P = [self.p(k) for k in path] if PULLNEAR_ON else None
        while a < len(path) - 1:
            best = a + 1
            for i in range(len(path) - 1, a + 1, -1):
                if P is not None and (abs(P[i][0] - P[a][0]) > PULL_M or abs(P[i][2] - P[a][2]) > PULL_M or math.hypot(P[i][0] - P[a][0], P[i][2] - P[a][2]) > PULL_M): continue   # s8t498 PULLNEAR
                if self._line_clear(path[a], path[i]): best = i; break
            out.append(path[best]); a = best
        return out

    def round_corners(self, pts, min_turn=45.0, max_cut=0.6):
        """v48f: replace each corner sharper than min_turn by an entry and an exit node up to max_cut before / after it, so the bot
        starts turning early (pre7: bots skid to the outside after fast turns - heading +55, moving +97). The entry -> exit chord must
        pass _line_clear (non-tight floor at its height); else half the cut; else the corner stays. Stairs: no rounding where the
        corner's legs change height (flight ends). [D]"""
        if len(pts) < 3: return list(pts)
        out = [pts[0]]
        for a, c, b in zip(pts, pts[1:], pts[2:]):
            A, C, B = self.p(a), self.p(c), self.p(b)
            h1 = math.atan2(C[0] - A[0], C[2] - A[2]); h2 = math.atan2(B[0] - C[0], B[2] - C[2]); turn = abs((math.degrees(h2 - h1) + 180) % 360 - 180)
            l1 = math.hypot(C[0] - A[0], C[2] - A[2]); l2 = math.hypot(B[0] - C[0], B[2] - C[2]); done = False
            if turn >= min_turn and abs(A[1] - C[1]) < 0.15 and abs(B[1] - C[1]) < 0.15 and l1 > 0.2 and l2 > 0.2:
                for cut in (min(max_cut, 0.4 * l1, 0.4 * l2), min(max_cut, 0.4 * l1, 0.4 * l2) / 2):
                    if cut < 0.2: continue
                    ex, ez = C[0] - (C[0] - A[0]) / l1 * cut, C[2] - (C[2] - A[2]) / l1 * cut
                    xx, xz = C[0] + (B[0] - C[0]) / l2 * cut, C[2] + (B[2] - C[2]) / l2 * cut
                    e = self.nearest(ex, C[1], ez, 0.15, 0.2); x = self.nearest(xx, C[1], xz, 0.15, 0.2)
                    if e is None or x is None or e == x or self.flags[e] & 32 or self.flags[x] & 32: continue
                    if self._line_clear(out[-1], e) and self._line_clear(e, x) and self._line_clear(x, b):
                        out += [e, x]; done = True; break
            if not done: out.append(c)
        out.append(pts[-1]); return out

    def _line_clear(self, ka, kb, step=0.125):
        """Straight line between nodes ka -> kb is walkable when every 0.125 m sample stands on a non-tight node (flag 32) near the
        line's height and consecutive samples are the SAME node or LINKED neighbours over a non-STEP link - the line follows the map's
        own walkable links (v48j; pre9a: the old +-0.3 m height test let a line pass over a ramp edge onto a 0.31 m lip)."""
        A, B = self.p(ka), self.p(kb); L = math.hypot(B[0] - A[0], B[2] - A[2]); n = max(1, int(L / step) + 1)
        if abs(B[1] - A[1]) > 0.10 + 1.19 * L: return False
        prev = ka
        for q in range(1, n + 1):
            t = q / n; x, y, z = A[0] + t * (B[0] - A[0]), A[1] + t * (B[1] - A[1]), A[2] + t * (B[2] - A[2])
            if q == n: k = kb
            else:
                k = None
                for c in self.cell.get((round(x / self.g), round(z / self.g)), ()):
                    hc = self.xyz[3 * c + 1]
                    if abs(hc - y) < 0.3 and not self.flags[c] & 32 and not self.dropk[c] and not self.ledge[c] and (k is None or abs(hc - y) < abs(self.xyz[3 * k + 1] - y)): k = c
                if k is None: return False
            if k != prev:
                if k not in self.nbrs(prev) or (min(k, prev), max(k, prev)) in self.step: return False
                prev = k
        return True

    def live(self):
        """s8t441 GUNSPOT: one byte per node - 1 = a man can get there from the street (its piece holds an entry node, flag 2), 0 = a sealed room or the
        inside of a solid block. Made once (0.02-0.3 s)"""
        L = self.__dict__.get("_live")
        if L is None:
            L = bytearray(self.n); q = [k for k in range(self.n) if self.flags[k] & 2]; ptr, ind = self.ptr, self.ind
            for k in q: L[k] = 1
            while q:
                k = q.pop()
                for j in ind[ptr[k]:ptr[k + 1]]:
                    if not L[j]: L[j] = 1; q.append(j)
            self._live = L
        return L
    # s8t498 PIECEONCE. FACT [V Broodseinde server round 12-22 05:15; scratch symm.py]: 6 of the first 10 cycles over 0.2 s stood in component(): 16 goals in the biggest trench system walked its 253,378 nodes 16 times
    # (up to 150 ms each) and kept 16 equal sets (~10 MB each; the brain held 2 GB). No link of the building map is one-way (19.2 M links there, 1.8 M on Bocage), so every node of a piece has the same piece.
    # RULE [D] (switch pieceonce): a piece is walked once and shared (callers only look things up in it). 0 = as before
    def component(self, s):
        if not PIECEONCE_ON: return self._walk_piece(s)
        P = self.__dict__.setdefault("_pieces", [])
        for c in P:
            if s in c: return c
        c = self._walk_piece(s); P.append(c); return c
    def _walk_piece(self, s):
        seen = {s}; st = [s]
        while st:
            u = st.pop()
            for w in self.nbrs(u):
                if w not in seen: seen.add(w); st.append(w)
        return seen
