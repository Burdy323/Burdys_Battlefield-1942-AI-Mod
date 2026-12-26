"""s8t502 HOWITZER - guns whose barrel cannot be laid level: howitzers and tilted mortars fire over the ground at enemies the team knows.

USER BF1918 Amiens 2026-12-22: 'The french bots were not using their artillery. They'd get in, wait about 15 seconds, and then get out without firing a shot,
even though using said artillery would be very important to them regarding winning the battle'.
FACTS [V bf42brain.log 21:17-21:23, modwork/bf1918/objects]: ten crews sat in the three Frz155er for 20-25 s each, 'tgt -', 0 rounds, then 'team 2 bleeds
tickets and the gun saw no target for 20 s'. Its barrel lies 10 deg up on its pitch bundle (tools/vehcrew.base_pitch): it moves 4..16 deg up, never level. The
brain took the bundle's -6..+6 for the barrel: 'level fire, soldiers 15..248 m' (true: about 170..630 m) and a direct gun fires only at what its gunner sees.
The same fault in 24 more BF1918 guns (6in26cwt, Ger150er, Bel120er, 21cmMrs, Brit60 ...). The German Werfer16 (7 on the map, the gun manned most) stands 37 deg up:
lowest angle 23 deg, 2 short of a mortar's 25 - handled as a direct gun, the tilt not taken in: planned +12 / +18 / +26 deg, launched at +50 / +55 / +63 deg,
23 shells in five rounds, nobody hit. FH's own mortars (36..86 deg) lost every 'support / defence' reason to the pitch test of GUNPITCH (s8t369).
RULE [D] (switch howitzer): a gun of a vehicle that does not drive, with a shell of HOW_SPLASH_M blast or more and under HOW_V_MAX m/s, whose TRUE lowest
elevation (bundle limits + base + mount) is over HOW_LO_MIN is an ARC GUN:
  range    what its elevations can reach (rmin..rmax), both ends measured by its own shells when they are known (mortarfix)
  crew     wanted / kept for known enemies, crewed vehicles, an attacked or threatened point within that range; no level sight needed (gunuse, bf42brain)
  target   the indirect-fire list of gunner.py (what the team knows, the point with most enemies, no own men in the blast), low or high arc; nothing known there:
           where enemies were seen in the last HOW_OLD_S, then the enemy flag the team attacks; a call for artillery counts HOW_REQ_SCORE men; never the men spawning in a base nobody can take
  shot     game rays along the arc first (a hill, a wall: another target), no own man in the first HOW_LANE_M of a low arc"""
import math
from . import switches as _sw

HOWITZER_ON = _sw.flag("howitzer", True)
HOW_SPLASH_M, HOW_V_MAX, HOW_LO_MIN = 10.0, 250.0, -1.0
HOW_LO_PAD = 0.5            # the lowest / highest half degree is not planned with
HOW_TILT_TOL = 15.0         # the live barrel must stand as the data say (+- the ground's slope), else the gun is handled as before
HOW_OLD_S, HOW_PITCH_TOL = 30.0, 0.25
HOW_REQ_S, HOW_REQ_SCORE = 60.0, 4   # a call for artillery (radio / a squad) counts like four men there, this long
HOW_LANE_M, HOW_LANE_R, HOW_LANE_UP = 80.0, 2.0, 2.6
MIN_M = 30.0


def _f(x, d=0.0):
    try: return float(x) if x is not None else d
    except (TypeError, ValueError): return d


def offset(seat):
    """degrees the barrel stands off its pitch bundle (BF convention: negative = up)"""
    p = (seat or {}).get("pitch") or {}; return _f(p.get("base")) + _f(p.get("mount"))


def els(seat):
    """(lowest, highest) true elevation of the seat's barrel over its mount, up positive; None without pitch data"""
    p = (seat or {}).get("pitch") or {}
    if p.get("min") is None or p.get("max") is None: return None
    o = offset(seat); a, b = -(_f(p["max"]) + o), -(_f(p["min"]) + o); return min(a, b), max(a, b)


