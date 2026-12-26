"""s8t440 REALBORDER: the border the game itself uses to kill people 'outside the combat area' (switch realborder, 0 = the old rectangle only).
USER Essen 2026-12-13: 'I noticed one time the C47 flew out of bounds and blew up, despite being able to turn sharper and avoid that.'
FACTS [V static BF1942.exe, the server's player loop 0x4B1810-0x4B1A1C]: a living player counts as outside when his position is outside the active
combat area (GameLogic vt 0xBC / 0xC4: min x, min z, size x, size z; the world square when the level sets none) OR when the terrain's material
under him (terrain vt 0x4C(x, z) = the level's MaterialMap.raw) equals the byte at +0x568 = 7 (set in the constructor, never written again). The
time outside is summed up in player +0x1C0 and reset by one tick inside; past the byte +0x74 (10 s, constructor 0x486EAE) he takes damage every
tick. [V Essen log 2026-12-13]: three C47 crews died in unhurt planes 14-16 s after their path entered material 7, 130-300 m INSIDE the area
rectangle (0,0)-(1792,1792); Essen's material 7 is 72 % of the map. [V all levels of this PC]: most maps paint 20-95 % of the map that way
(Anzio 82 %, Cassino 82 %, Husky 74 %, Mimoyecques 52 %, Fall_Weiss 32 %), Wake / Iwo_Jima / Guadalcanal / Hastings none.
Data: Maps/<level>/bounds.bin, made at the first brain start from the level's archives (~0.1-0.5 s), remade when VER changes.
  ground: a cell is outside = painted 7 or outside the combat area (walking: navslope opens nothing there)
  air:    the same, but outside strips / islands narrower than 2 x AIR_THIN_M are flown over (a plane crosses them in ~2 s) -> signed distance D
          (m, + inside, - outside) per material cell"""
import json, math, os, re, struct, sys, zlib
VER = 2
MAT_OUT = 7            # [V] BF1942.exe 0x48DC9C
OUT_S = 10.0           # [V] BF1942.exe 0x486EAE: seconds outside before the damage starts
AIR_THIN_M = 60.0      # [D] outside ground narrower than twice this is no border for a plane

def level_files(here, level):
    """(MaterialMap bytes or None, world size or None, combat area [x, z, w, h] or None) of a level, its archives in load order (later wins)"""
    tools = os.path.join(here, "tools")
    if tools not in sys.path: sys.path.insert(0, tools)
    import gamefs
    files = None
    try:
        from . import level as _lv
        if _lv.CURRENT.get("key") == level: files = list(_lv.CURRENT["archives"])
    except Exception: pass
    if not files:
        bj = json.load(open(os.path.join(here, "Maps", level, "build.json")))
        files = gamefs.level_archives(gamefs.mod_chain(os.path.dirname(here), bj["mod"]), bj["level"])
    return from_archives(files)

def from_archives(files):
    import gamefs
    mat = ws = ca = None
    for f in files:
        for n, b in gamefs.read_some(f, lambda n: n.replace("\\", "/").endswith(("/materialmap.raw", "init/terrain.con", "/init.con"))).items():
            n = n.replace("\\", "/")
            if n.endswith(".raw"): mat = b; continue
            for line in b.decode("latin1", "replace").splitlines():
                p = line.split()
                if len(p) >= 2 and p[0].lower() == "geometrytemplate.worldsize" and re.fullmatch(r"\d+(\.\d+)?", p[1]): ws = float(p[1])
                elif len(p) >= 5 and p[0].lower() == "game.setactivecombatarea" and n.count("/") <= 3:
                    try: ca = [float(v) for v in p[1:5]]
                    except ValueError: pass
    return mat, ws, ca

