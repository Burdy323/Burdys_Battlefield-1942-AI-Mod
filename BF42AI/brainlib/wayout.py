"""s8t441 WAYOUT: the ways out of closed ground made by the map build (tools/wayout.py, Maps/<level>/wayout.bin; switch wayout, 0 = off).
Two uses: (1) nobody is dropped / bails out onto ground that leads nowhere (air.py, heli.py: bad_landing); (2) a man who stands on closed ground walks the real
way out instead of toward the nearest open cell, which may lie behind a fence or a wall (nav.py waypoint: way)."""
import json, math, os, struct, sys, zlib
try:
    from . import switches as _sw
    ON = _sw.flag("wayout", True)
    OPEN_ON = _sw.flag("wayopen", True)
except Exception: ON = OPEN_ON = True
# s8t510 WAYOPEN. FACTS [V Broodseinde w560 - w567]: 18 - 135 'CIRCLE ... plan None' lines a round at (534,780): bot39 set out for gun 22 (56 m off), and stood 77 s between two points: the route on the walking map leads through the British
# base by (534.5,781.5), the way out of closed ground leads to its exit (533.5,778.5). wayout.bin is made on the map as first built; the brain opens 128,361 cells of that base at its start (navrules GEO OPEN, s8t342), so the ground is closed
# for one rule and open for the other. RULE [D] (switch wayopen): a cell that is open on the map in play and hangs together with the main ground (the field of the point that most other points lie in) is open ground: 0 m to walk.
VER = 1
FAR_M, NEAR_M = 100.0, 8.0     # [D] a longer walk to the open ground makes a spot a bad landing / a shut cell takes the best cell this near
WAY_MIN_M, AHEAD = 6.0, 7      # [D] a shorter way is left to the old rule (the nearest open cell) / cells the waypoint lies ahead
NB = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))

