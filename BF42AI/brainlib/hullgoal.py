"""s8t490 HULLGOAL - a way point or a place under a parked vehicle
FACTS [V 'STUCKPOS' lines of six rounds 12-21, scratch hullpt.py]: men who ran on the spot at a vehicle they had no business with were 80 of 136 stuck lines on Foy 04:21 (27 of 51 on Alpenfestung, 70 of 182 on Foy 02:54):
bot57 on his way to an ammo truck at (783.1,932.8) for 16 s, his next way point (784.5,933.5) inside the Opel Blitz parked beside it, 'chest ray 0.43 m'; OBJHOLD slots under parked trucks, OBJ points under a Nebelwerfer / Flak.
[V code]: the walking map knows no parked vehicles, and hazards._vehs leaves every vehicle within TARGET_SKIP_M of the point he walks to out of the avoidance - 'the bot is going TO this vehicle', also when it is just a way point.
RULE [D] (men of the states below; standing vehicles that are not his plan's own): the straight line to his point crosses the hull -> it is avoided like any other (detour / squeeze past). The point itself lies under the hull ->
the next point of his path that is free; none: his place - the nearest free spot beside the hull, he stands there; a way point of a field walk (no path list) - the free spot on the far side."""
import math
from . import switches as _sw490h
ON = _sw490h.flag("hullgoal", True)
# BOARDSIDE. FACT [V Foy 12-21 07:32:03-07:32:48, five men, 11 ORBITSTOP]: two Opel Blitz parked side by side; the approach point behind the wanted one, (787.5,936.5), lay under the other - the last point of a boarding walk stayed
# as it was, the men ran round the wrong truck, left and right in turn, until it drove off. RULE [D]: then the free spot nearest to that point from which the straight line to HIS vehicle crosses no other hull; there on to the
# vehicle itself (crew.py presses E as soon as an entry is in reach). Switch boardside; counter haz_hullgoal_door
BOARDSIDE_ON = _sw490h.flag("boardside", True); DOOR_S = 1.0
# s8t506 HULLEDGE. FACTS [V 6 Amiens rounds]: 48 of 181 ORBITSTOP lines are boarding walks past a parked vehicle; 02:32:46-02:33:23 bot34 circled 41 s (-1826 deg) beside a Breguet: his way point (432.5,748.5) lay 0.4-1.2 m
# from its wing - no point under a hull for the rule above (IN_M), but one hazards never lets him reach (it keeps VEH_MARGIN_M): every step towards it was turned aside. RULE [D] (switch hulledge): a way point that near a standing
# hull, with the hull between -> on to the next of the next EDGE_N points that is clear of it and in open ground from here
HULLEDGE_ON, EDGE_M, EDGE_N = _sw490h.flag("hulledge", True), 1.25, 4
# s8t509 HULLPASS. FACTS [V Amiens server round w552 13:33:05-13:40:42]: bot16 ran rings of 1.4 m for 457 s round (1369.5,1096.5), the point HULLEDGE gave him past a parked Werfer16: his plan still held the way point now
# behind the hull (1365.5,1097.5) as the next one - he never came near it, so nothing was ticked off, and the point he had reached stayed the answer. RULE [D] (switch hullpass): when he is within PASS_M of the later point he was
# sent to, his plan's path starts there (pl hg_pass; legsight.pop, the one place where all stored paths are ticked off, drops the points before it). Counter haz_hullpass
HULLPASS_ON = _sw490h.flag("hullpass", True)
WALK = ("OBJ", "OBJHOLD", "MOVE", "FMOVE", "HUNT", "WIN", "KITGO")
IN_M, OUT_M, PASS_M, STAND_M, NEAR_M, KEEP_S, FAR_MAX_M, V_MAX = 0.4, 0.65, 1.2, 0.6, 14.0, 3.0, 9.0, 0.5   # [D]


