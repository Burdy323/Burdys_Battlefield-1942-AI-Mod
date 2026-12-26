"""s8t510 APARTWAY (switch apartway): a man in a trench that only a door, a tunnel or a jump leads out of does not call a place in the open 'unreachable'.
FACT [V Broodseinde, server round w570]: bot39 stood in the trench (988,741) - (988,762), 19 window positions of Thames_Farm (42 m off as the crow flies, 338 m on foot through link 488) one after the other: the search
(nav.path_to) and the table of a single place (nav.point_field) know no links, so his trench had no value in it, waypoint_f took the nearest cell that had one - behind the trench wall, 3.8 m east -, he was stuck 43 times, and
every position was marked bad for the whole team and the whole round (126 marks in w570).
RULE [D]: the place lies on the big connected ground (MAIN_F of the open cells or more), his own open cell has no value -> it is he who is apart: the place stays good, he gives his squad position up for a while
(bf42brain hold_unreach, as after 'no walking route') and travels to the point by the walking tables, which lead through the links.
Counters bwalk_apart, hold_apart; log HOLDAPART."""
MAIN_F = 0.2   # [D]
try:
    from . import switches as _sw; ON = _sw.flag("apartway", True)
except Exception: ON = True


def big(nav, k, f):
    """place k's table f covers the big connected ground (kept per place and map state)"""
    c = nav.__dict__.setdefault("_aw_big", {}); key = (k, getattr(nav, "grid_ver", 0)); r = c.get(key)
    if r is None:
        r = c[key] = len(f) - f.count(65535) >= MAIN_F * bytes(nav.grid).count(0)
    return r


def apart(nav, k, x, z):
    """the man at (x, z) and place k -> True: he is the one cut off, False: not so, None: the table is not ready yet"""
    if not ON: return False
    c = nav._k(x, z)
    if c is None or nav.grid[c]: return False   # (closed ground: wayout.py)
    f = nav.point_field(k)
    if f is None: return None
    return f[c] == 65535 and big(nav, k, f)
