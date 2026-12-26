"""s8t498 RUNIN: a strafing run starts early enough to bring the nose down, or not at all.

FACTS [V replay_20261221-160337 at 10 Hz + FLY lines, 41 runs; soaks 2026-12-22, 125 runs, scratch noserr2.py / strbank.py]: once the nose is on the target the planes aim very well (both errors inside the 5 m gate
in 75-92 % of the samples from 2.5 s after the run's start on). But the DLL starts the run where the line to the target has the run's slope, with the plane still level: the nose stands 23 deg over the target, does
nothing for half a second and then comes down at ~15 deg/s - on the target after 2.5 s of a 4 s run (the bomb dive has an allowance for that, the gun run has none). Runs that began under 300 m fired in 1 of 18
cases, those from 380 m on in 52 of 55.
RULES [D]: (1) while the plane still flies up to its run (DLL phase 0) the slope it is given is the one of the line at the place where the pitch-over has to begin: ts seconds and the height lost in them earlier. (2) a
plane that closes on its target and would have less than USE_M of gun range left after the pitch-over, before its break-off, drops that target at once and looks for another one - before, it flew the run without a shot,
broke off and climbed away (10-15 s). Offline model (rollsim3.py): seconds of fire per minute +25 %, runs with a shot 90 -> 99 %. Switch runin (0 = as before)."""
import math

try:
    from . import switches as _sw; ON, FAR_ON = _sw.flag("runin", True), _sw.flag("runfar", True)
except Exception: ON = FAR_ON = True
FAR_M = 450.0   # [D] s8t498 RUNFAR (rule in late())
LAG_S, DOWN_DEG_S, TS_MAX, USE_M, FIRE_M, BREAK_M, AGAIN_S = 0.5, 14.0, 3.0, 40.0, 350.0, 90.0, 2.5   # [V] lag, rate; [D] rest (FIRE_M / BREAK_M = STRAFE_FIRE_M / STRAFE_BREAK_M of the DLL)


def settle(pit, down):
    """seconds until the nose, now at pit (deg, up +), stands down deg under the horizon"""
    return min(TS_MAX, LAG_S + max(0.0, pit + down) / DOWN_DEG_S)


def slope(dh, hT, v, pit, deg):
    """the slope to send while the plane has not begun its run: dh / hT = distance on the ground / height over the target, deg = the run's own slope"""
    t = math.tan(math.radians(deg))
    if hT <= 5.0 or t <= 0.0 or dh <= hT / t: return deg                        # at or past the old starting point
    ts = settle(pit, deg); d1 = max(0.0, hT - v * math.sin(math.radians(deg / 2.0)) * (ts - LAG_S)) / t + v * ts
    return max(6.0, min(deg, math.degrees(math.atan2(hT, d1))))


def room(dh, hT, v, pit, deg, brk):
    """metres of gun range left after the pitch-over when the run began now"""
    if hT <= brk: return -1.0
    los = math.degrees(math.atan2(hT, max(1.0, dh)))
    return min(dh - v * settle(pit, min(deg, los)), FIRE_M) - max(BREAK_M, brk * dh / hT)


def late(r, pt, deg, brk):
    """r = the plane's report (phase 0 of the run) -> True: it closes on the target and has no room for a shot any more"""
    dx, dz = pt[0] - r["x"], pt[2] - r["z"]; dh = math.hypot(dx, dz); v = math.hypot(r["vx"], r["vz"])
    if v < 20.0 or (dx * r["vx"] + dz * r["vz"]) < 0.3 * v * dh: return False
    hT = r["y"] - pt[1]
    if hT <= brk and dh > FIRE_M: return False                                  # still climbing to its height
    # s8t498 RUNFAR. FACT [V server rounds 12-22 Irving 03:49-03:59, Fall Weiss 04:47-04:57]: 15 runs were broken off here, 11 of them 518-778 m out and 46-87 m over the target - over the break-off height, so not 'still
    # climbing', yet with all the room to climb on (runs begun 540-577 m out fired from 85-113 m); one Skyraider was sent away four times in 10 s. RULE [D] (switch runfar): farther out than FAR_M nothing is too late
    if FAR_ON and dh > FAR_M: return False
    return room(dh, hT, v, r.get("pitch") or 0.0, deg, brk) < USE_M
