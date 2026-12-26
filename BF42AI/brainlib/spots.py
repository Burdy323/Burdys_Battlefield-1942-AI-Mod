"""v48n (step 4, USER 2026-10-30: bots use buildings by a TACTICAL SPOT SCORE on every storey, incl. firing out of windows).
Reader for Maps/<level>/spots.bin (tools/spotgen.py, from the level's own collision meshes; checks vs in-game sweeps: window torso-crouch
0.32 vs 0.31, walls 0.32 / 0.46 / 0.33 exact) - stdlib only.
Per spot (a standing node of nav_bld.bin): free distance in NB bearings at HEIGHTS = eye stand 1.65 / torso stand 1.30 / eye crouch 1.12 /
torso crouch 0.77 above the floor (crouch eye [U], see spotgen.py).
best(): window spot toward a threat bearing = eyes see >= VIEW_M over the threat sector +-1 AND torso covered <= COVER_M in the threat sector. [D]"""
import array, math, os, struct, zlib

VIEW_M = 15.0        # [D] eyes must see this far toward the threat (sector and both neighbours)
COVER_M = 1.5        # [D] torso blocked within this distance toward the threat = covered
SPACING_M = 1.5      # [D] v59z81 (USER 2026-11-12: bunker windows 'are wide enough ... to fit multiple bots'): 4.0 -> 1.5 m between bots at windows (3D)
STOREY_CROWD_M, STOREY_DY_M, STOREY_XZ_M = 12.0, 1.5, 12.0   # [D] v49i: same-storey crowding cost / storey height band / same-building radius
UPPER_M, UP_BONUS_M = 2.5, 15.0   # [D] v49h: upper storey = floor >= 2.5 m above the bot's floor; its score bonus in walk-cost metres
STOREY_COST = 3.0    # [D] walk-cost metres per metre of height (stairs + turns)


