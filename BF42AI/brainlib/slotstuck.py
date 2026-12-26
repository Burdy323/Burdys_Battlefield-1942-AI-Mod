"""s8t498 SLOTSTUCK: a holding position a man cannot reach is given up.
FACTS [V 11 server / played rounds, scratch spots.py]: a man stuck four times or more at one spot (< 3 m): 11 of 39 cases on the way to a holding position (OBJHOLD), 393 s in all, the largest group. Foy 07:35:16-07:36:01
and 07:37:25-07:38:32 bot48, 30 times into the same wall 9 m from a window position: the SCAN rays said 'wall toward the target -> blocked' from the second time on, but the walk to a position in a building
(bf42brain hold_step, slot3) does not read that mark and ran into its 45 s limit; then the same position was chosen again. Bocage 03:06:21-03:06:59 bot7: stuck 3 times 3.8 m from his position, pulled out by the
building rescue, a short fight, the same position again, 3 times more.
RULE [D] (switch slotstuck): stuck STUCK_N times within NEAR_M on the way to the same position (whatever came in between, within MEM_S) -> this position and those within NOGO_R are out for this man for NOGO_S and he
gets another one; with no other he holds where he is. A window position is marked bad as after 'no way in'. A fire-team position is marked blocked (the FMGAVEUP rule sends an attacker on to the objective).
Not for a place a player ordered. 0 = as before."""
import math
try:
    from . import switches as _sw
    SLOTSTUCK_ON = _sw.flag("slotstuck", True)
except Exception: SLOTSTUCK_ON = True
STUCK_N, NEAR_M, SAME_M, MEM_S, NOGO_R, NOGO_S = 3, 3.0, 1.5, 180.0, 3.0, 180.0   # [D]


def check(ctx, holds, i, b, pl, now):
    """once per hold step -> True: the position is given up (the caller picks another one)"""
    sl = pl.get("slot"); n = pl.get("stucks", 0); seen, pl["ss_n"] = pl.get("ss_n", 0), n
    if not SLOTSTUCK_ON or sl is None or pl.get("at_slot") or n <= seen or str(pl.get("dp_src") or "").startswith("ORDER"): return False
    S = ctx.__dict__.setdefault("slotstuck", {}); q = S.get(i)
    if q is None or math.hypot(q[0] - sl[0], q[1] - sl[1]) > SAME_M or math.hypot(q[2] - b["x"], q[3] - b["z"]) > NEAR_M or now - q[5] > MEM_S: q = S[i] = [sl[0], sl[1], b["x"], b["z"], 0, now]
    q[4] += 1; q[5] = now
    if q[4] < STUCK_N: return False
    del S[i]; ctx.inc("hold_slot_stuck"); s3 = pl.get("slot3")
    if ctx.rn("hold_slot_stuck") <= 40: ctx.log(f"SLOTSTUCK bot{i} {pl.get('cp')}: {'window' if s3 else 'position'} ({sl[0]:.1f},{sl[1]:.1f}) {math.hypot(sl[0] - b['x'], sl[1] - b['z']):.1f} m away not reached, {STUCK_N} times stuck at ({b['x']:.1f},{b['z']:.1f}) - given up")
    if str(pl.get("dp_src") or "").startswith("FM") and not s3: pl["blocked"] = True; return False
    holds.__dict__.setdefault("nogo", {}).setdefault(i, []).append((sl[0], sl[1], now + NOGO_S))
    if s3 and getattr(holds, "spots", None) is not None: holds.spots.bad.add(s3[2])
    for k in ("blocked", "slot", "slot3"): pl.pop(k, None)
    pl["stucks"] = pl["scans"] = pl["walls"] = pl["ss_n"] = 0; holds.drop(i); return True


def stay(ctx, i, b, pl, now):
    """no other position free -> he holds where he is"""
    if pl.get("slot") is None: pl["slot"] = (b["x"], b["z"]); pl["slot_t"] = pl["at_slot"] = now; ctx.set_pose(i, "crouch"); ctx.inc("hold_slot_stuck_stay")


def nogo(holds, i, now):
    """[(x, z)] positions man i gave up, for hold.assign"""
    L = holds.__dict__.get("nogo", {}).get(i)
    if not L: return ()
    L[:] = [p for p in L if p[2] > now]; return [(p[0], p[1]) for p in L]
