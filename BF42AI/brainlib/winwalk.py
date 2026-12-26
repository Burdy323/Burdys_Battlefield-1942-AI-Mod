"""s8t498 WINWALK: a man on his way to a window keeps the enemy he goes there for in mind.
FACTS [V six rounds 2026-12-21/22, PEEKDBG]: 7-19 of 16-41 window fights a round (36-70 %) ended 'threatgone' 1.0-1.2 s after they began - win_step ended the walk at the
first tick without a target, and a man who turns to the stairs loses it at once; Wake bot38 01:34:26-01:34:39 started the same window (354 m target) seven times, 2 s apart,
and circled in front of it (WDOG ORBIT label WIN).
RULE [D] (switch winwalk): the walk goes on for WALK_S after the last tick with a target; a man who arrives without one watches (WINHOLD) toward where he last knew it.
The other ends stand (enemy dead, close and seen, time limit, no route)."""
import math
from . import switches as _sw

WINWALK_ON = _sw.flag("winwalk", True)
WALK_S = 8.0


def note(pl, b, now):
    """each tick of the walk: b["t"] = the target's place or None -> kept in the plan (lt = [t, x, z])"""
    t = b.get("t")
    if t is not None: pl["lt"] = (now, t[0], t[2])


def go_on(ctx, pl, now):
    """no target this tick: True = walk on"""
    lt = pl.get("lt")
    if not WINWALK_ON or lt is None or now - lt[0] > WALK_S: return False
    if not pl.get("wk_said"): pl["wk_said"] = True; ctx.inc("win_walkon")
    return True


def bearing(pl, b):
    """the way to watch from (b) after such a walk: toward the last known place"""
    lt = pl.get("lt")
    return b["hd"] if lt is None else math.degrees(math.atan2(lt[1] - b["x"], lt[2] - b["z"]))
