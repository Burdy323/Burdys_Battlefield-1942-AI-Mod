"""Cover planning: is the bot exposed to its threat, and which nearby spot is reachable and hidden from it (own raycasts)."""
import math
from . import switches as _sw
from . import vehalert as _va   # s8t494
from .core import EYE, CHEST, blocked, cover_hit, ground_dy, terrain_lip, COVER_SPACING_M

RINGS, DIRS = (6.0, 12.0), 8
KNEE = -0.6   # v22c: second reachability ray 0.6 m below the position point (~0.4 m above ground). 21:12 run: bots 19/26 STUCK on MOVE with
              # the chest ray clear and this low ray hitting object 0x18483FB0 0.3-0.5 m ahead (low obstacle the chest ray passes over)

def knee_y(b):
    """0.4 m above the terrain under the bot when known (a prone bot's position point is only ~0.5 m up), else position + KNEE."""
    return b["terr"] + 0.4 if b.get("terr") is not None else b["y"] + KNEE

ADVANCE_MIN_M = 4.0   # v36o DESIGN: an advance spot must be at least this much closer to the threat than the bot is now
ADV_RINGS, ADV_DIRS, ADV_ARC = (6.0, 12.0, 20.0, 30.0), 16, 110.0   # v36p DESIGN (user 22:57: go farther, flank - 50 m -> 30 m on a flank is
                                                                    # ideal): spots up to 30 m, 16 directions, within +-110 deg of the threat
                                                                    # bearing (flanks included); best = hidden spot nearest the threat

import os as _os, time as _time
try: ASYNC = _sw.raw("raybatch").strip() != "0"   # v48t: same switch as fight
except OSError: ASYNC = True
PENDING = object()

CROUCH_EYE = 0.12   # v53h: crouched camera above the standing position point (fight.POSE_EYE, VERIFIED game data CommonSoldierData.inc)
STAND_UP_M = 1.0    # v53h [D]: standing position point above the terrain (s7t4 human HJUMP rows: 0.6-1.1 m)
TERRAIN_CANDS, T_RINGS, T_DIRS, T_MAX = True, (4.0, 8.0, 12.0, 16.0, 20.0), 16, 4   # v53h [D]: extra cover candidates where the heightmap shows a rise
                                                                                # toward the threat within TERRAIN_NEAR_M of a crouched eye (nearest T_MAX)
GRID_CLEAR_M = 0.20   # [D] v48z11: was 0.35 (t96q: spot found 10.5% -> 5%); the 1 m map is coarse - v48z5: soldier half width 0.29 m - straight walk to a spot must keep this from map-blocked cells
def grid_ok(ctx, b, cx, cz):
    """v48z5 (t96n: 19 of 21 learn events = bots driving straight into walls the 2D map HAS; 22 of 28 sidesteps were FMOVE to firing spots):
    True if the straight walk bot -> (cx, cz) keeps GRID_CLEAR_M from blocked nav cells, or if the map cannot judge it (no map / the bot's own
    spot is a map-blocked cell - the 1 m map is coarse next to walls)."""
    nv = getattr(ctx, "nav", None)
    if nv is None: return True
    kb = nv._k(b["x"], b["z"])
    if kb is None or nv.grid[kb]: return True                  # bot stands in a map-blocked cell: the map cannot judge
    dx, dz = cx - b["x"], cz - b["z"]; L = math.hypot(dx, dz)
    if L <= 0.6: return True
    sx, sz = b["x"] + dx / L * 0.6, b["z"] + dz / L * 0.6       # clearance tested from 0.6 m out (a bot beside a wall fails it at its own spot)
    return nv._clear(sx, sz, cx, cz, r=GRID_CLEAR_M)
COVER_WAIT_S, COVER_MAX_S, COVER_TTL_S = 0.3, 1.5, 0.5   # [D] v48t: wait for a round's replies / give up / reuse a finished result

def plan_cover(ctx, i, b, advance=False):
    """blocking form (one cast_batch per ray round) - used when raybatch.txt is '0'"""
    g = plan_cover_g(ctx, i, b, advance)
    try:
        req = next(g)
        while True: req = g.send(ctx.cast_batch(req))
    except StopIteration as e: return e.value