class WayOut:
    def __init__(self, meta, db, cb):
        import array
        self.meta = meta; self.x0, self.z0, self.w, self.h = (int(meta[k]) for k in ("x0", "z0", "w", "h")); a = array.array("H"); a.frombytes(db)
        if sys.byteorder != "little": a.byteswap()
        self.D = a; self.cb = cb; self.memo = {}; self.wmemo = {}; self.nav = None; self.main = (None, -1)
    def cell(self, x, z):
        i, j = int(math.floor(x)) - self.x0, int(math.floor(z)) - self.z0
        return (i, j) if 0 <= i < self.w and 0 <= j < self.h else None
    def d(self, i, j):
        """metres to the open ground from cell (i, j): 0 = open, None = shut / off the map"""
        if not (0 <= i < self.w and 0 <= j < self.h): return None
        v = self.D[j * self.w + i]
        if v and self.nav is not None and self.live(i, j): return 0.0   # s8t510 WAYOPEN
        return None if v == 65535 else v * 0.5
    def main_field(self):
        """the walking field of the point the most other points lie in, or None"""
        nav = self.nav; F = nav.field
        if self.main[1] != len(F):
            C = [nav._k(*c[:2]) for c in nav.cps.values()]; n = {p: sum(1 for k in C if k is not None and f[k] != 65535) for p, f in F.items()}; b = max(n, key=n.get) if n else None
            self.main = (b if b is not None and n[b] >= 2 else None, len(F))
        return F.get(self.main[0])
    def live(self, i, j):
        nav = self.nav; k = nav._k(i + self.x0 + 0.5, j + self.z0 + 0.5)
        if not OPEN_ON or k is None or nav.grid[k]: return False
        f = self.main_field(); return f is not None and f[k] != 65535
    def covered(self, i, j):
        k = j * self.w + i; return bool(self.cb[k >> 3] >> (7 - (k & 7)) & 1)
    def best(self, x, z, r):
        """(d, i, j) of the cell at (x, z), or of the nearest cell within r m that has a way; None = none"""
        c = self.cell(x, z)
        if c is None: return None
        v = self.d(*c)
        if v is not None: return v, c[0], c[1]
        b = None; n = int(math.ceil(r))
        for dj in range(-n, n + 1):
            for di in range(-n, n + 1):
                e = math.hypot(di, dj)
                if e > r or (b is not None and e >= b[0]): continue
                v = self.d(c[0] + di, c[1] + dj)
                if v is not None: b = (e, v, c[0] + di, c[1] + dj)
        return None if b is None else (b[1] + b[0], b[2], b[3])
    def bad_landing(self, x, z):
        """a man who comes down at (x, z) finds no way to the open ground, or one longer than FAR_M"""
        k = (int(x) >> 1, int(z) >> 1); r = self.memo.get(k)
        if r is None:
            if len(self.memo) > 20000: self.memo.clear()
            q = self.best(x, z, NEAR_M); r = self.memo[k] = 1 if q is None or q[0] > FAR_M else 0
        return bool(r)
    def good_near(self, x, z, r=60.0):
        """the nearest spot within r m that is no bad landing, 3 m inside it -> (x, z) or None"""
        for q in range(4, int(r) + 1, 4):
            b = None
            for a in range(0, 360, 15):
                px, pz = x + q * math.sin(math.radians(a)), z + q * math.cos(math.radians(a)); c = self.cell(px, pz)
                v = self.d(*c) if c else None
                if v is None or v > FAR_M: continue
                px, pz = px + 3.0 * math.sin(math.radians(a)), pz + 3.0 * math.cos(math.radians(a)); c = self.cell(px, pz); v2 = self.d(*c) if c else None
                if v2 is not None and v2 <= FAR_M and (b is None or v2 < b[0]): b = (v2, px, pz)
            if b: return b[1], b[2]
        return None
    def clear(self, i0, j0, i1, j1):
        """no shut cell on the line between two cells, no squeezing between two that touch at a corner"""
        n = max(abs(i1 - i0), abs(j1 - j0)) * 4; a, b = i0, j0
        for k in range(1, n + 1):
            i, j = int(math.floor(i0 + 0.5 + (i1 - i0) * k / n)), int(math.floor(j0 + 0.5 + (j1 - j0) * k / n))
            if (i, j) == (a, b): continue
            if self.d(i, j) is None or (i != a and j != b and (self.d(a, j) is None or self.d(i, b) is None)): return False
            a, b = i, j
        return True
    def way(self, x, z):
        """a man on foot at (x, z) -> None (open ground, a short way, under / on a structure or no data: the old rule), 'shut' (no way out), or
        (waypoint x, z, metres still to walk, exit x, z)"""
        c = self.cell(x, z)
        if c is None: return None
        v = self.d(*c)
        if v == 0.0: return None
        if c in self.wmemo: return self.wmemo[c]
        if len(self.wmemo) > 5000: self.wmemo.clear()
        r = self.wmemo[c] = self._way(x, z, c, v); return r
    def _way(self, x, z, c, v):
        if v is not None and self.covered(*c): return None
        q = self.best(x, z, 2.5)   # (a man against a fence: the nearest cell with a way is the one on his side)
        if q is None: return "shut" if not self.covered(*c) and self.best(x, z, NEAR_M) is None else None
        if q[0] < WAY_MIN_M or self.covered(q[1], q[2]): return None
        i, j = q[1], q[2]; P = [(i, j)]
        for _ in range(4000):
            v = self.d(i, j)
            if v <= 0.0: break
            b = None
            for di, dj in NB:
                u = self.d(i + di, j + dj)
                if u is None: continue
                if di and dj and (self.d(i + di, j) is None or self.d(i, j + dj) is None): continue
                if u < v and (b is None or (v - u) / math.hypot(di, dj) > b[0]): b = ((v - u) / math.hypot(di, dj), i + di, j + dj)
            if b is None: break
            i, j = b[1], b[2]; P.append((i, j))
        k = min(AHEAD, len(P) - 1)
        while k > 1 and not self.clear(c[0], c[1], *P[k]): k -= 1
        a, e = P[k], P[-1]; return a[0] + self.x0 + 0.5, a[1] + self.z0 + 0.5, q[0], e[0] + self.x0 + 0.5, e[1] + self.z0 + 0.5

def load(lvl, log=print):
    """Maps/<level>/wayout.bin -> WayOut or None"""
    if not ON: return None
    try:
        raw = zlib.decompress(open(os.path.join(lvl, "wayout.bin"), "rb").read()); k = struct.unpack_from("<I", raw, 0)[0]; m = json.loads(raw[4:4 + k])
        if m.get("_ver") != VER: return None
        n = int(m["w"]) * int(m["h"]); p = 4 + k; o = WayOut(m, raw[p:p + 2 * n], raw[p + 2 * n:])
        log(f"WAYOUT closed ground: {m.get('ways')} cells with a way to the open ground ({m.get('far')} of them over 100 m), {m.get('shut')} shut"); return o
    except FileNotFoundError: return None
    except Exception as e: log(f"WAYOUT not loaded: {e!r}"); return None
