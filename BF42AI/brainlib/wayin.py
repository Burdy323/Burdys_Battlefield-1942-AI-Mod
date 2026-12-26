"""s8t509 WAYIN: walks inside closed ground, and into it

FACTS [V server round w560 + bs501, Broodseinde]: the two heavy British howitzers (598,840), (600,820) were taken by 16 men (and 7 in the older round), not one of them got there. The spawn (582,789) and both guns lie on ground the walking map does not
join to the rest; its way out leads through (533.5,778.5) (Maps/<level>/wayout.bin). wayout.way sent everybody who stood there OUT, also a man whose goal lay inside: bot35, 55 m from his gun, ran 48 m the other way; at the exit the planner sent him back
in, the next step WAYOUT sent him out, until the walk's time was over (watchdog: 5 men rocking at (535,781), in every older round too). On 18 maps 11 of 609 vehicles stand on such ground.
RULES [D] (switch wayin), asked first in nav.path_to: the goal lies on closed ground (CLOSED_M or more to its exit): (1) a man on the same ground, or at its exit, walks there directly: a search over the cells a man can walk (wayout's own field: not
shut; the ground's slope up to UP_T up, DOWN_T down, as the map build has it), EXP_MAX cells at most; (2) a man elsewhere walks to that exit first. No such way: the old rules. (3) who takes a gun is judged by walk_m, the way he really has (a man 19 m from the gun behind the trench wall has
267 m)."""
import heapq, math
from . import switches as _sw

ON = _sw.flag("wayin", True)
CLOSED_M, EXIT_M, SAME_M, EXP_MAX, RETRY_S, OFF_M, AT_M = 6.0, 6.0, 12.0, 8000, 30.0, 4.0, 1.5
UP_T, DOWN_T = 0.9004, 1.4281   # as tools/wayout.py
NB = tuple((a, b, math.hypot(a, b)) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b)


class Ground:
    def __init__(self, wo, hgt): self.wo = wo; self.hgt = hgt; self.H = {}
    def h(self, c):
        q = self.H.get(c)
        if q is None: q = self.H[c] = self.hgt(c[0] + self.wo.x0 + 0.5, c[1] + self.wo.z0 + 0.5) if self.hgt is not None else 0.0
        return q
    def step(self, a, b):
        """a man can walk from cell a to its neighbour b"""
        wo = self.wo
        if wo.d(*b) is None: return False
        di, dj = b[0] - a[0], b[1] - a[1]
        if di and dj and (wo.d(a[0] + di, a[1]) is None or wo.d(a[0], a[1] + dj) is None): return False
        u = self.h(b) - self.h(a); L = 1.4142 if di and dj else 1.0
        return -(DOWN_T * L + 0.3) <= u <= UP_T * L + 0.15
    def wall(self, c): return any(self.wo.d(c[0] + s, c[1] + t) is None for s, t in ((1, 0), (-1, 0), (0, 1), (0, -1)))
    def line(self, a, b, own=None):
        """he can walk straight from cell a to cell b; own = the route's cells: beside a wall only where the route itself is"""
        n = max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 4; c = a
        for k in range(1, n + 1):
            q = (int(math.floor(a[0] + 0.5 + (b[0] - a[0]) * k / n)), int(math.floor(a[1] + 0.5 + (b[1] - a[1]) * k / n)))
            if q != c:
                if not self.step(c, q) or own is not None and q not in own and self.wall(q): return False
                c = q
        return True
    def route(self, a, b, n_max=EXP_MAX):
        """-> [cells] from a to b, or None"""
        Q = [(0.0, 0.0, a)]; G = {a: 0.0}; F = {a: None}; done = set(); wo = self.wo
        while Q and len(done) < n_max:
            _, g, c = heapq.heappop(Q)
            if c in done: continue
            done.add(c)
            if c == b:
                P = []
                while c is not None: P.append(c); c = F[c]
                return P[::-1]
            for di, dj, L in NB:
                q = (c[0] + di, c[1] + dj)
                if q in done or not self.step(c, q): continue
                e = g + L * (1.6 if self.wall(q) else 1.0)   # not along a wall when there is room
                if e < G.get(q, 1e18): G[q] = e; F[q] = c; heapq.heappush(Q, (e + math.hypot(q[0] - b[0], q[1] - b[1]), e, q))
        return None
    def points(self, P):
        """the route's corners -> [(x, z)]"""
        out = []; i = 0; own = set(P); xz = lambda c: (c[0] + self.wo.x0 + 0.5, c[1] + self.wo.z0 + 0.5)
        while i < len(P) - 1:
            j = min(len(P) - 1, i + 40)
            while j > i + 1 and not self.line(P[i], P[j], own): j -= 1
            out.append(xz(P[j])); i = j
        return out


