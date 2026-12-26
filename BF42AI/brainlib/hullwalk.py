"""v59z150 WALK ROUND THE HULL WHEN BOARDING (USER 2026-11-21: 'in FH and BF1942 - bots clip on the tail of the plane or wings or front of the plane
when attempting to board a plane, and take a little bit to dislodge themselves to board said vehicle. This also applies to other vehicles').
FACTS [V FH Fall Weiss log 00:47:31-54]: bot20 walking to the Ju87B at (780,223): 'STUCK bot20: moved 0.02 m in 1.5 s' at (779.9,216.5), 4 m from
its approach point, 'pathmap blocked ahead 00000' (the walking map is clear - vehicles are not on it), chest probe hit an object 0.2 m ahead;
two side-steps and two BOARDALT moves, in after 23 s from 90 m; the approach point of a plane is its entry moved 'back' metres rearward
= on the fuselage between the wing and the tail [V crew.entry_point; vehicles_FH.json Ju87B entry (0,0,-0.5) radius 6.6, tail parts z -5.9].
11 BOARDALT on the Opel Blitz this round (stuck near the approach point at its tail board).
RULE [D]: the hull is a set of boxes in the vehicle's own frame (x right, z forward): its 'footprint' from the vehicle data when there is one;
for planes from the physics parts (main wing panels -> wing box, tail parts -> tailplane box, nose / engine to tail -> fuselage box); else a
default box. A boarding walk near the vehicle goes from corner to corner of the boxes (inflated by a soldier's radius) when the straight line
crosses one, and an approach point inside a box moves out to the nearest edge."""
import math
from . import switches as _sw

SOLDIER_R = 0.6            # [D] body radius + margin (m)
DEF_HALF_W, DEF_HALF_L = 1.3, 3.0   # [D] a vehicle without footprint data
FUS_HALF_W = 0.9           # [D] fuselage half width
WING_TIP_EXTRA, WING_CHORD_BACK, WING_CHORD_FWD = 0.8, 1.4, 1.2   # [D] tip beyond the outer control surface; chord around the wing parts
TAIL_EXTRA_W, TAIL_BACK, TAIL_FWD = 1.0, 1.0, 1.0   # [D] tailplane beyond its control surfaces
PLANE_VTS = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")
_cache = {}
# s8t488 BOATHULL (USER 2026-12-21): the mod's data now holds every boat's own hull ('hull_box', tools/vehsize.py); the walk / swim round a landing-craft-type boat used
# the Lcvp's 3.4 x 11 m or the default 2.6 x 6 m for all of them - a raft is 1.4 x 3, an Elco PT boat 5.7 x 18, a Daihatsu 3.6 x 14. Not for a boat over BOAT_MAX_L (an
# LCT: men walk its deck, its own rules) nor one of the Lcvp's size (its hold lines are measured). Switch boathull
BOATHULL_ON = _sw.flag("boathull", True)
BOAT_MAX_L, BOAT_SAME_M = 24.0, 0.6
def boat_box(d, lcvp=(-1.7, 1.7, -5.5, 5.5)):
    """(x0, x1, z0, z1) of a small boat's own hull, None = keep the old box"""
    hb = (d or {}).get("hull_box")
    if not BOATHULL_ON or not hb or d.get("vtype") != "VTLcvp" or hb[3] - hb[2] > BOAT_MAX_L or all(abs(a - b) <= BOAT_SAME_M for a, b in zip(hb, lcvp)): return None
    return tuple(float(q) for q in hb[:4])

