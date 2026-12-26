"""s8t509 DECKTURN: a tank crosswise on a bridge

FACTS [V server round w559, bot0's FT17 at (729.7,721.5) on Amiens]: it took its firing position on the small bridge (the vehicle map knows that bridge as open ground, not as a deck: no entry in vnav.vd, so 'not on a bridge' did not hold), turned
there for its next goal and stood at -34 deg, the bridge runs at 75. Ahead and behind the hull lay water: the water rule cut the throttle AND the steering, for 456 s, to the round's end. Every 4 s water_hold taught the map nine bad cells, 870
stucks in all (a round has 30), most of them on the bridge itself.
RULES [D] (switch deckturn): (a) nobody parks (crew.spot_ok: firing positions, cover, hiding places) over water that is no puddle. (b) water ahead AND behind: a tracked vehicle turns on the spot to the heading next to its
route's on which it can drive; TURN_S at most, then the old rule for REST_S. The controls: full throttle AND steering, the gear changes when it has crept CREEP_M from where it stood [V pivot3.py, 40 rounds: standing
tanks turn 10-50 deg/s that way, within 3 m; steering alone is not proven to turn them]. (c) water on both sides teaches the map nothing, and one vehicle teaches a cell TEACH_N times at most."""
import math
from . import switches as _sw

ON = _sw.flag("deckturn", True)
TURN_S, REST_S, STEP_DEG, GAIN_DEG, MIN_STEER, TEACH_N, AIM_M, CREEP_M, DONE_DEG, SPARE_DEG = 20.0, 15.0, 15, 30.0, 0.5, 3, 4.0, 0.5, 8.0, 10.0


def wrap(a): return (a + 180.0) % 360.0 - 180.0


def over_water(cr, x, z):
    nv = getattr(cr, "nav", None)
    if nv is None or getattr(nv, "wl", None) is None or not hasattr(nv, "is_wet"): return False
    return any(nv.is_wet(x + a, z + b) and not cr.puddle(x + a, z + b) for a, b in ((0.0, 0.0), (3.0, 0.0), (-3.0, 0.0), (0.0, 3.0), (0.0, -3.0)))


def way(st, x, z, hull):
    """the heading of the route's next point AIM_M or more away (the hull's when it has no route)"""
    for p in (st.get("path") or ())[:12]:
        if math.hypot(p[0] - x, p[1] - z) >= AIM_M: return math.degrees(math.atan2(p[0] - x, p[1] - z))
    return hull


def turn(cr, i, v, st, x, z, hull, sg, role, now):
    """-> (throttle, steering) of a turn on the spot, None: the water rule goes on as before. sg = the way the route wants to drive"""
    q = st.get("dt"); on = q is not None and now - q["c"] <= 2.0 and math.hypot(x - q["x"], z - q["z"]) <= 6.0   # a turn begun is finished, also when the way ahead or back is free by now
    if not on:
        st.pop("dt", None)
        if role not in ("tank", "td") or now < st.get("dt_rest", -1e9) or not cr.water_ahead(v, x, z, sg, 0.0, quiet=True) or not cr.water_ahead(v, x, z, -sg, 0.0, quiet=True): return None
        a = way(st, x, z, hull); H = [a + s * k for k in range(0, 181, STEP_DEG) for s in ((1, -1) if k else (1,))]
        def free(h): r = math.radians(h); return not cr.water_ahead(dict(v, fx=math.sin(r), fz=math.cos(r), speed=0.0), x, z, 1.0, 0.0, quiet=True)
        ok = [h for h in H if free(h)]; best = next((h for h in ok if free(h - SPARE_DEG) and free(h + SPARE_DEG)), ok[0] if ok else None)
        if best is None: st["dt_rest"] = now + REST_S; cr.ctx.inc("deckturn_none"); return None
        q = st["dt"] = dict(t0=now, c=now, x=x, z=z, h=best, g=1.0); cr.ctx.inc("deckturn")
        if cr.ctx.rn("deckturn") <= 40: cr.ctx.log(f"DECKTURN bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f}: water ahead and behind - turns on the spot to {wrap(best):.0f} (its route goes to {wrap(a):.0f})")
    q["c"] = now; e = wrap(q["h"] - hull)
    if abs(e) <= DONE_DEG: st.pop("dt", None); st["dt_rest"] = now + 3.0; cr.ctx.inc("deckturn_done"); return None
    if now - q["t0"] > TURN_S: st.pop("dt", None); st["dt_rest"] = now + REST_S; cr.ctx.inc("deckturn_failed"); return None
    r = math.radians(hull); d = (x - q["x"]) * math.sin(r) + (z - q["z"]) * math.cos(r)   # how far it has crept along its hull: the gear that brings it back
    if d > CREEP_M: q["g"] = -1.0
    elif d < -CREEP_M: q["g"] = 1.0
    return q["g"], math.copysign(max(MIN_STEER, min(1.0, abs(e) / GAIN_DEG)), e) * cr._sign(v, q["g"])


def may_teach(cr, v, x, z, sg): return not ON or not cr.water_ahead(v, x, z, -sg, 0.0, quiet=True)


def once(st, k):
    """this vehicle may teach cell k once more"""
    if not ON: return True
    d = st.setdefault("dt_taught", {}); d[k] = d.get(k, 0) + 1; return d[k] <= TEACH_N