# FRESHDECK. FACTS [V w560, Broodseinde]: 28 men set out to board the two howitzers, one got a seat. The spawn lies on a bunker mound; the DECK rule brought bot17 down on the howitzers' side at (574,791), but his flat route, planned on the other side,
# still led through (564,779) and (568,788): up on the mound again, down again, every 4 s until the boarding was given up (bot21 16 times, bot37 9, bot49, bot17, bot0 7). RULE [D] (switch freshdeck): whoever comes off a deck plans his flat route anew
# from where he stands.
FRESHDECK_ON = _sw.flag("freshdeck", True)


def fresh(pl, *more):
    """the plan's stored flat routes are planned again"""
    if not FRESHDECK_ON or pl is None: return
    if pl.get("state") == "BOARD" and pl.get("dry_pt") is None and not pl.get("shore_craft"): pl["path"] = None
    for d in (pl, pl.get("pst"), pl.get("via_st")) + more:
        if isinstance(d, dict): d.pop("pk", None); d.pop("wi", None)


def _exit(wo, c):
    """the cell's way out ends at -> (x, z), None: open ground, shut, or under a structure"""
    v = wo.d(*c)
    if v is None or v < CLOSED_M or wo.covered(*c): return None
    w = wo.way(c[0] + wo.x0 + 0.5, c[1] + wo.z0 + 0.5); return (w[3], w[4]) if isinstance(w, tuple) else None


def walk_m(nav, x, z, gx, gz, d):
    """the metres a man at (x, z) really has to a goal on closed ground (at least; d = the straight line, also the answer for every other goal)"""
    wo = getattr(nav, "wayout", None)
    if not ON or wo is None: return d
    g = wo.cell(gx, gz); M = nav.__dict__.setdefault("_wi_e", {})
    if g is None: return d
    if g not in M: M[g] = _exit(wo, g)
    e = M[g]; m = wo.best(x, z, 2.5) if e is not None else None
    if m is None: return d
    c = (m[1], m[2]); v = wo.d(*c); D = wo.d(*g)
    if v < CLOSED_M: return max(d, math.hypot(e[0] - x, e[1] - z) + D)
    me = _exit(wo, c)
    if me is None: return d
    s = math.hypot(me[0] - e[0], me[1] - e[1]); return max(d, 0.7 * abs(v - D)) if s <= SAME_M else max(d, v + s + D)


def step(nav, st, x, z, k, now):
    """-> None (not such a goal, or no way: the old rules), (point, points ahead), or ('exit', cell of the walking map)"""
    wo = nav.wayout; w = st.get("wi")
    if w is None or w["k"] != k:
        gx, gz = nav.x0 + k % nav.w + 0.5, nav.z0 + k // nav.w + 0.5; g = wo.cell(gx, gz); st["wi"] = w = dict(k=k, g=g, e=_exit(wo, g) if g is not None else None, P=None, t=-1e9)
    if w["e"] is None: return None
    m = wo.best(x, z, 2.5)
    if m is None: return None
    c = (m[1], m[2]); P = w["P"]; Gd = nav.__dict__.get("_wi_g")
    if Gd is None or Gd.wo is not wo: Gd = nav._wi_g = Ground(wo, getattr(nav, "wi_hgt", None))
    if P:
        while len(P) > 1:   # the corner counts as reached when he stands on it, or near it with the next point in a straight walk
            d = math.hypot(P[0][0] - x, P[0][1] - z)
            if d >= AT_M or d > 0.6 and not Gd.line(c, wo.cell(*P[1])): break
            w["a"] = P.pop(0)
        a = w["a"]; dx, dz = P[0][0] - a[0], P[0][1] - a[1]; L2 = dx * dx + dz * dz; t = max(0.0, min(1.0, ((x - a[0]) * dx + (z - a[1]) * dz) / L2)) if L2 > 1e-6 else 0.0
        if math.hypot(a[0] + dx * t - x, a[1] + dz * t - z) <= OFF_M: return P[0], P[:6]
        w["P"] = None; w["t"] = -1e9
    v = wo.d(*c); de = math.hypot(w["e"][0] - x, w["e"][1] - z)
    if de > EXIT_M:
        me = _exit(wo, c) if v else None
        if me is None or math.hypot(me[0] - w["e"][0], me[1] - w["e"][1]) > SAME_M:   # he stands elsewhere
            if v is None or v >= CLOSED_M: return None   # (closed ground of its own: out of it first; a cell or two of it on the way are no matter)
            q = nav.open_k(w["e"][0], w["e"][1]); return None if q is None else ("exit", q)
    if now - w["t"] < RETRY_S: return None
    w["t"] = now; R = Gd.route(c, w["g"]); ct = getattr(nav, "wi_ctx", None)
    if ct is not None: ct.inc("wayin" if R is not None else "wayin_none")
    if R is None: return None
    w["P"] = P = Gd.points(R) or [(w["g"][0] + wo.x0 + 0.5, w["g"][1] + wo.z0 + 0.5)]; w["a"] = (x, z)
    return P[0], P[:6]
