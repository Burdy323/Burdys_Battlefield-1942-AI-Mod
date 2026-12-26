"""s8t490 CMDFRONT - the point in the way is taken first, a flank goes round it
FACT [V soak round 12-21 02:33, FH Alpenfestung, Allies 0 of 4 points]: 47 attack orders in 15 min: 19 Lumbermill (the front point, 490 m from the Allied base), 28 for the three points BEHIND it (broaxis
760 m, broAlleis 1070 m, AXISBASE 1600 m): 'FLANK AXISBASE: 0 known enemies near it vs 19 at Lumbermill', and after an attack on Lumbermill stalled it went to the end of the order (prio 0.1). The
shortest way to all of them passes 21 m from the Lumbermill flag: the squads walked in small groups into the same guns. 205 Allied dead, 11 of them within 75 m of the flag, no point taken (three soak
rounds and the USER's round 12-21 00:59: 'the allies stall on this map'). A way round it exists: over (1290,800), 180 m from the flag, 50-100 m longer - nobody took it.
RULE [D]: an enemy point whose way from the team's own holdings (own points, own spawns) leads through the zone (THROUGH_M) of another enemy point lies BEHIND that one: no target while the other one is in
enemy hands. All squads take the point in the way; from FLANK_SQ squads on ONE squad flanks to the nearest point behind it, if a way exists that keeps ROUND_M away from the point in the way and is not much
longer - and its men walk that way (lanes.choose: a via beside the point in the way)."""
import array, heapq, math
from . import switches as _sw490
ON = _sw490.flag("cmdfront", True)
THROUGH_M, NEAR_M, AHEAD_M = 110.0, 165.0, 60.0  # through = the way over the point in between is at most 1.2 x THROUGH_M longer; points nearer to each other than NEAR_M are attacked as one; the point in the way lies at least AHEAD_M nearer
ROUND_M, ROUND_IN_M = 180.0, 120.0               # a way round keeps this far from the point in the way (the second when the first has none)
AROUND_F, AROUND_M = 1.45, 350.0                 # and is at most this much longer (the larger of the two)
GATED_PRIO, FLANK_SQ, FLANK_KEEP_S = -5.0, 4, 180.0
VIA_NEAR_M = 30.0                                # the via: the middle of the stretch at most this much farther from the point in the way than its nearest place
HOME_SEP_M, HOME_MAX, POPS = 60.0, 14, 1500


def gate_search(adj, s, block, goals, cap):
    """generator: the ways from node s to the nodes 'goals' over the block graph without the nodes 'block'; yields every POPS steps, returns {goal: (cost in 0.1 m, [nodes])} (not there = no way up to cap)"""
    d = {s: 0}; pv = {}; pq = [(0, s)]; want = set(goals); out = {}; done = set(); n = 0
    while pq and want:
        c, k = heapq.heappop(pq); n += 1
        if k in done: continue
        done.add(k)
        if k in want:
            want.discard(k); p = [k]
            while p[-1] != s: p.append(pv[p[-1]])
            out[k] = (c, p[::-1])
        if c > cap: break
        for m, cc in adj[k]:
            if m in done or m in block: continue
            e = c + cc
            if e < d.get(m, 1 << 30): d[m] = e; pv[m] = k; heapq.heappush(pq, (e, m))
        if n % POPS == 0: yield None
    return out
def gate_now(adj, s, block, goals, cap):
    g = gate_search(adj, s, block, goals, cap)
    while True:
        try: next(g)
        except StopIteration as e: return e.value


