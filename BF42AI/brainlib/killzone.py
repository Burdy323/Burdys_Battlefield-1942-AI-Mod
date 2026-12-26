"""v59z214 KILL ZONES (USER 2026-11-30 Anzio: 'I think this comes down to a lack of flanking').
FACTS [V replay_20261130-002544, session scratchpad rep_deathmap.py / rep_lives.py / kz_routes.py]: 44 of the 87 Axis deaths lay in one 75 x 75 m
spot round (1087,1512), where the walking route from the Axis base to o_bunker, radiobunker and both Allied bases comes into view of o_bunker (hit
from 92-145 m); of 118 Axis lives 10 came within 60 m of o_bunker, 3 within 60 m of radiobunker, 2 within 60 m of the harbour base. Ways round it
exist: radiobunker 391 -> 406 m, the harbour 631 -> 677 m, ALLIES_BASE 529 -> 592 m, o_bunker 268 -> 335 m; from the train station radiobunker
(473 m) and the harbour (791 m) need no detour at all - yet 71 of 113 bots spawned at the base. [V code] nothing read the team's own losses: lanes
score length, angle and what the point sees; threat.py's team fields know walls only and took 2 min a set (threat_cycles 4 in 8.5 min).
RULE [D]: KZ_MIN or more own men lost on foot within KZ_R of each other in the last KZ_S make a kill zone of that team (known to everybody in it -
they saw it happen); a walk that crosses one costs KZ_M metres per man lost there (at most KZ_MAX_M); a lane whose cost reaches KZ_AVOID_M is replaced
by the cheapest way on the coarse walking graph with those costs on its nodes, when that way is at most KZ_DETOUR_F x + KZ_DETOUR_M long and costs less
than half the losses; spawn groups are compared with the same cost; fire teams take no position in a zone (tactics). Zones within KZ_CP_M of the
walker's own point do not count (there is no other way in), nor one he stands in. Not for a team in the ATTACKER posture (Omaha: the bunker passages,
doors and the gate have their own rules - LINKROUTE, STAGE) and not for a walk that runs through a building link (the coarse graph has none)."""
import math, heapq, array
from . import switches as _sw
# s8t505 KZLINK (USER 2026-12-23 Amiens 'Yes, look into it': the French attack dies at the river). FACTS [V logs of three rounds + replay]: the bridge at (694,702) is a link of the walking graph (its deck is closed on the
# game's map), so 96 of 120 checks of a round ended in kz_link_skip; 9 men lay round (640,699) before it and the next ones walked the same way (0-2 French on foot within 60 m of the flag, 71 % of the time none). Offline on
# the losses of two rounds the way round them is 288-342 m, the bridge way 344-352 m. RULE [D]: a walk through a link is checked like any other; the way round is searched on the open ground, without links - a room only a
# link leads into has none and keeps its walk.
KZLINK_ON = _sw.flag("kzlink", True)
INF = 65535
KZ_S, KZ_R, KZ_MIN, KZ_M, KZ_MAX_M = 150.0, 25.0, 3, 12.0, 240.0
KZ_CP_M, KZ_NEAR_M, KZ_AVOID_M, KZ_DETOUR_F, KZ_DETOUR_M = 40.0, 20.0, 36.0, 1.5, 80.0
KZ_POPS, KZ_REDO_S, KZ_WANT_S, KZ_N = 700, 20.0, 60.0, 6   # heap pops per brain loop, rebuild period of a wanted field, how long a request keeps it wanted, zones per team
KZ_NODE_F, KZ_NODE_MAX, KZ_VIA_N, KZ_GAP_M = 30, 15, 8, 16.0   # field units (0.1 m) per man lost and node entered, cap, via tests, longest straight hop of a detour


