"""s8t498 MOVEKEEP: a man on his way to his firing spot keeps the enemy he goes there for.
FACTS [V server rounds 2026-12-22, scratch fmg.py]: walks to a firing spot (FMOVE) begun / arrived / 'end after 1.2-1.6 s: threat gone': Tobruk 448 / 247 / 178, Kharkov 327 / 210 / 95, Bocage 193 / 88 / 89 and
260 / 136 / 86. Bocage 02:57:50-02:58:25 bot60: an M10 160 m away in sight -> firing spot 8 m off -> 1.3 s later 'threat gone' -> back onto his route -> in sight again, 10 times: 72 m walked in circles, no shot.
Cause [V code]: an enemy beyond 30 m counts only while the man himself saw him within 1 s. A fight (FIGHT) and the search for its spot (FSEARCH, s8t333) hold their target as long as the team knows it (tk), the walk
between the two did not - and a man who walks to a spot looks away from the enemy.
RULE [D] (switch movekeep): in FMOVE the coming fight's target (fight.tk_pending) is held like a fight's own: dropped when dead, no longer known to the team, or when an enemy in sight takes its place.
The team 'knows' an enemy for 2 s after the last report (perception.LIVE_S), the walk takes 1-4 s: until SPOT_S after the last report the target is his last reported spot (last_spot). 0 = as before."""
try:
    from . import switches as _sw
    MOVEKEEP_ON = _sw.flag("movekeep", True)
except Exception: MOVEKEEP_ON = True
SPOT_S = 6.0   # [D] < perception.MEM_S 8 s


# s8t506 COVERWALK. FACTS [V 14 server rounds, audit]: 408 of 707 walks to cover ordered in an open fight were ended by that fight's own rules (269 'target out of sight 1.5 s' - of course: he runs to cover -, 88 'threat
# gone', 42 'breaking off to cover'), 162 of them before he could be there; 5 s later 218 had a new fight in the open, 106 were under fire again. RULE [D] (switch coverwalk): on the way to a cover spot his fight chose (at
# most COVER_GO_S) neither the lost sight nor the break-off time ends the fight and his target stays at its last reported spot; at the spot he has COVER_SIT_S to see him again. 0 = as before
from . import switches as _sw506c
COVERWALK_ON, COVER_GO_S, COVER_SIT_S = _sw506c.flag("coverwalk", True), 6.0, 3.0
def cover_walk(pl, b, now):
    """True while the man of open fight pl is on his way to the cover spot it chose"""
    cg = pl.get("cg") if COVERWALK_ON and pl and pl.get("state") == "FIGHT" and pl.get("omode") == "cover" else None
    return cg is not None and now - pl.get("cgt", -1e9) < COVER_GO_S and (cg[0] - b["x"]) ** 2 + (cg[1] - b["z"]) ** 2 >= 1.0


def target(ctx, fighter, pl, i):
    """pl = the man's plan -> key of the enemy his walk to a firing spot is for, else None"""
    if not MOVEKEEP_ON or not pl or pl.get("state") != "FMOVE": return None
    k = (getattr(fighter, "tk_pending", None) or {}).get(i)
    if k is not None: ctx.inc("fmove_tk")
    return k


def last_spot(ctx, perc, pl, i, b, k, now):
    """the enemy k of man i's walk to a firing spot is out of everybody's sight -> True: b["t"] / b["tb"] = where he was reported last (at most SPOT_S ago)"""
    if not MOVEKEEP_ON or k is None or isinstance(k, tuple) or not pl or (pl.get("state") != "FMOVE" and not cover_walk(pl, b, now)): return False
    o, m = perc._obj(k), (perc.mem.get(perc._team(i)) or {}).get(k)
    if not o or o.get("kind") != 2 or perc._air(k) or m is None or now - m[3] > SPOT_S: return False
    b["t"] = (m[0], m[1], m[2]); b["tb"] = k; ctx.inc("fmove_last_spot"); return True
