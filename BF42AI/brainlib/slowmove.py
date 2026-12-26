"""s8t500 SLOWMOVE: a slow hull is not a stuck one

FACTS [V 8 server rounds bf1918 Amiens / Broodseinde 2026-12-22, the VDRV line 1-3 s before each VSTUCK of the same vehicle]: 304 of 398 'stuck' vehicles were still
moving (0.15 m/s and more) or turning (1.5 deg/s and more): the field gun Ger77er at 0.16 m/s and 2.9 deg/s in the mean, the Mark IV at 0.2-0.3 m/s and 2 deg/s on a
slope. The rules had one clock for all: under 1 m and under 10 deg in 2.5 s = stuck, under 0.5 m and 5 deg in 1.2 s = the turn goes in the other gear, under 0.6 m in
1.6 s = the way out is blocked. A vehicle that needs 30 s for a quarter turn got none of it done: each alarm broke the turn off, backed the hull, put an object in
front of it that is not there and taught the map a wall.
RULES [D]: (a) while the way or the turn since the mark still grows by V m/s or DEG deg/s from one WIN_S to the next, it is no jam; when it stops growing it is one
at once, and after MAX_S in any case. (b) a turn on one spot ends after STUCK_TURN_MAX_S only when it is a spin (TURN_SUM deg in all), else after TURN_LONG_S. (c) a
manoeuvre keeps its gear and a way out its move while the hull creeps; a slow vehicle gets the time for a move that its measured speed asks for. (d) the stucks that vnav_learned.json holds
from before this rule count a quarter (OLD_DIV): on Amiens the walls learned from them had grown 0 - 7 - 8 - 16 in four rounds. Switch slowmove."""
import math
try:
    from . import switches as _sw
    ON = _sw.flag("slowmove", True)
except Exception: ON = True
V, DEG, WIN_S, MAX_S = 0.15, 1.5, 1.25, 7.5
TURN_SUM, TURN_LONG_S = 150.0, 35.0
RULE, OLD_DIV = 2, 4   # the mark in vnav_learned.json of stucks counted by this rule; the older ones: divided by
V_WALK = 1.6   # below this speed on the flat (hillspeed.py) a move gets more time


def goes(dt, d, a):
    """d metres and a degrees in dt seconds: slow, but on its way"""
    return ON and dt > 0.0 and (d >= V * dt or a >= DEG * dt)


def old_stucks(d):
    """what the stuck events of the learned file d are divided by"""
    return OLD_DIV if ON and (d.get("rule") or 1) < RULE else 1


def grows(st, sk, x, z, hull, now, key="slowmove"):
    """the hull's way and turn from its mark sk = (time, x, z, heading): True while they grew in the last whole window (False before the first one is over)"""
    if not ON: return False
    d = math.hypot(x - sk[1], z - sk[2]); a = abs((hull - sk[3] + 180.0) % 360.0 - 180.0); q = st.get(key)
    if q is None or q[0] != sk[0]: st[key] = [sk[0], now, d, a, False]; return False
    if now - q[1] >= WIN_S: q[4] = goes(now - q[1], d - q[2], a - q[3]); q[1], q[2], q[3] = now, d, a
    return q[4] and now - sk[0] < MAX_S


def slow_k(v_flat):
    """how much longer than a normal vehicle one of v_flat m/s on the flat needs for a move (1 = not longer / not known)"""
    return 1.0 if not ON or not v_flat or v_flat >= V_WALK else min(4.0, V_WALK / max(0.2, v_flat))
