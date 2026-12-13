"""v59z47 SCORED DECISIONS (USER 2026-11-09: 'I feel like we may have made the AI worse with all the exceptions/rules regarding certain engagements';
switch 'utility'). FACTS behind it [V s8t85 / s8t88 logs]: one bot stood 50 s firing at a target 290 m up a slope with every round hitting the
ground; rule chains kept bots in whatever state took them first. This arbiter scores ENGAGE against ADVANCE at the two places where infantry most
often got stuck - keeping a running fight, and starting a fight while travelling - from a few shared factors:
  hit    expected effect of firing: 1 inside the weapon's preferred range, falling to 0 at 3x its maximum (weapons.ranges), x0.3 when its rounds land short
  close  the target within CLOSE_M (it must be dealt with)
  role   fire-and-movement role (tactics.SquadFM.role): 'move' pushes ADVANCE, 'over' (overwatch) pushes ENGAGE
  goal   distance to the bot's position / objective (> GOAL_FAR_M pushes ADVANCE)
  hp     own health fraction (low health keeps the bot fighting from where it is rather than moving through fire)
ENGAGE = 0.6 hit + 0.35 over + 0.35 close + 0.15 (1 - hp);  ADVANCE = 0.45 move + 0.25 goal_far + 0.3 (1 - hit).
A running fight ends when ADVANCE beats ENGAGE by MARGIN on two checks CHECK_S apart (hysteresis); a new fight while travelling starts only when
ENGAGE >= ADVANCE. Each decision is logged with its factors (UTIL lines) and counted (util_*). Every number is [D]."""
import math
from . import switches as _sw

CHECK_S, MARGIN, CLOSE_M, GOAL_FAR_M, LOG_MAX = 1.0, 0.15, 60.0, 40.0, 300
LETHAL_CLOSE = _sw.flag("lethalclose", True)   # s8t333 (rule at Utility.close_m)
SKIP_S = 10.0   # after a fight ended by the arbiter, no new fight on the same target this long (fighter.rblock gate)


class Utility:
    def __init__(self, ctx, weapons, rounds, health, cmd_fn, goal_fn):
        self.ctx, self.weapons, self.rounds, self.health = ctx, weapons, rounds, health
        self.cmd_fn, self.goal_fn = cmd_fn, goal_fn     # -> commander (or None); (i, b) -> metres to the bot's goal or None
        self.last = {}                                   # bot -> (time, advance won?)

    def scores(self, i, b, now):
        t = b.get("t"); tb = b.get("tb")
        if t is None: return None
        d = math.hypot(t[0] - b["x"], t[2] - b["z"])
        r = None
        try: r = self.weapons.ranges(i)
        except Exception: r = None
        # v59z47 sim: 1 - d / max range (30-45 m for SMGs) skipped fights at 25-45 m -> full value inside the preferred range, falling to 0 at 3x max
        hit = (1.0 if d <= r[0] else max(0.0, 1.0 - (d - r[0]) / max(1.0, 3.0 * r[1] - r[0]))) if r and r[1] else 0.6
        if self.rounds is not None and tb is not None and self.rounds.blocked(i, tb, now, n=2, short_m=10.0): hit *= 0.3
        cm = self.cmd_fn(); fm = getattr(cm, "fm", None) if cm is not None else None
        role = fm.role(i) if fm is not None else None
        g = self.goal_fn(i, b)
        hp = self.health.frac(i) if self.health is not None else None
        hp = 1.0 if hp is None else hp
        cm_ = self.close_m(r)
        eng = 0.6 * hit + (0.35 if role == "over" else 0.0) + (0.35 if d < cm_ else 0.0) + 0.15 * (1.0 - hp)
        adv = (0.45 if role == "move" else 0.0) + (0.25 if g is not None and g > GOAL_FAR_M else 0.0) + 0.3 * (1.0 - hit)
        return dict(eng=eng, adv=adv, hit=hit, d=d, role=role, goal=g, hp=hp, tb=tb)

    def close_m(self, r):
        """s8t333 (USER FH Foy 03:06: bots did not react to his fire at range). FACT [code]: a 'move'-role bot with a far goal scores ADVANCE 0.70 -
        ENGAGE inside its preferred range without the CLOSE_M bonus is 0.60, so every fight beyond 60 m was skipped (util_start_no 871 in the round)
        while FH rifles kill in one hit at 200-300 m. In a lethal mod (weapons.lethality >= LETHAL_LONG_MIN) a target inside the held weapon's
        preferred range counts as close [D]; switch 'lethalclose' (0 = CLOSE_M everywhere)"""
        if not LETHAL_CLOSE or not r or not r[0]: return CLOSE_M
        try:
            from .weapons import LETHAL_LONG_MIN
            return max(CLOSE_M, float(r[0])) if self.weapons.lethality() >= LETHAL_LONG_MIN else CLOSE_M
        except Exception: return CLOSE_M

    def _log(self, i, what, s):
        if self.ctx.stats.get("util_log", 0) >= LOG_MAX: return
        self.ctx.inc("util_log")
        self.ctx.log(f"UTIL bot{i} {what}: engage {s['eng']:.2f} advance {s['adv']:.2f} | hit {s['hit']:.2f} target {s['d']:.0f} m role {s['role'] or '-'} "
                     f"goal {'-' if s['goal'] is None else '%.0f m' % s['goal']} hp {s['hp']:.2f}")

    def keep_fight(self, i, b, pl, now):
        """called every FIGHT tick -> False when the fight should end now (ADVANCE won twice)"""
        lt = self.last.get(i)
        if lt and now - lt[0] < CHECK_S: return True
        s = self.scores(i, b, now)
        if s is None: return True
        won = s["adv"] > s["eng"] + MARGIN
        prev = lt[1] if lt else False
        self.last[i] = (now, won)
        if won and prev:
            self.ctx.inc("util_fight_end"); self._log(i, "ends fight, advances", s); self.last.pop(i, None)
            return False
        self.ctx.inc("util_fight_keep")
        return True

    def may_start(self, i, b, now, why):
        """called before a fight starts while the bot travels / holds -> True = start it"""
        s = self.scores(i, b, now)
        if s is None: return True
        ok = s["eng"] >= s["adv"]
        self.ctx.inc("util_start_" + ("yes" if ok else "no"))
        if not ok: self._log(i, f"skips fight ({why})", s)
        return ok
