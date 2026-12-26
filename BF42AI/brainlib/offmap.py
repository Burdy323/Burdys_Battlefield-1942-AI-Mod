"""s8t498 OFFMAPROUND: a man outside the walking map who gets nowhere on the straight way back walks round what stops him.
FACTS [V bf42brain.log FH Crete server round 12-22, bot28 04:24:38-04:33]: a paratrooper came down in the sea, swam ashore at (1476,1016), 164 m outside the walking map, and pressed against one spot for
eight minutes: the walk back (bf42brain._offmap_walk, v59z90) sends 'mv' straight at the nearest land cell of the map and knows no obstacle; none of the walking helpers (move.py) works without a map.
RULE [D] (switch offmapround): less than STEP_M in CHECK_S -> one of TURNS degrees off the straight line for LEG_S, with a jump at its start, then straight on again; a leg that gets nowhere in SHUT_S -> the
next of TURNS at once. A leg that moved is tried first the next time. Counter offmap_round."""
import math
from . import switches as _sw

try: ON = _sw.flag("offmapround", True)
except Exception: ON = True
CHECK_S, STEP_M, LEG_S, SHUT_S = 4.0, 1.5, 6.0, 2.5
TURNS = (45.0, -45.0, 90.0, -90.0, 135.0, -135.0)
LEG_M = 20.0


def way(st, sol, x, z, land, now):
    """st = the man's record (kept between calls) -> (x, z, jump): where he walks now"""
    if not ON: return land[0], land[1], False
    if st.get("sol") != sol: st.clear(); st.update(sol=sol, t=now, x=x, z=z, n=0, leg=None)
    leg = st["leg"]; turn = False
    if leg is not None:
        if now - leg[1] >= SHUT_S and math.hypot(x - leg[2], z - leg[3]) < STEP_M: st["n"] += 1; turn = True        # that way is shut too
        elif now - leg[1] >= LEG_S: st["leg"] = leg = None; st.update(t=now, x=x, z=z)                             # over: straight on again
    elif now - st["t"] >= CHECK_S:
        turn = math.hypot(x - st["x"], z - st["z"]) < STEP_M; st.update(t=now, x=x, z=z)
    if turn: st["leg"] = leg = (math.atan2(land[0] - x, land[1] - z) + math.radians(TURNS[st["n"] % len(TURNS)]), now, x, z)
    if leg is None: return land[0], land[1], False
    return x + LEG_M * math.sin(leg[0]), z + LEG_M * math.cos(leg[0]), turn
