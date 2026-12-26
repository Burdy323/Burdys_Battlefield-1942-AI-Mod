"""s8t498 WPWATCH: who loses the per-frame walk order between two brain cycles. FACTS [V Kharkov 12-22 02:29 / Bocage 01:41 / Foy]: 'wp' walk orders 340000 / 278000 / 361000 a round, and 149000 / 160000 / 231000 times the
next cycle did not renew it, so the main loop stopped the follower (counter wp_stop_stale) - every second or third order. A stop that is followed by a new order within BACK_S is no stop but a stumble. This census
names the cause: plan state, what the body was told in the cycle of the stop ('thr 1.00' = the slow per-cycle steering took over, 'thr 0.00' = stood, 'no ctl' = nothing), the heading error of the walk.
Log 'WPSTALE' every CENSUS_S, counters wp_stale_back, wp_stale_back_ms. Measuring only (switch wpwatch, 0 = off)."""
import collections
import math

try:
    from . import switches as _sw
    ON = _sw.flag("wpwatch", True)
except Exception: ON = True
BACK_S, CENSUS_S = 0.6, 180.0   # [D]
# s8t498 HALFKEEP. FACTS [V Bocage 12-22 02:55, first WPSTALE census]: 55808 walk orders not renewed in 180 s, 55429 taken up again one cycle later, 53084 of them OBJ / OBJHOLD 'no ctl'; obj_halfrate_skip 31360 =
# wp_stop_stale 31321. The every-second-cycle rule for quiet walkers (v59z179) counts on the DLL follower walking on for its 700 ms, but the older stale-follower stop (v49f) ended it in the same cycle: every man on
# his way to a point steered half of the cycles only and went straight ahead in the others. RULE [D] (switch halfkeep): a man skipped by that rule keeps the follower of the last cycle, unless his point is nearer
# than HALF_NEAR_M (the follower would stand on it). 0 = as before
try: HALFKEEP_ON = _sw.flag("halfkeep", True)
except Exception: HALFKEEP_ON = True
HALF_NEAR_M, HALF_FRESH_S = 1.5, 0.2   # [D]
def keep(ctx, i, b, pl, now):
    """rule at HALFKEEP_ON -> True: the follower of man i counts as renewed in this cycle"""
    wo, g = ctx.__dict__.get("wp_on"), pl.get("target")
    if not HALFKEEP_ON or not wo or not g or i not in wo or now - wo[i] > HALF_FRESH_S or math.hypot(g[0] - b["x"], g[1] - b["z"]) < HALF_NEAR_M: return False
    wo[i] = now; ctx.inc("wp_half_keep"); return True


class Watch:
    def __init__(self, ctx): self.ctx, self.st, self.n, self.c, self.back, self.t0 = ctx, {}, 0, collections.Counter(), collections.Counter(), None
    def key(self, i, t0):
        """t0 = wall time this cycle began"""
        pl = self.ctx.plan.get(i) or {}; ct = (self.ctx.__dict__.get("ctl_t") or {}).get(i); th = (self.ctx.__dict__.get("ctl_thr") or {}).get(i); e = pl.get("mv_err")
        told = "no ctl" if ct is None or ct[0] < t0 else ("handed back" if ct[1] else f"thr {th}")
        return f"{pl.get('state')} {told} err {'?' if e is None else '<45' if abs(e) < 45 else '45-90' if abs(e) < 90 else '>90'}" + (" stucks" if pl.get("stucks") else "") + (" n3d" if pl.get("mvnav") or pl.get("wpnav") else "")
    def tick(self, now, t0, stale, fresh):
        """stale = men whose follower is stopped in this cycle, fresh = {man: time of his order}"""
        if self.t0 is None: self.t0 = now
        for i in stale: self.n += 1; k = self.key(i, t0); self.c[k] += 1; self.st[i] = (now, k)
        for i in [i for i in self.st if i in fresh or now - self.st[i][0] > BACK_S]:
            t, k = self.st.pop(i)
            if i in fresh and now - t <= BACK_S: self.back[k] += 1; self.ctx.inc("wp_stale_back"); self.ctx.inc("wp_stale_back_ms", int(1000 * (now - t)))
        if now - self.t0 >= CENSUS_S:
            if self.n: self.ctx.log(f"WPSTALE {self.n} walk orders not renewed in {now - self.t0:.0f} s, {sum(self.back.values())} taken up again within {BACK_S} s: " + " | ".join(f"{v}x {k}" for k, v in self.back.most_common(10)))
            self.t0, self.n = now, 0; self.c.clear(); self.back.clear()
