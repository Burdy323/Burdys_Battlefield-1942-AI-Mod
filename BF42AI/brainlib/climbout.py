"""s8t510 CLIMBOUT (switch climbout): a jump that got a man up out of a trench is remembered as a way out.
FACTS [V Broodseinde, server rounds w560 - w569, 8 logs]: trenches whose walls are 0.8 - 1.4 m high all round have places where a jump gets a man up: bot13 (w562) (1139.0,932.1) floor 74.3 -> 75.5, the crest between
two flooded holes (a swimmer cannot jump); bot14 (w568) and bot19 (w569) (1156.6,807.7) 74.9 -> 75.7. Each did it by chance, pressed at the wall, and nobody learned it: the borders of these steps were shut (GEOSHUT, GEOLEAK),
the cell in front of the wall was 'learned' shut after a second try (nav.learn), and the next man stayed: bot15 5 min in the same pit, bot13 (w569) 7 min in the trench system whose table led into a blind alley.
RULE [D]: a man on foot who stands (two looks at the same height) UP_M or more above his take-off, AFTER_S after a jump the brain sent him, at most NEAR_M away, and is then AWAY_M off without having come down again, has found a
way out. It is kept per map with the track he took from there (climbs.json: 'take-off cell, landing cell' -> [got up, did not, take-off, landing, track]), at once and from the next round's start: the borders and cells under the jump and his track are open (the cells behind the wall at Daisy_Wood were shut) and no step rule shuts them
again, they are not learned shut, a jump link offers it, and the distance tables lead there. A way out with FAIL_N more failures than successes is left out.
PROVEN PLACES: the jump places of the map build and the survey that got men over PROVEN_N times or more and at least three times as often as not (jump_failed.json) are kept open the same way. w570: bot3 failed once from a
standstill at (1041,700), nav.learn shut the cell over which 19 of 20 jumps had gone, and he circled 7 min in the trench beside his spawn.
CLIMBSURE (switch climbsure). FACT [V climbs.json after w576]: places 0.7 - 1.0 m high got men up 16 times and failed twice; those of 1.1 - 1.5 m 13 times against 18 (the jump alone does not carry a man that high: a mate under him, a
sloping edge). One lucky jump opened (1106,992) -> (1104,992), 1.32 m, for everybody: 3 up, 8 not; bot32 and bot61 stood there 299 s in w576, bot12 130 s at (689,875), 1.36 m. RULE [D]: a place over HIGH_M counts once men got up HIGH_UP
times and not more failed; one place = all entries within SAME_M; it is judged in the round too: a way out that is none is shut again as it was (not when it is the only one). Counter climbout_shut.
Counters climbout, climbout_new; log CLIMBOUT."""
import json, math, os, re
UP_M, UP_MAX_M, AFTER_S, UNTIL_S, NEAR_M, AWAY_M, AWAY_S, FLAT_M, FAIL_N, KEEP_N, TRACE_M, TRACE_N, PROVEN_N = 0.55, 1.8, 0.8, 3.0, 2.6, 6.0, 15.0, 0.06, 3, 300, 0.7, 24, 3   # [D]
D8 = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1))   # the step keys' directions
try:
    from . import switches as _sw; ON = _sw.flag("climbout", True)
except Exception: ON = True
try: SURE_ON = _sw.flag("climbsure", True)
except Exception: SURE_ON = True
HIGH_M, HIGH_UP, SAME_M, JUDGE_S = 1.1, 2, 1.6, 2.0   # [D]
_RE = re.compile(r"ok (\d+)")


def sent(mv, reply, now):
    """the game's answer to a jump the brain sent ('jump ok 22 ms=150 ...')"""
    m = _RE.search(reply)
    if not ON or m is None: return
    i = int(m[1]); b = mv.ctx.bots.get(i)
    if b is None or b.get("x") is None or b.get("y") is None or b.get("seated") == 1: return
    P = mv.__dict__.setdefault("_climbs", {}); p = P.get(i)
    if p is None or p["up"] is None and now - p["t"] > 0.5: P[i] = {"t": now, "a": (b["x"], b["y"], b["z"]), "last": None, "up": None, "sol": b.get("sol")}