class Front:
    def __init__(self, ctx, nav):
        self.ctx, self.nav = ctx, nav; self.res = {}; self.job = {}; self.said = {}; self.out = {1: {}, 2: {}}; self.fl = {}
    # ------------------------------------------------------------ helpers
    def _d(self, c, x, z):
        try: return self.nav.dist(c, x, z)
        except (KeyError, IndexError, TypeError): return None
    def _node(self, x, z):
        n = self.nav; k = n.open_k(x, z)
        if k is None: k = n.open_k(x, z, 12)
        return None if k is None else n._cn[k]
    def homes(self, t, pic, spawns):
        """where team t's people come from: own points, own spawns (one of each patch of HOME_SEP_M)"""
        out = []
        for x, z in [(p["x"], p["z"]) for p in pic.values() if p["owner"] == t] + list(spawns):
            if all(math.hypot(x - a, z - b) > HOME_SEP_M for a, b in out): out.append((x, z))
            if len(out) >= HOME_MAX: break
        return out
    def _through(self, c, p, h, dc, pic):
        """does the way h -> c (dc metres) lead through point p? -> metres to p or None"""
        a = self._d(p, *h); b = self._d(c, pic[p]["x"], pic[p]["z"])
        return None if a is None or b is None or a > dc - AHEAD_M or a + b > dc + 1.2 * THROUGH_M else a
    # ------------------------------------------------------------ the rule
    def gated(self, t, pic, att, spawns):
        """-> {point of att: (the enemy point in its way, the way round it (x, z, metres) or None, metres straight on)}"""
        if not ON or len(att) < 2: self.out[t] = {}; return {}
        homes = self.homes(t, pic, spawns); D = {}
        for c in att:   # the way from the nearest home
            q = [(d, h) for h in homes for d in (self._d(c, *h),) if d is not None]
            if q: D[c] = min(q)
        out = {}
        for c in att:
            if c not in D: continue
            dc, h = D[c]; best = None
            for p in att:
                if p == c or pic[p]["owner"] != 3 - t or math.hypot(pic[p]["x"] - pic[c]["x"], pic[p]["z"] - pic[c]["z"]) < NEAR_M: continue
                a = self._through(c, p, h, dc, pic)
                if a is not None and (best is None or a < best[0]): best = (a, p)
            if best is not None: out[c] = (best[1], self.around(c, best[1], h, pic, dc), dc)
        if len(out) >= len(att): out = {}
        key = tuple(sorted((c, q[0]) for c, q in out.items()))
        if self.said.get(t) != key and (key or t in self.said):
            self.said[t] = key; self.ctx.inc("cmdfront_set")
            self.ctx.log(f"CMDFRONT t{t}: " + ("; ".join(f"{c} lies behind {p}" for c, p in key) + " - the point in the way first" if key else "no point lies behind another enemy point"))
        if out: self.ctx.inc("cmdfront_gated", len(out))
        self.out[t] = out; return out
    def flank(self, t, now, n_sq):
        """the one point behind another that a squad may go for, round it (kept FLANK_KEEP_S) -> point or None"""
        g = self.out.get(t) or {}; o = self.fl.get(t)
        C = {c: q for c, q in g.items() if q[1] and q[0] not in g} if n_sq >= FLANK_SQ else {}
        if o is not None and o[0] in C and now - o[1] < FLANK_KEEP_S: return o[0]
        if not C: self.fl.pop(t, None); return None
        c = min(C, key=lambda c: C[c][1][2]); self.fl[t] = (c, now); self.ctx.inc("cmdfront_flank")
        if o is None or o[0] != c: self.ctx.log(f"CMDFRONT t{t}: one squad flanks to {c} round {C[c][0]} by ({C[c][1][0]:.0f},{C[c][1][1]:.0f}), {C[c][1][2]:.0f} m (straight on {C[c][2]:.0f} m)")
        return c
    def around(self, c, p, h, pic, dc):
        """the way from home h to c that keeps out of p's zone, not much longer: (x, z beside p, metres); None = none / not known yet"""
        hk = (int(h[0] // 8), int(h[1] // 8)); key = (c, p, hk)
        if key in self.res: return self.res[key]
        n = self._node(pic[c]["x"], pic[c]["z"]); last = None
        for r in (ROUND_M, ROUND_IN_M):
            q = self._ask(p, h, pic, dc, r)
            if q is None: self.ctx.inc("cmdfront_wait"); return None
            w = q.get(n)
            if w is None: continue
            last = w[0] / 10.0
            if last > max(dc * AROUND_F, dc + AROUND_M): continue
            v = self._via(w[1], pic[p]); self.res[key] = v = None if v is None else (v[0], v[1], last)
            self.ctx.log(f"CMDFRONT way to {c} round {p} ({r:.0f} m off): {last:.0f} m" + (f" by ({v[0]:.0f},{v[1]:.0f})" if v else ", no place beside it") + f", straight on {dc:.0f} m"); return v
        self.res[key] = None; self.ctx.log(f"CMDFRONT way to {c} round {p}: " + ("none" if last is None else f"{last:.0f} m, too long") + f", straight on {dc:.0f} m"); return None
    def _xy(self, node): nv = self.nav; k = nv._crep[node]; return nv.x0 + k % nv.w + 0.5, nv.z0 + k // nv.w + 0.5
    def _via(self, nodes, p):
        """the middle of the stretch of the way beside the point (as near to it as the way comes + VIA_NEAR_M): from the home to there and on from there the shortest ways keep out of the zone too"""
        P = [self._xy(q) for q in nodes]; D = [math.hypot(a - p["x"], b - p["z"]) for a, b in P]; m = min(D) + VIA_NEAR_M; I = [i for i, d in enumerate(D) if d <= m]
        if not I: return None
        j = I[0]; L = 0.0; W = [0.0]
        for a, b in zip(I, I[1:]): L += math.hypot(P[b][0] - P[a][0], P[b][1] - P[a][1]) if b - a < 4 else 0.0; W.append(L)
        j = min(range(len(I)), key=lambda q: abs(W[q] - L / 2.0)); return P[I[j]] if 0 < I[j] < len(P) - 1 else None
    def _ask(self, p, h, pic, dc, r):
        """the search without p's zone (radius r): in the helper process, else here in slices (tick) -> {node: (cost, nodes)} or None"""
        nv = self.nav; k = (p, int(h[0] // 8), int(h[1] // 8), r); j = self.job.get(k)
        if j is None:
            if getattr(nv, "_cn", None) is None: nv._build_coarse()
            s = self._node(*h)
            if s is None or s < 0: self.job[k] = dict(r={}); return {}
            w = nv.w; px, pz = pic[p]["x"] - nv.x0, pic[p]["z"] - nv.z0; blk = set(); n = int(r) + 1; cn = nv._cn; i0, j0 = int(px), int(pz)
            for b in range(max(0, j0 - n), min(nv.h, j0 + n + 1), 2):
                for a in range(max(0, i0 - n), min(w, i0 + n + 1), 2):
                    if (a - px) ** 2 + (b - pz) ** 2 < r * r:
                        q = cn[b * w + a]
                        if q >= 0: blk.add(q)
            blk.discard(s); goals = {g for g in (self._node(q["x"], q["z"]) for q in pic.values()) if g is not None and g >= 0} - blk
            j = self.job[k] = dict(a=(s, blk, goals, int(10 * 3.0 * dc) + 20000)); H = getattr(nv, "helper", None)
            j["i"] = H.gate(*j["a"]) if H is not None and hasattr(H, "gate") else None
            if j["i"] is None: j["g"] = gate_search(nv._cadj, *j["a"])
        self._step(j, False); return j.get("r")
    def _step(self, j, work):
        if "r" in j: return False
        if j.get("i") is not None:
            r = self.nav.helper.gate_take(j["i"])
            if r is False: j["i"] = None; j["g"] = gate_search(self.nav._cadj, *j["a"])   # the helper broke off: here
            elif r is not None: j["r"] = r
        elif work and j.get("g") is not None:
            try: next(j["g"])
            except StopIteration as e: j["r"] = e.value; j["g"] = None
            return True
        return False
    def tick(self):
        """once per loop: asks for the helper's answers (they are thrown away when nobody asks) / one slice of a search made here"""
        for j in self.job.values():
            if self._step(j, True): return
    # ------------------------------------------------------------ the men's way
    def lane(self, b, cp, team, nav):
        """a man on his way to a point behind another one -> its via (x, z, cell) beside the point in the way, None = the usual lanes"""
        q = (self.out.get(team) or {}).get(cp)
        if not ON or q is None or not q[1]: return None
        c = nav.cps.get(q[0]); d = self._d(cp, b["x"], b["z"])
        if c is None or d is None: return None
        pic = {q[0]: dict(x=c[0], z=c[1])}
        if self._through(cp, q[0], (b["x"], b["z"]), d, pic) is None or math.hypot(b["x"] - c[0], b["z"] - c[1]) < ROUND_IN_M: return None   # past it already / in the middle of it
        k = nav.open_k(q[1][0], q[1][1])
        return None if k is None else (q[1][0], q[1][1], k)
