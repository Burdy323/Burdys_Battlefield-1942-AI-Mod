"""s8t509 ARTYPREP: tanks wait for their own artillery before they drive into the sight of several field guns. (USER 'Adress the entire not solved list': the slope west of the river on BF1918 Amiens.)
FACTS [V rounds w551-w557, scratch crest509.py / prep.py / slopewhy.py]: from x 560 to 690 the ground there is level and open, three German field guns see all of it from 225-300 m; there is no place to hide a hull (that is why the FT17 found
no firing position five times a round, and the Chamond always the same one on the far bank). In all six rounds the tanks came into the open 52-78 s after the start and were lost at 75-96 s (the Chamond with five men), the French howitzers fired
their first shell at 57-84 s and had silenced all three guns at 88-132 s: the tanks were 30-40 s early.
RULE [D] (switch artyprep): a tank that attacks and whose way comes into the sight of PREP_GUNS_N or more manned fixed guns within PREP_GUN_R stops once in its life at the last place fewer of them see, while its team has howitzers that reach these
guns. It drives on when at most one of them is still manned, when it is hit or meets a tank, when no howitzer is served after PREP_START_S, or after PREP_MAX_S. While a tank waits, its team's howitzers shell these guns even when nobody sees them (they
stand on the map; tanks reckon with them anyway: MAPGUNS), before other targets. A gun that nobody has served yet counts as manned in the first PREP_NEW_S. Three waits in a row that ran out of time
(the artillery does not get these guns): no more waiting for this team this round. Only tanks: men on foot and the spawns wait for nothing (USER: attackers keep pushing)."""
import math
from . import switches as _sw
from . import howitzer as _how
from . import tankpos as _tp

PREP_ON = _sw.flag("artyprep", True)
PREP_NEAR_M = 100.0   # nearer than this to one of the guns nobody waits
PREP_FAR_M = 120.0   # the stretch whose guns the artillery is to silence
PREP_AHEAD_M, PREP_SEEN_M, PREP_GUN_R, PREP_GUNS_N, PREP_MAX_S, PREP_START_S, PREP_NEW_S = 30.0, 8.0, 400.0, 2, 60.0, 35.0, 90.0   # [D]
PREP_FAILS = 3
PREP_SCORE = 4   # howitzers: what a gun is worth more while a tank waits for it (gunner.IND_VEH_SCORE 3 + its men)


