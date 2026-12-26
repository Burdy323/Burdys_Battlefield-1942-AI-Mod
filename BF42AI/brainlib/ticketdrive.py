"""s8t496 TICKETDRIVE - what the tickets ask of a team: BLEEDMAP (which points start / stop a ticket bleed), HASTE (a bleeding team pushes) and STALEMATE (more flanks)

USER 2026-12-21 (FH Goodwood): 'on maps where a teams tickets are actively bleeding ..., said team should be more quick, aggressive, and reckless with their pushes especially if it's a
fast bleed and every second matters so they can stop the bleed. Simultaneously, if a team is losing and there is no ticket bleed, they should try and force the enemy into a ticket bleed. I also
think that in stalemates, bots should be a bit more liberal with taking flanking routes in an attempt to dislodge a stalemate.'
FACTS [V 54 recorded rounds 12-17..12-21, the points held against the tickets lost, minute by minute, scratchpad p3 area2.py]: every point has an areaValue (ControlPointTemplates.con, per game
mode). A team bleeds while the points of the OTHER side add up to 100 or more, never below: Alpenfestung 80 -> 2 tickets/min, 100 -> 23, 130-180 -> 17; Goodwood (6 x 20, the home bases count)
80 -> 4, 100 -> 43-50; Foy 80 -> 3 (never a bleed: the Allies' points cannot reach 100 without the last one); Tarawa 105 -> 41. The speed does not grow with the sum. [V code] the commander
knew the bleed only from the falling tickets and gave every point the same worth: it did not know which point ends the bleed or starts the enemy's; soldiers and tanks did not know of it at all.
RULES [D]
 (1) BLEEDMAP (switch bleedmap): the values are read from the level's archives for the running mode. A bleeding team goes for the points whose loss puts the enemy under 100 (a neutral flag is
     enough); a team that is behind without bleeding goes for those that lift itself to 100, which starts the enemy's bleed. When one point does it alone, those that do are weighted WANT_F, the
     main effort goes there; when more are needed, the fewest that do. The rule checks itself: when the tickets do not follow the sums for CHECK_N looks, it is off for the round.
 (2) HASTE (switch bleedhaste): 0..1 per team from the bleed (share of the start tickets lost a minute, HASTE_PCT) and the minutes left (HASTE_MIN); BEHIND_U for a team behind without a bleed.
     With haste: near misses stop a running man less often (hits still do) and shorter; he goes straight for the flag from farther away and at a higher risk; squads bound faster and storm from
     farther out; tanks wait less at a firing place and do not stop for a look. Defenders are not touched.
 (3) STALEMATE (switch stalemate): no point changed hands for STALE_S (full after STALE_FULL_S): wide ways round cost less against the straight one and may be longer, a second squad flanks, tanks
     spread wider over the ways to the front. It ends with the next captured point."""
import math, os, random, sys
from . import switches as _sw
MAP_ON = _sw.flag("bleedmap", True); HASTE_ON = _sw.flag("bleedhaste", True); STALE_ON = _sw.flag("stalemate", True)
BLEED_SUM = 100.0
WANT_F, CHECK_N, CHECK_SETTLE_S, CHECK_BLEED, CHECK_QUIET = 1.6, 10, 75.0, 8.0, 1.5   # a sum over 100 must cost CHECK_BLEED a minute at least once settled, one under it less than that
# server round 22:16, FH Alpenfestung: 15-20 of 884 tickets a minute all round = 2 % a minute gave only 0.2-0.3 with (1, 5) %; now 0.4-0.5, and more once under 25 minutes are left
HASTE_PCT, HASTE_MIN, HASTE_LOW, BEHIND_U, BEHIND_F, BEHIND_F2, SMOOTH_S = (0.5, 4.5), (25.0, 5.0), 0.30, 0.25, 0.95, 0.98, 12.0
STALE_S, STALE_FULL_S, STALE_U0 = 210.0, 480.0, 0.4
MODE_DIRS = {"coop": ("coop", "singleplayer", "conquest"), "conquest": ("conquest", "coop", "singleplayer")}


def _ramp(v, a, b): return max(0.0, min(1.0, (v - a) / (b - a)))


