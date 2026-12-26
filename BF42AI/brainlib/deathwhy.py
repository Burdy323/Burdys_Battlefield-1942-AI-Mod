"""s8t509 DEATHWHY: what killed each of the brain's soldiers on foot (switch deathwhy, 0 = off).
WHY. FACT [V 9 Amiens server rounds, scratch slope509.py]: 81-108 French and 88-158 German soldiers a round died; the log named the place, never the cause. The slope west of the river was worked on for three sessions on what could be
reckoned back from shell lines - a third of the deaths there, the rest stayed unknown. No auditor counted it.
RULE [D]: when a man is gone, the last hit on him is kept (hits.last_hit: shooter, his weapon or vehicle, distance); WAIT_S later it is weighed against what burst or drove there: a hit under HIT_S before the end = that; else a shell / bomb /
main-gun round that burst within its radius + EDGE_M between BEFORE_S before and AFTER_S after (the nearest; ours or theirs); else the last hit under OLD_S; else a vehicle within RUN_M that drove RUN_V or faster; else a wreck within WRECK_M that
burst just now; else drowned; else unknown (grenades, mines and falls have no line of their own yet). One DEATHWHY line a man (LOG_N a round), DEATHSUM lines at the round end, Maps/<level>/death_audit.json (old rounds weigh DECAY less) and a
section of audit_report.txt with the causes per side and the places that cost most."""
import json, math, os, time
from . import switches as _sw
ON = _sw.flag("deathwhy", True)
WAIT_S, HIT_S, OLD_S, BEFORE_S, AFTER_S, EDGE_M, RUN_M, RUN_V, WRECK_M, LOG_N, DECAY, CELL = 3.0, 0.8, 3.0, 1.0, 1.5, 3.0, 5.0, 3.0, 10.0, 260, 0.85, 40


def _top(d, n): return sorted(d.items(), key=lambda e: -e[1])[:n]


