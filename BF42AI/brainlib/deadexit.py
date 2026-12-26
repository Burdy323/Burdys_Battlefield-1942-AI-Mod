"""s8t500 DEADEXIT - exits of the building map that lead nowhere.

FACT [V bf42brain.log 2026-12-22 13:56-14:08, Broodseinde (964,996), 240 bot-s stuck of 568 on foot; scratchpad deadexit.py]: the trenches are one
piece of the building map (253378 nodes), the walking map has a closed box of 36 cells in them at a joint of two trench pieces. The way out of the
trench is the nearest node with the exit mark (navgraph.to_exit), and the terrain nodes in that box carry it: 'PRE EXIT 16 nodes -> 1 points', the man
is handed to the walking map after 4 m, presses on the 2 m wall between him and his goal, counts as 'in the building' again, and so on (bot31 three
times in 30 s; 9 of 18 such flips of the round were here). Exits whose ground leads to no control point: Broodseinde 2097 of 114120 in 54 places,
Amiens 782 of 47504 in 15; Fall Weiss and Stalingrad none.
NOW: (1) such an exit loses its mark when his piece has another way out (apply; a cluster with no other way out keeps it - as before); (2) nav3d.active
does not hand a man over to the walking map on such ground, and takes one who stands there (dead_cell), while the building map has a way on.
Switch deadexit 0 = as before. tests/test_deadexit.py.
"""
import time

from . import switches as _sw

DEADEXIT_ON = _sw.flag("deadexit", True)
DEAD_MS = 2.0         # [D] a repeat after the start takes this long a loop
LOW_DY = 1.0          # [D] this far below the ground of a cell = not on that ground
EXIT = 2              # navgraph flag: terrain node, the walking map takes over there


def _leads(pg, nav, reach, i, memo):
    """does the ground of exit node i - its own cell or, when that is shut, the nearest open one within 1 m - lead to a control point? None = no open ground there"""
    x, _, z = pg.p(i); c = nav._k(x, z)
    if c is None: return None
    if nav.grid[c]:
        c = nav.open_k(x, z, 1)
        if c is None: return None
    g = getattr(nav, "fgy", None)
    if g and g.get(c, -1e9) - LOW_DY > pg.p(i)[1]: return False   # the walking map means the ground above him there (a plank over the trench, the far half of a cut cell)
    r = memo.get(c)
    if r is None: r = memo[c] = bool(reach(c))
    return r


def lead_nowhere(pg, nav, reach):
    """the exit nodes on open ground with no way to a control point"""
    memo = {}; return [i for i, f in enumerate(pg.flags) if f & EXIT and _leads(pg, nav, reach, i, memo) is False]


def clusters(pg, nodes):
    left = set(nodes); out = []
    while left:
        q = [left.pop()]; i = 0
        while i < len(q):
            for w in pg.nbrs(q[i]):
                if w in left: left.remove(w); q.append(w)
            i += 1
        out.append(q)
    return out


def steps(pg, nav, reach):
    """generator (it stops every few exits, so the caller can spread it over many loops): takes the exit mark off exits that lead nowhere, gives it back to
    those taken off earlier whose ground leads on again -> (taken off, places, kept because there is no other way out, given back) or None: nothing to do.
    s8t500, second part: the walls of the map build (switch fences), doors and self-audit cells come into the walking fields only seconds after the brain's
    start (nav.fields_ver) - asked once at the start, the rule took off 2689 of Broodseinde's 4463"""
    memo = {}; off = getattr(pg, "dead_off", None) or set(); D = []; back = []
    for i in range(len(pg.flags)):
        if i % 4096 == 0: yield
        if not pg.flags[i] & EXIT and i not in off: continue
        r = _leads(pg, nav, reach, i, memo)
        if len(memo) % 64 == 0: yield
        if r is False: D.append(i)
        elif i in off: back.append(i)
    if not D and not back: pg.dead_off = set(); pg.dead_kept = set(); return None
    if not isinstance(pg.flags, bytearray): pg.flags = bytearray(pg.flags)
    for k in back: pg.flags[k] |= EXIT
    for k in D: pg.flags[k] &= ~EXIT & 255
    pg.dead_off = set(D); C = clusters(pg, D); keep = []
    for c in C:
        yield
        if pg.to_exit(c[0]) is None: keep.append(c)
    for c in keep:
        for k in c: pg.flags[k] |= EXIT
        pg.dead_off.difference_update(c)
    pg.dead_kept = {k for c in keep for k in c}; n = sum(map(len, keep))
    return len(D) - n, len(C) - len(keep), n, len(back)


def apply(pg, nav, reach):
    """steps() in one go -> (taken off, places, kept because there is no other way out, ms) or None: nothing to do"""
    t = time.time(); g = steps(pg, nav, reach)
    while True:
        try: next(g)
        except StopIteration as e: r = e.value; break
    return None if r is None or not (r[0] or r[2]) else r[:3] + (1000.0 * (time.time() - t),)


def dead_cell(pg, nav, reach, s, c, memo, low=False):
    """walking-map cell c (open) leads nowhere - or he stands below its ground (low) - but the building map has a way on from node s (one search per cell)"""
    r = memo.get((c, low))
    if r is None:
        if not low and reach(c): return False
        p = pg.to_exit(s); r = memo[c, low] = bool(p) and p[-1] not in getattr(pg, "dead_kept", ())
    return r