def parse(txt):
    """ControlPointTemplates.con -> {name: value} (lower case)"""
    out, cur = {}, None
    for l in txt.replace("\r", "").split("\n"):
        p = l.split()
        if len(p) >= 3 and p[0].lower() == "objecttemplate.create": cur = p[2].lower() if p[1].lower() == "controlpoint" else None
        elif cur and len(p) >= 2 and p[0].lower() == "objecttemplate.areavalue":
            try: out[cur] = float(p[1])
            except ValueError: pass
    return out


def read_values(archives, mode, here=None):
    """{point: areaValue} of the running mode from the level's archives (patches last = win)"""
    if here:
        t = os.path.join(here, "tools")
        if t not in sys.path: sys.path.insert(0, t)
    import gamefs
    D = {}
    for f in archives:
        for n, b in gamefs.read_some(f, lambda n: n.replace("\\", "/").lower().endswith("/controlpointtemplates.con")).items():
            D[n.replace("\\", "/").lower().split("/")[-2]] = parse(b.decode("latin1", "replace"))
    for m in MODE_DIRS.get(mode or "coop", (mode, "conquest", "singleplayer")):
        if D.get(m): return D[m]
    return {}


class TicketDrive:
    def __init__(self, ctx, cps, tk, values):
        self.ctx, self.cps, self.tk = ctx, cps, tk; self.val = {str(k).lower(): float(v) for k, v in (values or {}).items()}
        self.on = MAP_ON and any(v > 0 for v in self.val.values()); self.u = {1: 0.0, 2: 0.0}; self.band = {}; self.stale = 0.0; self.t0 = None; self.t_chg = None; self.last = None; self.t_u = None
        self.chk = [0, 0, -1e9]; self._wlog = {}
        ctx.haste = self.haste; ctx.stale = 0.0
        ctx.log("BLEEDMAP " + (("a side bleeds while the other's points add up to %.0f: " % BLEED_SUM) + ", ".join(f"{k} {v:.0f}" for k, v in sorted(self.val.items(), key=lambda q: -q[1])) if self.on
                               else "off" if not MAP_ON else "no point values in the level"))

    # ---- (1) the sums ----
    def sums(self):
        own = getattr(self.cps, "owner", None) or {}; s = {1: 0.0, 2: 0.0}
        for c, o in own.items():
            if o in s: s[o] += self.val.get(str(c).lower(), 0.0)
        return s

    def want(self, t, cand):
        """-> (kind 'stop' / 'start', the points of cand to take, how many of them are needed) or None"""
        if not self.on or not cand: return None
        s = self.sums(); foe = 3 - t; own = self.cps.owner; V = lambda c: self.val.get(str(c).lower(), 0.0)
        if s[foe] >= BLEED_SUM: kind, miss, C = "stop", s[foe] - BLEED_SUM + 1e-6, [c for c in cand if own.get(c) == foe]
        elif s[t] < BLEED_SUM and self.behind(t): kind, miss, C = "start", BLEED_SUM - s[t], [c for c in cand if own.get(c) != t]
        else: return None
        one = [c for c in C if V(c) >= miss]
        if one: return kind, one, 1
        k, a = 0, 0.0; C = sorted((c for c in C if V(c) > 0), key=lambda c: -V(c))
        for c in C:
            k += 1; a += V(c)
            if a >= miss: return kind, [q for q in C if V(q) >= V(c)], k
        return None

    def behind(self, t):
        """fewer tickets left than the enemy, as a share of its start (a small gap counts when it also runs out first at the current rates)"""
        try:
            a, b = self.tk.frac(t), self.tk.frac(3 - t)
            return a is not None and b is not None and (a < BEHIND_F * b or a < BEHIND_F2 * b and self.tk.losing_team() == t)
        except Exception: return False

    def weigh(self, t, prio, att):
        """commander._plan: the wanted points' priority x WANT_F -> want() or None"""
        w = self.want(t, att)
        if w is None or len(w[1]) >= len(att): self._wlog.pop(t, None) if w is None else None; return w
        for c in w[1]: prio[c] *= WANT_F
        self.ctx.inc("tdrive_" + w[0])
        if self._wlog.get(t) != (w[0], tuple(sorted(w[1]))):
            self._wlog[t] = (w[0], tuple(sorted(w[1]))); s = self.sums()
            self.ctx.log(f"BLEEDMAP t{t} {'stops its bleed' if w[0] == 'stop' else 'makes the enemy bleed'} with {w[2]} of {', '.join(sorted(w[1]))} (points t1 {s[1]:.0f} t2 {s[2]:.0f}) -> prio x{WANT_F}")
        return w

    def _check(self, now):
        """the rule against the tickets themselves"""
        if not self.on or not self.tk.ready() or self.t_chg is None or now - max(self.t_chg, self.t0) < CHECK_SETTLE_S or now - self.chk[2] < 5.0: return
        s = self.sums(); self.chk[2] = now; bad = 0
        for t in (1, 2):
            b = self.tk.bleed_pm(t)
            if (s[3 - t] >= BLEED_SUM and b < CHECK_QUIET) or (s[3 - t] < BLEED_SUM and b > CHECK_BLEED): bad = 1
        self.chk[bad] += 1
        if self.chk[1] >= CHECK_N and self.chk[1] > self.chk[0]:
            self.on = False; self.ctx.inc("tdrive_off"); self.ctx.log(f"BLEEDMAP off for this round: the tickets do not follow the points (t1 {s[1]:.0f} t2 {s[2]:.0f}, bleed {self.tk.bleed_pm(1):.0f} / {self.tk.bleed_pm(2):.0f} a minute)")

    # ---- (2) haste ----
    def target(self, t):
        if not self.tk.ready(): return 0.0
        b = self.tk.bleed_pm(t); s0 = self.tk.start.get(t) or 0; s = self.sums() if self.on else None
        if b >= 2.0 and s0 > 0 and (s[3 - t] >= BLEED_SUM if s is not None else b >= 5.0):
            z = self.tk.ttz(t); return max(HASTE_LOW, _ramp(100.0 * b / s0, *HASTE_PCT), _ramp(z, *HASTE_MIN) if z < float("inf") else 0.0)
        return BEHIND_U if self.behind(t) else 0.0

    def haste(self, t): return self.u.get(t, 0.0) if HASTE_ON else 0.0

    # ---- every commander tick ----
    def tick(self, now):
        own = dict(getattr(self.cps, "owner", None) or {})
        if self.t0 is None: self.t0 = now
        if own and own != self.last:
            self.last = own; self.t_chg = now
            if self.stale > 0: self.ctx.log("STALEMATE over: a point changed hands")
        dt = 1.0 if self.t_u is None else max(0.0, now - self.t_u); self.t_u = now
        for t in (1, 2):
            g = self.target(t); self.u[t] += (g - self.u[t]) * min(1.0, dt / SMOOTH_S); b = int(self.u[t] * 4.0 + 0.5)
            if self.u[t] > 0.2: self.ctx.inc("tdrive_haste_ticks")
            if b != self.band.get(t, 0) and abs(self.u[t] - self.band.get(t, 0) / 4.0) > 0.2:
                self.band[t] = b; self.ctx.inc("tdrive_haste_step")
                self.ctx.log(f"HASTE t{t} {self.u[t]:.2f}: tickets {self.tk.tickets(t)} vs {self.tk.tickets(3 - t)}, bleed {self.tk.bleed_pm(t):.0f} a minute, {self.tk.ttz(t):.1f} min left")
        q = now - self.t_chg if self.t_chg is not None else 0.0; both = {1, 2} <= set(own.values())
        s = STALE_U0 + (1.0 - STALE_U0) * _ramp(q, STALE_S, STALE_FULL_S) if (STALE_ON and both and q >= STALE_S) else 0.0
        if s > 0 and self.stale <= 0: self.ctx.inc("tdrive_stalemate"); self.ctx.log(f"STALEMATE: no point changed hands for {q:.0f} s -> more and wider ways round")
        self.stale = self.ctx.stale = s; self._check(now)


# ---- what the others ask ----
def haste(ctx, t):
    f = getattr(ctx, "haste", None)
    return f(t) if f is not None and t in (1, 2) else 0.0


def stale(ctx): return float(getattr(ctx, "stale", 0.0) or 0.0)


def runs_on(ctx, i, t, why, now, win=8.0):
    """a man under fire without a hit runs on: one draw per WIN seconds, so that asking often does not change the odds"""
    u = haste(ctx, t)
    if u < 0.2 or str(why).startswith("hit"): return False
    r = random.Random(f"{i}:{int(now // win)}").random() < 0.8 * u
    if r: ctx.inc("tdrive_run_on")
    return r
