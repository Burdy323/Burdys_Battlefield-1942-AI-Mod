"""Precomputed building navigation (BF42AI\\Maps\\<level>\\nav_bld.bin, built offline by tools\\worldnav.py + navpack.py from the
game's own collision meshes + StaticObjects.con + Heightmap.raw; REFERENCE 7.2b). Pure standard library.
Nodes = standable FLOOR points (y = floor height; the bot position point is ~1.0 m higher, REFERENCE 3.3).
flags: 1 terrain, 2 entry (hand-over to the 2D nav), 4 indoor terrain, 8 edge (wall/drop beside it), 16 within 2 cells of one,
32 body-tight (geometry < 0.30 m from the soldier's axis).
Learning layer: self.blocked = set of (a, b) links (a < b) that A* skips."""
import heapq, math, struct, zlib, array
EDGE_COST = 1.0   # [D] extra cost per metre on edge nodes (soldier half width 0.29 m, REFERENCE 3.3)
EDGE2_COST = 0.3  # [D] second ring
STEP_COST = 10.0  # [D] v48e: link that is a vertical step (tools\navstep.py; pre4/pre5 stalls at a 0.31 m step)
TIGHT_COST = 10.0 # [D] v48b: node closer than 0.30 m to geometry at knee/waist/chest height (flag 32, tools\navclear.py)
DROP_COST, DROP2_COST = 5.0, 2.0   # [D] v48z4: node with a DROP beside it (no same-level node 0.25 m away, a node > DROP_M lower there) / 0.5 m away
BRIDGE_COST = 30.0   # [D] v48z10: drop on BOTH opposite sides within 0.5 m (a plank / rubble ramp 0.5-0.75 m wide - t96q bot55 fell off one twice)
LEDGE_DY = 0.3   # [D] v49t (t97k bot10: the pulled line ran the stair's west column (481.5) beside a 0.43-0.62 m drop that DROP_M 1.0 / same-level
#   +-0.5 m did not flag; the bot slid off and stalled 7x): a node with a 4-neighbour cell holding only nodes > 0.3 m lower is a LEDGE node - no
#   straight line (pull) runs over it; A* costs / bridges unchanged (stair steps between 0.25 m neighbours are <= 0.2 m)
STEEP_DY, MID_DY = 0.35, 0.15   # [D] v49w: links rising more than 0.35 m need a node half way (+-0.15 m of the mid height); 0.31 m lips already stall (REFERENCE 10)
DROP_M = 1.0                       # [D] height difference that makes a missing same-level neighbour a drop (stair steps are ~0.25 m)
class NavGraph:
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
        self.cell = {}
        for k in range(n): self.cell.setdefault((round(self.xyz[3 * k] / self.g), round(self.xyz[3 * k + 2] / self.g)), []).append(k)
        self.blocked = set()
        self._steep()   # v49w: before _drops (drop / ledge / bridge terms then see the cleaned links)
        self._drops()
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
    def astar(self, s, t, max_exp=200000, blocked=None):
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
        out = [path[0]]; a = 0
        while a < len(path) - 1:
            best = a + 1
            for i in range(len(path) - 1, a + 1, -1):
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

    def component(self, s):
        seen = {s}; st = [s]
        while st:
            u = st.pop()
            for w in self.nbrs(u):
                if w not in seen: seen.add(w); st.append(w)
        return seen