LATE_S = 1.6
MASS_N, MASS_S = 14, 0.8   # so many men gone at once = the round's end, no deaths
class DeathWhy:
    def __init__(self, ctx, lvl, hits=None, crew=None, weapons=None, gunner=None, cps=None, nav=None, log=None):
        self.ctx, self.hits, self.crew, self.weapons, self.gunner, self.cps, self.nav = ctx, hits, crew, weapons, gunner, cps, nav; self.log = log or ctx.log
        self.path = os.path.join(lvl, "death_audit.json") if lvl else None; self.q = []; self.im = []; self.pos = {}; self.dead_v = {}; self.seat = {}; self.clear(); self.d = {}
        try: self.d = json.load(open(self.path)) if self.path else {}
        except (OSError, ValueError): pass
        if not isinstance(self.d, dict) or self.d.get("_ver") != 1: self.d = {"_ver": 1, "rounds": 0, "why": {"1": {}, "2": {}}, "at": {"1": {}, "2": {}}}
    def clear(self): self.shots = {}; self.n = {1: {}, 2: {}}; self.at = {1: {}, 2: {}}; self.lines = 0; self.t0 = time.time()
    # -- what is known at the time
    def impact(self, name, team, x, z, R, t, src=None):
        """something burst (or will, howitzer shells) at (x, z) at time t, shot from src"""
        k = (team, name); self.shots[k] = self.shots.get(k, 0) + 1; self.im = [q for q in self.im if t - q[5] < 12.0][-200:]; self.im.append((name, team, x, z, R or 5.0, t, src))
    def who(self, j):
        """the shooter's weapon or vehicle, his place"""
        b = self.ctx.bots.get(j) or {}; v = None
        try: v = self.crew.vehicle_of_bot(j) if self.crew is not None else None
        except Exception: pass
        if v is not None: nm = v.get("name") or "vehicle"
        elif self.gunner is not None and j in getattr(self.gunner, "st", {}): s = self.gunner.st[j]; nm = "gun " + str((s.get("w") or {}).get("weapon") or s.get("wname") or "?")
        else:
            try: nm = self.weapons.template_of(j) or "?"
            except Exception: nm = "?"
        return nm, (b.get("x"), b.get("z"))
    def hit(self, i, x, z, t):
        """his last hit as of t -> (s before t, team, by what, metres, place) or None. FACT [V w552]: the report of the hit that kills comes up to 1 s after the man is gone - 34 % 'unknown'"""
        lh = (getattr(self.hits, "last_hit", None) or {}).get(i)
        if not lh or not -LATE_S <= t - lh[0] <= OLD_S: return None
        j = lh[3] if len(lh) > 3 else None
        nm, p = self.who(j) if isinstance(j, int) else ("the player" if j == "H" else str(lh[2]), (None, None)); return (t - lh[0], lh[1], nm, None if p[0] is None else math.hypot(p[0] - x, p[1] - z), p)
    def note(self, i, team, x, z, now, state=None):
        """bot i of team is gone from (x, z)"""
        if not ON or team not in (1, 2): return
        h = self.hit(i, x, z, now)
        s = self.seat.pop(i, None); s = s if s is not None and now - s[0] < 2.5 else None   # the vehicle he sat in
        run = None; vs = getattr(getattr(self.crew, "veh", None), "v", None) or {}
        for r, v in vs.items():
            if v.get("x") is None or (s is not None and r == s[1]): continue
            d = math.hypot(v["x"] - x, v["z"] - z)
            if d > WRECK_M: continue
            hp = v.get("hp")
            if s is not None and hp is not None and hp <= 0.0 and str(v.get("name")) == str(s[2]):   # [V w553: 5 men of one Chamond 'ran into another': the wreck beside them was their own, listed anew]
                o = vs.get(s[1]) or {}
                if o.get("x") is None or math.hypot(o["x"] - v["x"], o["z"] - v["z"]) < 2.0: continue
            if hp is not None and hp <= 0.0 and now - self.dead_v.get(r, -1e9) < 6.0: run = run or ("wreck of " + str(v.get("name")), None, d)
            elif d <= RUN_M and self.speed(r) >= RUN_V: run = ("run over by " + str(v.get("name")), self.side(v), d)
        try: wet = bool(self.nav is not None and self.nav.swimming(x, z, (self.ctx.bots.get(i) or {}).get("y")))
        except Exception: wet = False
        self.q.append((now + WAIT_S, now, i, team, x, z, h, run, wet, state, s))
    def side(self, v):
        try: return self.crew.own_team(v)
        except Exception: return None
    def speed(self, r):
        p = self.pos.get(r); return 0.0 if p is None or len(p) < 2 or p[-1][0] - p[0][0] < 0.2 else math.hypot(p[-1][1] - p[0][1], p[-1][2] - p[0][2]) / (p[-1][0] - p[0][0])
    def tick(self, now):
        if not ON or now - self.__dict__.get("_t", -1e9) < 0.3: return
        self._t = now
        for r, v in (getattr(getattr(self.crew, "veh", None), "v", None) or {}).items():
            if v.get("x") is None: continue
            p = self.pos.setdefault(r, []); p.append((now, v["x"], v["z"])); del p[:-5]
            if (v.get("hp") or 0.0) > 0.0:
                for c in list(v.get("crew") or ()) + list(v.get("pcrew") or ()):
                    if isinstance(c, int): self.seat[c] = (now, r, v.get("name"))
            if (v.get("hp") or 0.0) > 0.0: self.dead_v.pop(r, None)
            elif v.get("hp") is not None: self.dead_v.setdefault(r, now)
        k = [q for q in self.q if q[0] <= now]
        if k and self.mass(k[0][0]): return
        self.q = [q for q in self.q if q[0] > now]
        for q in k: self.judge(q)
    def mass(self, t):
        """FACT [V w551]: 56 men 'died' in the second the round ended -> True: those due at t were such a crowd, dropped"""
        n = sum(1 for q in self.q if abs(q[0] - t) < MASS_S)
        if n < MASS_N: return False
        self.q = [q for q in self.q if abs(q[0] - t) >= MASS_S]; self.ctx.inc("deathwhy_mass", n); return True
    # -- the verdict
    def judge(self, q):
        _, t, i, team, x, z, h, run, wet, state, seat = q; c = None; sd = lambda s: "" if s not in (1, 2) else "own " if s == team else ""
        h = self.hit(i, x, z, t) or h
        if h is not None and h[0] <= HIT_S: c = h
        if c is None:
            b = [(math.hypot(e[2] - x, e[3] - z) / (e[4] + EDGE_M), e) for e in self.im if -AFTER_S <= t - e[5] <= AFTER_S + BEFORE_S]; b = [e for e in b if e[0] <= 1.0]
            if b: e = min(b, key=lambda e: e[0])[1]; why = sd(e[1]) + e[0]; dist = math.hypot(e[2] - x, e[3] - z); s_ = e[6]; extra = f"burst {dist:.0f} m from him" + (f", shot from ({s_[0]:.0f},{s_[1]:.0f}) {math.hypot(s_[0] - x, s_[1] - z):.0f} m" if s_ and s_[0] is not None else "")
            elif h is not None: c = h
        if c is not None: why = sd(c[1]) + c[2]; extra = "" if c[3] is None else f"{c[3]:.0f} m away at ({c[4][0]:.0f},{c[4][1]:.0f})"
        elif not b:
            if run is not None: why = sd(run[1]) + run[0]; extra = f"{run[2]:.0f} m"
            elif wet: why = "drowned or shot in the water"; extra = ""
            else:   # what came nearest, for the trace
                why = "unknown"; e = min((e for e in self.im if abs(t - e[5]) < 6.0), key=lambda e: math.hypot(e[2] - x, e[3] - z), default=None); al = (getattr(self.hits, "last_hit", None) or {}).get(i)
                extra = "| nearest burst " + ("none" if e is None else f"{e[0]} {math.hypot(e[2] - x, e[3] - z):.0f} m, {t - e[5]:+.1f} s") + " | last hit " + ("never" if not al else f"{t - al[0]:.0f} s before")
        if seat is not None:   # crews and passengers: what became of the vehicle
            if why == f"own {seat[2]} bomb": why = "unknown"; extra = "| its bombs went up with it"   # w546, w555: a plane shot down in its dive bursts with its load, that is no cause
            nm = str(seat[2]); why = f"in his {nm}: " + ("ran into another" if run is not None and why == sd(run[1]) + run[0] else "shot up or crashed" if why == "unknown" else why); state = "seat"
        N = self.n[team]; N[why] = N.get(why, 0) + 1; k = f"{int(x // CELL) * CELL},{int(z // CELL) * CELL}"; A = self.at[team].setdefault(k, {}); A[why] = A.get(why, 0) + 1; self.ctx.inc("deathwhy_unknown" if why == "unknown" else "deathwhy_known")
        if self.lines < LOG_N: self.lines += 1; self.log(f"DEATHWHY bot{i} t{team} at ({x:.0f},{z:.0f}) {state or '-'}: {why} {extra}".rstrip())
        return why
    def round_end(self, now, why="round"):
        for t in sorted({q[0] for q in self.q}): self.mass(t)
        for q in self.q: self.judge(q)
        self.q = []; n = {t: sum(self.n[t].values()) for t in (1, 2)}; out = []
        for t in (1, 2):
            if not n[t]: continue
            out.append(f"DEATHSUM t{t} {n[t]} men, {sum(k for a, k in self.n[t].items() if a.startswith('in his '))} of them in vehicles: " + ", ".join(f"{a} {k}" for a, k in _top(self.n[t], 14)))
            out.append(f"DEATHSUM t{t} places: " + "; ".join(f"({c}) {sum(e.values())}: " + ", ".join(f"{a} {k}" for a, k in _top(e, 3)) for c, e in sorted(self.at[t].items(), key=lambda q: -sum(q[1].values()))[:8]))
            B = [(nm, k, sum(c for a, c in self.n[t].items() if a == nm or a.endswith(": " + nm))) for (tm, nm), k in self.shots.items() if tm == 3 - t and k >= 5]
            if B: out.append(f"DEATHSUM t{t} by enemy bursts: " + ", ".join(f"{nm} {k} bursts {c} men ({100.0 * c / k:.0f} in 100)" for nm, k, c in sorted(B, key=lambda q: -q[2])[:8]))
        for l in out: self.log(l)
        if sum(n.values()) >= 10:
            self.d["rounds"] += 1
            for t in (1, 2):
                W, P = self.d["why"][str(t)], self.d["at"][str(t)]
                for a in list(W): W[a] = round(W[a] * DECAY, 2)
                for a, k in self.n[t].items(): W[a] = round(W.get(a, 0) + k, 2)
                for c in list(P):
                    P[c] = {a: round(k * DECAY, 2) for a, k in P[c].items() if k * DECAY >= 0.2}
                    if not P[c]: del P[c]
                for c, e in self.at[t].items():
                    for a, k in e.items(): P.setdefault(c, {}); P[c][a] = round(P[c].get(a, 0) + k, 2)
                for a in [a for a, k in W.items() if k < 0.2]: del W[a]
            if self.path:
                try:
                    with open(self.path + ".tmp", "w") as f: json.dump(self.d, f)
                    os.replace(self.path + ".tmp", self.path)
                except OSError as e: self.log(f"DEATHWHY not written {e!r}")
        self.clear(); return out
    def report(self):
        L = [f"What kills the men (brainlib/deathwhy.py, {self.d['rounds']} rounds, old ones weigh {100 * (1 - DECAY):.0f} % less each round):"]
        for t in (1, 2):
            W, P = self.d["why"][str(t)], self.d["at"][str(t)]; s = sum(W.values())
            if s <= 0: continue
            L.append(f"  team {t}: " + ", ".join(f"{a} {100 * k / s:.0f} %" for a, k in _top(W, 10)))
            for c, e in sorted(P.items(), key=lambda q: -sum(q[1].values()))[:5]: L.append(f"    40 m square ({c}): {100 * sum(e.values()) / s:.0f} % of them, " + ", ".join(f"{a} {k:.0f}" for a, k in _top(e, 3)))
        return L
