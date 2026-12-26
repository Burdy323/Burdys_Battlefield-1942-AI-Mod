"""s8t510 VEHBLD: a parked gun or vehicle is in the way on the building map too.
FACTS [V Broodseinde w562, w563, w566]: the field gun Ger77er stands on the roof of the bunker at (956,877). bot1's way over the roof led through it: 11 stalls in 28 s at
(955.04,876.54), each followed by the same plan (vehicles are not on the building map, and since s8t443 N3VEH a stall near one teaches nothing - rightly, the gun is not the
building); the same gun held one man in w562 (1 stall) and one in w563 (8). The flak gun at (935,981) stopped 4, 5, 4 and 2 men in four rounds.
RULE [D] (switch vehbld): a man who stalls within NEAR_M of the outline of a gun or vehicle that stands still shuts the links of the building map under it (outline + IN_M,
from DN under to UP over his feet, not the points within OWN_M of him) for both teams - as the standing doors do (nav3d.door_block) - until it moves MOVE_M, turns TURN_D
degrees, is gone, or KEEP_S have passed. No way at all with them shut = the way through them, as before (who walks TO the gun ends inside its outline). Planes are left out
(their outline is mostly wing). Counters n3d_veh_shut (hulls), n3d_veh_shut_links, n3d_veh_open, n3d_veh_through; log VEHBLD."""
import math
NEAR_M, IN_M, OWN_M, DN, UP = 0.9, 0.25, 0.4, 0.8, 1.6
MOVE_M, TURN_D, KEEP_S, STILL_V, DY_M, NODES_MAX, TICK_S = 0.5, 12.0, 60.0, 0.3, 3.5, 4000, 1.0
try:
    from . import switches as _sw510; ON = _sw510.flag("vehbld", True)
except Exception: ON = True
def under(G, x, z, c, s, fp, foot, own):
    """links (u, w) of the building map's points under one outline fp = (x0, x1, z0, z1) at (x, z), heading (sin s, cos c); own = the man (x, z), whose own points stay"""
    r = max(math.hypot(a, b) for a in fp[:2] for b in fp[2:]) + IN_M; gi, gj = round(x / G.g), round(z / G.g); rr = int(math.ceil(r / G.g)); out = set(); n = 0
    for di in range(-rr, rr + 1):
        for dj in range(-rr, rr + 1):
            for k in G.cell.get((gi + di, gj + dj), ()):
                p = G.p(k); dx, dz = p[0] - x, p[2] - z; lx = c * dx - s * dz; lz = s * dx + c * dz
                if not (fp[0] - IN_M <= lx <= fp[1] + IN_M and fp[2] - IN_M <= lz <= fp[3] + IN_M and foot - DN <= p[1] <= foot + UP): continue
                if math.hypot(p[0] - own[0], p[2] - own[1]) <= OWN_M: continue
                n += 1
                if n > NODES_MAX: return set()
                for q in G.nbrs(k): out.add((k, q) if k < q else (q, k))
    return out
def close(nav, i, b, now, foot_up):
    """a man stalled: shuts the building map under the parked vehicles he stands against -> how many outlines"""
    hz = getattr(nav.ctx, "hazards", None)
    if not ON or hz is None or nav.pg is None: return 0
    n = 0; V = nav.__dict__.setdefault("_vehshut", {})
    for r_, v, s, c, fp, _ in hz._vlist()[1]:
        if ("veh", r_) in V or isinstance(fp[0], (tuple, list)) or v.get("speed", 0.0) > STILL_V or abs(v.get("y", 1e9) - b["y"]) > DY_M: continue
        if not hz._in_fp(b["x"], b["z"], v["x"], v["z"], c, s, fp, NEAR_M): continue
        L = under(nav.pg, v["x"], v["z"], c, s, fp, b["y"] - foot_up, (b["x"], b["z"]))
        if not L: continue
        V[("veh", r_)] = (v["x"], v["z"], s, c, now); nav.door_block(("veh", r_), L, True); n += 1; nav.ctx.inc("n3d_veh_shut"); nav.ctx.inc("n3d_veh_shut_links", len(L))
        if nav.ctx.rn("n3d_veh_shut") <= 40: nav.ctx.log(f"VEHBLD bot{i} stands against {v.get('name')} at ({v['x']:.1f},{v['z']:.1f}): {len(L)} building-map links under it shut while it stands there")
    return n
def tick(nav, now):
    """opens again what no longer stands there (before a plan, once in TICK_S)"""
    V = nav.__dict__.get("_vehshut")
    if not V or now - nav.__dict__.get("_vehshut_t", -1e9) < TICK_S: return
    nav._vehshut_t = now; rows = {("veh", r_): (v, s, c) for r_, v, s, c, fp, _ in nav.ctx.hazards._vlist()[1]}
    for k, (x, z, s0, c0, t) in list(V.items()):
        q = rows.get(k)
        if q is not None and now - t < KEEP_S and math.hypot(q[0]["x"] - x, q[0]["z"] - z) < MOVE_M and q[1] * s0 + q[2] * c0 > math.cos(math.radians(TURN_D)): continue
        del V[k]; nav.door_block(k, (), False); nav.ctx.inc("n3d_veh_open")
def through(nav, team):
    """-> the shut links without the vehicles' (None: no vehicle shuts any): for a plan that found no way round them"""
    V = nav.__dict__.get("_vehshut")
    if not V: return None
    nav.ctx.inc("n3d_veh_through"); return nav.pblk.setdefault(team, set()).union(*[L for k, L in nav._dkeys.items() if k not in V])