class CoverJobs:
    """v48t (step 3 profile: plan_cover = the last blocking ray caller, ~42 ms per call): plan_cover as a background job. get() starts it and
    answers PENDING (the caller keeps the bot's current plan and asks again next tick); each tick run() advances every job one ray round once its
    replies are in (cap COVER_WAIT_S); the rays go out with everyone else's in ctx.ray_flush(). A finished result is reused for COVER_TTL_S while
    the bot (2 m) and its threat (1 m) have not moved - the same answer the blocking call would recompute [D]."""
    def __init__(self, ctx): self.ctx = ctx; self.jobs = {}; self.done = {}
    @staticmethod
    def _key(b): t = b["t"]; return (round(b["x"] / 2), round(b["z"] / 2), round(t[0]), round(t[1]), round(t[2]))
    def get(self, i, b, advance, now, hide=False):
        if not ASYNC:
            g_ = plan_hide_g(self.ctx, i, b) if hide else plan_cover_g(self.ctx, i, b, advance)
            try:
                req = next(g_)
                while True: req = g_.send(self.ctx.cast_batch(req))
            except StopIteration as e: return e.value
        k = (i, "hide" if hide else advance); ck = self._key(b); d = self.done.get(k); hk_ = hide and _va.HIDEKEEP_ON
        if hk_: ck = (b["x"], b["z"]) + tuple(b["t"])   # s8t494 HIDEKEEP
        if d and now - d[0] < COVER_TTL_S and (_va.kept(d[1], b) if hk_ else d[1] == ck): self.ctx.inc("cover_cache_hit"); return d[2]
        if hk_ and d and now - d[0] < COVER_TTL_S: self.ctx.inc("hide_search_lost")
        if k in self.jobs: self.ctx.inc("cover_busy"); return PENDING
        g = plan_hide_g(self.ctx, i, b) if hide else plan_cover_g(self.ctx, i, b, advance)
        try: req = next(g)
        except StopIteration as e: self.done[k] = (now, ck, e.value); return e.value
        self.jobs[k] = dict(g=g, gm=self.ctx.ray_submit(req), sent=now, t0=now, ck=ck); self.ctx.inc("cover_started"); return PENDING
    def run(self, now):
        for k, j in list(self.jobs.items()):
            if k[0] not in self.ctx.bots: j["g"].close(); del self.jobs[k]; self.ctx.inc("cover_dropped"); continue
            if now - j["t0"] > COVER_MAX_S: j["g"].close(); del self.jobs[k]; self.ctx.inc("cover_timeout"); continue
            if not (self.ctx.ray_ready(j["gm"]) or now - j["sent"] > COVER_WAIT_S): continue
            try: j["gm"] = self.ctx.ray_submit(j["g"].send(self.ctx.ray_take(j["gm"]))); j["sent"] = now
            except StopIteration as e: del self.jobs[k]; self.done[k] = (now, j["ck"], e.value); self.ctx.inc("cover_done")
        if len(self.done) > 256: self.done = {k: v for k, v in self.done.items() if now - v[0] < COVER_TTL_S}