class HullGoal:
    def __init__(self, hz): self.hz = hz; self.e = {}; self.m = {}; self.foreign = (); self.stand = None
    def _own(self, pl, r_, v):
        st = pl.get("state")
        if st in WALK or st == "BOARD": return pl.get("root") == r_
        return bool(v.get("mobile", True)) is False if st == "GUNWALK" else True
    def _in(self, L, px, pz, m):
        for r_, v, s, c, fp, fr in L:
            if self.hz._in_fp(px, pz, v["x"], v["z"], c, s, fp, m): return r_
        return None
    def _free(self, L, px, pz):
        if self._in(L, px, pz, OUT_M) is not None: return False
        nv = self.hz.nav
        if nv is None: return True
        k = nv._k(px, pz); return k is not None and not nv.grid[k]
    def _beside(self, L, gx, gz, x, z):
        """the free spot nearest to (gx, gz), of those the one nearest to the man"""
        for n in range(1, int(FAR_MAX_M / 0.25) + 1):
            r = 0.25 * n; c = [(gx + r * math.sin(a * math.pi / 12), gz + r * math.cos(a * math.pi / 12)) for a in range(24)]; c = [p for p in c if self._free(L, *p)]
            if c: return min(c, key=lambda p: math.hypot(p[0] - x, p[1] - z))
        return None
    def _beyond(self, L, gx, gz, x, z):
        d = math.hypot(gx - x, gz - z)
        if d < 0.3: return None
        for n in range(1, int(FAR_MAX_M / 0.25) + 1):
            p = (gx + (gx - x) / d * 0.25 * n, gz + (gz - z) / d * 0.25 * n)
            if self._free(L, *p): return p
        return None
    def _door(self, L, own, gx, gz):
        """BOARDSIDE: -> the free spot beside his vehicle (own) nearest to (gx, gz), else None"""
        A = L + [own]; ox, oz = own[1]["x"], own[1]["z"]
        for n in range(1, int(FAR_MAX_M / 0.25) + 1):
            r = 0.25 * n; c = []
            for a in range(24):
                p = (gx + r * math.sin(a * math.pi / 12), gz + r * math.cos(a * math.pi / 12))
                if not self._free(A, *p): continue
                m = max(1, int(math.hypot(ox - p[0], oz - p[1]) / 0.4))
                for t in range(1, m + 1):
                    q = (p[0] + (ox - p[0]) * t / m, p[1] + (oz - p[1]) * t / m)
                    if self._in([own], q[0], q[1], 0.0) is not None: c.append(p); break
                    if self._in(L, q[0], q[1], IN_M) is not None: break
            if c: return min(c, key=lambda p: math.hypot(p[0] - ox, p[1] - oz))
        return None
    def _reached(self, pl, P, k):
        """HULLPASS: he stands at P[k], a later point of his path than the one his plan waits for"""
        if not HULLPASS_ON or not 0 < k < len(P): return
        a, e = tuple(P[0]), tuple(P[k]); pl["hg_pass"] = (a, e)
        if pl.get("hg_c") != (a, e): pl["hg_c"] = (a, e); self.hz.ctx.inc("haz_hullpass")
        for st in [q for v in list(pl.values()) if isinstance(v, dict) for q in (v, v.get("ps")) if isinstance(q, dict) and q.get("pp")]:   # nav.path_to keeps its points in a dict of its own
            j = next((n for n in range(1, min(len(st["pp"]), 8)) if tuple(st["pp"][n]) == e), 0) if tuple(st["pp"][0]) == a else 0
            if j: del st["pp"][:j]; st["pa"] = e
    def _edge(self, i, L, gx, gz, x, z, pl, now):
        """HULLEDGE: -> the way point to walk to instead of (gx, gz), or None"""
        P = pl.get("wp2d_pts") or []; q = self.e.get(i)
        if q is not None and math.hypot(q["g"][0] - gx, q["g"][1] - gz) <= 0.3 and 0.0 <= now - q["t"] < KEEP_S:
            q["t"] = now
            if len(P) > 1 and math.hypot(P[0][0] - gx, P[0][1] - gz) <= 0.05 and math.hypot(q["p"][0] - x, q["p"][1] - z) < PASS_M: self._reached(pl, P, next((k for k in range(1, len(P)) if (P[k][0], P[k][1]) == q["p"]), 0))
            return q["p"]
        if len(P) < 2 or math.hypot(P[0][0] - gx, P[0][1] - gz) > 0.05: return None
        r_ = self._in(L, gx, gz, EDGE_M)
        if r_ is None: return None
        H = [e for e in L if e[0] == r_]; m = max(1, int(math.hypot(gx - x, gz - z) / 0.5))
        if not any(self._in(H, x + (gx - x) * t / m, z + (gz - z) * t / m, EDGE_M - 0.4) is not None for t in range(1, m + 1)): return None
        for p in P[1:1 + EDGE_N]:
            if self._in(L, p[0], p[1], EDGE_M) is None and self.hz._open(x, z, p[0], p[1]):
                self.e[i] = dict(g=(gx, gz), p=(p[0], p[1]), t=now); self.hz.ctx.inc("haz_hulledge")
                self.hz._log(i, now, f"HAZARD bot{i} way point ({gx:.1f},{gz:.1f}) at the edge of a parked {H[0][1].get('name', '?')} -> on to ({p[0]:.1f},{p[1]:.1f})")
                return p[0], p[1]
        return None
    def fix(self, i, x, z, gx, gz, now, pl, vehs):
        """vehs = [(root, row, sin, cos, footprint, reach)] of all vehicles -> the point he walks to now; self.foreign = the roots to avoid although his point is near them; self.stand = i: he is there"""
        self.foreign = (); self.stand = None; st = (pl or {}).get("state")
        if not ON or (st not in WALK and st not in ("BOARD", "GUNWALK")) or math.hypot(gx - x, gz - z) > NEAR_M: return gx, gz
        y = self.hz.y; L = [e for e in vehs if abs(e[1]["x"] - x) < NEAR_M + e[5] and abs(e[1]["z"] - z) < NEAR_M + e[5] and e[1].get("speed", 0.0) <= V_MAX and (y is None or abs(e[1].get("y", y) - y) < 3.0) and not self._own(pl, e[0], e[1])]
        if not L: return gx, gz
        ctx = self.hz.ctx
        if self._in(L, gx, gz, IN_M) is not None:
            q = self.m.get(i)
            if q is None or math.hypot(q["g"][0] - gx, q["g"][1] - gz) > 0.3 or not 0.0 <= now - q["t"] < KEEP_S: q = self.m[i] = dict(g=(gx, gz), n=1, p=None, t=now)
            q["t"] = now; P = pl.get("wp2d_pts") or []; P = P if P and math.hypot(P[0][0] - gx, P[0][1] - gz) <= 0.05 else []; n = q["n"]
            while n < len(P) and (self._in(L, P[n][0], P[n][1], IN_M) is not None or (n < len(P) - 1 and math.hypot(P[n][0] - x, P[n][1] - z) < PASS_M)): n += 1
            for k in range(min(n, len(P) - 1), 0, -1):
                if math.hypot(P[k][0] - x, P[k][1] - z) < PASS_M: self._reached(pl, P, k); break
            if n < len(P): q["n"] = n; ctx.inc("haz_hullgoal_next"); gx, gz = P[n][0], P[n][1]
            elif st == "BOARD":   # the last point of a boarding walk
                own = next((e for e in vehs if e[0] == pl.get("root")), None) if BOARDSIDE_ON else None
                if own is None or own[1].get("speed", 0.0) > V_MAX: return gx, gz   # crew.py's business
                if now - q.get("td", -1e9) > DOOR_S: q["td"] = now; q["d"] = self._door(L, own, gx, gz); ctx.inc("haz_hullgoal_door")
                if q["d"] is None: return gx, gz
                gx, gz = q["d"]
                if math.hypot(gx - x, gz - z) < STAND_M or q.get("at") == q["d"]: q["at"] = q["d"]; return own[1]["x"], own[1]["z"]
            else:
                if q["p"] is None:
                    q["p"] = (self._beyond(L, gx, gz, x, z) if st == "OBJ" and not P else None) or self._beside(L, *((P[-1][0], P[-1][1]) if P else (gx, gz)), x, z) or (gx, gz); ctx.inc("haz_hullgoal_spot")
                    self.hz._log(i, now, f"HAZARD bot{i} {st} point ({gx:.1f},{gz:.1f}) under a parked {next((e[1].get('name') for e in L if e[0] == self._in(L, gx, gz, IN_M)), '?')} -> ({q['p'][0]:.1f},{q['p'][1]:.1f})")
                gx, gz = q["p"]
                if math.hypot(gx - x, gz - z) < STAND_M: self.stand = i; ctx.inc("haz_hullgoal_stand"); return x, z
        elif HULLEDGE_ON:
            e_ = self._edge(i, L, gx, gz, x, z, pl, now)
            if e_ is not None: gx, gz = e_
        d = math.hypot(gx - x, gz - z); m = max(1, int(d / 0.5))
        self.foreign = {r_ for r_ in (self._in(L, x + (gx - x) * t / m, z + (gz - z) * t / m, IN_M) for t in range(1, m + 1)) if r_ is not None}
        if self.foreign: ctx.inc("haz_hullgoal_cross")
        return gx, gz
