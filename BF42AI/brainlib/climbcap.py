"""s8t434 CLIMBCAP - slopes a vehicle type cannot climb are walls for its routes

USER 2026-12-12 (EoD_Operation_Hastings, 'Pic 2 - Big pileup near helicopter valley'). FACTS [V replay 20261212-172633 + bf42brain.log 17:37-17:40]: the only way up
to Helicopter_Valley is a lane 12-16 m wide, 100 m at 21-30 degrees. A V-100 stood at its foot for two minutes (VSTUCK 5x at (1155-1162,735-742)): it came 5-12 m
up and slid back every time, in the way of four tanks. [V all 30 replays of 2026-12, 8 m climbs / slides back by slope]: V-100 19-23 deg 4 / 2, 23-26 deg 3 / 1,
26-33 deg 0 / 4; M35 truck 26-29 deg 56 / 1; M551 59 / 2; Patton 26 / 1; T54 22 / 3.
RULES [D]: (a) LEARN: every land vehicle a bot or the player drives counts per template and slope bin (BINS, deg): a climb = CLIMB_M metres upward over ground of
that slope; a slide = full throttle for SLIDE_S, after LEAD_M metres of climbing, and it rolled back >= 1.5 m, or it stood still on the slope with nobody within
10 m ahead. Saved in climb_learned.json (all maps and mods, by template). (b) CAP: the lowest bin with >= SLIDE_N slides and more slides than climbs there and in
all steeper bins. (c) ROUTE: for a vehicle with a cap, cells whose ground is as steep as the cap are closed to the route search (bridge cells not); one that stands
on such ground itself plans freely. With no other way the route ends at the foot of the hill ('ok partial'). Switch climbcap."""
import json, math, os, time
try:
    from . import switches as _sw
    ON = _sw.flag("climbcap", True)
except Exception: ON = True
BINS = (19.0, 23.0, 26.0, 29.0, 33.0); CLIMB_M, LEAD_M, SLIDE_S, SLIDE_N, KEEP_S = 8.0, 4.0, 2.5, 2, 7.0
# s8t509 CLIMBPROOF. FACT [V climb_learned.json / hill_learned.json]: two failures closed every slope from there on for a type on all maps - M19 (318 m driven uphill at 20 deg and more, 3.3 m/s), T34-85 (115 m), Hanomag (104 m) and four more;
# the failures of one round came from one jammed place. RULE [D] (switch climbproof): failures within PLACE_M of one another count once a round; a type that has driven HILL_M metres uphill at 20 deg or more at HILL_V m/s or more (hillspeed.py) has no
# limit below 26 deg; a failure counts FADE less at every start, so an old limit is tried again some day.
PLACE_M, HILL_M, HILL_V, FADE = 30.0, 50.0, 1.5, 0.97
try: PROOF_ON = _sw.flag("climbproof", True)
except Exception: PROOF_ON = True
SEED = {"v-100": [[4, 2], [3, 1], [0, 2], [0, 2], [0, 0]]}   # [V the replays, see above]


class Steep(set):
    """the steep cells a search met (filled by the cost function; the smoother keeps off them)"""