def boxes(d, vtype):
    """-> list of (xmin, xmax, zmin, zmax) in the vehicle frame, NOT inflated"""
    k = (d.get("name") or "").lower() + "|" + str(vtype)
    if k in _cache: return _cache[k]
    out = []
    fp = d.get("footprint")
    ph = d.get("phys") or {}
    if vtype in PLANE_VTS and ph.get("wings"):
        parts = [w.get("pos") for w in ph.get("wings") or [] if w.get("pos")]
        eng = [e.get("pos") for e in ph.get("engines") or [] if e.get("pos")]
        tail_z = min(p[2] for p in parts)
        tail = [p for p in parts if p[2] <= tail_z + 1.5]
        main = [p for p in parts if p[2] > tail_z + 2.5 and abs(p[0]) > 1.0]
        nose_z = max([p[2] for p in parts] + [p[2] for p in eng if abs(p[0]) < 1.5] + [0.0]) + 0.8
        if not [p for p in eng if abs(p[0]) < 1.5]: nose_z = max(nose_z, max([p[2] for p in eng] + [0.0]) + 1.5)
        out.append((-FUS_HALF_W, FUS_HALF_W, tail_z - TAIL_BACK, nose_z))
        if main:
            sx = max(abs(p[0]) for p in main) + WING_TIP_EXTRA
            z0 = min(p[2] for p in main) - WING_CHORD_BACK; z1 = max(p[2] for p in main) + WING_CHORD_FWD
            we = [p for p in eng if abs(p[0]) >= 1.5]
            if we: z1 = max(z1, max(p[2] for p in we) + 1.0); sx = max(sx, max(abs(p[0]) for p in we) + 1.0)
            out.append((-sx, sx, z0, z1))
        if tail:
            tx = max([abs(p[0]) for p in tail] + [0.0]) + TAIL_EXTRA_W
            out.append((-tx, tx, tail_z - TAIL_BACK, tail_z + TAIL_FWD))
    elif fp and len(fp) == 4:
        out.append((float(fp[0]), float(fp[1]), float(fp[2]), float(fp[3])))
    elif boat_box(d): out.append(boat_box(d))
    else:
        out.append((-DEF_HALF_W, DEF_HALF_W, -DEF_HALF_L, DEF_HALF_L))
    _cache[k] = out
    return out

def _infl(bs, r=SOLDIER_R): return [(a - r, b + r, c - r, d + r) for a, b, c, d in bs]
def _inside(p, bx, eps=1e-3): return bx[0] + eps < p[0] < bx[1] - eps and bx[2] + eps < p[1] < bx[3] - eps