HIDE_RINGS, HIDE_DIRS, HIDE_T_RINGS, HIDE_T_MAX, HIDE_REACH_N, HIDE_BACK_M = (8.0, 16.0, 26.0), 10, (6.0, 12.0, 18.0, 24.0, 30.0), 6, 6, 22.0
PRONE_EYE_UP = 0.35   # [D] prone eye above the terrain (game: prone camera ~0.3-0.4 m)
# v59z176 attackers (b['obj'] = their point): hidden spots are ranked by ground gained toward the point (HIDE_ADV_W per metre, prone HIDE_ADV_PRONE_M
# worse than crouched); an attacker that is already hidden moves on to a hidden spot at least HIDE_ADV_MIN_M nearer the point; no gain is counted
# inside HIDE_ADV_NEAR_M of the point or for spots within HIDE_ADV_VEH_M of the vehicle [D]
HIDE_ADV_MIN_M, HIDE_ADV_W, HIDE_ADV_NEAR_M, HIDE_ADV_VEH_M, HIDE_ADV_PRONE_M = 6.0, 2.0, 10.0, 20.0, 6.0
def plan_hide_g(ctx, i, b):
    """v59z175 HIDE FROM A VEHICLE (USER 2026-11-22: 'Simply going prone without concealment or cover (object or terrain) is not a great idea, they will be
    easier targets if they remain in the line of sight of the tank. They should instead prioritize finding concealment or cover to get out of the tanks
    line of sight.' FACT [V 22:58 log]: vcover_nospot 7 of 10 tries - plan_cover's rings are 6 / 12 m (terrain to 20 m) and 'hidden' needs a blocker
    next to the spot (cover_hit), while out of a tank's sight is any spot whose line to the tank is blocked anywhere). b['t'] = the vehicle's eye
    point (gun height). Round 1: the bot's own eye line to it (already hidden -> stay), and from every candidate (HIDE_RINGS x HIDE_DIRS + up to
    HIDE_T_MAX heightmap rises within HIDE_T_RINGS; crowding / 2D-map walls filtered) the crouched and the prone eye line - blocked short of the
    vehicle = hidden; round 2: chest + knee reach rays for the HIDE_REACH_N best hidden ones (crouch before prone, then near, then away from the
    vehicle). -> (exposed, eye_clear, best) with best (r, x, z, pose 'crouch' / 'prone' / 'here' / 'retreat') or None; no hidden spot -> the
    reachable candidate farthest from the vehicle at least HIDE_BACK_M out ('retreat', search again there) [D]"""
    from .core import BODY_VT
    def hb(x): return blocked(x) and not (len(x) >= 3 and x[2] == BODY_VT)   # a soldier in the way is no concealment
    tx, ty, tz = b["t"]; ray, d = ctx.eye_ray(b, tx, ty - EYE, tz, short=3.0)   # to the vehicle's eye point, 3 m short (its own hull is no cover)
    if ray is None: return None
    pts = []
    for r in HIDE_RINGS:
        for j in range(HIDE_DIRS):
            a = 2 * math.pi * j / HIDE_DIRS; pts.append((r, b["x"] + r * math.sin(a), b["z"] + r * math.cos(a)))
    if getattr(ctx, "terr", None) is not None:
        tp = []
        for r in HIDE_T_RINGS:
            for j in range(T_DIRS):
                a = 2 * math.pi * j / T_DIRS; cx, cz = b["x"] + r * math.sin(a), b["z"] + r * math.cos(a)
                if terrain_lip(ctx, cx, cz, tx, tz, STAND_UP_M + CROUCH_EYE, ty) is not None: tp.append((r, cx, cz))
                if len(tp) >= HIDE_T_MAX: break
            if len(tp) >= HIDE_T_MAX: break
        pts += tp
    def to_veh(cx, ey_, cz, vx, vy, vz):   # a spot's eye line to a vehicle's eye point, 2.5 m short (the vehicle's own hull is no cover)
        ex, ey, ez = vx - cx, vy - ey_, vz - cz; de = math.sqrt(ex * ex + ey * ey + ez * ez); ke = max(de - 2.5, 0.1) / max(de, 0.1)
        return (i, (cx, ey_, cz), (ex * ke, ey * ke, ez * ke))
    # v59z177: b['t2'] = other enemy vehicles' eye points (vehicles.HIDE_OTHERS_N nearest): the bot's own eye line to each in round 1 (hidden now = from
    # all), the found pose's eye line from each of the best spots to each in round 2 - spots hidden from all of them first [D]
    oth = list(b.get("t2") or ())[:3]
    cands = []; ceye = []; reqs = {f"e{i}": (i, ray[0], ray[1])}
    for k, (ox, oy, oz) in enumerate(oth):
        ro_, _ = ctx.eye_ray(b, ox, oy - EYE, oz, short=3.0)
        if ro_ is not None: reqs[f"o{i}_{k}"] = (i, ro_[0], ro_[1])
    nosp_ = ctx.__dict__.get("splash") is not None and ctx.splash.spacing(i, COVER_SPACING_M) > COVER_SPACING_M and all(ctx.crowded(i, cx, cz, COVER_SPACING_M) for _, cx, cz in pts)   # s8t327 review: every spot fails the splash spacing -> the normal 2.5 m (USER 2026-11-12 cover rule)
    for r, cx, cz in pts:
        if ctx.crowded(i, cx, cz, COVER_SPACING_M, splash=not nosp_): ctx.inc("crowded_rejected"); continue
        if not grid_ok(ctx, b, cx, cz): ctx.inc("cover_c_grid"); continue
        dyc = ground_dy(ctx, b, cx, cz); n = len(cands); cands.append((r, cx, cz, dyc))
        gy_ = b["terr"] + dyc if b.get("terr") is not None else b["y"] + dyc - STAND_UP_M   # the terrain at the spot
        ys_ = (b["y"] + dyc + CROUCH_EYE, gy_ + PRONE_EYE_UP); ceye.append(ys_)
        for key, ey_ in (("c", ys_[0]), ("p", ys_[1])): reqs[f"{key}{i}_{n}"] = to_veh(cx, ey_, cz, tx, ty, tz)
    res = yield reqs; ctx.inc("rays", len(reqs)); ctx.inc("hide_plans")
    eye_clear = not hb(res.get(f"e{i}"))
    exposed = eye_clear   # the vehicle's sight, not the game's line-of-fire flag (that is about the bot's soldier target)
    ob = b.get("obj"); dbo = math.hypot(ob[0] - b["x"], ob[1] - b["z"]) if ob else 0.0
    pv = b.get("pv")   # s8t494 HIDEMOVE: where the vehicle will be (also the first of b['t2'])
    def dveh(cx, cz): dv = math.hypot(tx - cx, tz - cz); return dv if pv is None else min(dv, math.hypot(pv[0] - cx, pv[1] - cz))
    def gain(cx, cz):   # v59z176: metres this spot brings an attacker toward its point
        if not ob or math.hypot(tx - cx, tz - cz) < HIDE_ADV_VEH_M: return 0.0
        if _va.HIDEMOVE_ON and dveh(cx, cz) < min(d - 2.0, _va.NEARER_M): return 0.0
        return max(0.0, dbo - max(math.hypot(ob[0] - cx, ob[1] - cz), HIDE_ADV_NEAR_M))
    seen_o = sum(1 for k in range(len(oth)) if f"o{i}_{k}" in reqs and not hb(res.get(f"o{i}_{k}")))   # v59z177: other vehicles that see the bot now
    hidden_now = not eye_clear and not seen_o
    here = (0.0, b["x"], b["z"], "here", 0.0, seen_o) if oth else (0.0, b["x"], b["z"], "here")
    if hidden_now and (not ob or dbo < HIDE_ADV_NEAR_M + HIDE_ADV_MIN_M): ctx.inc("hide_here"); return exposed, eye_clear, here
    hid = []
    for n, (r, cx, cz, dyc) in enumerate(cands):
        pose = "crouch" if hb(res.get(f"c{i}_{n}")) else "prone" if hb(res.get(f"p{i}_{n}")) else None
        if pose is None: continue
        dv_ = dveh(cx, cz); closer = max(0.0, d - dv_)   # metres gained toward the vehicle
        if _va.HIDEMOVE_ON and dv_ < min(d, _va.KEEP_OFF_M): closer += _va.KEEP_OFF_COST
        g_ = gain(cx, cz)
        if hidden_now and g_ < HIDE_ADV_MIN_M: continue   # v59z176: already hidden - move only to a hidden spot nearer the point
        if ob: hid.append((0, r + 1.5 * closer - HIDE_ADV_W * g_ + (HIDE_ADV_PRONE_M if pose == "prone" else 0.0), n, pose, g_))
        else: hid.append(((0 if pose == "crouch" else 1), r + 1.5 * closer, n, pose, 0.0))
    if hidden_now and not hid: ctx.inc("hide_here"); return exposed, eye_clear, here
    hid.sort(); top = hid[:HIDE_REACH_N + (2 if oth else 0)]
    far = sorted(((math.hypot(tx - cx, tz - cz), n) for n, (r, cx, cz, dyc) in enumerate(cands) if r >= HIDE_RINGS[1] - 0.1), reverse=True)[:3] if eye_clear else []
    rq = {}
    for _, _, n, pose, _ in top:
        r, cx, cz, dyc = cands[n]; rq[f"r{i}_{n}"] = (i, (b["x"], b["y"] + CHEST, b["z"]), (cx - b["x"], dyc, cz - b["z"])); rq[f"m{i}_{n}"] = (i, (b["x"], knee_y(b), b["z"]), (cx - b["x"], dyc, cz - b["z"]))
        for k, (ox, oy, oz) in enumerate(oth): rq[f"q{i}_{n}_{k}"] = to_veh(cx, ceye[n][0 if pose == "crouch" else 1], cz, ox, oy, oz)
    for _, n in far:
        if f"r{i}_{n}" not in rq: r, cx, cz, dyc = cands[n]; rq[f"r{i}_{n}"] = (i, (b["x"], b["y"] + CHEST, b["z"]), (cx - b["x"], dyc, cz - b["z"])); rq[f"m{i}_{n}"] = (i, (b["x"], knee_y(b), b["z"]), (cx - b["x"], dyc, cz - b["z"]))
    rs = (yield rq) if rq else {}; ctx.inc("rays", len(rq))
    def reach(n):
        r, cx, cz, dyc = cands[n]; a, k = rs.get(f"r{i}_{n}"), rs.get(f"m{i}_{n}")
        return a is not None and k is not None and not (blocked(a) and a[1] < r - 0.5) and not (blocked(k) and k[1] < r - 0.5)
    def nsee(n): return sum(1 for k in range(len(oth)) if not hb(rs.get(f"q{i}_{n}_{k}")))   # other vehicles that would see spot n (no reply = sees)
    def pick(n, pose, g_, ns_):
        ctx.inc(f"hide_{pose}"); r, cx, cz, _ = cands[n]
        if g_ >= HIDE_ADV_MIN_M: ctx.inc("hide_advance")
        return exposed, eye_clear, ((r, cx, cz, pose, g_, ns_) if oth else (r, cx, cz, pose, g_))
    if oth:   # v59z177: a reachable spot hidden from every vehicle first
        for _, _, n, pose, g_ in top:
            if reach(n) and nsee(n) == 0: ctx.inc("hide_all"); return pick(n, pose, g_, 0)
        if not eye_clear: ctx.inc("hide_here"); return exposed, eye_clear, here   # hidden from the main vehicle, no spot hidden from all: stay
        ctx.inc("hide_partial")
    for _, _, n, pose, g_ in top:
        if reach(n): return pick(n, pose, g_, nsee(n))
    if not eye_clear: ctx.inc("hide_here"); return exposed, eye_clear, here   # v59z176: no reachable spot nearer the point - stay hidden
    for dt, n in far:
        if dt >= d + HIDE_BACK_M * 0.5 and reach(n): ctx.inc("hide_retreat"); r, cx, cz, _ = cands[n]; return exposed, eye_clear, (r, cx, cz, "retreat")
    ctx.inc("hide_none"); return exposed, eye_clear, None

