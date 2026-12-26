"""s8t500 LEDGEOUT: the way out of a building without an exit - off an open ledge (switch ledgeout, 0 = off).
FACTS [V 5 Broodseinde rounds + nav_bld.bin]: German_HQ_Spawn6 (1308,75,820) lies inside a bunker whose piece of the building map (2680 nodes, two floors) has no 'entry' node: its only
way out is the upper floor's south-east corner, 1.0 m over the open ground beside it, and tools/worldnav.py joins steps only. 'NAV3D PRE no path', after 4 s the walking map, whose way
starts on the other side of the bunker's back wall: bot11 pushed against it from the first to the last second of a round, one or two men in 3 of 5 rounds. The same piece-without-exit
under a soldier spawn on ground the walking map has closed: Fall Weiss (two spawns), Wake (alliesSpawnPoint_southbase_3).
RULE [D]: when a man has found no way out on the building map and his piece has no exit node at all, its rim nodes from which reachable open ground lies within a metre, at most DROP_M
lower and with nothing in the way at their own level, become exits (flag 2). Once per piece; the walking map takes over there and he walks off."""
import collections
from . import switches as _sw
LEDGEOUT_ON = _sw.flag("ledgeout", True)
DROP_M, UP_M, PIECE_N = 3.0, 0.45, 40000   # [D] a fall of 3 m costs a man nothing
TERRAIN, EXIT, TIGHT = 1, 2, 32            # navgraph flags


def piece(pg, s, cap=PIECE_N):
    """the nodes joined to s, or None: more than cap"""
    P = {s}; q = collections.deque([s])
    while q:
        for w in pg.nbrs(q.popleft()):
            if w not in P:
                P.add(w); q.append(w)
                if len(P) > cap: return None
    return P


def ledges(pg, nav, ground, P, reach):
    """rim nodes of piece P a man can walk off onto open ground (reach(cell) = that ground leads somewhere) -> [(node, drop)]"""
    out = []
    for k in P:
        if pg.flags[k] & TIGHT: continue
        x, y, z = pg.p(k); c = nav.open_k(x, z, 1)
        if c is None or not reach(c): continue
        h = ground(nav.x0 + c % nav.w + 0.5, nav.z0 + c // nav.w + 0.5)
        if h is not None and -UP_M <= y - h <= DROP_M: out.append((k, y - h))
    return out


def open_piece(pg, nav, ground, s, reach):
    """marks the ledges of s's piece as exits -> (number marked, nodes in the piece, lowest drop), or None: nothing to do (it has an exit, is too big, or no such ledge)"""
    P = piece(pg, s)
    if P is None or any(pg.flags[k] & EXIT for k in P): return None
    L = ledges(pg, nav, ground, P, reach)
    if not L: return None
    if not isinstance(pg.flags, bytearray): pg.flags = bytearray(pg.flags)
    for k, _ in L: pg.flags[k] |= EXIT
    return len(L), len(P), min(d for _, d in L)
