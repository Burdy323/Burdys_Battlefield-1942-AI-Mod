"""s8t507 THE GUNS BEHIND THE LINE (USER after s8t506: 'look into why the French fall on the slope west of the river').
FACTS [V 24 Amiens rounds 12-22 05:30 - 12-23 05:14, scratch hist.py / hist2.py / hist3.py / slope3.py]: until s8t500 the German Ger77er shells came down 26-46 m past their target (5-17 % within 10 m) and 0-25 French fell on the slope
(x 560-700) per 10 min; since ARTYAIM (s8t500) the median miss is 0-7 m, 40-68 % within 10 m, and 14-80 fall there. Deaths against predicted impacts, shifted in time: 316 of 465 with a shell within 14 m at shift 0, 160-200 at -4 / +5 s.
Two or three howitzers 680-860 m off fire about 100 shells each a round and lose no hit point: the French 155s end at 620-660 m.
ARTYERR [D] (switch artyerr): the 155s and mortars miss as a man would (gunner.IND_ERR_*, USER 2026-11-29 'add a margin of error to the mortar aims'), a vehicle's howitzer (crew.arty_gunner) hit the point itself. Now one rule for all: a
target its gunner does not see himself is aimed at with that error, and repeat shells at one spot walk in. A target in his own sight, a flat-shooting gun and registered fire stay as they were. No shell is aimed at our own men by the error.
ARTYSEEN [D] (switch artyseen): crew.known_enemies and gunner._indirect_target gave a man's TRUE place for 15 / 8 s after anybody last saw him: shells followed men behind walls. Now, ARTY_SEEN_S after the last look, artillery and mortars
shell the place where he was last seen."""
import math, random
from . import switches as _sw

ARTYERR_ON, ARTYSEEN_ON, ARTY_SEEN_S = _sw.flag("artyerr", True), _sw.flag("artyseen", True), 2.0


def error(s, tx, tz, ox, oz, friends, clear, now):
    """the point the next shell at (tx, tz) is really aimed at, from (ox, oz) -> (x, z, m long, m right, scale) or None: every draw lies within `clear` m of one of our men. s: the gunner's memory (ae_z this shell's draw, ae_last the last shell)"""
    from .gunner import IND_ERR_RANGE_F, IND_ERR_LAT_F, IND_BRACKET_M, IND_BRACKET_S, IND_BRACKET_K, IND_ERR_MIN_K
    d = math.hypot(tx - ox, tz - oz); la = s.get("ae_last")
    if d < 1.0: return tx, tz, 0.0, 0.0, 1.0
    k = max(IND_ERR_MIN_K, la[3] * IND_BRACKET_K) if la and now - la[2] < IND_BRACKET_S and math.hypot(tx - la[0], tz - la[1]) < IND_BRACKET_M else 1.0
    ux, uz = (tx - ox) / d, (tz - oz) / d
    for _ in range(4):
        zr, zl = s.setdefault("ae_z", (random.gauss(0.0, 1.0), random.gauss(0.0, 1.0))); er, el = zr * IND_ERR_RANGE_F * d * k, zl * IND_ERR_LAT_F * d * k
        x, z = tx + ux * er + uz * el, tz + uz * er - ux * el
        if not any((f[0] - x) ** 2 + (f[1] - z) ** 2 < clear * clear for f in friends): return x, z, er, el, k
        s.pop("ae_z")
    return None


def fired(s, tx, tz, k, now):
    """a shell left for (tx, tz): the next one draws anew and, at the same spot, walks in"""
    s["ae_last"] = (tx, tz, now, k); s.pop("ae_z", None)


def last_seen(known, mem, vknown, now):
    """crew.known_enemies rows (x, z, kind, key, at) -> the same with the place where he was last seen for everybody nobody has seen for ARTY_SEEN_S. mem: soldier -> (x, y, z, t, ..), vknown: vehicle -> (t, x, y, z, ..)"""
    out = []
    for e in known:
        if e[2] == "soldier": m = mem.get(e[3]); q = (m[3], m[0], m[2]) if m else None
        else: m = vknown.get(e[3]); q = (m[0], m[1], m[3]) if m else None
        out.append(e if q is None or now - q[0] <= ARTY_SEEN_S else (q[1], q[2]) + tuple(e[2:]))
    return out
