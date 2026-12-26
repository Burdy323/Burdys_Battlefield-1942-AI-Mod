"""s8t498 BODYRAYS: what holds a stuck man - rays as wide and as low as his body, measured from the floor he stands on.
FACTS [V 8 server rounds, scratch nohit.py / blind.py]: in 49 of 197 stuck probes every ray ahead was free (chest, knee, 0.85 m, 1.6 m) and the walking map open: nothing learned, no jump, a side step and back.
(1) The floor: for a man less than 0.8 m above the ground the rays were measured from the TERRAIN. In the mill of Bocage (floor 0.36 m up, 11 of the 26 repeated stucks of b3) the knee ray ran 4 cm over the boards.
(2) The width: all rays start at his middle; a post or wall end at his shoulder is 0.3 m beside them. Irving 03:09:50-03:10:08 and 03:12:38-03:12:58: two men 14 times at the same spot (1018.8,1223.6).
(3) A rail: the 0.85 m ray hit something, the knee ray went under it, 1.6 m was free (6 of 197): jumpable, but the jump rule asked for a hit at the knee.
RULE [D] (switch bodyrays): the floor is his feet (position - 1.0 m) unless he lies or stands on the ground; six more rays: 0.35 m left and right at 0.4 and 0.85 m, the middle at 0.2 m;
a rail or a low edge counts as a knee hit for the jump rule; a hit at one shoulder is learned as a wall (GAPKEEP rules) and he steps to the other side; with nothing hit at all, BLIND_N stucks (of whichever men)
at one spot in one direction close the cell ahead for this round, unless a comrade or a vehicle stands there. 0 = as before."""
import math
try:
    from . import switches as _sw
    BODYRAYS_ON = _sw.flag("bodyrays", True); GUNLEARN_ON = _sw.flag("gunlearn", True); TOUCHRAY_ON = _sw.flag("touchray", True); UPFLOOR_ON = _sw.flag("upfloor", True)
except Exception: BODYRAYS_ON = GUNLEARN_ON = TOUCHRAY_ON = UPFLOOR_ON = True
# s8t498 UPFLOOR. FACTS [V Battle of Hue server round 12-22 03:34-03:47]: 66 of 126 stucks were men on an upper floor (2.6 m and more over the ground) whom their state (holding, a gun walk, supply) moved by the walking map
# of the streets; bot59 pressed on an inner wall at (440.5,275.7), 5 m up, for 97 s: the rescue out of a building (bf42brain bld_rescue) took nobody more than 2.4 m up. And 12 of the 19 walls learned in the round were such
# inner walls, written into the walking map of the street below (kept for later rounds). RULE [D] (switch upfloor): a man on a floor over the ground that is no deck of the walking map teaches it nothing; stuck there he is
# taken down by the building walker like a man on the ground floor, with UP_MAX_S for the way. 0 = as before.
UP_M, UP_MAX_S = 2.2, 45.0
def upstairs(nav, b):
    """the man stands on a floor the walking map does not know"""
    t = b.get("terr")
    if not UPFLOOR_ON or t is None or b.get("y") is None or b["y"] - 1.0 - t <= UP_M: return False
    k = nav._k(b["x"], b["z"]) if nav is not None else None; return k is None or not (k in (getattr(nav, "deck", None) or ()) or k in (getattr(nav, "tail_y", None) or ()))


# s8t498 TOUCHRAY. FACTS [V DLL bestRay (bf42ai.c); Irving server round 12-22 03:08-03:21]: when the first thing a ray meets is less than 0.3 m from its start, the DLL casts again and skips THAT thing instead of the man's
# own body. All stuck probes started at the middle of the man, so whatever he touched was invisible: the probe said 'free' (49 of 197) or named a soldier's body - his own leg (45 of 156 stucks on Irving, 13 men, each of them
# always the same body of his own, wherever he stood). Nothing was learned, no jump. RULE [D] (switch touchray): the probes of a stuck man start BACK_M behind his middle, the distances are counted from the middle again;
# a hit behind the middle or on a body nearer than OWN_M (his own) is no answer. 0 = as before.
BACK_M, OWN_M = 0.35, 0.55   # [D] (his own leg: up to 0.53 m ahead of his middle [V Irving])


def back(req):
    """level rays {key: (bot, start, vector)} -> the same rays from BACK_M behind their start"""
    if not TOUCHRAY_ON: return req
    out = {}
    for k, (i, o, v) in req.items():
        l = math.hypot(v[0], v[2]); out[k] = (i, o, v) if l < 1e-6 else (i, (o[0] - v[0] / l * BACK_M, o[1], o[2] - v[2] / l * BACK_M), (v[0] * (l + BACK_M) / l, v[1], v[2] * (l + BACK_M) / l))
    return out


def front(res, body):
    """replies to back(req) -> distances from the old start; None where only his own body / something behind him was hit"""
    if not TOUCHRAY_ON: return res
    out = {}
    for k, r in res.items():
        if r is None or r[0] == 0: out[k] = r; continue
        d = r[1] - BACK_M; out[k] = None if d < 0.0 or (d < OWN_M and len(r) > 2 and r[2] == body) else (r[0], d) + tuple(r[2:])
    return out


