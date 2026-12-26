"""s8t509 OWNFLOOR: a man who stands at the start of a passage, but on another floor than the passage. FACT [V BF1918 Amiens server round w551, 2026-12-23 13:21-13:24]: the passage from cell (1328.5,814.5) starts on
the trench floor (76.6 m); the men who come over the field stand on the plate over the trench's rim (79.8 m), 3.2 m higher. _link_enter refuses the passage there (LINK_FLOOR_M 3.0, v59z220), the walking field knows no
other way, and nothing ended it: bot15 stood there 189 s, bot10 60 s; 8112 refused ticks in that round, 400-1700 in the four before; 123 of the map's 638 passage starts have a floor more than 3 m over their node. The
standstill watchdog (< 1 m in 20 s) never fired: every 16 s the building walker led him 5 m to the nearest exit and the field back to the cell.
RULES [D] (switch ownfloor): refused for WAIT_S -> (a) the passage's far end lies in the piece of the building map he stands on: he takes the passage from his floor; (b) else the next cells of the field behind the passage
that his own floor reaches (43 m round the end of that trench): the building walker leads him there; (c) no such place: the passages of this cell that start on another floor count as failed (link_failed), the field goes
another way. 0 = he is refused for ever. The watchdog (PACE_S / PACE_M in bf42brain) also takes a traveller who has not left a circle of 6 m in 45 s."""
import math
WAIT_S, CHAIN_N, NEAR_M, MAX_M, FLOOR_DY, KEEP_S, FAIL_S, MAX_EXP = 1.2, 160, 3.0, 90.0, 1.5, 60.0, 90.0, 20000
try:
    from . import switches as _sw
    OWNFLOOR_ON = _sw.flag("ownfloor", True)
except Exception: OWNFLOOR_ON = True


class OwnFloor:
    def __init__(self, ctx): self.ctx = ctx; self.w = {}; self.c = {}; self.bad = {}

    def refused(self, i, ca, now):
        """man i is refused at cell ca this tick -> True when he has been for WAIT_S"""
        r = self.w.get(i)
        if r is None or r[0] != ca or now - r[2] > 1.0: self.w[i] = [ca, now, now]; return False
        r[2] = now
        if now - r[1] < WAIT_S: return False
        self.w.pop(i, None); return True

    def way(self, G, nav, f, x, floor, z, ca, cb, gn, blocked, key, now):
        """-> dict(kind 'link' / 'over', node, L metres, cell) or None. G building map, f the walking field, gn the passage's far node, key (team, point)"""
        s = G.nearest(x, floor, z, 0.8, 0.8)
        if s is None: return None
        k = (key, ca, cb, round(floor)); h = self.c.get(k)
        if h is not None and now - h[0] < KEEP_S and h[1] == len(blocked or ()): return h[2]
        r = self._way(G, nav, f, x, floor, z, s, cb, gn, blocked, k, now); self.c[k] = (now, len(blocked or ()), r); return r

    def _way(self, G, nav, f, x, floor, z, s, cb, gn, blocked, k, now):
        if now - self.bad.get(k, -1e9) < FAIL_S: return None
        P = G.component(s); C = []
        if gn in P:
            L = self._len(G, s, gn, blocked)
            if L is not None and L <= MAX_M: return dict(kind="link", node=gn, L=L, cell=cb)
        cur = cb
        for _ in range(CHAIN_N):
            cx, cz = nav.x0 + cur % nav.w + 0.5, nav.z0 + cur // nav.w + 0.5
            if not nav.grid[cur] and math.hypot(cx - x, cz - z) >= NEAR_M:
                n = G.nearest(cx, floor, cz, 0.6, FLOOR_DY, 0, None)
                if n is not None and n in P: C.append((cur, n, bool(G.flags[n] & 2), nav.link_next(f, cur) is not None))
            nb = nav.down(f, cur)
            if nb == cur:
                ln = nav.link_next(f, cur)
                if ln is None: break
                nb = ln[0]
            cur = nb
        C.sort(key=lambda c: (c[3], not c[2]))   # first where no passage starts again and the building map meets the ground; the field's order within
        for c in C[:3]:
            L = self._len(G, s, c[1], blocked)
            if L is not None and L <= MAX_M: return dict(kind="over", node=c[1], L=L, cell=c[0])
        return None

    def _len(self, G, s, t, blocked):
        r = G.astar(s, t, MAX_EXP, blocked)
        return None if not r else sum(math.dist(G.p(a), G.p(b)) for a, b in zip(r, r[1:]))

    def failed(self, k, now):
        """a walk found here did not get there: not offered again for FAIL_S"""
        self.bad[k] = now; self.c.pop(k, None)