def _seg_hits(p, q, bx):
    """the open segment p-q passes through the interior of box bx (Liang-Barsky on a box shrunk by 1 cm)"""
    x0, x1, z0, z1 = bx[0] + 0.01, bx[1] - 0.01, bx[2] + 0.01, bx[3] - 0.01
    dx, dz = q[0] - p[0], q[1] - p[1]; t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dz, p[1] - z0), (dz, z1 - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0: return False
            continue
        r = qq / pp
        if pp < 0: t0 = max(t0, r)
        else: t1 = min(t1, r)
        if t0 > t1: return False
    return t1 - t0 > 1e-6

class Frame:
    """world <-> vehicle frame (x right, z forward) - the transform of crew.entry_point"""
    def __init__(self, v):
        n = math.hypot(v["fx"], v["fz"]) or 1.0; self.fx, self.fz = v["fx"] / n, v["fz"] / n; self.rx, self.rz = self.fz, -self.fx; self.x, self.z = v["x"], v["z"]
    def loc(self, p): dx, dz = p[0] - self.x, p[1] - self.z; return (dx * self.rx + dz * self.rz, dx * self.fx + dz * self.fz)
    def wld(self, q): return (self.x + self.rx * q[0] + self.fx * q[1], self.z + self.rz * q[0] + self.fz * q[1])

PUSH_NEAR_M = 3.0          # [D] candidate edge points within this of the goal: the one on the walker's side wins

def push_out(bs, g, s=None):
    """local goal g inside an inflated box -> a point just outside every box near it (None when g is outside all): of the candidates within
    PUSH_NEAR_M of g the one nearest the walker s (its side of the hull), else the one nearest g"""
    B = _infl(bs)
    if not any(_inside(g, b) for b in B): return None
    cs = []
    for b in B: cs += [(b[0] - 0.05, g[1]), (b[1] + 0.05, g[1]), (g[0], b[2] - 0.05), (g[0], b[3] + 0.05)]   # straight out first
    cs = [c for c in cs if not any(_inside(c, b) for b in B)]
    if not cs:
        for b in B: cs += [(b[0] - 0.05, b[2] - 0.05), (b[1] + 0.05, b[2] - 0.05), (b[0] - 0.05, b[3] + 0.05), (b[1] + 0.05, b[3] + 0.05)]
        cs = [c for c in cs if not any(_inside(c, b) for b in B)]
    if not cs: return None
    nr = [c for c in cs if math.hypot(c[0] - g[0], c[1] - g[1]) <= PUSH_NEAR_M]
    if nr and s is not None: return min(nr, key=lambda c: math.hypot(c[0] - s[0], c[1] - s[1]))
    return min(cs, key=lambda c: math.hypot(c[0] - g[0], c[1] - g[1]))

REACH_STEP_M = 0.5        # [D] v59z161: spacing of the candidate points along the hull box edges (reach_point)

def reach_point(bs, ents, s):
    """v59z161: a point just outside every inflated box from which one of the entries is in reach -> the one nearest the walker s, or None.
    ents = [(x, z, reach)] local, reach = how far on the ground the game's 3D entry rule still takes (crew.reach_ents)."""
    B = _infl(bs); cs = []
    for b in B:
        x0, x1, z0, z1 = b[0] - 0.05, b[1] + 0.05, b[2] - 0.05, b[3] + 0.05
        nx = max(1, int((x1 - x0) / REACH_STEP_M)); nz = max(1, int((z1 - z0) / REACH_STEP_M))
        cs += [(x0 + (x1 - x0) * k / nx, z) for k in range(nx + 1) for z in (z0, z1)]
        cs += [(x, z0 + (z1 - z0) * k / nz) for k in range(nz + 1) for x in (x0, x1)]
    cs = [c for c in cs if not any(_inside(c, b) for b in B) and any(math.hypot(c[0] - e[0], c[1] - e[1]) <= e[2] for e in ents)]
    if not cs: return None
    return min(cs, key=lambda c: math.hypot(c[0] - s[0], c[1] - s[1]))

def route(bs, s, g, clear=None):
    """local start s, local goal g -> list of local points (corners ..., g) round the inflated boxes, or None when the straight line is free
    (or no way round). clear(p, q) -> False drops an edge (walking-map obstacles, world test supplied by the caller)."""
    B = _infl(bs)
    if not any(_seg_hits(s, g, b) for b in B): return None
    nodes = [s, g]
    for b in B:
        for c in ((b[0] - 0.05, b[2] - 0.05), (b[1] + 0.05, b[2] - 0.05), (b[1] + 0.05, b[3] + 0.05), (b[0] - 0.05, b[3] + 0.05)):
            if not any(_inside(c, bb) for bb in B): nodes.append(c)
    n = len(nodes); INF = 1e18; dist = [INF] * n; prev = [-1] * n; dist[0] = 0.0; done = [False] * n
    def ok(i, j):
        p, q = nodes[i], nodes[j]
        if any(_seg_hits(p, q, b) for b in B): return False
        return clear is None or clear(p, q)
    for _ in range(n):
        u = min((k for k in range(n) if not done[k]), key=lambda k: dist[k], default=None)
        if u is None or dist[u] >= INF: break
        done[u] = True
        if u == 1: break
        for k in range(n):
            if done[k] or k == u: continue
            w = math.hypot(nodes[k][0] - nodes[u][0], nodes[k][1] - nodes[u][1])
            if dist[u] + w < dist[k] and ok(u, k): dist[k] = dist[u] + w; prev[k] = u
    if dist[1] >= INF: return None
    out = []; k = 1
    while k != 0: out.append(nodes[k]); k = prev[k]
    return out[::-1]
