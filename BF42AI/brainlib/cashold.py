"""s8t507 CASHOLD: the halt of a gun with little traverse lasts until its shot.

FACTS (7 Amiens rounds, GATE lines, BF1918 Chamond, gun -8 / +5 deg): 104 times a target ahead, 42 with a shot; of the 55 that lasted 4 s or longer
36 ended without one, the tank stood in 260 of their 409 samples. v539 08:40:26: halt at 224 m, target 24 deg off; the hull was on it at 08:40:29,
the halt (CAS_HALT_S = 3 s) ended at 08:40:29.5 while the barrel still came up, the route turned the hull away again, next halt from the start.
RULE [D]: a halt that turned the hull goes on while the target is seen and within CH_EY_DEG of the gun, up to CH_MAX_S; the shot ends it. No shot by
then: no such halt for CH_REST_S, it drives on. Orders to back off (back_until) still come first.
Each such halt may turn the hull anew (face_for): the turning budget (crew.FACE_MAX_S = 6 s per bearing, then FACE_RETRY_S = 8 s nothing) ran on from the
halt before - v540 08:44:36 turned and fired, 08:44:44-08:44:48 at the next stop, 27 deg off, the hull did not move at all; the tank was lost there."""
from . import switches as _sw
CASHOLD_ON = _sw.flag("cashold", True)
CH_MAX_S, CH_REST_S, CH_EY_DEG, CH_STEP_S = 7.0, 8.0, 15.0, 0.5


def begin(st, now):
    """a halt that turns the hull was ordered"""
    if CASHOLD_ON: st["ch_t0"] = now; st["face_for"] = None


def tick(ctx, st, now, seen, ey):
    """every tick of the gun; lengthens st['fire_halt'] or ends the waiting"""
    t0 = st.get("ch_t0")
    if t0 is None: return
    if st.get("main_t", -1e9) >= t0: st["ch_t0"] = None; ctx.inc("crew_cashold_shot"); return
    if now - t0 >= CH_MAX_S: st["ch_t0"] = None; st["halt_cool"] = now + CH_REST_S; ctx.inc("crew_cashold_out"); return
    if now > st.get("fire_halt", 0.0): st["ch_t0"] = None; return   # over: not seen, or too far off when its time was up
    if seen and abs(ey) <= CH_EY_DEG and st["fire_halt"] - now < CH_STEP_S:
        st["fire_halt"] = now + CH_STEP_S; st["halt_cool"] = max(st.get("halt_cool", 0.0), now + CH_STEP_S + 1.0); ctx.inc("crew_cashold")