def out_mask(mat, ws, ca):
    """numpy bool array [z][x] of outside cells (see the module rule) + the cell size, or (None, 0.0)"""
    import numpy as np
    if not ws: return None, 0.0
    n = int(round(math.sqrt(len(mat)))) if mat else 0
    if not mat or n * n != len(mat) or n < 64: n = 256; m = np.zeros((n, n), bool)   # no readable material map: the area rectangle alone
    else: m = np.frombuffer(mat, np.uint8).reshape(n, n) == MAT_OUT
    c = ws / n; q = (np.arange(n) + 0.5) * c
    if ca and ca[2] > 1.0 and ca[3] > 1.0:
        m = m | (q < ca[0])[None, :] | (q > ca[0] + ca[2])[None, :] | (q < ca[1])[:, None] | (q > ca[1] + ca[3])[:, None]
    return m, c

def make(mat, ws, ca):
    """-> (meta, distance int16 array bytes, outside bits bytes) or None"""
    import numpy as np
    from scipy import ndimage as nd
    m, c = out_mask(mat, ws, ca)
    if m is None or m.all(): return None
    n = m.shape[0]; r = max(1, int(round(AIR_THIN_M / c)))
    P = np.pad(m, r + 2, constant_values=True)                     # the world's own rim is outside too
    core = nd.distance_transform_edt(P) * c > AIR_THIN_M           # opening by a disc of AIR_THIN_M
    air = (nd.distance_transform_edt(~core) * c <= AIR_THIN_M) if core.any() else core
    air &= P
    ins = nd.distance_transform_edt(~air) if air.any() else np.full(P.shape, 1e4 / c); out = nd.distance_transform_edt(air) if (~air).any() else np.zeros(P.shape)
    D = np.where(air, -(out - 0.5), ins - 0.5) * c; k = r + 2; D = np.clip(D[k:-k, k:-k], -32000, 32000).astype("<i2")
    zz, xx = np.nonzero(D > 0)
    box = [float(xx.min() * c), float(zz.min() * c), float((xx.max() + 1) * c), float((zz.max() + 1) * c)] if len(xx) else [0.0, 0.0, float(ws), float(ws)]
    meta = {"ver": VER, "n": n, "c": c, "world": float(ws), "ca": ca, "box": box, "m7": round(100.0 * float((np.frombuffer(mat, np.uint8) == MAT_OUT).mean()), 1) if mat else 0.0,
            "out": round(100.0 * float(m.mean()), 1), "air_out": round(100.0 * float((D <= 0).mean()), 1)}
    return meta, D.tobytes(), np.packbits(m).tobytes()

