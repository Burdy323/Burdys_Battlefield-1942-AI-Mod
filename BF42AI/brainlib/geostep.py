"""s8t510 GEOSHUT: a step the map build left open for a jump is shut when the men do not get up it.
FACTS: tools/geowalls.py leaves a step of 0.6 - 1.54 m between open cells open and gives it a jump link ('g<low cell x>,<z>,<dir8>'). [V jump_failed.json of all maps] jumps over / not
over by height: 0.8 m 30 / 2, 1.0 m 11 / 19, 1.2 m 17 / 23, 1.4 m 5 / 5 - worth offering, but not a way for everybody. A survey link that fails gets its strip closed; a 'g' link was
only taken off the jump list, the step stayed open on the walking map and every route went on over it. [V w566] bot51 failed g606,864,6 (1.23 m, a British mortar pit) once and stood at
its foot for the 6 minutes to the round's end, too near for a run-up; 14 of 235 stuck lines; 26 lines at such steps in w566, 0 - 8 in four rounds before.
[V w566] bot9 and bot49 stood 60 s and more in a hollow under a trench crossing (1225,852) with steps of 1.2 - 1.3 m all round, open and without a jump link: the ground heights
beside the borders (geo_walls.json 'fence_ground', nav.fgy) tell of those.
RULE [D] (switch geoshut): a jump that got nobody over, or a man stuck at the foot of the step with his target beyond it (once in STUCK_GAP_S per man), counts against the step; SHUT_N of
them with nobody over it in this round -> the step is a border for the rest of the round, if a walk of up to WAY_M round it exists (else it stays: the only way). The counts go to
jump_failed.json; a step with JUMP_FAIL_N and nobody over is shut from the start, and FADE is taken off each round, so that it is tried again after some rounds.
LEAKS (switch geoleak). [V w567, 412 of 537 rocking bot-seconds] a cell half trench floor, half bank (or with a dugout under the bank) lets the walking map climb a wall no man can: the distance table led from the trench floor
(74.2) at (1138,954) by (1138,953) up on the bank (76.4), bot35 pressed there 95 s, bot14 190 s at (1157,806); a border at one cell sends the next man to the next leak, and the tables of a round never heard of it.
RULE [D]: when a step is proven (SHUT_N failures) the cells the man can reach on HIS level within LEAK_R are walked through (a cell without a height of its own: as high as he came in, 3 in a row at most) and every open border to
ground LEAK_M or more above that level is a leak (no jump is offered there: he would only run against it) ('l' keys): all are shut together if he can still get to REACH_N cells; in a pit (Daisy_Wood (1157,806): steps of 0.8 - 1.0 m all round)
the lowest ones (LOW_M more at most) stay open and get a jump link, the others are shut. The tables are made anew (at most every REGRID_S), and they stay shut for 3 more rounds (LEAK_CNT, FADE).
Counters geoshut, geoshut_stuck, geoshut_only, geoleak, geoleak_pit; log GEOSHUT."""
import math, time
try: from brainlib.oneway import code as _lc   # s8t510 ONEWAY
except ImportError: from oneway import code as _lc   # (the map tools load the modules by themselves)
FBIT = {(1, 0): 1, (-1, 0): 2, (0, 1): 4, (0, -1): 8}   # nav.FBIT
SHUT_N, STUCK_GAP_S, WAY_M, FADE = 2, 3.0, 22, 0.34
RISE_M, FEET_M, RISE_MAX_M = 0.9, 0.6, 2.3   # (RISE_MAX_M: more is the ground over a tunnel) a step without a jump link: the next cell's ground this much higher, his feet this near his own cell's ground
ALONG, SIDE = (-0.8, 1.8), 0.9
LEAK_R, LEAK_M, LEAK_MAX_M, REACH_N, REGRID_S, LEAK_CNT, LOW_M, EXITS_N = 10, 0.75, 3.5, 6000, 60.0, 4.0, 0.08, 3
DIRS = {0: (0, 1), 2: (1, 0), 4: (0, -1), 6: (-1, 0)}
try:
    from . import switches as _sw510; ON = _sw510.flag("geoshut", True); LEAK_ON = _sw510.flag("geoleak", True)