class KillZones:
    def __init__(self, ctx, nav, hits):
        self.ctx, self.nav, self.hits = ctx, nav, hits
        self.on = True; self.linked = False; self.now = 0.0; self.dead = {1: [], 2: []}; self._z = {}; self.threat = None; self.want = None
        self.fields = {}; self.req = {}; self.job = None; self._bk = None; self._lz = {}

    # ---------- losses ----------
    def note(self, team, x, z, now):
        if team not in self.dead: return
        d = self.dead[team]; d.append((now, x, z)); d[:] = [q for q in d if now - q[0] < KZ_S]; self._z.pop(team, None)
    def losses(self, team, x, z, now):
        """own men lost within KZ_R of (x, z) in the last KZ_S, 0 below KZ_MIN"""
        if not self.on or (getattr(self.ctx, "kz_off", None) or {}).get(team): return 0
        n = sum(1 for t_, a, c in self.dead.get(team, ()) if now - t_ < KZ_S and abs(a - x) < KZ_R and abs(c - z) < KZ_R and math.hypot(a - x, c - z) < KZ_R)
        return n if n >= KZ_MIN else 0
    def zones(self, team, now):
        """-> [(x, z, n)] kill zones of the team now, most losses first (kept 1 s)"""
        if (getattr(self.ctx, "kz_off", None) or {}).get(team): return []
        c = self._z.get(team)
        if c is not None and now - c[0] < 1.0: return c[1]
        D = [(a, b) for t_, a, b in self.dead.get(team, ()) if now - t_ < KZ_S]; out = []
        while len(out) < KZ_N and len(D) >= KZ_MIN:
            best = max(([q for q in D if math.hypot(q[0] - p[0], q[1] - p[1]) < KZ_R] for p in D), key=len)
            if len(best) < KZ_MIN: break
            out.append((sum(q[0] for q in best) / len(best), sum(q[1] for q in best) / len(best), len(best)))
            D = [q for q in D if q not in best]
        self._z[team] = (now, out); return out
    def zones_for(self, team, cp, x=None, z=None):
        """the zones that count for a walk to point cp from (x, z)"""
        c = (self.nav.cps or {}).get(cp); out = []
        for q in self.zones(team, self.now):
            if c is not None and math.hypot(q[0] - c[0], q[1] - c[1]) < c[2] + KZ_CP_M: continue
            if x is not None and math.hypot(q[0] - x, q[1] - z) < KZ_NEAR_M: continue
            out.append(q)
        return out
    def cost(self, zs, pts):
        """metres a route (points) costs for the zones it crosses"""
        m = 0.0
        for zx, zz, n in zs:
            if any(abs(px - zx) < KZ_R and abs(pz - zz) < KZ_R and math.hypot(px - zx, pz - zz) < KZ_R for px, pz in pts): m += KZ_M * n
        return min(KZ_MAX_M, m)
    def main_field(self, team, cp):
        f = (getattr(self.threat, "f", None) or {}).get((team, cp)) if self.threat is not None else None
        return f if f is not None else self.nav.field[cp]
    def descent(self, f, k, n=2500):
        """points (every 3rd cell) of the route field f from cell k to its point"""
        nv = self.nav; w, h = nv.w, nv.h; out = [(nv.x0 + k % w + 0.5, nv.z0 + k // w + 0.5)]; self.linked = False
        for s_ in range(n):
            v = f[k]
            if v == 0 or v == INF: break
            gx = k % w; nb = k; bv = v
            for o in (1, -1, w, -w, w + 1, w - 1, 1 - w, -1 - w):
                m = k + o
                if 0 <= m < w * h and f[m] < bv and abs(m % w - gx) <= 1: bv = f[m]; nb = m
            if nb == k:
                ln = nv.link_next(f, k) if hasattr(nv, "link_next") else None
                if not ln: break
                nb = ln[0]; self.linked = True
            k = nb
            if s_ % 3 == 0: out.append((nv.x0 + k % w + 0.5, nv.z0 + k // w + 0.5))
        return out
    def land_cost(self, team, cp, x, z):
        """spawnsel: metres the walk from a land spawn point to cp costs for the team's kill zones (kept 5 s per 8 m cell)"""
        if not self.on or not self.zones(team, self.now): return 0.0
        key = (team, cp, int(x // 8), int(z // 8)); c = self._lz.get(key)
        if c is not None and self.now - c[0] < 5.0: return c[1]
        zs = self.zones_for(team, cp); r = 0.0; k = self.nav.open_k(x, z, 4)
        if zs and k is not None:
            r = self.cost(zs, self.descent(self.main_field(team, cp), k))
            if self.linked: r = 0.0
        if len(self._lz) > 400: self._lz.clear()
        self._lz[key] = (self.now, r); return r

    # ---------- the way round ----------
    def _buckets(self):
        if self._bk is None:
            nv = self.nav; nv._build_coarse(); bk = {}; w = nv.w
            for n, k in enumerate(nv._crep): bk.setdefault((int(k % w) >> 5, int(k // w) >> 5), []).append(n)
            self._bk = bk; self._bk_n = len(nv._crep)
        return self._bk
    def _extra(self, zs):
        nv = self.nav; bk = self._buckets(); w = nv.w; ex = {}; R = KZ_R + 5.0
        for zx, zz, n in zs:
            gx, gz = zx - nv.x0, zz - nv.z0; c_ = KZ_NODE_F * min(n, KZ_NODE_MAX)
            for bx in range(int(gx - R) >> 5, (int(gx + R) >> 5) + 1):
                for bz in range(int(gz - R) >> 5, (int(gz + R) >> 5) + 1):
                    for m in bk.get((bx, bz), ()):
                        k = nv._crep[m]
                        if math.hypot(k % w - gx, k // w - gz) < R: ex[m] = max(ex.get(m, 0), c_)
        return ex
    def tick(self, now):
        """one brain loop: keep the wanted avoid fields fresh, KZ_POPS heap pops at most"""
        self.now = now
        if not self.on: return
        if self.job is None:
            if self.want is not None and now - getattr(self, "_wt", -1e9) > 5.0:
                self._wt = now
                for t in (1, 2):
                    if not self.zones(t, now): continue
                    for cp in self.want(t): self.req[(t, cp)] = now
            todo = []
            for key, tr in list(self.req.items()):
                if now - tr > KZ_WANT_S: self.req.pop(key, None); self.fields.pop(key, None); continue
                zs = self.zones_for(*key)
                if not zs: self.fields.pop(key, None); continue
                fl = self.fields.get(key); sig = tuple((int(q[0] // 8), int(q[1] // 8), q[2] // 3) for q in zs)
                if fl is None: todo.append((0.0, key, zs, sig))
                elif fl["sig"] != sig and now - fl["t"] > KZ_REDO_S: todo.append((fl["t"], key, zs, sig))
            if not todo: return
            _, key, zs, sig = min(todo, key=lambda q: q[0])
            nv = self.nav; nv._build_coarse(); c = nv.cps.get(key[1])
            k = nv.open_k(c[0], c[1], 6) if c else None
            s = nv._cn[k] if k is not None else -1
            if s < 0: self.req.pop(key, None); return
            nn = len(nv._cadj); f = array.array("i", [1 << 30]) * nn; pv = array.array("i", [-1]) * nn; f[s] = 0
            self.job = dict(key=key, sig=sig, zs=zs, f=f, pv=pv, pq=[(0, s)], ex=self._extra(zs), k=k)
        j = self.job; f, pv, pq, ex = j["f"], j["pv"], j["pq"], j["ex"]; adj = self.nav._cadj; nn = len(f); n = 0; pop, push = heapq.heappop, heapq.heappush
        while pq and n < KZ_POPS:
            d, c = pop(pq); n += 1
            if d > f[c]: continue
            for m, cc in adj[c]:
                if m >= nn: continue
                nd = d + cc + ex.get(m, 0)
                if nd < f[m]: f[m] = nd; pv[m] = c; push(pq, (nd, m))
        if not pq:
            self.fields[j["key"]] = dict(sig=j["sig"], t=now, f=f, pv=pv, zs=j["zs"], k=j["k"]); self.job = None; self.ctx.inc("kz_fields")
    def way(self, team, cp, kb, direct):
        """-> ([path points], via (x, z, cell), length m, losses cost m) round the team's kill zones from cell kb, None = none, 'wait' = being built"""
        key = (team, cp); self.req[key] = self.now; fl = self.fields.get(key)
        if fl is None: return "wait"
        nv = self.nav; c = nv._cn[kb]
        if c < 0 or c >= len(fl["f"]) or fl["f"][c] >= 1 << 30: return None
        ch = [kb]; pv = fl["pv"]; c = pv[c]
        for _ in range(20000):
            if c < 0: break
            ch.append(nv._crep[c]); c = pv[c]
        w = nv.w; pt = lambda k: (nv.x0 + k % w + 0.5, nv.z0 + k // w + 0.5); P = [pt(k) for k in ch]
        L = [0.0]
        for a, b_ in zip(P, P[1:]): L.append(L[-1] + math.hypot(b_[0] - a[0], b_[1] - a[1]))
        if L[-1] > KZ_DETOUR_F * direct + KZ_DETOUR_M: self.ctx.inc("kz_way_long"); return None
        cx, cz, cr = nv.cps[cp]; mf = self.main_field(team, cp); zs = self.zones_for(team, cp, *P[0]); via = None; nt = 0
        qz_ = min(range(len(P)), key=lambda q: min((math.hypot(P[q][0] - a, P[q][1] - b_) - 2.0 * n_ for a, b_, n_ in zs), default=0.0))   # where the way passes the (worst) zone
        nx_ = max(30.0, L[qz_] - 30.0)
        for q in range(1, len(ch)):   # the first place from where the ordinary route is clear of the zones
            if L[q] < nx_: continue
            if math.hypot(P[q][0] - cx, P[q][1] - cz) < cr + KZ_CP_M or nt >= KZ_VIA_N: via = q; break
            nx_ = L[q] + 30.0; nt += 1
            if mf[ch[q]] != INF and self.cost(zs, self.descent(mf, ch[q])) < KZ_AVOID_M and not any(math.hypot(P[q][0] - a, P[q][1] - b_) < KZ_R + 5.0 for a, b_, _ in zs): via = q; break
        if via is None: via = len(ch) - 1
        cells = [ch[0]]
        for k in ch[1:via + 1]:
            if k == cells[-1]: continue
            if nv._los(cells[-1], k): cells.append(k); continue
            sp = nv.astar_xz(*pt(cells[-1]), *pt(k), max_exp=800)
            if not sp: self.ctx.inc("kz_way_splice_fail"); return None
            cells.extend(nv._k(px, pz) for px, pz in sp)
            if cells[-1] != k: cells.append(k)
        out = []; a = 0; ws = nv.wet_sum(cells) if hasattr(nv, "wet_sum") else None   # s8t506 DRYPRUNE
        while a < len(cells) - 1:   # straight hops, but short ones: a long one would cut back through the zone
            b_ = a + 1
            while b_ + 1 < len(cells) and math.hypot(cells[b_ + 1] % w - cells[a] % w, cells[b_ + 1] // w - cells[a] // w) <= KZ_GAP_M and (nv._los_dry(cells, a, b_ + 1, ws) if ws is not None else nv._los(cells[a], cells[b_ + 1])): b_ += 1
            out.append(pt(cells[b_])); a = b_
        if not out: return None
        return out, (out[-1][0], out[-1][1], cells[-1]), L[-1], self.cost(zs, P[:via + 1] + (self.descent(mf, ch[via]) if mf[ch[via]] != INF else P[via:]))
    def check(self, lanes, i, b, cp, team, ln, via, info):
        """a chosen lane -> the same, or the way round the team's kill zones"""
        zs = self.zones_for(team, cp, b["x"], b["z"])
        if not zs: return ln, via, info
        nv = self.nav; kb = nv.open_k(b["x"], b["z"]); mf = self.main_field(team, cp)
        if kb is None or nv.field[cp][kb] == INF: return ln, via, info
        m0_ = self.descent(mf if mf[kb] != INF else nv.field[cp], kb)
        if self.linked:
            if not KZLINK_ON: self.ctx.inc("kz_link_skip"); return ln, via, info
            self.ctx.inc("kz_link_walk")
        if via is None: pts = m0_
        else:
            pp = lanes.paths.get(i) or [(b["x"], b["z"]), (via[0], via[1])]; pts = []; br_ = getattr(lanes, "bridge", {}).get(i)
            if br_: pp = list(pp) + [(nv.x0 + br_[2] % nv.w + 0.5, nv.z0 + br_[2] // nv.w + 0.5), (via[0], via[1])]   # s8t506 BRIDGELANE: over the bridge and on
            for a, c in zip([(b["x"], b["z"])] + list(pp), pp):
                n_ = max(1, int(math.hypot(c[0] - a[0], c[1] - a[1]) / 4.0)); pts += [(a[0] + (c[0] - a[0]) * q / n_, a[1] + (c[1] - a[1]) * q / n_) for q in range(1, n_ + 1)]
            if mf[via[2]] != INF: pts += self.descent(mf, via[2])
        c0 = self.cost(zs, pts)
        if c0 < KZ_AVOID_M: return ln, via, info
        self.ctx.inc("kz_lane_hit"); direct = nv.field[cp][kb] / 10.0
        r = self.way(team, cp, kb, direct)
        if r == "wait": self.ctx.inc("kz_way_wait"); return ln, via, info + f" | kill zone cost {c0:.0f} m"
        if r is None or r[3] > 0.5 * c0: self.ctx.inc("kz_way_none"); return ln, via, info + f" | kill zone cost {c0:.0f} m, no way round"
        path, v2, L, c1 = r; cx, cz, _ = nv.cps[cp]
        side = "left" if (v2[0] - b["x"]) * (cz - b["z"]) - (v2[1] - b["z"]) * (cx - b["x"]) < 0 else "right"
        lanes.paths[i] = path; getattr(lanes, "bridge", {}).pop(i, None); brg = lanes.meta.get(i, (None, 0.0))[0]
        lanes.meta[i] = (brg, (math.degrees(math.atan2(v2[0] - cx, v2[1] - cz)) - (brg or 0.0) + 180.0) % 360.0 - 180.0)
        self.ctx.inc("kz_lane_avoid")
        return side, v2, f"KILLZONE round {', '.join(f'({q[0]:.0f},{q[1]:.0f}) {q[2]} men' for q in zs[:3])}: {L:.0f} m (direct {direct:.0f} m), losses cost {c1:.0f} instead of {c0:.0f} m | was {ln} | " + info
