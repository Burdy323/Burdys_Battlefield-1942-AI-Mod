"""s8t500 HILLSPEED: a climb costs a vehicle's route the time it really takes

FACTS [V server rounds bf1918 Amiens 2026-12-22, terrain under every VDRV / VSTUCK line]: the Mark IV drives 2.5-3 m/s on ground up to 5 degrees, 1.0 at 5-10 and
0.7 above 10 (every second sample there stands still), the FT17 climbs the same ground at 2; crater walls at (1290-1310,1024-1042) rise 2-3 m over 4 m. Routes led
straight through the craters: the tank map calls ground up to 30 degrees open, one metre costs one metre, and vnav's heights (one per 4 m cell, at its centre between
the terrain's own points) and climbcap.py's slope (over 8 m of them) read a crater as nearly flat (31 of 36 jams before a wall of 20 deg and more: under 15 deg there).
RULES [D]: (a) LEARN: for every land vehicle a brain driver takes along its route with full throttle, seconds and metres per climb bin (BINS, degrees over 4 m in the
driving direction, true terrain heights: tools/climbgen.py -> Maps/<level>/climb.bin) - by template, over all maps, hill_learned.json. (b) PRICE: a step uphill costs flat speed / speed there - 1 per metre
more (EXTRA_MAX), from MIN_S seconds of driving in the bin and MIN_FLAT_S on the flat on; a steeper bin costs at least as much as the one below it, and a bin not
driven yet goes on with the loss of the last one when the vehicle is a slow climber (TREND_F). No ground is closed: with no other way the route climbs. (c) the smoother takes no shortcut that costs more than the searched route. Switch hillspeed."""
import array, json, math, os, struct, zlib
try:
    from . import switches as _sw
    ON = _sw.flag("hillspeed", True)
except Exception: ON = True
BINS = (-5.0, 5.0, 10.0, 15.0, 20.0); RISE = tuple(math.tan(math.radians(b)) for b in BINS)   # bin 0 = the flat
SPAN_M, MIN_S, MIN_FLAT_S, GAIN_MIN, EXTRA_MAX, KEEP_S, TREND_F = 4.0, 20.0, 60.0, 0.35, 8.0, 3000.0, 0.75


def rise_bin(r):
    """the bin of a rise r (metres up per metre), None = downhill"""
    if r < RISE[0]: return None
    i = 0
    while i + 1 < len(RISE) and r >= RISE[i + 1]: i += 1
    return i


def bin_at(vn, x, z, hd):
    """the climb bin of the ground under a hull at (x, z) heading hd (radians from north)"""
    s, c = math.sin(hd) * SPAN_M / 2, math.cos(hd) * SPAN_M / 2; k = vn.k(x, z)
    if k is None or k in (getattr(vn, "ubr", None) or ()): return None   # (on a bridge the ground says nothing)
    return rise_bin((vn.ground(x + s, z + c) - vn.ground(x - s, z - c)) / SPAN_M)


def load(vn, path):
    """tools/climbgen.py's climb.bin -> vn.gh / vn.ghm (true terrain heights) and vn.cbin (8 climb bins per planner cell) -> True when it is there and fits"""
    vn.gh = vn.ghm = vn.cbin = None
    if not ON: return False
    try: raw = zlib.decompress(open(path, "rb").read())
    except (OSError, zlib.error): return False
    if raw[:5] != b"BFCL1": return False
    n = struct.unpack_from("<I", raw, 5)[0]; m = json.loads(raw[9:9 + n].decode()); p = 9 + n; a = m["nx"] * m["nz"]
    if (m["w"], m["h"]) != (vn.w, vn.h) or tuple(m["bins"]) != BINS or len(raw) != p + 2 * a + 8 * vn.w * vn.h: return False
    H = array.array("H"); H.frombytes(raw[p:p + 2 * a]); vn.gh = H; vn.ghm = (float(m["x0"]), float(m["z0"]), float(m["s"]), int(m["nx"]), int(m["nz"]), float(m["q"])); vn.cbin = raw[p + 2 * a:]
    return True


def extras(r):
    """[[seconds, metres] per bin] -> the price per metre of a step in each bin, None = nothing worth a price"""
    if r is None or r[0][0] < MIN_FLAT_S or r[0][1] <= 0.0: return None
    v0 = r[0][1] / r[0][0]; out = [0.0]; v = [v0]
    for i, (t, d) in enumerate(r[1:], 1):
        q = max(0.0, v[-1] - max(0.0, v[-2] - v[-1])) if len(v) > 1 and v[-1] < TREND_F * v0 else v[-1]   # hardly driven yet: it goes on losing what the last bin lost
        q = d / t if t >= MIN_S else (d + q * (MIN_S - t)) / MIN_S
        q = max(0.05, min(v[-1], q)); v.append(q); out.append(min(EXTRA_MAX, v0 / q - 1.0))
    out = [0.0 if e < GAIN_MIN else round(e, 3) for e in out]
    return tuple(out) if out[-1] > 0.0 else None


def write(path, types):
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"v": 1, "note": "s8t500 brainlib/hillspeed.py: per vehicle template and climb bin " + "/".join("%d" % b for b in BINS) + " deg: [seconds, metres] with full throttle on a route", "types": {k: [[round(a, 1), round(b, 1)] for a, b in v] for k, v in sorted(types.items())}}, f, indent=0)
    os.replace(path + ".tmp", path)


class HillSpeed:
    def __init__(self, crew, here):
        self.c = crew; self.path = os.path.join(here, "hill_learned.json"); self.n = {}; self.tr = {}; self.dirty = False; self.x = {}; self.t_save = 0.0
        try:
            for k, v in (json.load(open(self.path, encoding="utf-8")).get("types") or {}).items():
                if len(v) == len(BINS): self.n[str(k)] = [[float(a), float(b)] for a, b in v]
        except (OSError, ValueError, TypeError, AttributeError): pass
    def price(self, name):
        """-> the prices per climb bin for vehicle template name, None = it climbs well / not known yet"""
        k = (name or "").lower()
        if not ON: return None
        if k not in self.x: self.x[k] = extras(self.n.get(k))
        return self.x[k]
    def flat(self, name):
        """metres per second of vehicle template name on the flat, None = not known yet"""
        r = self.n.get((name or "").lower()); return r[0][1] / r[0][0] if r and r[0][0] >= MIN_FLAT_S else None
    def sample(self, r_, v, x, z, hd, thr, follow, now):
        """one drive tick of vehicle r_: heading hd (radians), throttle, follow = it drives along its route"""
        o = self.tr.get(r_); self.tr[r_] = q = (now, x, z, hd, thr > 0.9 and follow)
        if not ON or o is None or not (o[4] and q[4]): return
        dt = now - o[0]; d = (x - o[1]) * math.sin(hd) + (z - o[2]) * math.cos(hd)
        if not 0.02 < dt < 1.0 or abs(d) > 25.0 * dt + 1.0: return
        b = bin_at(self.c.vn, (x + o[1]) / 2, (z + o[2]) / 2, hd) if self.c.vn is not None else None
        if b is None: return
        k = (v.get("name") or "").lower(); r = self.n.setdefault(k, [[0.0, 0.0] for _ in BINS])[b]; r[0] += dt; r[1] += max(0.0, d); self.dirty = True; self.x.pop(k, None)
        if r[0] > KEEP_S: r[0] *= 0.5; r[1] *= 0.5   # the newest rounds count
    def save(self):
        if not (ON and self.dirty): return None
        try: write(self.path, self.n); self.dirty = False; return self.path
        except OSError: return None