def plan_cover_g(ctx, i, b, advance=False):
    """generator: yields ray request dicts, receives their replies; returns (exposed, eye_clear, best) or None if the threat is too close. best = (ring_r, x, z) or None.
    exposed: game line-of-fire flag when known (0/1), else own eye ray. eye_clear: own eye->threat ray is clear."""
    tx, ty, tz = b["t"]; ray, d = ctx.eye_ray(b, tx, ty, tz)
    if ray is None: return None
    reqs = {f"e{i}": (i, ray[0], ray[1])}; cands = []
    tb_ = math.atan2(tx - b["x"], tz - b["z"])
    pts = []
    for r in (ADV_RINGS if advance else RINGS):
        for j in range(ADV_DIRS if advance else DIRS):
            a = 2 * math.pi * j / (ADV_DIRS if advance else DIRS)
            if advance and abs((math.degrees(a - tb_) + 180) % 360 - 180) > ADV_ARC: continue
            pts.append((r, b["x"] + r*math.sin(a), b["z"] + r*math.cos(a)))
    if TERRAIN_CANDS and getattr(ctx, "terr", None) is not None:   # v53h: spots behind a terrain rise (heightmap) are tested too, nearest first
        tp = []
        for r in T_RINGS:
            for j in range(T_DIRS):
                a = 2 * math.pi * j / T_DIRS
                if advance and abs((math.degrees(a - tb_) + 180) % 360 - 180) > ADV_ARC: continue
                cx, cz = b["x"] + r*math.sin(a), b["z"] + r*math.cos(a)
                if advance and math.hypot(tx - cx, tz - cz) > d - ADVANCE_MIN_M: continue
                if terrain_lip(ctx, cx, cz, tx, tz, STAND_UP_M + CROUCH_EYE, ty + EYE) is not None: tp.append((r, cx, cz))
                if len(tp) >= T_MAX: break
            if len(tp) >= T_MAX: break
        ctx.inc("cover_tcand", len(tp)); pts += tp
    nosp_ = ctx.__dict__.get("splash") is not None and ctx.splash.spacing(i, COVER_SPACING_M) > COVER_SPACING_M and all(ctx.crowded(i, cx, cz, COVER_SPACING_M) for _, cx, cz in pts)   # s8t327 review: every spot fails the splash spacing -> the normal 2.5 m (USER 2026-11-12 cover rule)
    for r, cx, cz in pts:
            if ctx.crowded(i, cx, cz, COVER_SPACING_M, splash=not nosp_): ctx.inc("crowded_rejected"); continue          # v17: keep spacing between bots
            if not grid_ok(ctx, b, cx, cz): ctx.inc("cover_c_grid"); continue          # v48z5: map wall between bot and spot
            dyc = ground_dy(ctx, b, cx, cz)   # v53h: the spot at the bot's height above the terrain; reach rays follow the slope
            n = len(cands); cands.append((r, cx, cz))
            reqs[f"r{i}_{n}"] = (i, (b["x"], b["y"]+CHEST, b["z"]), (cx-b["x"], dyc, cz-b["z"]))            # reachable (chest line)
            reqs[f"m{i}_{n}"] = (i, (b["x"], knee_y(b), b["z"]), (cx-b["x"], dyc, cz-b["z"]))             # v22c: and knee line
            for key, eh in (("h", EYE), ("c", CROUCH_EYE)):                                                # hidden from threat eye: standing, v53h crouched
                ce = (cx, b["y"] + dyc + eh, cz); ex, ey, ez = tx-ce[0], ty+EYE-ce[1], tz-ce[2]
                de = math.sqrt(ex*ex + ey*ey + ez*ez); ke = max(de - 1.0, 0.1) / max(de, 0.1)
                reqs[f"{key}{i}_{n}"] = (i, ce, (ex*ke, ey*ke, ez*ke))
    res = yield reqs; ctx.inc("rays", len(reqs)); ctx.inc("plans")
    eye_clear = not blocked(res[f"e{i}"])
    ctx.__dict__.setdefault("uf_eye", {})[i] = (tx, tz, res[f"e{i}"])   # s8t335: the eye line's result for bf42brain._uf_here_far (where it is blocked)
    exposed = (b["lof"] == 1) if b["lof"] in (0, 1) else eye_clear
    best = None; part = None; parts = []
    for n, (r, cx, cz) in enumerate(cands):
        reach, hid = res.get(f"r{i}_{n}"), res.get(f"h{i}_{n}")
        if reach is None or hid is None: continue
        if blocked(reach) and reach[1] < r - 0.5: continue   # wall in the way
        knee = res.get(f"m{i}_{n}")
        if knee is None or (blocked(knee) and knee[1] < r - 0.5): ctx.inc("knee_blocked"); continue   # v22c: low obstacle in the way
        pose = "stand" if cover_hit(hid) else "crouch" if cover_hit(res.get(f"c{i}_{n}")) else None   # v53h: hidden standing, else crouched
        if pose:
            hb_ = hid if pose == "stand" else res.get(f"c{i}_{n}")
            ctx.inc(f"cover_{pose}_{'terrain' if len(hb_) > 2 and hb_[2] == '0x00000000' else 'obj'}")
        if advance and not pose:                             # v36p: no full cover there - remember partly hidden spots as a fallback
            if blocked(hid):
                dt = math.hypot(tx - cx, tz - cz)
                if dt <= d - ADVANCE_MIN_M: parts.append((dt, r, cx, cz, hid[1]))
            continue
        if not pose: continue                                # v16: needs a blocker within COVER_NEAR_M of the spot (not a soldier)
        if advance:                                          # v36o (user 22:45): close in cover to cover - hidden spot nearest the threat
            dt = math.hypot(tx - cx, tz - cz)
            if dt <= d - ADVANCE_MIN_M and (best is None or dt < best[3]): best = (r, cx, cz, dt, pose)
            continue
        if best is None or r < best[0]: best = (r, cx, cz, pose)   # nearest hidden spot (v53h: terrain candidates come after the rings)
    from . import fight as _f
    if advance and best is None and parts and not _f.HUG_ON:   # v37e A/B: old fallback (far blocker allowed)
        part = min(((p[0], p[1], p[2], p[3]) for p in parts), key=lambda q: q[0]); part = (part[1], part[2], part[3], part[0])
    if advance and best is None and parts and _f.HUG_ON:
        # v37b (user 01:19/01:20: hide close to the fence, not 50 m behind it): a partly hidden spot is used only after moving it up to
        # HUG_GAP_M in front of its blocker (knee path clear, eye still blocked within HUG_M there); the far-blocker fallback is gone.
        from .fight import HUG_M, HUG_GAP_M
        parts.sort(); rq = {}
        for n, (dt, r, cx, cz, hd) in enumerate(parts[:4]):
            L = math.hypot(tx - cx, tz - cz) or 1.0; mv = max(0.0, hd - HUG_GAP_M); ax, az = cx + (tx - cx) / L * mv, cz + (tz - cz) / L * mv
            rq[f"p{i}_{n}"] = (i, (cx, knee_y(b), cz), (ax - cx, 0.0, az - cz))
            e = (ax, b["y"] + EYE, az); ex, ey, ez = tx-e[0], ty+EYE-e[1], tz-e[2]; de = math.sqrt(ex*ex+ey*ey+ez*ez); ke = max(de - 1.0, 0.1) / max(de, 0.1)
            rq[f"q{i}_{n}"] = (i, e, (ex*ke, ey*ke, ez*ke))
        rs = (yield rq) if rq else {}; ctx.inc("rays", len(rq))
        for n, (dt, r, cx, cz, hd) in enumerate(parts[:4]):
            L = math.hypot(tx - cx, tz - cz) or 1.0; mv = max(0.0, hd - HUG_GAP_M); ax, az = cx + (tx - cx) / L * mv, cz + (tz - cz) / L * mv
            pth, hq = rs.get(f"p{i}_{n}"), rs.get(f"q{i}_{n}")
            if pth is not None and not (blocked(pth) and pth[1] < mv - 0.3) and cover_hit(hq, HUG_M + 0.5):
                part = (math.hypot(ax - b["x"], az - b["z"]), ax, az, math.hypot(tx - ax, tz - az)); ctx.inc("advance_hug"); break
        if part is None: ctx.inc("advance_hug_none")
    if advance:
        if best is None and part is not None: best = part; ctx.inc("advance_partial")   # v36p: line of sight blocked somewhere, not near the spot
        if best is not None: best = best[:3] + ((best[4],) if len(best) > 4 else ())
    return exposed, eye_clear, best
