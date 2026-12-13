"""s8t334 CONCEALMENT FOR INFANTRY (USER FH Foy round 2026-12-03 19:15: 'a lot of them were advancing in the open and not utilizing cover whilst
advancing/concealment (i.e. the forrests on both sides of the road)'). FACTS [V r334 analysis B, bf42brain_20261203_191511_foy_s8t334.log]:
0 of the 17 bots the user killed at 100 m or more after 19:28:50 stood in a wood and all 17 died 8-45 m from one; the trees of the level
(brainlib/tall.py, Maps/<level>/tall.json: Foy 4147 trees + 4383 bushes) were read only by planes (air.py); the team threat field
(threat.py) marked ground as exposed only within 90 m of a known enemy and saw walls, not woods.
WHAT [D]: per 4 m cell of the walking map (the threat field's EXPO_CELL grid) the TREES of tall.json (bushes do not count: the open belt where
the victims died, (1350,1040), has 5 trees + 11 bushes within 15 m) summed over a 5 x 5 cell box (20 m x 20 m); FOREST_MIN trees or more = a
wood (4 trees in 400 m2 = B's '6 trees within 15 m', which put 0 of the 17 victims in a wood). Used by threat.py (a wood
stops the exposure rays, long-range exposure) and bf42brain.underfire_step (no cover in reach -> the nearest wood instead of the zig-zag).
NOT KNOWN [U]: how much a crown hides a man from the player (the engine draws the foliage, gaps remain) - a wood counts as 'harder to see',
its cells keep a third of the exposure cost."""
import math

CELL, BOX = 4, 2              # [D] cell = threat.EXPO_CELL; box half-width in cells (5 x 5 cells = 20 m)
FOREST_MIN = 4                 # [D] trees in the box
# s8t335 (FACT [V r335 analysis B, r1 log]: 39 of the 40 logged wood points had only 4-5 trees in the box - the thinnest treeline cell -, 13 of 40 walks went
# to patches of 5 cells or fewer ((716,876) 2 cells x7, (948,960) 1 cell x4) while denser cells lay within 12 m; 49 % of Foy's wood cells are at the minimum):
# a found point moves to the densest wood cell within DEEP_R cells that the bot reaches on a straight line (DEEP_TRIES tries), and a patch of fewer than
# THIN_CELLS cells counts as a wood only where its density is THIN_DENS or more ('thin') [D]. Switch 'wooddeep' (bf42brain sets DEEP).
DEEP, DEEP_R, DEEP_TRIES, THIN_CELLS, THIN_DENS = True, 3, 6, 3, 6