def watch(mv, now):
    """every tick: the men who jumped -> number of ways out found"""
    P = mv.__dict__.get("_climbs")
    if not P: return 0
    n = 0
    for i, p in list(P.items()):
        b = mv.ctx.bots.get(i); a = p["a"]
        if b is None or b.get("x") is None or b.get("y") is None or b.get("sol") != p["sol"] or b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0"): P.pop(i); continue
        d = math.hypot(b["x"] - a[0], b["z"] - a[2]); up = b["y"] - a[1]
        if p["up"] is None:
            if now - p["t"] > UNTIL_S or d > NEAR_M + 1.0: P.pop(i); continue
            if now - p["t"] < AFTER_S: continue
            l = p["last"]; p["last"] = (now, b["y"])
            if l is not None and now - l[0] < 0.1: p["last"] = l; continue
            if l is not None and abs(b["y"] - l[1]) <= FLAT_M and UP_M <= up <= UP_MAX_M and 0.2 <= d <= NEAR_M: p["up"] = (b["x"], b["y"], b["z"]); p["t"] = now; p["tr"] = []
            continue
        if up < 0.1 and d < AWAY_M / 2 or now - p["t"] > AWAY_S: P.pop(i); continue   # (fell back / still there)
        l = p["tr"][-1] if p["tr"] else (p["up"][0], p["up"][2])
        if math.hypot(b["x"] - l[0], b["z"] - l[1]) >= TRACE_M and len(p["tr"]) < TRACE_N: p["tr"].append((round(b["x"], 1), round(b["z"], 1)))
        if d >= AWAY_M: P.pop(i); n += found(mv, i, a, p["up"], p["tr"])
    return n


def cells(nav, a, u):
    """the cells under the jump a -> u, one straight step after the other (over the open one of the two at a corner)"""
    L = math.hypot(u[0] - a[0], u[2] - a[2]); out = []; m = max(1, int(L / 0.1))
    for s in range(m + 1):
        k = nav._k(a[0] + (u[0] - a[0]) * s / m, a[2] + (u[2] - a[2]) * s / m)
        if k is None: return []
        if out and k == out[-1]: continue
        if out:
            q = out[-1]; dx, dz = k % nav.w - q % nav.w, k // nav.w - q // nav.w
            if dx and dz: out.append(q + dx if not nav.grid[q + dx] or nav.grid[q + dz * nav.w] else q + dz * nav.w)
        out.append(k)
    return out


