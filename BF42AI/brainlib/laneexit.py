"""brainlib/laneexit.py - s8t495 LANEEXIT: which way a vehicle leaves a narrow lane / a bridge (switch laneexit)

USER 2026-12-20: 'Allied tanks were not even crossing the bridge. They need to be better at bridge crossings whilst in combat'; 2026-12-21: 'the vehicle jam near the bridge'.
FACTS [V server round 17:30-18:06 FH Alpenfestung, the bridge (1250,1116-1158)]: 15 stuck events there, two tanks 241 s and 166 s in front of it with 19 and 17 new goals (other visits: 10 s).
Four rules - LANEOUT (a new goal behind the hull: out of the lane first), LANEHALT / DECKOFF (no halt in a lane) - sent a hull to the end it FACES:
  17:35:31 PantherG (1252,1117) hd 3, 1 m onto the bridge, its target south of it - 'first out of the lane to (1243,1153)': over the whole bridge, away from the enemy
  17:37:04 / 26 / 46 the same tank before the north end - its order (1174,810) and the lane's end (1252,1106) took turns, each change a new route and a turn on the spot
  user's round 16:38:12-16:39:50 PantherD (1063,1923) hd -85: 'first out of the lane' 11 times, every 10.7 s - it backed out along its route, the rule sent it forward again
In three rounds + the user's: 115 LANEOUT.
RULES [D]:
 (1) the way out: where the route leads (its point LEAD_M on, measured along the lane); no route in the lane: the nearer end
 (2) a new goal behind the hull: the end it faces only when that is the nearer one; else the goal stays and the hull backs out the few metres it came in - unless one of our own
     vehicles stands behind it in the lane
 (3) once led out it is not led out again within COOL_M of there for COOL_S
 (4) a goal behind the hull is not yet a way back: FACT [V server rounds 19:47:30 and 20:24:49 (s8t495), the winding lane (1257,1167)-(1294,1130) beside the bridge]: a PantherG on its
     way through it, its goal (1242,1054) 'behind' - 141 m on through the lane, 104 m + 25 m from its far end - backed out, turned, 40 s lost. Before it backs out the route to the goal
     is searched from where it stands (3-50 ms): one that leads on through the lane -> on, as before
 (5) s8t498 LANEOLD (switch laneold): a goal it already has, with a route that leads on through the lane, stands. FACT [V server round 04:23 FH Crete]: the road to (1159,959) winds 400 m
     west first; the goal lay 'behind' in each of its lanes, so 60 times in 11 min the lane's end took its place: stop there, new route, 2-3 turns (4-12 s, up to 3 times per trip, 63 GOALFLIP)"""
import math
from . import switches as _sw
ON = _sw.flag("laneexit", True); OLD_ON = _sw.flag("laneold", True)
LEAD_M, LEAD_MIN_M, COOL_M, COOL_S, BEHIND_OFF_M = 10.0, 1.5, 20.0, 45.0, 4.0   # [D]
ROUTE_N, ROUTE_KEEP_S = 12000, 8.0   # [D] rule (4): expansions of one search; its answer is kept (goal within 12 m, hull within 8 m)


def ends(lb, x, z, hull, out=12.0):
    """the lane of 20 m+ (x, z) lies in -> dict(L, sa, sb, a, b, ux, uz): metres to the end the hull faces / behind it, the points `out` m past them, the lane's direction there
    (the way it faces); None outside or turned across it (as lanebook.ahead)"""
    h = math.radians(hull)
    for L in lb.lanes:
        x0, z0, x1, z1 = L["box"]
        if L["len"] < 20.0 or not (x0 - 3 < x < x1 + 3 and z0 - 3 < z < z1 + 3) or not lb.deep(L, x, z): continue
        _off, so, ux, uz = lb.proj(L["P"], x, z); al = math.sin(h) * ux + math.cos(h) * uz
        if abs(al) < 0.5: return None
        def past(P):
            (ax, az), (bx, bz) = P[max(0, len(P) - 4)], P[-1]; n = math.hypot(bx - ax, bz - az) or 1.0
            return bx + (bx - ax) / n * out, bz + (bz - az) / n * out
        f, r = past(L["P"]), past(L["P"][::-1]); sg = 1.0 if al > 0 else -1.0
        return dict(L=L, sa=L["len"] - so if al > 0 else so, sb=so if al > 0 else L["len"] - so, a=f if al > 0 else r, b=r if al > 0 else f, ux=ux * sg, uz=uz * sg)
    return None