except Exception: ON = LEAK_ON = True
def edge(key):
    """'g606,864,6' -> (low cell (606, 864), high cell (605, 864), the border as nav.set_fences takes it [605, 864, 0]); None = no such key"""
    try: x, z, d = (int(q) for q in str(key)[1:].split(",")); ux, uz = DIRS[d]
    except (ValueError, KeyError): return None
    if str(key)[:1] not in ("g", "l"): return None
    return (x, z), (x + ux, z + uz), [min(x, x + ux), min(z, z + uz), 0 if ux else 1]
def shut(nav, key):
    """the step becomes a border -> 'shut' / 'only' (no way round: it stays open) / None (nothing to do)"""
    e = edge(key)
    if e is None or nav is None: return None
    (ax, az), (bx, bz), f = e; ka, kb = nav._k(ax + 0.5, az + 0.5), nav._k(bx + 0.5, bz + 0.5)
    if ka is None or kb is None or nav.grid[ka] or nav.grid[kb] or tuple(f) in nav.__dict__.get("climb_edges", ()) or not nav.add_fence(f): return None   # climb_edges: climbout.py
    if nav.local_path(ax + 0.5, az + 0.5, bx + 0.5, bz + 0.5, margin=WAY_M) is not None or str(key)[:1] == "l" and reach(nav, ka): return "shut"
    nav.add_fence(f, False); return "only"
def failed(mv, key):
    """one more failure at step key is counted in mv.jstat"""
    if not ON or edge(key) is None: return
    st = mv.jstat.get(key) or [0, 0]; S = mv.__dict__.setdefault("geoshut", {})
    if key in S or st[0] or st[1] < SHUT_N: return
    r = S[key] = shut(getattr(mv.ctx, "nav", None), key); mv.ctx.inc("geoshut" if r == "shut" else "geoshut_only")
    if mv.ctx.rn("geoshut") + mv.ctx.rn("geoshut_only") <= 40: mv.ctx.log(f"GEOSHUT step {key}: {st[1]} failures, nobody over -> " + {"shut": "a border for this round", "only": "the only way within reach, stays open"}.get(r, "not on open ground"))
def reach(nav, k0, n_max=None, bad=()):
    """a man at cell k0 can walk to n_max cells (borders and links count) = he is not shut in; bad: links (or their sides, oneway.py) not to use"""
    n_max = REACH_N if n_max is None else n_max; w = nav.w; end = w * nav.h; g = nav.grid; F = nav.fdrop; seen = {k0}; Q = [k0]; L = {}; NB = [(oz * w + ox, bit) for (ox, oz), bit in FBIT.items() if not (ox and oz)]   # straight steps: the tables cut no closed corner
    for li, l in enumerate(getattr(nav, "links", None) or ()):   # both ways, as in nav.ladj
        if li in bad: continue
        for a, b in ((l[0], l[1]), (l[1], l[0])):
            if not bad or _lc(li, l, a) not in bad: L.setdefault(a, []).append(b)
    for q in Q:
        if len(Q) >= n_max: return True
        fd = F.get(q, 0)
        for o, bit in NB:
            e = q + o
            if 0 <= e < end and e not in seen and not g[e] and not fd & bit and abs(e % w - q % w) <= 1: seen.add(e); Q.append(e)
        for e in L.get(q, ()):
            if e not in seen: seen.add(e); Q.append(e)
    return len(Q) >= n_max