# s8t498 GUNLEARN. FACTS [V Broken Arrow server round 12-22 03:21-03:34]: a wall hit within 6 m of a vehicle teaches the walking map nothing (move.LEARN_VEH_M, made for parked planes) - and a fixed gun counted
# as a vehicle: 15 of 17 lessons were dropped; seven men on the way to the guns of SF_Base ran ten times into the same sandbag at (545.5,551.6), five metres from two Brownings.
# RULE [D] (switch gunlearn): a fixed gun (row 'mobile' False) stops the lesson only within GUN_SELF_M of itself. 0 = as before.
GUN_SELF_M = 1.5
SIDE_M, KNEE_M, RAIL_M, LOW_M, REACH_M, HIT_M = 0.35, 0.4, 0.85, 0.2, 1.3, 1.0   # [D]
BLIND_N, BLIND_R, BLIND_DEG, BLIND_AHEAD_M, NEAR_MATE_M, NEAR_VEH_M = 3, 1.0, 25.0, 0.8, 1.8, 6.0   # [D]


def floor(b):
    """height of the floor under his feet"""
    f, t = b["y"] - 1.0, b.get("terr")
    if t is None: return f
    if not BODYRAYS_ON: return t if abs(f - t) < 0.8 else f
    return t if f - t < 0.15 or (b.get("pose") == 2 and f - t < 0.8) else f


def ask(req, i, b, hd):
    """the extra rays of a stuck probe toward hd (deg)"""
    if not BODYRAYS_ON: return
    a = math.radians(hd); s, c = math.sin(a), math.cos(a); v = (REACH_M * s, 0.0, REACH_M * c); f = floor(b)
    for tag, off in (("L", -SIDE_M), ("R", SIDE_M)):
        for h, n in ((KNEE_M, "k"), (RAIL_M, "r")): req["b" + tag + n] = (i, (b["x"] + off * c, f + h, b["z"] - off * s), v)
    req["bM"] = (i, (b["x"], f + LOW_M, b["z"]), v)


def _hit(r, body): return r is not None and r[0] == 1 and r[1] <= HIT_M and not (len(r) > 2 and r[2] == body)


def judge(res, body):
    """replies -> (what, distance): 'rail' / 'low' (he may jump), 'L' / 'R' (at that shoulder), 'both', None (nothing hit), '' (the old rays hit something / no answer)"""
    if not BODYRAYS_ON or any(res.get(k) is None or res[k][0] != 0 for k in ("f", "kf", "tf")): return "", 0.0
    if _hit(res.get("hf"), body): return "rail", res["hf"][1]
    if _hit(res.get("bM"), body): return "low", res["bM"][1]
    d = {q: min([res[k][1] for k in ("b" + q + "k", "b" + q + "r") if _hit(res.get(k), body)] or [9.0]) for q in "LR"}
    if min(d.values()) > HIT_M: return (None, 0.0) if all(res.get(k) is not None and res[k][0] == 0 for k in ("hf", "bM", "bLk", "bLr", "bRk", "bRr")) else ("", 0.0)
    return ("both" if max(d.values()) <= HIT_M else "L" if d["L"] < d["R"] else "R"), min(d.values())


def veh_near(ctx, x, z, r):
    """a vehicle within r m of (x, z) - a fixed gun only within GUN_SELF_M (GUNLEARN)"""
    vs = getattr(getattr(ctx, "vehmod", None), "v", None) or {}
    return any(v.get("x") is not None and math.hypot(v["x"] - x, v["z"] - z) <= (GUN_SELF_M if GUNLEARN_ON and v.get("mobile") is False else r) for v in vs.values())


def _near(ctx, i, x, z):
    """a comrade or a vehicle stands there: nothing to learn"""
    if any(j != i and q.get("x") is not None and math.hypot(q["x"] - x, q["z"] - z) < NEAR_MATE_M for j, q in ctx.bots.items()): return True
    return veh_near(ctx, x, z, NEAR_VEH_M)


def teach(ctx, nav, learn, i, b, sp, what, d, now):
    """learn(nav, x, z, y, mx, mz): the wall at a shoulder, or the cell ahead after BLIND_N stucks without any hit -> the side to step to ('l' / 'r') or None"""
    a = math.radians(sp["hd"]); s, c = math.sin(a), math.cos(a); note = ""
    if what in ("L", "R"):
        off = -SIDE_M if what == "L" else SIDE_M; x, z = sp["x"] + off * c + (d + 0.2) * s, sp["z"] - off * s + (d + 0.2) * c
        if nav is not None and not _near(ctx, i, x, z): note = " - learned" if learn(nav, x, z, b["y"], sp["x"], sp["z"]) else " - known / kept open"
        ctx.inc("body_side")
    elif what is None:
        ctx.inc("body_blind"); L = ctx.__dict__.setdefault("body_blind", []); q = next((q for q in L if math.hypot(q[0] - sp["x"], q[1] - sp["z"]) < BLIND_R and abs((q[2] - sp["hd"] + 180.0) % 360.0 - 180.0) < BLIND_DEG), None)
        if q is None: L.append([sp["x"], sp["z"], sp["hd"], 1, {i}])
        else:
            q[3] += 1; q[4].add(i); x, z = sp["x"] + BLIND_AHEAD_M * s, sp["z"] + BLIND_AHEAD_M * c
            if q[3] >= BLIND_N and nav is not None and not _near(ctx, i, x, z):
                q[3] = 0
                if learn(nav, x, z, b["y"], sp["x"], sp["z"]): ctx.inc("body_blind_closed"); note = f" - the cell ahead is closed after {BLIND_N} stucks of {len(q[4])} men"
    if what != "" and ctx.rn("body_log") < 60: ctx.inc("body_log"); ctx.log(f"BODYRAYS bot{i} at ({sp['x']:.1f},{sp['z']:.1f}) hd {sp['hd']:.0f}: {what or 'nothing hit'}{f' {d:.2f} m' if what else ''}, floor {floor(b) - (b.get('terr') or 0.0):+.2f} over the ground{note}")
    return {"L": "r", "R": "l"}.get(what)