class ClimbCap:
    def __init__(self, crew, here):
        self.c = crew; self.path = os.path.join(here, "climb_learned.json"); self.n = {k: [list(q) for q in v] for k, v in SEED.items()}; self.tr = {}; self.g = {}; self.vn = None; self.dirty = False; self.t_save = time.time(); self.said = set(); self.pl = []
        try:
            for k, v in (json.load(open(self.path, encoding="utf-8")).get("types") or {}).items():
                if len(v) == len(BINS): self.n[str(k)] = [[float(a), float(b) * (FADE if PROOF_ON else 1.0)] for a, b in v]
        except (OSError, ValueError, TypeError, AttributeError): pass
    def cap(self, name):
        """-> the slope (deg) template name cannot climb, or None"""
        r = self.n.get((name or "").lower())
        if not ON or r is None: return None
        up_ = PROOF_ON and self.proven(name)
        for i, b in enumerate(BINS):
            if up_ and b < 26.0: continue   # s8t509 CLIMBPROOF
            s = sum(q[1] for q in r[i:]); u = sum(q[0] for q in r[i:])
            if r[i][1] >= (0.7 if PROOF_ON else 1) and s >= SLIDE_N * (0.7 if PROOF_ON else 1.0) and s > u and r[i][1] > r[i][0]: return b
        return None
    def proven(self, name):
        """s8t509 CLIMBPROOF: this type has driven up ground of 20 deg and more at a fair speed (hill_learned.json, measured every round)"""
        r = (getattr(getattr(self.c, "hill", None), "n", None) or {}).get((name or "").lower())
        return bool(r) and r[-1][1] >= HILL_M and r[-1][1] >= HILL_V * r[-1][0]
    def grade(self, k):
        """the slope (deg) of vehicle map cell k over +-1 cell"""
        g = self.g.get(k)
        if g is None:
            vn = self.vn; w = vn.w; H = vn.hgt; a, b = k % w, k // w
            x0, x1, z0, z1 = max(0, a - 1), min(w - 1, a + 1), max(0, b - 1), min(vn.h - 1, b + 1)
            g = self.g[k] = math.degrees(math.atan(math.hypot((H[b * w + x1] - H[b * w + x0]) / max(1, x1 - x0), (H[z1 * w + a] - H[z0 * w + a]) / max(1, z1 - z0)) / vn.c))
        return g
    def wrap(self, ex, v):
        """-> (cost function with the too steep cells closed, the set of those it met) for a plan of vehicle v; (ex, None) when nothing is closed"""
        vn = self.c.vn; cap = self.cap(v.get("name")) if vn is not None else None
        if cap is None: return ex, None
        if self.vn is not vn: self.vn = vn; self.g = {}
        k0 = vn.k(v["x"], v["z"])
        if k0 is None or self.grade(k0) >= cap: return ex, None
        S = Steep(); br = getattr(vn, "ubr", None) or (); gr = self.grade
        def f(k):
            if k not in br and gr(k) >= cap: S.add(k); return None
            return ex(k) if ex else 0.0
        if ex is None or getattr(ex, "d", None) is not None: f.d = ("steep", cap, getattr(ex, "d", None))   # s8t442 SECONDCORE
        self.c.ctx.inc("climbcap_plans")
        return f, S
    def sample(self, r_, v, x, z, thr, now):
        """one drive tick of vehicle r_ (thr = the bot's throttle, None = the player)"""
        vn = self.c.vn
        if not ON or vn is None: return
        if self.vn is not vn: self.vn = vn; self.g = {}
        k = vn.k(x, z)
        if k is None or k in (getattr(vn, "ubr", None) or ()): self.tr.pop(r_, None); return
        T = self.tr.setdefault(r_, dict(q=[], up0=None, done=-1e9)); q = T["q"]
        if q and now - q[-1][0] < 0.2: return
        if q and (now - q[-1][0] > 2.0 or math.hypot(x - q[-1][1], z - q[-1][2]) > 12.0): q.clear(); T["up0"] = None
        h = vn.height(x, z); q.append((now, x, z, h, thr))
        while q and now - q[0][0] > KEEP_S: q.pop(0)
        b = self._bin(self.grade(k))
        if b is None: T["up0"] = None; return
        u = T["up0"]
        if u is None or h < u[2] - 0.5: T["up0"] = u = (x, z, h)
        d = math.hypot(x - u[0], z - u[1])
        if d >= CLIMB_M:
            g = self._bin(math.degrees(math.atan2(h - u[2], d))); T["up0"] = (x, z, h)
            if g is not None: self._add(v, g, 0)
        if thr is None or thr <= 0.0 or now - T["done"] < 8.0: return
        w = [p for p in q if now - p[0] <= SLIDE_S + 0.3]
        if not w or now - w[0][0] < SLIDE_S or any((p[4] or 0.0) <= 0.0 for p in w): return
        e = [p for p in q if p[0] <= w[0][0]]; fx, fz = v.get("fx") or 0.0, v.get("fz") or 1.0; n = math.hypot(fx, fz) or 1.0; mv = ((x - w[0][1]) * fx + (z - w[0][2]) * fz) / n
        up = w[0][3] - min(p[3] for p in e); still = math.hypot(x - w[0][1], z - w[0][2]) < 0.4
        if (mv <= -1.5 and h < w[0][3] - 0.5 and up >= 1.0) or (still and up >= 1.0 and not self._ahead(r_, x, z, fx / n, fz / n)):
            T["done"] = now; self._add(v, b, 1)
    def _ahead(self, r_, x, z, fx, fz):
        for q, o in self.c.veh.v.items():
            if q == r_ or o.get("x") is None: continue
            dx, dz = o["x"] - x, o["z"] - z; a = dx * fx + dz * fz
            if -2.0 < a < 10.0 and abs(dx * fz - dz * fx) < 5.0: return True
        return False
    @staticmethod
    def _bin(g):
        r = None
        for i, b in enumerate(BINS):
            if g >= b: r = i
        return r
    def _add(self, v, i, what):
        if what and PROOF_ON:   # s8t509: one place counts once a round
            nm = (v.get("name") or "").lower()
            if any(q[0] == nm and math.hypot(q[1] - v["x"], q[2] - v["z"]) < PLACE_M for q in self.pl): self.c.ctx.inc("climbcap_same"); return
            self.pl.append((nm, v["x"], v["z"]))
        n = (v.get("name") or "").lower(); old = self.cap(n); self.n.setdefault(n, [[0.0, 0.0] for _ in BINS])[i][what] += 1.0; self.dirty = True; self.c.ctx.inc("climbcap_slide" if what else "climbcap_climb"); new = self.cap(n)
        if what and self.c.ctx.rn("climbcap_log") < 60: self.c.ctx.inc("climbcap_log"); self.c.ctx.log(f"CLIMBCAP {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}) does not get up a {BINS[i]:.0f}+ deg slope ({self.n[n][i][0]:.0f} climbs, {self.n[n][i][1]:.0f} failures so far)")
        if new != old: self.c.ctx.log(f"CLIMBCAP {v.get('name')}: " + (f"ground of {new:.0f} deg and steeper is closed to its routes now" if new else "no slope is closed to it any more"))
    def save(self, now=None):
        if not (ON and self.dirty): return None
        try:
            for r in self.n.values():   # a long memory fades: the newest rounds count
                if sum(a + b for a, b in r) > 400.0: r[:] = [[a * 0.5, b * 0.5] for a, b in r]
            with open(self.path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"v": 1, "note": "s8t434 brainlib/climbcap.py: per vehicle template and slope bin " + "/".join("%d" % b for b in BINS) + " deg: [climbs of 8 m, failures]", "types": {k: [[round(a, 1), round(b, 1)] for a, b in v] for k, v in sorted(self.n.items())}}, f, indent=0)
            os.replace(self.path + ".tmp", self.path); self.dirty = False; return self.path
        except OSError: return None