class ArtyPrep:
    def __init__(self, tpos): self.tp, self.cr, self.ctx = tpos, tpos.cr, tpos.cr.ctx; self.arc = {}; self.had = {}; self.goal = {1: {}, 2: {}}; self.fail = {1: 0, 2: 0}; self.t0 = None; self.n = 0

    def _log(self, s):
        if self.n < 60: self.n += 1; self.ctx.log(s)

    def howitzers(self, t, G):
        """team t's standing arc guns that reach one of the guns G -> [(vehicle row, served now)]"""
        out = []; cr = self.cr
        for r, v in cr.veh.v.items():
            n = (v.get("name") or "").lower()
            if n not in self.arc: self.arc[n] = None if cr.role(v) in ("tank", "td", "apc", "jeep") else next((a for a in (_how.arc_gun(s) for s in (cr.data(v) or {}).get("seats") or []) if a), None)
            a = self.arc[n]
            if a is None or not cr.veh.alive(v): continue
            crew = bool(v.get("crew") or v.get("pcrew")); tm = cr.veh.vteam(v) if crew else self._side(v)
            if tm != t: continue
            lo, hi = _how.reach(a, 14.2)
            if any(lo <= math.hypot(o["x"] - v["x"], o["z"] - v["z"]) <= hi for o in G): out.append((v, crew))
        return out

    def _side(self, v):
        """the side an unserved gun belongs to (tankpos.gun_side)"""
        cr = self.cr; own = cr.cps.owner if cr.cps is not None else {}; return _tp.gun_side(cr, v, own, [(c[0], c[1], own.get(n)) for n, c in (cr.cp_list() or {}).items()])

    def armed(self, o, now):
        """the fixed gun o is served now, or it is early in the round and nobody has been at it yet"""
        ev = self.cr.veh.v.get(o["root"])
        if ev is None or not self.cr.veh.alive(ev): return False
        if ev.get("crew") or ev.get("pcrew"): self.had[o["root"]] = True; return True
        return o["root"] not in self.had and self.t0 is not None and now - self.t0 < PREP_NEW_S

    def guns(self, t, now): return [o for o in self.tp.watchers(t, now) if o["kind"] == "gun" and self.armed(o, now)]

    def view(self, G, pts, now, far=None):
        """the guns of G that see the hull on at least PREP_SEEN_M of the way pts (its first 'far' metres, PREP_AHEAD_M), and those that see it at its first point"""
        far = far or PREP_AHEAD_M; S = [(o, s) for o, s in ((o, self.tp.sight(o, now)) for o in G) if s is not None]; m = {}; L = 0.0
        see = lambda o, s, x, z: math.hypot(o["x"] - x, o["z"] - z) <= PREP_GUN_R and self.tp.state(s, x, z) == 2
        here = [o for o, s in S if see(o, s, *pts[0])]
        for a, b in zip(pts, pts[1:]):
            d = math.hypot(b[0] - a[0], b[1] - a[1]); k = max(1, int(d // 4.0))
            for i in range(k):
                L += d / k
                if L > far: break
                q = (a[0] + (b[0] - a[0]) * (i + 0.5) / k, a[1] + (b[1] - a[1]) * (i + 0.5) / k)
                for o, s in S:
                    if see(o, s, *q): m[o["root"]] = m.get(o["root"], 0.0) + d / k
            if L > far: break
        return [o for o, s in S if m.get(o["root"], 0.0) >= PREP_SEEN_M], here

    def tick(self, now):
        if self.t0 is None: self.t0 = now

    def targets(self, t, now):
        """the roots of the guns team t's howitzers shell first now (a tank waits for them)"""
        q = self.goal.get(t) or {}; return {r for r, u in q.items() if now <= u}

    def hold(self, v, st, t, now, role, tgt):
        """-> True: this tank waits here for its artillery"""
        if not PREP_ON or role not in ("tank", "td") or self.tp.hts is None or t not in (1, 2): return False
        self.tick(now); w = st.get("prep")
        if w is not None and w.get("end"): return False
        if w is None and self.fail[t] >= PREP_FAILS: self.ctx.inc("prep_given_up"); return False
        if w is None and (not st.get("path") or now - st.get("prep_c", -1e9) < 0.5): return False
        if w is not None and now - w["c"] < 0.5: return True
        st["prep_c"] = now; x, z = v["x"], v["z"]; cr = self.cr; hit = now - cr._hull_dmg(v, now) < 6.0; foe = tgt is not None and bool(tgt.get("armour")) and bool(tgt.get("seen")) and tgt.get("root") not in self.targets(t, now)
        G = self.guns(t, now) if len(self.tp.watchers(t, now)) >= PREP_GUNS_N else []
        if w is None:
            if hit or foe or len(G) < PREP_GUNS_N or cr.veh_wet(v) or self.tp.at_bridge(x, z) or self.tp._attack(v, st, t, role, now) is None: return False
            pts = [(x, z)] + [(p[0], p[1]) for p in st["path"][:24]]; A, here = self.view(G, pts, now)
            if len(A) < PREP_GUNS_N or len(here) >= PREP_GUNS_N: return False
            A = self.view(G, pts, now, PREP_FAR_M)[0]
            if any(math.hypot(o["x"] - x, o["z"] - z) < PREP_NEAR_M for o in A): self.ctx.inc("prep_near"); return False   # in front of the gun already (w561: an FT17 waited 31 s 63 m from it): fight
            H = self.howitzers(t, A)
            if not H: self.ctx.inc("prep_no_howitzer"); return False
            w = st["prep"] = dict(t0=now, c=now, pts=pts, n=len(A)); self.ctx.inc("prep_wait"); self._mark(t, A, now)
            self._log(f"ARTYPREP {v.get('name')} t{t} at ({x:.0f},{z:.0f}): {len(A)} guns see the way ahead {[(round(o['x']), round(o['z'])) for o in A]} - waits for {len(H)} howitzer(s), {sum(1 for h in H if h[1])} served"); return True
        w["c"] = now; A, _ = self.view(G, w["pts"], now, PREP_FAR_M); s_ = now - w["t0"]; H = self.howitzers(t, A) if A else []
        why = "hit" if hit else "a tank" if foe else "guns silent" if len(A) < PREP_GUNS_N else "time is up" if s_ > PREP_MAX_S else "no howitzer served" if s_ > PREP_START_S and not any(h[1] for h in H) else None
        if why is None: self._mark(t, A, now); self.ctx.inc("prep_ticks"); return True
        w["end"] = now; self.fail[t] = self.fail[t] + 1 if why[0] in "tn" else 0 if why[0] == "g" else self.fail[t]; self.ctx.inc("prep_end_" + why.split()[0]); self._log(f"ARTYPREP {v.get('name')} t{t} at ({x:.0f},{z:.0f}) drives on after {s_:.0f} s: {why}, {len(A)} of {w['n']} guns still served"); return False

    def _mark(self, t, A, now):
        for o in A: self.goal[t][o["root"]] = now + 3.0