def leads(path, x, z, ux, uz):
    """the route's way in the lane: +1 along (ux, uz), -1 against it, 0 = no route / not clear"""
    if not path: return 0
    s = 0.0; px, pz = x, z; q = None
    for p in path:
        d = math.hypot(p[0] - px, p[1] - pz)
        if d > 1e-6 and s + d >= LEAD_M: f = (LEAD_M - s) / d; q = (px + (p[0] - px) * f, pz + (p[1] - pz) * f); break
        s += d; px, pz = p[0], p[1]
    if q is None: q = (px, pz)
    al = (q[0] - x) * ux + (q[1] - z) * uz
    return 1 if al > LEAD_MIN_M else -1 if al < -LEAD_MIN_M else 0


def way(path, x, z, ux, uz, sa, sb):
    """rule (1) -> True = to the end the hull faces, False = to the one behind it"""
    w = leads(path, x, z, ux, uz)
    return w > 0 if w else sa <= sb


def behind(c, v, q):
    """one of our own crewed vehicles stands behind the hull in the lane (it cannot back out)"""
    x, z = v["x"], v["z"]
    for r, o in c.veh.v.items():
        if r == v.get("root") or o.get("x") is None or not c.veh.alive(o) or not o.get("crew") or not o.get("mobile", True): continue
        if hasattr(c, "other_level") and c.other_level(v, o): continue
        al = (o["x"] - x) * q["ux"] + (o["z"] - z) * q["uz"]
        if -q["sb"] - 8.0 < al < -1.0 and abs((o["x"] - x) * q["uz"] - (o["z"] - z) * q["ux"]) < BEHIND_OFF_M: return True
    return False


def route_on(c, v, st, x, z, q, goal, now):
    """rule (4): the route from (x, z) to the goal leads on through the lane, to the end the hull faces"""
    vn = getattr(c, "vn", None)
    if vn is None or goal is None: return False
    k = st.get("lx_rt")
    if k is not None and now - k[0] < ROUTE_KEEP_S and math.hypot(goal[0] - k[1], goal[1] - k[2]) < 12.0 and math.hypot(x - k[3], z - k[4]) < 8.0: return k[5]
    j = vn.start(x, z, goal[0], goal[1], None, max_total=ROUTE_N, amph=c.water_mode(v), solid=c._solid(v)); w = 0
    if j is not None:
        j["loc"] = j["rough"] = True; n = 0   # (here and now, not by the route helper)
        while not vn.step(j, 3000) and n < 40: n += 1
        w = leads(j.get("path"), x, z, q["ux"], q["uz"])
    c.ctx.inc("laneexit_route"); st["lx_rt"] = (now, goal[0], goal[1], x, z, w > 0); return w > 0


def lane_out(c, v, st, x, z, hull, now, goal=None):
    """rules (2), (3), (4) for LANEOUT -> the point past the lane's end it faces, or None = the new goal stands"""
    q = ends(c.vdrv.lb, x, z, hull)
    if q is None: return None
    lx = st.get("lx_done"); lo = st.get("lane_out")
    if lo is None or now - lo[1] > 10.0:   # (one that is on its way out goes on)
        g0 = st.get("goal")
        if OLD_ON and goal is not None and g0 is not None and math.hypot(goal[0] - g0[0], goal[1] - g0[1]) < 12.0 and leads(st.get("path"), x, z, q["ux"], q["uz"]) > 0: c.ctx.inc("laneexit_old"); return None   # rule (5)
        if lx is not None and now - lx[2] < COOL_S and math.hypot(lx[0] - x, lx[1] - z) < COOL_M: c.ctx.inc("laneexit_again"); return None
        if q["sb"] < q["sa"] and not behind(c, v, q) and route_on(c, v, st, x, z, q, goal, now): c.ctx.inc("laneexit_on")
        elif q["sb"] < q["sa"] and not behind(c, v, q):
            c.ctx.inc("laneexit_back")
            if now - st.get("lx_log", -1e9) > 15.0 and c.ctx.rn("laneexit_log") < 40:
                st["lx_log"] = now; c.ctx.inc("laneexit_log")
                c.ctx.log(f"LANEEXIT {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f}: its new goal lies behind it, {q['sb']:.0f} m into a lane with {q['sa']:.0f} m to go - backs out")
            return None
    st["lx_done"] = (x, z, now); return q["a"]