class Spots:
    def __init__(self, path):
        raw = zlib.decompress(open(path, 'rb').read())
        if raw[:5] != b'BFSP1': raise ValueError('not a BFSP1 file')
        self.n, self.nb, self.nh, self.maxd, self.unit = struct.unpack_from('<IBBff', raw, 5); o = 19
        self.heights = struct.unpack_from('<%df' % self.nh, raw, o); o += 4 * self.nh
        self.xyz = array.array('f'); self.xyz.frombytes(raw[o:o + 12 * self.n]); o += 12 * self.n
        self.node = array.array('i'); self.node.frombytes(raw[o:o + 4 * self.n]); o += 4 * self.n
        self.d = raw[o:o + self.n * self.nh * self.nb]
        self.cell = {}
        for k in range(self.n): self.cell.setdefault((int(self.xyz[3 * k] // 4), int(self.xyz[3 * k + 2] // 4)), []).append(k)
        self.bad = set()   # spots whose live view ray failed (this run)
        self.up = set()   # s8t510 WINPOSE: (spot, sector) where a crouching man sees nobody (this run)
        self.shut = set()   # s8t510 WINSHOT: (spot, sector) the rifle does not shoot out of (this run)

    def p(self, k): return self.xyz[3 * k], self.xyz[3 * k + 1], self.xyz[3 * k + 2]
    def dist(self, k, h, b): return self.d[(k * self.nh + h) * self.nb + b % self.nb] * self.unit

    def near(self, x, z, r):
        out = []
        for cx in range(int((x - r) // 4), int((x + r) // 4) + 1):
            for cz in range(int((z - r) // 4), int((z + r) // 4) + 1): out += self.cell.get((cx, cz), ())
        return out

    def sector(self, brg): return int(round((brg % 360.0) / (360.0 / self.nb))) % self.nb

    def window(self, k, brg):
        """-> pose 'crouch' / 'stand' whose eyes see and torso is covered toward bearing brg, else None (crouch first: smaller target)"""
        s = self.sector(brg)
        if (k, s) in self.shut: return None   # s8t510 WINSHOT
        for pose, he, ht in (("crouch", 2, 3), ("stand", 0, 1)):
            if pose == "crouch" and (k, s) in self.up: continue
            if min(self.dist(k, he, s - 1), self.dist(k, he, s), self.dist(k, he, s + 1)) >= VIEW_M and self.dist(k, ht, s) <= COVER_M: return pose
        return None

    def best(self, cx, cy, cz, maxr, brg, taken, bx, by, bz, up=False):
        """best window spot within maxr (3D) of (cx, cy, cz), >= SPACING_M (3D) from taken [(x, y, z)] -> (score, k, pose) or None.
        v49h up=True (USER 2026-10-31: 'go to the second story window, hold and defend'): a spot >= UPPER_M above the bot's floor scores
        UP_BONUS_M better (an upper-storey window beats a ground-floor one unless it is much farther)."""
        best = None
        for k in self.near(cx, cz, maxr):
            if k in self.bad: continue
            x, y, z = self.p(k)
            if math.dist((x, y, z), (cx, cy, cz)) > maxr: continue
            sc = math.hypot(x - bx, z - bz) + STOREY_COST * abs(y - by) - (UP_BONUS_M if up and y - by >= UPPER_M else 0.0)
            if best is not None and sc >= best[0]: continue   # v49u (t97m profile: 6 ms per call at 35 m): crowding only adds -> cannot win
            if any(math.dist((x, y, z), t) < SPACING_M for t in taken): continue
            pose = self.window(k, brg)
            if not pose: continue
            # v49i (USER 2026-10-31: use ALL storeys of a building and their windows, not just the top): each window already taken on the SAME
            # storey of the same building (< STOREY_XZ_M apart, |dy| < STOREY_DY_M) adds STOREY_CROWD_M -> the next bot takes another storey
            sc += STOREY_CROWD_M * sum(1 for t in taken if abs(t[1] - y) < STOREY_DY_M and math.hypot(t[0] - x, t[2] - z) < STOREY_XZ_M)
            if best is None or sc < best[0]: best = (sc, k, pose)
        return best


def load(here, level):
    p = os.path.join(here, "Maps", level, "spots.bin")
    return Spots(p) if os.path.exists(p) else None


DOOR_R = 1   # [D] v49r: open 2D cell within this many cells of an entry node = street door


def attach_doors(sp, G, nav, ctx=None):
    """v49r (USER 2026-10-31: check window trips - t97i: 24 window walks ended 'noroute'): label the bridge-free building pieces of the
    precomputed graph G (A* never enters bridge nodes) and list each piece's STREET DOORS = entry nodes (flag 2) with an open 2D cell within
    DOOR_R cells (1: t97j bot20 left through an 'entry' node 2.25 m from its open cell, beyond the wall, at r 2). Spots whose piece has no street door (offline: 1826 of 21368) go into sp.bad for the whole run (never picked). Sets
    sp.lab (node -> piece, -1 on bridges), sp.doors (piece -> [(node, x, y, z)]) for bwalk's doorway-first approach. ~0.5 s at start."""
    import array as _a
    from . import doorcells
    dc = getattr(G, "doorcells", None)   # s8t441 DOORCHECK: way-in points behind a wall are no street doors
    F, BR = G.flags, G.bridge; lab = _a.array('i', [-1]) * G.n; doors = []
    for s in range(G.n):
        if lab[s] >= 0 or BR[s]: continue
        c = len(doors); lab[s] = c; st = [s]; d = []
        while st:
            u = st.pop()
            if F[u] & 2:
                x, y, z = G.p(u)
                if doorcells.cell(dc, nav, u, x, z, DOOR_R) is not None: d.append((u, x, y, z))
            for w in G.nbrs(u):
                if lab[w] < 0 and not BR[w]: lab[w] = c; st.append(w)
        doors.append(d)
    sp.lab, sp.doors = lab, doors; n0 = len(sp.bad)
    for k in range(sp.n):
        nd = sp.node[k]
        if nd < 0 or lab[nd] < 0 or not doors[lab[nd]]: sp.bad.add(k)
    if ctx is not None: ctx.log(f"SPOTS doors: {len(doors)} pieces, {sum(1 for d in doors if d)} with street doors; {len(sp.bad) - n0} of {sp.n} spots unreachable (skipped)")
    return sp


def door_for(sp, G, goal_node, bx, bz):
    """v49r: the street door of goal_node's piece minimising (bot -> door straight 2D) + (door -> goal 3D) [D], or None"""
    if goal_node is None or getattr(sp, "lab", None) is None or sp.lab[goal_node] < 0: return None
    gx, gy, gz = G.p(goal_node); best = None
    for u, x, y, z in sp.doors[sp.lab[goal_node]]:
        c = math.hypot(x - bx, z - bz) + math.dist((x, y, z), (gx, gy, gz))
        if best is None or c < best[0]: best = (c, u, x, y, z)
    return best[1:] if best else None
