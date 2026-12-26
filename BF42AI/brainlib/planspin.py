"""s8t498 PLANSPIN: who throws a man's plan away as fast as he gets it?
FACTS [V Wake soak 2026-12-22, PEEKDBG]: 2-5 new objective walks a second for the whole team are normal; on Wake there were bursts of 10-35 a second for up to 25 s (01:31:30,
01:36:39, 01:37:56, 01:39:39-01:40:31): one or two men got a plan and lost it in every tick - they stand still, and the search for their holding place costs time each time.
Nothing in the log named the line that ended the plan.
RULE [D] (switch planspin): ctx.plan notes for each man when a plan begins and which line of code ended it. SPIN_N beginnings within SPIN_S -> one PLANSPIN line (at most one a man per
SAY_S) with the ends of the last plans; counters planspin (episodes) and planspin_ends (plans lost while spinning). Notes only: nothing about the plans is changed.
PLANAGAIN: a walk or a hold that ended and began anew for the same point within AGAIN_S was cut for nothing; every CENSUS_S one line with the code lines that cut most of them."""
import collections, os, sys, time
from . import switches as _sw

PLANSPIN_ON = _sw.flag("planspin", True)
SPIN_N, SPIN_S, SAY_S = 12, 2.0, 30.0
AGAIN_S, CENSUS_S = 4.0, 180.0
# s8t498 LEFTONCE. FACT [V Bocage 12-22 02:57:00, first PLANSPIN lines of a server round]: the Lumbermill fell to team 2 and ten of its men lost and got the same plan 12 times in 0.7 s: 'owned by team 2 - next objective'
# ended the hold, their squad's order still named the point (the commander gives the next one up to a second later), so they got it back; 127 of 328 plans cut for nothing in 180 s. RULE [D] (switch leftonce): a man who
# left a captured point and was sent back to it stays LEFT_S before he leaves it again. 0 = as before
LEFTONCE_ON, LEFT_S = _sw.flag("leftonce", True), 3.0
def left_again(ctx, held, i, cp, now):
    """held {(man, point): time he left it last} -> True: he has only just left this point, no second time now"""
    if not LEFTONCE_ON or now - held.get((i, cp), -1e9) >= LEFT_S: return False
    ctx.inc("obj_left_again"); return True


class PlanTable(dict):
    """a dict of bot -> plan"""
    def __init__(self, ctx, clock=time.time):
        dict.__init__(self); self.ctx, self.clock = ctx, clock; self.born, self.ends, self.said = {}, {}, {}; self.cut, self.again, self.t_c = {}, collections.Counter(), clock()
    def _end(self, i, p, f):
        if isinstance(p, dict) and p.get("state") in ("OBJ", "OBJHOLD"): self.cut[i, p["state"], p.get("cp")] = (self.clock(), f.f_code.co_filename, f.f_lineno, f.f_code.co_name)
    def _begin(self, i, p):
        c = self.cut.pop((i, p.get("state"), p.get("cp")), None) if isinstance(p, dict) else None; t = self.clock()
        if c is not None and t - c[0] <= AGAIN_S: self.ctx.inc("plan_again"); self.again[f"{os.path.basename(c[1])}:{c[2]} {c[3]} {p['state']}"] += 1
        if t - self.t_c > CENSUS_S:
            if self.again: self.ctx.log(f"PLANAGAIN {sum(self.again.values())} plans in {t - self.t_c:.0f} s cut and begun anew within {AGAIN_S:.0f} s: " + " | ".join(f"{n}x {k}" for k, n in self.again.most_common(6)))
            self.t_c = t; self.again.clear(); self.cut = {k: c_ for k, c_ in self.cut.items() if t - c_[0] <= AGAIN_S}
    def __setitem__(self, i, p):
        o = dict.get(self, i)
        if o is not None and o is not p and isinstance(p, dict) and (o.get("state"), o.get("cp")) != (p.get("state"), p.get("cp")): self._end(i, o, sys._getframe(1))
        if o is not p: self._begin(i, p)
        if i not in self:
            q = self.born.get(i)
            if q is None: q = self.born[i] = collections.deque(maxlen=SPIN_N)
            t = self.clock(); q.append(t)
            if len(q) == SPIN_N and t - q[0] <= SPIN_S:
                self.ctx.inc("planspin_ends")
                if t - self.said.get(i, -1e9) > SAY_S: self.said[i] = t; self._say(i, p, t - q[0])
        dict.__setitem__(self, i, p)
    def pop(self, i, *d):
        if i in self:
            f = sys._getframe(1); p = dict.get(self, i); e = self.ends.get(i); self._end(i, p, f)
            if e is None: e = self.ends[i] = collections.deque(maxlen=4)
            e.append((f.f_code.co_filename, f.f_lineno, f.f_code.co_name, p.get("state") if isinstance(p, dict) else None, p.get("why") if isinstance(p, dict) else None))
        return dict.pop(self, i, *d)
    def _say(self, i, p, s):
        b = (getattr(self.ctx, "bots", None) or {}).get(i) or {}; self.ctx.inc("planspin")
        w = collections.Counter(f"{os.path.basename(f)}:{n} {fn} ended {st} ({why})" for f, n, fn, st, why in self.ends.get(i) or ())
        self.ctx.log(f"PLANSPIN bot{i}: {SPIN_N} plans in {s:.1f} s at ({b.get('x') or 0.0:.1f},{b.get('z') or 0.0:.1f}), now {p.get('state')} {p.get('cp', '')} | " + "; ".join(f"{k} x{n}" for k, n in w.most_common()))
