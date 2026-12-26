"""s8t457 DECKTIGHT (USER 2026-12-17 FH Tarawa: 'bots getting stuck on objects on the LCT5'). FACTS [V bf42brain.log 17:54:51-17:57:28 + the LCT_MK5 meshes]:
men stood still at ship-local (2.9,-12.6), (2.7,-13.3), (-2.7,-13.3), (3.4,-16.6) on the LCT's stern - beside the two 20 mm guns (pedestal 0.52 x 0.46 m at
(+-3.2,-13.27), shield and gun body 1.0-1.8 m over the deck from z -14.32 to -11.45), a locker and a post; the deck graph has nodes on the pedestal's edge and
under the gun body: a node needs headroom on its centre line only and a link only a free centre ray at +0.4 / +0.9 / +1.4 m (the ray along z -13.0 passes 4 cm
north of the pedestal, the one from (2.5,-14.5) to (4.0,-14.0) 1 cm behind the gun) - a man is 0.6 m wide.
RULE [D] (switch decktight, map build; 0 = no flag): a deck node is TIGHT (flag 32 in deck_<tpl>.bin) when something stands within DT_R of its centre line on
two opposite sides (rays DT_R long in 8 directions at DT_H over the floor; blocked in direction k and in one at least 135 degrees from it) - a pinch a body does
not pass, or the inside of a thin object. A wall, rail or object on ONE side is no pinch (he walks beside it; the brain's clearance cost keeps him off it).
The brain (naval DECKTIGHT) prices tight nodes so a path uses them only when there is no other, and follows cramped paths node by node."""
import numpy as np
DT_R, DT_H = 0.45, (0.5, 1.0, 1.5)   # [D] half a man + 0.15 m; knee / belt / head
# s8t457 part 2 DECKTOUCH (USER 2026-12-17 19:40 round: 'On the LCT5, the bots were still clipping on the MG'). FACT [V bf42brain.log 19:44:41 'DECKBLOCK bot49 LCT_MK5: moved 0.07 m
# in 2.5 s at local (-2.8,3.0,-13.7) heading to (-4.0,-13.5)', LCT_MK5 meshes]: the path ran along the port 20 mm gun's pedestal (x -3.46..-2.94, z -13.5..-13.04) 0.1-0.2 m off its edge;
# the node at (-3.5,-13.5) lies 0.04 m from it and was not 'tight' (open on its other side). RULE [D]: a node with anything within DT_TOUCH_M of its centre line (any of the 8 rays,
# any of the 3 heights) also gets flag 32 - a body there touches it. Price, not a wall: a path still uses such nodes where there is no other way (ladders, narrow places).
DT_TOUCH_M = 0.35   # [D] a soldier's half width + 0.05 m
_D8 = [(1.0, 0.0), (0.7071, 0.7071), (0.0, 1.0), (-0.7071, 0.7071), (-1.0, 0.0), (-0.7071, -0.7071), (0.0, -1.0), (0.7071, -0.7071)]
def near_walls(n, E):
    """nodes with fewer than 8 deck links and their neighbours: the only ones tested (open deck has nothing within DT_R - a carrier's 78k nodes would take minutes)"""
    deg = np.array([len(E.get(i, ())) for i in range(n)]); m = deg < 8
    for a in np.flatnonzero(deg < 8):
        for b in E.get(int(a), ()): m[b] = True
    return m
def tight_nodes(N, Z, r=DT_R, hs=DT_H, sel=None, touch=0.0):
    """N (n, 3) ship-local floor points, Z = worldnav.Zone of the ship, sel = mask of the nodes to test (None = all) -> bool mask of the tight nodes"""
    n = len(N); out = np.zeros(n, bool)
    if not n: return out
    for i in (range(n) if sel is None else np.flatnonzero(sel)):
        x, y, z = (float(v) for v in N[i])
        try: ks = Z.cand(x - r, z - r, x + r, z + r)
        except Exception: ks = (0,)
        if not len(ks): continue
        m = 0
        for h in hs:
            p0 = np.array([x, y + h, z])
            for k, (dx, dz) in enumerate(_D8):
                if not (m >> k) & 1 and Z.blocked(p0, p0 + np.array([dx * r, 0.0, dz * r])):
                    m |= 1 << k
                    if touch > 0.0 and Z.blocked(p0, p0 + np.array([dx * touch, 0.0, dz * touch])): out[i] = True   # s8t457 DECKTOUCH
        if not m: continue
        for k in range(8):
            if (m >> k) & 1 and ((m >> ((k + 4) % 8)) & 1 or (m >> ((k + 3) % 8)) & 1 or (m >> ((k + 5) % 8)) & 1): out[i] = True; break
    return out