def leaks(nav, b, rise=None):
    """the open borders from the ground on the man's level up to ground he cannot step on -> ['l' keys]; rise {key: metres}"""
    k0 = nav._k(b["x"], b["z"]); g_ = getattr(nav, "swim_graph", None); G = g_() if g_ is not None else None
    if k0 is None or b.get("y") is None or nav.grid[k0]: return []
    w = nav.w; Y = nav.fgy; C = {}; seen = {k0: (b["y"] - 1.0, 0)}; Q = [k0]; x0, z0 = k0 % w, k0 // w; E = []
    for q in Q:
        f, n = seen[q]
        for d, (ox, oz) in DIRS.items():
            e = q + oz * w + ox
            if not (0 <= e < w * nav.h) or abs(e % w - x0) > LEAK_R or abs(e // w - z0) > LEAK_R or nav.grid[e] or nav.fdrop.get(q, 0) & FBIT[ox, oz]: continue
            y = Y.get(e)
            if y is None and G is not None:
                if e not in C: C[e] = nav._swim_floor(G, e)
                y = C[e]
            if y is None:
                if e not in seen and n < 3: seen[e] = (f, n + 1); Q.append(e)
            elif y - f >= LEAK_M:
                if y - f <= LEAK_MAX_M and n <= 1:   # (n > 1: that far on a slope may have led up)
                    E.append(f"l{nav.x0 + q % w},{nav.z0 + q // w},{d}")
                    if rise is not None: rise[E[-1]] = y - f
            elif e not in seen and f - y < LEAK_M: seen[e] = (y, 0); Q.append(e)
    return E
def level(mv, b, now):
    """a step near man b is proven: every leak of his level is shut -> number"""
    nav = getattr(mv.ctx, "nav", None)
    if not LEAK_ON or nav is None: return 0
    R = {}; K = [k for k in leaks(nav, b, R) if tuple(edge(k)[2]) not in nav.__dict__.get("climb_edges", ()) and nav.add_fence(edge(k)[2])]; low = []
    if K and not reach(nav, nav._k(b["x"], b["z"])):   # a pit: these steps are his only way out
        m = min(R[k] for k in K); low = sorted((k for k in K if R[k] <= m + LOW_M), key=R.get)
        for k in low: nav.add_fence(edge(k)[2], False)
        mv.ctx.inc("geoleak_pit"); K = [k for k in K if k not in low]
        if not reach(nav, nav._k(b["x"], b["z"])):
            for k in K: nav.add_fence(edge(k)[2], False)
            K = []
        have = mv.__dict__.setdefault("_geo_exits", set()); new = [k for k in low[:EXITS_N] if k not in have]; have.update(new)
        for k in new:
            (ax, az), (bx, bz), _ = edge(k); ux, uz = bx - ax, bz - az; q, p = nav._k(ax + 0.5, az + 0.5), nav._k(ax + 0.5 - ux, az + 0.5 - uz)
            back = 1.0 if p is not None and not nav.grid[p] and not nav.fdrop.get(q, 0) & FBIT[-ux, -uz] else 0.0   # room for a run-up
            mv.add_links([(ax + 0.5 - back * ux, az + 0.5 - back * uz, float(ux), float(uz), k)])
        if new: mv.ctx.log(f"GEOSHUT pit at ({b['x']:.0f},{b['y'] - 1.0:.1f},{b['z']:.0f}): the lowest steps out of it get a jump: " + " ".join(f"{k} {R[k]:.2f} m" for k in new))
    for k in K: mv.jstat[k] = [0, LEAK_CNT]; mv.__dict__.setdefault("geoshut", {})[k] = "shut"
    if K:
        mv.ctx.inc("geoleak", len(K)); mv.__dict__["_geo_regrid"] = True
        if mv.ctx.rn("geoleak") <= 200: mv.ctx.log(f"GEOSHUT {len(K)} leaks up from the ground at ({b['x']:.0f},{b['y'] - 1.0:.1f},{b['z']:.0f}) are borders: " + " ".join(K[:12]))
    return len(K)
def tables(mv, now):
    """the distance tables learn of the leaks"""
    nav = getattr(mv.ctx, "nav", None)
    if not mv.__dict__.get("_geo_regrid") or nav is None or now - mv.__dict__.get("_geo_regrid_t", -1e9) < REGRID_S or getattr(nav, "_cjob", None) is not None: return
    mv._geo_regrid = False; mv._geo_regrid_t = now; nav.grid_ver += 1; [nav.__dict__.pop(a, None) for a in ("_pf", "_pfjob")]; nav.regrid(why="leaks up from trenches", log=mv.ctx.log)
def step_at(nav, b, tx, tz):
    """the open step of RISE_M or more between a man's cell and the next one towards (tx, tz), from the known ground heights -> its key / None"""
    Y = getattr(nav, "fgy", None); k = nav._k(b["x"], b["z"]) if Y else None
    if k is None or b.get("y") is None or nav.grid[k]: return None
    y = Y.get(k); foot = b["y"] - 1.0; g_ = getattr(nav, "swim_graph", None); G = g_() if g_ is not None else None
    if y is None or abs(foot - y) > FEET_M:   # a cell half trench, half bank has no height of its own (bot14, Daisy_Wood (1157,806): 190 s in w567): his feet and the building map's floor beside him tell
        if G is None: return None
        y = foot
    L = math.hypot(tx - b["x"], tz - b["z"]); w = nav.w
    for c, d in sorted((-((tx - b["x"]) * u[0] + (tz - b["z"]) * u[1]) / L, d) for d, u in DIRS.items())[:2]:
        if c > -0.4: break
        u = DIRS[d]; e = nav._k(b["x"] + u[0], b["z"] + u[1])
        if e is None or nav.grid[e] or nav.fdrop.get(k, 0) & FBIT[u]: continue
        ye = Y.get(e)
        if ye is None and G is not None: ye = nav._swim_floor(G, e)
        if ye is not None and RISE_M <= ye - y <= RISE_MAX_M: return f"g{nav.x0 + k % w},{nav.z0 + k // w},{d}"
    return None
def stuck(mv, i, b, tx, tz, now):
    """a man on foot is stuck on his way to (tx, tz): at the foot of such a step? -> its key"""
    if not ON: return None
    tables(mv, now); L = math.hypot(tx - b["x"], tz - b["z"])
    if L < 1e-6: return None
    from .move import JUMP_CELL_M
    cx, cz = int(b["x"] // JUMP_CELL_M), int(b["z"] // JUMP_CELL_M); nav = getattr(mv.ctx, "nav", None); at = step_at(nav, b, tx, tz) if nav is not None else None
    if at is not None: return _count(mv, i, at, now, b)
    for ox in (-1, 0, 1):
        for oz in (-1, 0, 1):
            for x0, z0, ux, uz, _, key in mv.jumps.get((cx + ox, cz + oz), ()):
                if str(key)[:1] != "g": continue
                dx, dz = b["x"] - x0, b["z"] - z0
                if not ALONG[0] <= dx * ux + dz * uz <= ALONG[1] or abs(dx * uz - dz * ux) > SIDE or (tx - b["x"]) * ux + (tz - b["z"]) * uz <= 0.4 * L: continue
                return _count(mv, i, key, now, b)
    return None
def _count(mv, i, key, now, b):
    T = mv.__dict__.setdefault("_geostuck", {})
    if now - T.get(i, -1e9) >= STUCK_GAP_S: T[i] = now; mv.jstat.setdefault(key, [0, 0])[1] += 1; mv.ctx.inc("geoshut_stuck"); was = key in mv.__dict__.get("geoshut", {}); failed(mv, key); (None if was or key not in mv.geoshut else level(mv, b, now))
    return key
def at_start(nav, lvl, log, budget_s=0.8):
    """the steps that failed in earlier rounds -> number shut"""
    if not ON: return 0
    from . import navrules
    t0 = time.time(); n = o = 0; K = sorted(k for k in navrules.jump_failed(lvl) if edge(k))
    for k in K:
        if time.time() - t0 > budget_s: break
        r = shut(nav, k); n += r == "shut"; o += r == "only"
    if K: log(f"GEOSHUT {n} steps nobody got up in earlier rounds are borders, {o} stay open as the only way ({len(K)} on the list)")
    return n
def fade(L, tried):
    """jump_failed.json at a round's end: a shut step nobody tried comes nearer to its next trial"""
    if not ON: return
    from .navrules import JUMP_FAIL_N
    for k, v in L.items():
        if k not in tried and edge(k) and v[0] == 0 and v[1] >= JUMP_FAIL_N: v[1] = round(min(v[1], JUMP_FAIL_N + 1.0) - FADE, 2)
