"""s8t498 SWIMNET: a swimmer who only steps to and fro at a bank is not getting on.
FACT [V Bocage server round b3, bot24]: 03:05:25-03:06:14 in the water at a bank he cannot climb ('pathmap blocked ahead 01111'), stuck 9 times, three objectives re-picked with the same first waypoint; the rule for swimmers
without headway (bf42brain swim_prog: less than 1 m in 8 s -> out at another bank) came after 49 s only, because every side step of 1.8-2.5 m (SIDESTEP / SCAN) counted as headway. He took damage from 90 s in the water on.
RULE [D] (switch swimnet): inside a circle of NET_M for NET_S counts as no headway as well. 0 = as before."""
import math
try:
    from . import switches as _sw
    SWIMNET_ON = _sw.flag("swimnet", True)
except Exception: SWIMNET_ON = True
NET_M, NET_S, GAP_S = 5.0, 12.0, 3.0   # [D] a swimmer makes 1-2 m/s: 12-24 m in that time


def stalled(ctx, i, b, now):
    """every step of a travelling swimmer -> True once per NET_S when he stayed inside NET_M"""
    S = ctx.__dict__.setdefault("swimnet", {}); q = S.get(i)
    if q is None or now - q[3] > GAP_S or math.hypot(b["x"] - q[1], b["z"] - q[2]) >= NET_M: S[i] = [now, b["x"], b["z"], now]; return False
    q[3] = now
    if not SWIMNET_ON or getattr(ctx, "frozen", False) or now - q[0] <= NET_S: return False
    del S[i]; ctx.inc("swim_net_stall"); return True