def _border(nav, p, q):
    a, b = min(p, q), max(p, q); return [nav.x0 + a % nav.w, nav.z0 + a // nav.w, 0 if b - a == 1 else 1]


def open_way(nav, a, u, tr=(), key=None):
    """the borders and closed cells under the jump and the track after it are open for good (key: until shut_way) -> True = something was shut there"""
    C = cells(nav, a, u); W = [u] + [(x, 0.0, z) for x, z in tr]
    for p, q in zip(W, W[1:]): C += cells(nav, p, q)[1:]
    E = nav.__dict__.setdefault("climb_edges", set()); ch = False
    B = [tuple(_border(nav, p, q)) for p, q in zip(C, C[1:])]; was = nav.__dict__.setdefault("climb_was", set()); n = nav.__dict__.setdefault("climb_n", {})   # what was shut before / how many ways use a border or a cell
    for f in B:
        E.add(f)
        if nav.add_fence(list(f), False): was.add(f); ch = True
    for q in set(B) | set(C): n[q] = n.get(q, 0) + 1
    if key is not None: nav.__dict__.setdefault("climb_open", {})[key] = set(B) | set(C)
    nl = nav.__dict__.get("no_learn"); nav.no_learn = set(nl or ()) | set(C)
    shut = [k for k in C if nav.grid[k]]
    if shut:
        if not isinstance(nav.grid, bytearray): nav.grid = bytearray(nav.grid)
        for k in shut: nav.grid[k] = 0; was.add(k)
        for a_ in ("_pen", "_mask", "_moves"): nav.__dict__.pop(a_, None)
    return ch or bool(shut)


def shut_way(nav, key):
    """the way out key is none: what only it had opened is shut again"""
    n = nav.climb_n; was = nav.climb_was; cells_ = []
    for q in nav.climb_open.pop(key, ()):
        n[q] = n.get(q, 1) - 1
        if n[q] > 0: continue
        if isinstance(q, tuple):
            nav.climb_edges.discard(q)
            if q in was: nav.add_fence(list(q), True)
        else:
            nav.no_learn = set(nav.no_learn) - {q}
            if q in was: cells_.append(q)
    for k in cells_: nav.grid[k] = 1
    if cells_:
        for a_ in ("_pen", "_mask", "_moves"): nav.__dict__.pop(a_, None)


def kept(nav, f):
    """border f = [x, z, dir] is a way out: no rule shuts it"""
    return tuple(f) in nav.__dict__.get("climb_edges", ())


def link(key, v):
    (x, _, z), (X, _, Z) = v[2], v[3]; L = math.hypot(X - x, Z - z) or 1.0; return (x, z, (X - x) / L, (Z - z) / L, "e" + key)


def tally(T, key, D=None, J=None):
    """(got up, did not) at the place of entry key: all entries that begin and end within SAME_M of it; D, J = this round's"""
    a, u = T[key][2:4]; near = lambda p, q: math.hypot(p[0] - q[0], p[2] - q[2]) <= SAME_M; o = f = 0
    for k, v in T.items():
        if k == key or SURE_ON and near(v[2], a) and near(v[3], u): o += v[0] + (D or {}).get(k, 0); f += v[1] + int(((J or {}).get("e" + k) or (0, 0))[1])
    return o, f


def good(T, key, D=None, J=None):
    o, f = tally(T, key, D, J); v = T[key]
    return o >= HIGH_UP and f <= o if SURE_ON and v[3][1] - v[2][1] > HIGH_M else f < o + FAIL_N


def judge(mv, now):
    """in the round: the ways out that turn out to be none -> number shut"""
    nav = getattr(mv.ctx, "nav", None); O = nav.__dict__.get("climb_open") if nav is not None else None
    if not O or not SURE_ON or now - mv.__dict__.get("_climb_jt", 0.0) < JUDGE_S: return 0
    mv._climb_jt = now; s = sum(v[1] for k, v in mv.jstat.items() if str(k)[:1] == "e")
    if s == mv.__dict__.get("_climb_js", 0): return 0
    mv._climb_js = s; T = nav.climbs; n = 0; from . import geostep
    for key in list(O):
        if key in nav.__dict__.get("climb_only", ()) or good(T, key, mv.__dict__.get("_climb_done"), mv.jstat): continue
        a, u = T[key][2:4]; tr = T[key][4] if len(T[key]) > 4 else (); shut_way(nav, key); k0 = nav._k(a[0], a[2])
        if k0 is not None and not nav.grid[k0] and not geostep.reach(nav, k0, bad=nav.__dict__.get("link_bad") or ()): open_way(nav, a, u, tr, key); nav.__dict__.setdefault("climb_only", set()).add(key); continue
        for L in mv.jumps.values(): L[:] = [e for e in L if e[5] != "e" + key]
        mv.__dict__["_geo_regrid"] = True; n += 1; mv.ctx.inc("climbout_shut"); o, f = tally(T, key, mv.__dict__.get("_climb_done"), mv.jstat)
        if mv.ctx.rn("climbout_shut") <= 40: mv.ctx.log(f"CLIMBOUT ({a[0]:.1f},{a[2]:.1f}) -> ({u[0]:.1f},{u[2]:.1f}), {u[1] - a[1]:.2f} m up, is no way out: {o} got up, {f} did not - as before")
    return n


def found(mv, i, a, u, tr=()):
    """man i got up from a to u (his positions, 1 m over his feet)"""
    nav = getattr(mv.ctx, "nav", None)
    if nav is None: return 0
    C = cells(nav, a, u)
    if len(C) < 2: return 0
    key = f"{nav.x0 + C[0] % nav.w},{nav.z0 + C[0] // nav.w},{nav.x0 + C[-1] % nav.w},{nav.z0 + C[-1] // nav.w}"; T = nav.__dict__.setdefault("climbs", {}); r = lambda p: [round(c, 2) for c in p]
    mv.ctx.inc("climbout"); D = mv.__dict__.setdefault("_climb_done", {}); D[key] = D.get(key, 0) + 1
    if key not in T: T[key] = [0, 0, r(a), r(u), [list(q) for q in tr]]; mv.ctx.inc("climbout_new")
    if key in nav.__dict__.get("climb_open", ()) or not good(T, key, D, mv.__dict__.get("jstat")): return 1
    ch = open_way(nav, a, u, tr, key); mv.add_links([link(key, T[key])])
    if ch: mv.__dict__["_geo_regrid"] = True   # geostep.tables: the distance tables learn of it
    if mv.ctx.rn("climbout_new") <= 40: mv.ctx.log(f"CLIMBOUT bot{i} got up from ({a[0]:.1f},{a[1] - 1:.1f},{a[2]:.1f}) to ({u[0]:.1f},{u[1] - 1:.1f},{u[2]:.1f}): a way out from now on" + (" (it was shut)" if ch else ""))
    return 1


def _path(nav, lvl=None): return os.path.join(lvl or os.path.dirname(nav.path), "climbs.json")


def ends(key):
    """the open cells at both ends of a jump place 's<x>,<z>,<x>,<z>' / 'g<x>,<z>,<direction 0 - 7>' -> two points / None"""
    try: v = [int(q) for q in key[1:].split(",")]
    except ValueError: return None
    if key[:1] == "s" and len(v) == 4: return (v[0] + 0.5, 0.0, v[1] + 0.5), (v[2] + 0.5, 0.0, v[3] + 0.5)
    if key[:1] == "g" and len(v) == 3 and 0 <= v[2] < 8: return (v[0] + 0.5, 0.0, v[1] + 0.5), (v[0] + D8[v[2]][0] + 0.5, 0.0, v[1] + D8[v[2]][1] + 0.5)
    return None


def proven(nav, lvl):
    """the jump places that worked stay open -> (number, of them shut before)"""
    try: L = json.load(open(os.path.join(lvl, "jump_failed.json")))["links"]
    except (OSError, ValueError, KeyError): return 0, 0
    E = [ends(k) for k, v in L.items() if v[0] >= PROVEN_N and v[0] >= 3 * v[1]]; E = [e for e in E if e]
    return len(E), sum(open_way(nav, a, u) for a, u in E)


def at_start(nav, lvl, log):
    """the ways out of earlier rounds -> number"""
    if not ON: return 0
    p = proven(nav, lvl)
    if p[0]: log(f"CLIMBOUT {p[0]} jump places that got men over stay open, {p[1]} of them had been shut")
    try: T = json.load(open(_path(nav, lvl)))["climbs"]
    except (OSError, ValueError, KeyError): return 0
    nav.climbs = T; n = s = 0
    for k, v in T.items():
        if good(T, k): n += 1; s += open_way(nav, v[2], v[3], v[4] if len(v) > 4 else (), k)
    if T: log(f"CLIMBOUT {n} of {len(T)} places where men got up out of a trench are ways out, {s} of them had been shut")
    return n


def links(nav): return [link(k, nav.climbs[k]) for k in nav.__dict__.get("climb_open", ())] if ON else []


def save(mv, nav, log):
    """round's end: this round's climbs and the jumps at the offered places -> climbs.json"""
    T = nav.__dict__.get("climbs"); D = mv.__dict__.get("_climb_done", {})
    if not ON or not T: return None
    J = {k: v for k, v in mv.jstat.items() if str(k)[:1] == "e" and k[1:] in T}
    if not D and not J: return None
    for k, v in T.items(): v[0] += D.get(k, 0); v[1] += int((J.get("e" + k) or (0, 0))[1])
    for k in sorted(T, key=lambda k: T[k][1] - T[k][0])[KEEP_N:]: T.pop(k)
    for v in T.values():
        if v[0] + v[1] > 40: v[0], v[1] = (v[0] + 1) // 2, v[1] // 2
    p = _path(nav); tmp = p + ".tmp"; json.dump({"climbs": T, "note": "s8t510 climbout.py: take-off cell, landing cell -> [got up, did not, take-off x y z, landing x y z, track after it]"}, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, p)
    log(f"CLIMBOUT {sum(D.values())} climbs of this round saved, {len(T)} places known"); mv._climb_done = {}; return len(T)