class Conceal:
    def __init__(self, nav, trees):
        self.nav = nav; self.x0, self.z0 = nav.x0, nav.z0
        cw = self.cw = (nav.w + CELL - 1) // CELL; ch = self.ch = (nav.h + CELL - 1) // CELL
        raw = [0] * (cw * ch); n = 0
        for t in trees:
            x, z, k = t[0], t[1], t[2]
            gx, gz = int((x - self.x0) // CELL), int((z - self.z0) // CELL)
            if k and 0 <= gx < cw and 0 <= gz < ch: raw[gz * cw + gx] += 1; n += 1
        W = cw + 1; S = [0] * (W * (ch + 1))   # integral image -> box sums in O(cells)
        for z in range(ch):
            run = 0; row = z * cw; o = (z + 1) * W; p = z * W
            for x in range(cw):
                run += raw[row + x]; S[o + x + 1] = S[p + x + 1] + run
        d = bytearray(cw * ch)
        for z in range(ch):
            za, zb = max(0, z - BOX) * W, min(ch, z + BOX + 1) * W
            for x in range(cw):
                xa, xb = max(0, x - BOX), min(cw, x + BOX + 1)
                s = S[zb + xb] - S[za + xb] - S[zb + xa] + S[za + xa]
                d[z * cw + x] = s if s < 255 else 255
        self.d = d; self.n = n
        self.fo = bytearray(1 if v >= FOREST_MIN else 0 for v in d)
        self.nforest = sum(self.fo)
        lab = [0] * (cw * ch); size = [0]; nl = 0   # s8t335: wood patches (4-neighbour) -> patch size per cell (thin test)
        for k0 in range(cw * ch):
            if not self.fo[k0] or lab[k0]: continue
            nl += 1; st = [k0]; lab[k0] = nl; c = 0
            while st:
                k = st.pop(); c += 1; x, z = k % cw, k // cw
                for kk, in_ in ((k - 1, x > 0), (k + 1, x < cw - 1), (k - cw, z > 0), (k + cw, z < ch - 1)):
                    if in_ and self.fo[kk] and not lab[kk]: lab[kk] = nl; st.append(kk)
            size.append(c)
        self.lab = lab; self.psize = size; self.npatch = nl

    def thin(self, k):
        """s8t335: wood cell k lies in a patch of fewer than THIN_CELLS cells and has fewer than THIN_DENS trees in its box"""
        return DEEP and self.psize[self.lab[k]] < THIN_CELLS and self.d[k] < THIN_DENS

    def wood(self, x, z):
        """s8t335: (x, z) stands in a wood that counts (forest and not thin)"""
        k = self.k(x, z); return k is not None and self.fo[k] == 1 and not self.thin(k)

    def k(self, x, z):
        gx, gz = int((x - self.x0) // CELL), int((z - self.z0) // CELL)
        return gz * self.cw + gx if 0 <= gx < self.cw and 0 <= gz < self.ch else None

    def dens(self, x, z):
        k = self.k(x, z); return 0 if k is None else self.d[k]

    def forest(self, x, z):
        k = self.k(x, z); return k is not None and self.fo[k] == 1

    def nearest(self, x, z, rmax, threat=None, away_deg=45.0, tries=8, ok=None, pathfn=None, path_k=1.6):
        """-> (x, z, metres) of the nearest wood cell within rmax that does not lie toward the threat (its bearing at least away_deg off the
        threat's), reachable on a straight line of the walking map (nav._los to an open cell within 2 m of the cell centre); the own cell when it
        is a wood (metres 0); else None. ok(x, z) -> False rejects a point (the caller's spacing; why 'crowded' when only that rejected).
        s8t334 (FACT [V sim s334_foy_fix4]: 56 of 100 tries had woods in reach but no straight walkable line - hedges / fences): with pathfn(x0, z0,
        x1, z1) -> [(x, z), ...] the nearest such point that ok accepts is tried once on a walked path no longer than path_k x max(metres, 10)
        -> (x, z, metres, path) (why nopath / farpath when that fails)"""
        k0 = self.k(x, z); nv = self.nav; self.why = "off"   # why: the reason of the last None (off / nocell / noline / crowded)
        if k0 is None: return None
        if self.fo[k0] and not self.thin(k0): return (x, z, 0.0)
        ks = nv.open_k(x, z, 2)
        if ks is None: return None
        gx0, gz0 = k0 % self.cw, k0 // self.cw; R = int(rmax // CELL) + 1; cands = []
        tb = math.degrees(math.atan2(threat[0] - x, threat[2] - z)) if threat else None; nthin = 0
        for oz in range(-R, R + 1):
            gz = gz0 + oz
            if not 0 <= gz < self.ch: continue
            for ox in range(-R, R + 1):
                gx = gx0 + ox
                if not 0 <= gx < self.cw or not self.fo[gz * self.cw + gx]: continue
                if self.thin(gz * self.cw + gx): nthin += 1; continue   # s8t335
                cx, cz = self.x0 + (gx + 0.5) * CELL, self.z0 + (gz + 0.5) * CELL
                dd = math.hypot(cx - x, cz - z)
                if dd > rmax: continue
                if tb is not None and abs((math.degrees(math.atan2(cx - x, cz - z)) - tb + 180.0) % 360.0 - 180.0) < away_deg: continue
                cands.append((dd, cx, cz))
        cands.sort(); tried = []; self.why = "noline" if cands else ("thin" if nthin else "nocell"); pf = None; self.deeper = None
        for dd, cx, cz in cands:
            if len(tried) >= tries: break
            if any(abs(cx - a) < 6.0 and abs(cz - b) < 6.0 for a, b in tried): continue   # spread the tries
            tried.append((cx, cz))
            kt = nv.open_k(cx, cz, 2)
            if kt is None: continue
            px, pz = kt % nv.w + nv.x0 + 0.5, kt // nv.w + nv.z0 + 0.5
            if nv._los(ks, kt):
                if ok is None or ok(px, pz): return self._deeper(x, z, ks, cx, cz, px, pz, dd, tb, away_deg, ok, rmax) if DEEP else (px, pz, dd)
                self.why = "crowded"
            elif pf is None and pathfn is not None and (ok is None or ok(px, pz)): pf = (px, pz, dd)
        if pf is not None:
            p = pathfn(x, z, pf[0], pf[1])
            if p:
                L, ax, az = 0.0, x, z
                for q in p: L += math.hypot(q[0] - ax, q[1] - az); ax, az = q[0], q[1]
                if L <= path_k * max(pf[2], 10.0): return (pf[0], pf[1], pf[2], [tuple(q[:2]) for q in p])
                if self.why != "crowded": self.why = "farpath"
            elif self.why != "crowded": self.why = "nopath"
        return None

    def _deeper(self, x, z, ks, cx, cz, px, pz, dd, tb, away_deg, ok, rmax=1e9):
        """s8t335 (rule at DEEP): the densest wood cell within DEEP_R cells of the found one that is denser, not toward the threat, reachable on a
        straight line from the bot and accepted by ok -> (x, z, metres); none -> the found point. self.deeper = (density, found density) or None"""
        nv = self.nav; k1 = self.k(cx, cz); d1 = self.d[k1]; gx1, gz1 = k1 % self.cw, k1 // self.cw; cs = []
        for oz in range(-DEEP_R, DEEP_R + 1):
            gz = gz1 + oz
            if not 0 <= gz < self.ch: continue
            for ox in range(-DEEP_R, DEEP_R + 1):
                gx = gx1 + ox
                if not 0 <= gx < self.cw: continue
                kk = gz * self.cw + gx
                if not self.fo[kk] or self.d[kk] <= d1: continue
                qx, qz = self.x0 + (gx + 0.5) * CELL, self.z0 + (gz + 0.5) * CELL
                if tb is not None and abs((math.degrees(math.atan2(qx - x, qz - z)) - tb + 180.0) % 360.0 - 180.0) < away_deg: continue
                dq_ = math.hypot(qx - x, qz - z)
                if dq_ > rmax: continue   # s8t335 review: not beyond the caller's radius
                cs.append((-self.d[kk], dq_, qx, qz))
        cs.sort()
        for nd, dq, qx, qz in cs[:DEEP_TRIES]:
            kt = nv.open_k(qx, qz, 2)
            if kt is None: continue
            ex, ez = kt % nv.w + nv.x0 + 0.5, kt // nv.w + nv.z0 + 0.5
            if math.hypot(ex - x, ez - z) <= rmax + 1.0 and nv._los(ks, kt) and (ok is None or ok(ex, ez)): self.deeper = (-nd, d1); return (ex, ez, math.hypot(ex - x, ez - z))
        return (px, pz, dd)


def load(nav, here, level, chain, log=print):
    """-> Conceal for the level's trees (tall.json; tall.load builds it from the level files when missing), or None"""
    from . import tall as _tall
    t = _tall.load(here, level, chain, log)
    if t is None or not t.trees: return None
    return Conceal(nav, t.trees)