# s8t506 HOWLEVEL. FACTS [V 12 aud1 maps, audit]: FH's 105 mm howitzer (-5..+40 deg, 220 m/s, blast 20 m) CAN be laid level, so it was a direct gun and fired only at what its gunner saw: the Goodwood battery had 13 crews in ten minutes and
# 4 shells; 10 of the 13 left after 20 s with 'the gun saw no target', sent there because the team KNEW 9 enemies in its arc. Same class: FH nebelwerfer (-10..+35), howitzerbattery3-5, EoD's M2A1 (-10..+38). Coast guns (+30), ships and
# everything that drives stay as they are. RULE [D] (switch howlevel): a standing gun of the vehicle types LEVEL_VT whose barrel reaches HOW_LEVEL_HI or more is an arc gun too - low arc near, high arc far, at what the team knows. 0 = as before
HOWLEVEL_ON = _sw.flag("howlevel", True)
HOW_LEVEL_HI, HOW_LEVEL_LO, LEVEL_VT = 35.0, -12.0, ("VTArtillery", "VTDefGun", "VTATGun")

def arc_gun(seat, vt=None):
    """seat data -> dict(lo, hi, v, gm, radius, rof, name) of an arc gun, else None (rule above; the caller knows that the vehicle does not drive)"""
    if not HOWITZER_ON: return None
    e = els(seat)
    lev_ = HOWLEVEL_ON and vt in LEVEL_VT and e is not None and e[1] >= HOW_LEVEL_HI and e[0] >= HOW_LEVEL_LO   # vt: given only by callers that ask about a gun standing on the map
    if e is None or e[1] - e[0] < 1.0 or (e[0] <= HOW_LO_MIN and not lev_) or e[1] > 95.0: return None
    ws = [w for w in (seat.get("weapons") or []) if isinstance(w, dict) and _f(w.get("velocity")) > 0.0]
    w = next((q for q in ws if q.get("fire_slot") == 8), ws[0] if ws else None)
    if w is None or _f(w.get("radius")) < HOW_SPLASH_M or _f(w["velocity"]) >= HOW_V_MAX or _f(w.get("gravity_mod"), 1.0) <= 0.0: return None
    return dict(lo=e[0], hi=e[1], v=_f(w["velocity"]), gm=_f(w.get("gravity_mod"), 1.0), radius=_f(w["radius"]), rof=_f(w.get("rof")) or 0.2, name=w.get("name"))


def reach(h, g, k=1.0):
    """arc gun, world g, measured range ratio -> (nearest, farthest) metres its shells can come down on level ground"""
    def r(el): return h["v"] ** 2 * math.sin(math.radians(2.0 * el)) / (g * h["gm"])
    lo, hi = max(HOW_LO_PAD, h["lo"] + HOW_LO_PAD), min(89.0, h["hi"] - HOW_LO_PAD)
    a, b = r(lo), r(hi); far = r(45.0) if lo <= 45.0 <= hi else max(a, b)
    return max(MIN_M, k * min(a, b)), max(MIN_M, k * far)


def lane_block(ox, oy, oz, yaw, el, v, g, men):
    """men [(x, y, z, who)] -> who of the own men stands where the shell passes low in its first HOW_LANE_M; None = clear"""
    s, c = math.sin(math.radians(yaw)), math.cos(math.radians(yaw)); t = math.tan(math.radians(el)); ce = math.cos(math.radians(el))
    for x, y, z, who in men:
        a = (x - ox) * s + (z - oz) * c
        if not 1.5 < a < HOW_LANE_M or abs((x - ox) * c - (z - oz) * s) > HOW_LANE_R: continue
        if oy + a * t - g * a * a / (2.0 * (v * ce) ** 2) < y + HOW_LANE_UP: return who
    return None
