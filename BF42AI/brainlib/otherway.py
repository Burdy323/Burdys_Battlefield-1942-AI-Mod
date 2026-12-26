"""s8t509 OTHERWAY (switch otherway): the street leg of a building walk (bf42brain.bwalk) whose door no ground route reaches.
FACT [V w560, Broodseinde]: 'stood 20 s on the building-map walk' ended 25 gun walks of one round (gun 11 7 x, gun 12 5 x); bwalk_field, the steps without a route, 74986 (Amiens 0-479). bwalk aimed at the street door of
the gun's trench, whose open cell lies in a closed pocket; open ground with a normal route (22 points from bot53's place) lies 1.4 m from the gun. He stood until the clock ran out, the next man did the same.
RULE [D]: no route and no room to leave: once per walk the target becomes the open cell nearest the goal (NEAR_M, at the goal's height within DY_M) that is no closed pocket (more than POCKET_N cells, or his own); from
there the building map leads on as before. Still no route for NOWAY_S: the walk ends (a gun walk as a stall: the man is freed, the gun not marked as broken).
FACT 2 [V w562, scratch noway3.py / doors.py, the live map's fences loaded]: guns 6, 9, 11, 12, 14 stand in trenches no known entrance leads into (0 exits of their piece on ground the men reach); one man after the other walked there. RULE 2: when
the man himself stands on ground that leads to the points, the fault is the goal's ('goal'): his team sends nobody there for gunuse.NOROUTE_TEAM_S; a man in a closed pocket ('man') only ends his own walk."""
import math
try:
    from .switches import flag as _f
except ImportError:
    from switches import flag as _f
ON = _f("otherway", True)
try: from .nav import FBIT
except ImportError: from nav import FBIT
NEAR_M, DY_M, POCKET_N, NOWAY_S, GAP_S = 7, 2.5, 400, 4.0, 1.0


def pocket(nav, k, n=POCKET_N):
    """the cells of the closed pocket k lies in, None = open ground (more than n cells)"""
    g, w, m = nav.grid, nav.w, len(nav.grid); seen = {k}; st = [k]; fd = getattr(nav, "fdrop", None) or {}; B = ((1, FBIT[(1, 0)]), (-1, FBIT[(-1, 0)]), (w, FBIT[(0, 1)]), (-w, FBIT[(0, -1)]))
    while st:
        c = st.pop(); f = fd.get(c, 0) if fd else 0
        for o, bit in B:
            q = c + o
            if 0 <= q < m and q not in seen and not g[q] and not f & bit:
                seen.add(q); st.append(q)
                if len(seen) > n: return None
    return seen


def cell(nav, x, z, goal, no=None):
    """the open cell nearest the goal (x, y, z) that a man at (x, z) can be led to; no = the cell that has no route"""
    me = nav.open_k(x, z, 1); hg = getattr(nav, "wi_hgt", None); c = []; shut = set()
    for ox in range(-NEAR_M, NEAR_M + 1):
        for oz in range(-NEAR_M, NEAR_M + 1):
            k = nav._k(goal[0] + ox, goal[2] + oz)
            if k is None or nav.grid[k] or k == no: continue
            px, pz = nav.x0 + k % nav.w + 0.5, nav.z0 + k // nav.w + 0.5; d = math.hypot(px - goal[0], pz - goal[2])
            if d > NEAR_M: continue
            y = hg(px, pz) if hg is not None else None
            if y is None or abs(y - goal[1]) <= DY_M: c.append((d, k))
    for d, k in sorted(c):
        if k in shut: continue
        p = pocket(nav, k)
        if p is None or me in p: return k
        shut |= p
    return None


def step(nav, st, x, z, goal, now, ctx):
    """a step without a route: -> "again" (new target, plan again), "end" (give the walk up), None (as before)"""
    if not ON: return None
    if "ow" not in st:
        k = st["ow"] = cell(nav, x, z, goal, st.get("k"))
        if k is not None:
            for a in ("door", "porch", "porch_t0", "porch_ph", "pk", "pp", "wi"): st.pop(a, None)
            st["k"] = k; ctx.inc("otherway"); return "again"
        ctx.inc("otherway_none")
    t = st.get("now_t")
    if t is None or now - t[1] > GAP_S: st["now_t"] = [now, now]; return None
    t[1] = now
    if now - t[0] <= NOWAY_S: return None
    me = nav.open_k(x, z, 1); F = getattr(nav, "field", None) or {}
    st["noway"] = "goal" if me is not None and (any(v[me] != 65535 for v in F.values()) if F else pocket(nav, me) is None) else "man"
    ctx.inc("otherway_end_" + st["noway"]); return "end"