class Bounds:
    def __init__(self, meta, db, mb):
        import array
        self.meta = meta; self.n = meta["n"]; self.c = meta["c"]; self.world = meta["world"]; self.box = tuple(meta["box"])
        a = array.array("h"); a.frombytes(db)
        if sys.byteorder != "little": a.byteswap()
        self.D = self.D0 = a; self.mb = self.mb0 = mb; self._via = {}
    def learned(self, out, safe):
        """s8t441 BORDERLEARN: the border with the learned spots [(x, z, radius)] out of bounds / in bounds"""
        if not out and not safe: self.D, self.mb = self.D0, self.mb0; return
        import array
        import numpy as np
        n, c = self.n, self.c; D = np.array(self.D0, np.float32).reshape(n, n); m = np.unpackbits(np.frombuffer(self.mb0, np.uint8))[:n * n].reshape(n, n) > 0
        q = (np.arange(n) + 0.5) * c; X, Z = np.meshgrid(q, q)
        for x, z, r in safe: h = r - np.hypot(X - x, Z - z); D = np.maximum(D, h); m &= h <= 0.0
        for x, z, r in out: h = np.hypot(X - x, Z - z) - r; D = np.minimum(D, h); m |= h < 0.0
        a = array.array("h"); a.frombytes(np.clip(D, -32000, 32000).astype(np.int16).tobytes()); self.D = a; self.mb = np.packbits(m).tobytes(); self._via = {}
    def out0(self, x, z):
        """out() by the level's files alone, without what was learned"""
        i, j = int(x // self.c), int(z // self.c)
        if i < 0 or j < 0 or i >= self.n or j >= self.n: return True
        k = j * self.n + i; return bool(self.mb0[k >> 3] >> (7 - (k & 7)) & 1)
    def via(self, x, z, gx, gz, now, m=40.0):
        """s8t441 BORDERVIA: (gx, gz) when the straight line to it stays inside, else the next point of the shortest way round the outside ground
        (A* on cells of VIA_C m that lie m inside), None when there is none"""
        L = math.hypot(gx - x, gz - z)
        if L < 1.0 or self.dist(x, z) <= 0.0 or self.dist(gx, gz) <= 0.0 or self.ray(x, z, (gx - x) / L, (gz - z) / L, L) >= L: return gx, gz
        s = max(self.c, 24.0); a, b = (int(x // s), int(z // s)), (int(gx // s), int(gz // s)); key = (a, b); e = self._via.get(key)
        if e is None or now - e[0] > 20.0:
            if len(self._via) > 400: self._via.clear()
            e = self._via[key] = (now, self._way(a, b, s, m) or self._way(a, b, s, 12.0))
        P = e[1]
        if not P: return None
        best = None
        for px, pz in P:
            l = math.hypot(px - x, pz - z)
            if l < 1.0: continue
            if self.ray(x, z, (px - x) / l, (pz - z) / l, l) >= l: best = (px, pz)
            elif best is not None: break
        return best
    def _way(self, a, b, s, m):
        import heapq
        n = int(self.world // s) + 1; h = lambda p: math.hypot(p[0] - b[0], p[1] - b[1]); Q = [(h(a), 0.0, a)]; G = {a: 0.0}; P = {}; memo = {}
        def free(p):
            v = memo.get(p)
            if v is None: v = memo[p] = p == b or (0 <= p[0] < n and 0 <= p[1] < n and self.dist((p[0] + 0.5) * s, (p[1] + 0.5) * s) >= m)
            return v
        k = 0
        while Q and k < 12000:
            f, g, p = heapq.heappop(Q); k += 1
            if p == b:
                R = [p]
                while p in P: p = P[p]; R.append(p)
                return [((u + 0.5) * s, (v + 0.5) * s) for u, v in R[::-1][1:]]
            if g > G[p]: continue
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                q = (p[0] + dx, p[1] + dz)
                if not free(q): continue
                w = g + (1.4142 if dx and dz else 1.0)
                if w < G.get(q, 1e9): G[q] = w; P[q] = p; heapq.heappush(Q, (w + h(q), w, q))
        return None
    def out(self, x, z):
        """the game's own test (ground rule, no thinning): is this spot outside?"""
        i, j = int(x // self.c), int(z // self.c)
        if i < 0 or j < 0 or i >= self.n or j >= self.n: return True
        k = j * self.n + i
        return bool(self.mb[k >> 3] >> (7 - (k & 7)) & 1)
    def dist(self, x, z):
        """metres to the border for a plane: + inside, - outside"""
        n, c = self.n, self.c; i, j = int(x // c), int(z // c)
        if 0 <= i < n and 0 <= j < n: return float(self.D[j * n + i])
        qx, qz = min(max(x, 0.0), self.world - 0.01), min(max(z, 0.0), self.world - 0.01)
        return min(0.0, float(self.D[int(qz // c) * n + int(qx // c)])) - math.hypot(x - qx, z - qz)
    def dist0(self, x, z):
        """dist() by the level's files alone, without what was learned (0.0 outside the world)"""
        i, j = int(x // self.c), int(z // self.c); return float(self.D0[j * self.n + i]) if 0 <= i < self.n and 0 <= j < self.n else 0.0
    def ray(self, x, z, ux, uz, far=3000.0):
        """metres from (x, z) along the unit vector (ux, uz) to the border (0.0 = outside already)"""
        d = 0.0; st = self.c
        while d < far:
            q = self.dist(x + ux * d, z + uz * d)
            if q <= 0.0: return d
            d += max(st, 0.95 * q)
        return far
    def pull(self, x, z, m):
        """(x, z) moved inward until it lies m metres inside (or on the inner ridge of a narrower place)"""
        if not (math.isfinite(x) and math.isfinite(z)): return x, z
        e = 1.5 * self.c; w = self.world
        for _ in range(40):
            d = self.dist(x, z)
            if d >= m: break
            gx, gz = self.dist(x + e, z) - self.dist(x - e, z), self.dist(x, z + e) - self.dist(x, z - e); g = math.hypot(gx, gz)
            if g < 0.2 * e:
                if d >= 0.5 * m or d > 25.0: break   # the ridge of a narrow place
                gx, gz = 0.5 * (self.box[0] + self.box[2]) - x, 0.5 * (self.box[1] + self.box[3]) - z; g = math.hypot(gx, gz)
                if g < 1.0: break
            s = min(max(0.8 * (m - d), self.c), 400.0); x = min(w, max(0.0, x + gx / g * s)); z = min(w, max(0.0, z + gz / g * s))
        return x, z
    def turn(self, x, z, vx, vz, bank, side, bmax, rr, lag=0.4, deg=200.0, dt=0.5, kf=1.0, need=None):
        """a level turn flown from now: roll from bank (deg, + = right) at rr deg/s to side * bmax after lag s -> (least distance to the border m,
        seconds outside). Heading grows to the right; turn rate = kf x g tan(bank) / v (s8t470 TURNLEARN: kf = this type's measured rate / that).
        need (s8t490 EDGEWAY): the turn is over as soon as the way ahead is inside for that many metres"""
        v = max(20.0, math.hypot(vx, vz)); h = math.atan2(vx, vz); b = bank; mn = self.dist(x, z); tout = 0.0; t = 0.0; done = 0.0
        while done < math.radians(deg) and t < 25.0:
            if need is not None and self.ray(x, z, math.sin(h), math.cos(h), need) >= need: break
            if t >= lag: w = side * bmax - b; b += max(-rr * dt, min(rr * dt, w))
            dh = kf * 9.81 * math.tan(math.radians(max(-80.0, min(80.0, b)))) / v * dt
            x += math.sin(h + 0.5 * dh) * v * dt; z += math.cos(h + 0.5 * dh) * v * dt; h += dh; t += dt
            if dh * side > 0: done += abs(dh)
            q = self.dist(x, z)
            if q < mn: mn = q
            if q < 0.0: tout += dt
        return mn, tout

def load(here, level, log=print):
    """Maps/<level>/bounds.bin, made from the level's archives when missing / old -> Bounds or None (None = the old rectangle rules)"""
    fp = os.path.join(here, "Maps", level, "bounds.bin")
    try:
        raw = zlib.decompress(open(fp, "rb").read()); k = struct.unpack_from("<I", raw, 0)[0]; meta = json.loads(raw[4:4 + k])
        if meta.get("ver") == VER:
            p = 4 + k; nn = meta["n"] ** 2; return Bounds(meta, raw[p:p + 2 * nn], raw[p + 2 * nn:])
    except (OSError, ValueError, KeyError, struct.error, zlib.error): pass
    import time
    t0 = time.time()
    try: r = make(*level_files(here, level))
    except Exception as e: log(f"BOUNDS {level}: not read from the level ({e!r}) - the combat area rectangle is used"); return None
    if r is None: log(f"BOUNDS {level}: no usable area in the level's files - the combat area rectangle is used"); return None
    meta, db, mb = r; h = json.dumps(meta).encode()
    try:
        tmp = fp + ".tmp"
        with open(tmp, "wb") as f: f.write(zlib.compress(struct.pack("<I", len(h)) + h + db + mb, 6))
        os.replace(tmp, fp)
    except OSError as e: log(f"BOUNDS {level}: bounds.bin not written ({e!r})")
    log(f"BOUNDS {level}: read from the level in {time.time() - t0:.1f} s -> bounds.bin")
    return Bounds(meta, db, mb)
