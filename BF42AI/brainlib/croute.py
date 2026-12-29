"""s8t513 CROUTE (by the BattleGroup42 player, patch of 2026-12-28; checked and adapted here): the cell loop of vnav.VNav.step for land routes in C (croute_c.dll, source croute.c) - the same numbers in the same order, so the same routes; used by the route
helpers of secondcore.py. Why: two helpers in pure Python kept two of four processor cores (and their shared cache) busy, the game fell to 47-80 frames a second in long fights.
Anything special (amphibious plans, no DLL, an unknown price) -> False: the Python loop does it. Switch croute (0 = off).
The layers are copied once per map object: secondcore.Work.sync puts a NEW object in place whenever a layer changed, so the object itself is the key of the copy."""
import ctypes as C, math, os, array
from . import vnav as V
class S(C.Structure):
    _fields_ = [(n, C.c_int) for n in ("w", "h", "g", "goal_only")] + [(n, C.c_double) for n in ("c", "hf", "D2")] + [(n, C.c_void_p) for n in
        ("grid", "edge", "wall", "road", "near", "nearn", "bank", "slip", "ford", "hu", "cbin", "vdf", "vdm", "dyn", "hollow", "pline", "dear", "lwx", "rg", "hd", "hgt", "hyp", "hp")] + [(n, C.c_double) for n in
        ("road_off", "near_x", "near_road", "clut_x", "clut_n", "bank_x", "slip_x", "dyn_x", "ford_x", "edge_x", "vdeck_x", "ford_s", "hr1", "hr2", "hr3", "hr4")] + [(n, C.c_void_p) for n in
        ("cost", "prev", "exv", "exs", "q")] + [(n, C.c_longlong) for n in ("qn", "qmax", "n", "cap")] + [("best_h", C.c_double), ("best_k", C.c_int), ("k", C.c_int), ("f", C.c_double), ("ex", C.c_void_p),
        ("cells", C.c_int), ("err", C.c_int)] + [(n, C.c_void_p) for n in ("blk", "zone", "expo", "tile", "tx", "tz")] + [("tw", C.c_int), ("nat", C.c_int), ("expo_q", C.c_double), ("zone_x", C.c_double)]
class G(C.Structure):
    _fields_ = [(n, C.c_double) for n in ("x0", "z0", "c")] + [("w", C.c_int), ("h", C.c_int)] + [(n, C.c_void_p) for n in ("road", "hu", "gh")] + [(n, C.c_double) for n in ("gx0", "gz0", "gs", "gq", "r1", "r2", "r3", "r4")] + [("nx", C.c_int), ("nz", C.c_int)]
EX = C.CFUNCTYPE(C.c_double, C.c_int); NAN = float("nan"); _L = [None, None]; _K = {}
def lib():
    if _L[0] is None:
        try: _L[0] = C.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), "croute_c.dll")); _L[0].cr_run.argtypes = [C.c_void_p, C.c_longlong]; _L[0].cr_size.restype = C.c_int
        except (OSError, AttributeError): _L[0] = False
        if _L[0] and (_L[0].cr_size() != C.sizeof(S) or _L[0].cr_gsize() != C.sizeof(G)): _L[0] = False
        if _L[0]:
            D, P = C.c_double, C.c_void_p; _L[0].cr_climb.restype = D; _L[0].cr_climb.argtypes = [P, D, D, D, D, P]; _L[0].cr_low.argtypes = [P, D, D, D, D, D, P]; _L[0].cr_road.argtypes = [P, D, D, D, D, D]
            _L[0].cr_hidden.argtypes = [P, D, D, D, D, D, C.c_char_p, D]
    return _L[0]
def native(d, vn, s, n, keep):
    """the price descriptor d (secondcore.cost_of) as data for the C loop: zone(expo(threat | nothing)) in this order, or block; False: another one (the Python function is asked cell by cell)"""
    if d is None: return False
    if d[0] == "zone":
        s.zone = keep(_mark(d[1], n)); s.zone_x = d[2]; d = d[3]
        if d is None: s.nat = 1; return True
    if d[0] == "expo":
        if len(d[1]) < n: return False
        s.expo = keep(bytearray(d[1])); s.expo_q = d[2]; d = d[3]
        if d is None: s.nat = 1; return True
    if d[0] == "block": s.blk = keep(_mark(d[1], n)); s.nat = 1; return True
    if d[0] != "threat": return False
    if d[1]: s.blk = keep(_mark(d[1], n))
    if d[2]:
        c_ = d[3]; tx = [int((vn.x0 + (a + 0.5) * vn.c) // c_) for a in range(vn.w)]; tz = [int((vn.z0 + (b + 0.5) * vn.c) // c_) for b in range(vn.h)]
        ax, az = min(tx), min(tz); tw, th = max(tx) - ax + 1, max(tz) - az + 1; T = array.array("d", bytes(8 * tw * th))
        for (x, z), v in d[2].items():
            if ax <= x < ax + tw and az <= z < az + th: T[(z - az) * tw + x - ax] = v
        s.tile = keep(T); s.tx = keep(array.array("i", [t - ax for t in tx])); s.tz = keep(array.array("i", [t - az for t in tz])); s.tw = tw
    s.nat = 1; return True
def fast(cls):
    """vnav.VNav for the route helper: the straight-line tests of the smoothing in C"""
    if not lib(): return cls
    class Fast(cls):
        def _g(self):
            o = self.__dict__.get("_gk"); key = (self.road, self.ubr if hasattr(self, "ubr") else None, getattr(self, "gh", None), getattr(self, "ghm", None))
            if o is not None and all(a is b for a, b in zip(o[0], key)): return o[1]
            g = G(); n = self.w * self.h; hold = []
            def keep(b): hold.append(b); return _addr(b if isinstance(b, bytearray) else memoryview(b).cast("B"))
            ok = self.c in (1, 2, 4, 8, 16); g.x0, g.z0, g.c, g.w, g.h = self.x0, self.z0, self.c, self.w, self.h; g.r1, g.r2, g.r3, g.r4 = V.HILL_RISE[1:]
            if self.road is not None and len(self.road) == n: g.road = keep(bytearray(self.road))
            if key[1]: g.hu = keep(_mark(key[1], n))
            H, m = key[2], key[3]; hill = ok and H is not None and m is not None and getattr(H, "typecode", "") == "H" and len(H) == m[3] * m[4]
            if hill: g.gh = keep(array.array("H", H)); g.gx0, g.gz0, g.gs, g.nx, g.nz, g.gq = m
            r = self.__dict__["_gk"] = (key, (C.byref(g), ok, hill, g, hold)); return r[1]
        def _hp(self, hp):
            o = self.__dict__.get("_hpk")
            if o is None or o[0] != hp: a = array.array("d", [float(hp[i]) for i in range(5)]); o = self.__dict__["_hpk"] = (hp, a, _addr(memoryview(a).cast("B")))
            return o[2]
        def _climb_cost(self, a, b, hp):
            g = self._g(); return _L[0].cr_climb(g[0], a[0], a[1], b[0], b[1], self._hp(hp)) if g[2] else cls._climb_cost(self, a, b, hp)
        def _keeps_low(self, a, b, lim, hp):
            g = self._g(); return bool(_L[0].cr_low(g[0], a[0], a[1], b[0], b[1], lim, self._hp(hp))) if g[2] else cls._keeps_low(self, a, b, lim, hp)
        def _keeps_road(self, a, b, lim):
            g = self._g(); return bool(_L[0].cr_road(g[0], a[0], a[1], b[0], b[1], lim)) if g[1] and g[3].road else cls._keeps_road(self, a, b, lim)
        def _keeps_hidden(self, a, b, lim, xp):
            g = self._g(); return bool(_L[0].cr_hidden(g[0], a[0], a[1], b[0], b[1], lim, xp[0], xp[1])) if g[1] and type(xp[0]) is bytes and len(xp[0]) >= self.w * self.h else cls._keeps_hidden(self, a, b, lim, xp)
    Fast.__name__ = cls.__name__; return Fast
def _addr(b): return C.addressof((C.c_char * len(b)).from_buffer(b))
def _kept(name, src, n, make):
    """a flat copy of a map layer, made again when the layer is another object (a sync replaces it) or a dict / set of another size"""
    m = len(src) if hasattr(src, "__len__") else 0; o = _K.get(name)
    if o is None or o[0] is not src or o[1] != m or o[2] != n: a = make(); o = _K[name] = (src, m, n, a, _addr(memoryview(a).cast("B")) if not isinstance(a, bytearray) else _addr(a))
    return o[4]
def _raw(name, src, n):
    if src is None: return None
    if len(src) != n: raise ValueError(name)
    return _kept(name, src, n, lambda: bytearray(src))
def _sparse(name, d, n, f=lambda v: v):
    if not d: return None
    def mk():
        a = array.array("d", bytes(8 * n))
        for k, v in d.items():
            if 0 <= k < n: a[k] = f(v)
        return a
    return _kept(name, d, n, mk)
def _hyp(w, h):
    if _K.get("hyp", (0, 0))[:2] != (w, h): a = array.array("d", [math.hypot(x, z) for z in range(h) for x in range(w)]); _K["hyp"] = (w, h, a, _addr(memoryview(a).cast("B")))
    return _K["hyp"][3]
def _vd(vn, vd, n):
    def mk():
        f = bytearray(n); m = bytearray(n); w = vn.w
        for k, L in vd.items():
            f[k] = 1
            for q in L:
                dx, dz = q % w - k % w, q // w - k // w
                if (dx, dz) in V.EDGE_DIRS: m[k] |= 1 << V.EDGE_DIRS.index((dx, dz)); m[q] |= 1 << V.EDGE_DIRS.index((-dx, -dz))
        return f + m
    return _kept("vd", vd, n, mk)
def search(vn, j, beat=None, stop=None, d=None, cells=5000):
    """-> True: j is searched, vn.step(j) finishes it; False: not one for this loop (j is as it was); None: broken off (stop(), asked every 'cells' cells)"""
    L = lib()
    if not L or j["wc"] is not None or j["n"] or j.get("sm") is not None or len(j["open"]) != 1: return False
    n = vn.w * vn.h; s = S(); ex = j["extra"]; bad = []
    try:
        fd = vn.fordc if j.get("ford") else None; rd = vn.road; hp = j.get("hill"); ub = getattr(vn, "ubr", None) or (); vd = getattr(vn, "vd", None) or None
        s.w, s.h, s.g, s.c, s.hf, s.D2 = vn.w, vn.h, j["g"], vn.c, vn.c * V.ROAD_H if rd is not None else vn.c, math.sqrt(2.0)
        s.grid = _raw("grid", vn.grid, n); s.edge = _raw("edge", vn.edge, n); s.wall = _raw("wall", vn.wall, n); s.road = _raw("road", rd, n); s.near = _raw("near", vn.near, n); s.nearn = _raw("nearn", getattr(vn, "nearn", None), n)
        s.bank = _raw("bank", vn.bank, n); s.slip = _raw("slip", vn.slip_edge, n); s.ford = _raw("ford", fd, n)
        if ub: s.hu = _kept("hu", ub, n, lambda: _mark(ub, n))
        cb = getattr(vn, "cbin", None)
        if cb is not None and hp is not None: s.cbin = _raw("cbin", cb, n * 8)
        if vd is not None: s.vdf = _vd(vn, vd, n); s.vdm = s.vdf + n
        if vn.hollow: s.hollow = _sparse("hollow", vn.hollow, n, lambda v: V.HOLLOW_EXTRA * v)
        if vn.pline: p_ = vn.pline; s.pline = _kept("pline", p_, n, lambda: _marks(p_, n, V.PLINE_EXTRA))
        s.dear = _sparse("dear", vn.dear, n); s.lwx = _sparse("lwx", vn.lw, n, lambda v: V.LEARN_EXTRA * v)
        hd, op = vn.hd, vn.opened
        if hd or op:
            def mk():
                a = array.array("d", bytes(8 * n))
                for k in op: a[k] = op[k]
                for k in hd: a[k] = -V.HDRIVE_DISC
                return a
            s.hd = _kept("hd" + str(len(op)), hd, n, mk) if _K.get("op") is op else (_K.pop("hd" + str(len(op)), None), _K.__setitem__("op", op), _kept("hd" + str(len(op)), hd, n, mk))[2]
        if vn.hgt is not None: s.hgt = _kept("hgt", vn.hgt, n, lambda: array.array("d", vn.hgt))
        elif fd is not None or (hp is not None and cb is None): return False
        s.hyp = _hyp(vn.w, vn.h); s.road_off, s.near_x, s.near_road, s.clut_x, s.clut_n = V.ROAD_OFF, V.NEAR_EXTRA, V.NEAR_EXTRA * V.ROAD_NEAR_F, V.CLUTTER_EXTRA, V.CLUTTER_N
        s.bank_x, s.slip_x, s.dyn_x, s.ford_x, s.edge_x, s.vdeck_x, s.ford_s = V.WET_BANK_EXTRA, V.SLIP_EXTRA, V.DYN_EXTRA, V.FORD_EXTRA, V.FINE_EDGE_EXTRA, V.VDECK_EXTRA, V.FORD_SLOPE * vn.c
        s.hr1, s.hr2, s.hr3, s.hr4 = (q * vn.c for q in V.HILL_RISE[1:])
        if hp is not None: h_ = array.array("d", [float(hp[i]) for i in range(5)]); s.hp = _addr(memoryview(h_).cast("B"))
        if "wrk" not in _K or _K["wrk"][0] != n: _K["wrk"] = (n, bytearray(4 * n), bytearray(8 * n), bytearray(16 * (2 * n + 4096)), array.array("d", [1e18]) * n, bytearray(n), array.array("d", bytes(8 * n)))
        _n, prev, exv, q, inf, dyn, rgb = _K["wrk"]; cost = array.array("d", inf); exs = bytearray(n)
        for k in j["dyn"]:
            if 0 <= k < n: dyn[k] = 1
        rg = j.get("ring")
        if rg:
            for k, v in rg.items():
                if 0 <= k < n: rgb[k] = v
            s.rg = _addr(memoryview(rgb).cast("B"))
        try:
            s.dyn = _addr(dyn); s.cost = _addr(memoryview(cost).cast("B")); s.prev = _addr(prev); s.exv = _addr(exv); s.exs = _addr(exs); s.q = _addr(q); s.qmax = 2 * n + 4096; s.cap = j["cap"]; s.best_k = -1
            st = j["s"]; cost[st] = 0.0; C.cast(s.prev, C.POINTER(C.c_int))[st] = -1; C.cast(s.q, C.POINTER(C.c_double))[0] = 0.0; C.cast(s.q, C.POINTER(C.c_int))[2] = st; s.qn = 1
            hold = []
            def keep(b): hold.append(b); return _addr(b if isinstance(b, bytearray) else memoryview(b).cast("B"))
            if ex and not native(d, vn, s, n, keep):
                def cb_(k):
                    try: v = ex(k); return NAN if v is None else v
                    except Exception as e: bad.append(e); s.err = 1; return NAN
                fn = EX(cb_); s.ex = C.cast(fn, C.c_void_p)
            p = C.byref(s); r = 0
            while r == 0:
                r = L.cr_run(p, cells)
                if r == 0:
                    if beat is not None: beat()
                    if stop is not None and stop(): j["n"] = s.n; return None
        finally:
            for k in j["dyn"]:
                if 0 <= k < n: dyn[k] = 0
            if rg:
                for k in rg:
                    if 0 <= k < n: rgb[k] = 0.0
        if r > 3 or bad: return False
    except (ValueError, TypeError, KeyError, AttributeError, BufferError): return False
    pv = C.cast(s.prev, C.POINTER(C.c_int)); k = s.best_k if r == 3 else s.k; way = {}; a = k
    while a >= 0 and pv[a] >= 0 and a != st: way[a] = pv[a]; a = pv[a]
    j["prev"] = way; j["cost"] = {k: cost[k]}; j["n"] = s.n; j["best"] = (s.best_h, s.best_k) if s.best_k >= 0 else None; j["open"] = [] if r == 3 else [(s.f, k)]
    return True
def _mark(c, n):
    a = bytearray(n)
    for k in c:
        if 0 <= k < n: a[k] = 1
    return a
def _marks(c, n, v):
    a = array.array("d", bytes(8 * n))
    for k in c:
        if 0 <= k < n: a[k] = v
    return a
