"""escape.py - s8t427 ESCAPE: a better way out for a vehicle that is stuck (USER 2026-12-11: 'bots routinely getting stuck' + 'Let's do all of them').
FACTS [V 41 logs of Hastings / Battle of Britain]: 473 of 781 VSTUCK are the 4th or later try at one spot; newest round (18:13): 8 places hold 108 of 147, a T54 at
(1805,1227) tried 14 times in 169 s, an M35 at (1210,897) 8 times in 61 s - each try was the same two moves (3 s straight back, 3 s straight forward), then the
same route into the same spot. Offline (scratchpad t427 cmp.py, T54 with hidden objects on 14 routes): a wedged tank needs several short moves to and fro; single
straight rays (the first version of this module) moved it 1-2 m each, 40 tries long.
RULE [D]: from the ESC_N-th stuck in a row at one spot the timed moves end. The vehicle looks for a way out the way a driver shunts:
  search    (HullSearch) poses of the hull (0.5 m, 15 deg) joined by short moves - straight, left and right lock, forward and back, with the turning circle of its
            kind - that keep the hull's outline off metal, deep blocked ground, slopes into water, other vehicles and the objects met here; the cheapest chain
            that brings it ESC_GO_M away onto open ground, not where an earlier try ended. SLICE_MS per loop for all vehicles together
  known     a heading by which a vehicle came free here before (drivemem.way_out: kept over the rounds) makes that side cheaper
The moves are driven one after the other; a move that gains no ground for ESC_NOPROG_S means an object the map does not know: it is put in front of that end of the
hull (a turn: only barred from that pose) and the search runs again, at most ESC_OPTS times per stuck. No chain at all -> one gear, then the other. Out: the spot costs this vehicle ESC_ZONE_COST per m
within ESC_ZONE_R for ESC_ZONE_S, so the new route goes another way; the heading is remembered for everybody. Switch escape.
The state is st["wayout"] / ["wayout_sp"] / ["wayout_zone"] - st["esc"] is the APC escort's (crew.apc_escort)."""
import heapq, math, time
from . import switches as _sw
from .core import wrap
from . import vunder as _vu   # s8t495
from . import slowmove as _slow500, hillspeed as _hs500   # s8t500 SLOWMOVE / HILLSPEED
DROP_K = 0.7   # [D] s8t500: a steep way down costs this share of the climb back
ON = _sw.flag("escape", True)
ESC_N, ESC_OPTS, ESC_AGAIN = 2, 6, 14
ESC_GO_M, ESC_OUT_M = 8.0, 5.0
ESC_NOPROG_S, ESC_NOPROG_M, ESC_MAX_S, ESC_ALL_S = 1.6, 0.6, 9.0, 40.0
ESC_V = 3.0
ESC_ZONE_R, ESC_ZONE_COST, ESC_ZONE_S = 9.0, 5.0, 90.0
ESC_SPOT_M, ESC_SPOT_S = 12.0, 150.0
ESC_OBJ_R = 0.6
SLICE_MS, ESC_NODES = 6.0, 4000
W, CW, NH = 76, 38, 24               # search window in 0.5 m cells (38 m), its middle, headings of 15 deg
HD = 360.0 / NH
KTURN = {"car": 0.17, "half": 0.19, "track": 0.42}   # 1/m at full lock at walking speed (car / half [V fit309]; a tank turns 38 deg/s at 1-2 m/s)


def hd_of(dx, dz): return math.degrees(math.atan2(dx, dz))


D8 = [sum(3 << (2 * b) for b in range(8) if (a >> b) & 1) for a in range(256)]
def _dbl(r):
    """each bit of r twice (1 m cells -> 0.5 m cells)"""
    o = s = 0
    while r: o |= D8[r & 255] << s; s += 16; r >>= 8
    return o


def _rows(buf, w, h, x0, z0, n, out):
    """n rows of n bits of a bit map from (x0, z0); outside the map = out (0 / 1)"""
    R = []; full = (1 << n) - 1; lo, hi = max(0, x0), min(w, x0 + n); m = ((1 << max(0, hi - lo)) - 1) << (lo - x0) if hi > lo else 0
    for q in range(z0, z0 + n):
        if not 0 <= q < h or not m: R.append(full if out else 0); continue
        a = q * w + lo; b = (int.from_bytes(buf[a >> 3:((a + hi - lo) >> 3) + 1], "little") >> (a & 7)) << (lo - x0); R.append((b & m) | (full & ~m if out else 0))
    return R


class HullSearch:
    """where a hull can stand round (x, z): one big integer per heading and level - level 1 the hull, 2 the hull 0.35 m slimmer, 3 0.7 m slimmer"""
    def __init__(self, vn, x, z, fp, amph=False, boxes=(), discs=()):
        self.vn = vn; self.ox = math.floor(x * 2.0) / 2.0 - CW * 0.5; self.oz = math.floor(z * 2.0) / 2.0 - CW * 0.5; self.fp = fp; self.C = {}; self.n = 0
        n1 = W // 2 + 1; P = 3; n = n1 + 2 * P; fw, fh = vn.fw, vn.fh; fx0, fz0 = int(math.floor(self.ox - vn.x0)), int(math.floor(self.oz - vn.z0)); hx, hz = int(round((self.ox - vn.x0 - fx0) * 2)), int(round((self.oz - vn.z0 - fz0) * 2)); full = (1 << n1) - 1; fw2 = (1 << W) - 1
        raw = _rows(vn.fine, fw, fh, fx0 - P, fz0 - P, n, 1); zero = [0] * n; free = _rows(vn.free, fw, fh, fx0 - P, fz0 - P, n, 0) if vn.free is not None else zero
        slip = _rows(vn.slip, fw, fh, fx0 - P, fz0 - P, n, 0) if vn.slip is not None and not amph else zero
        mesh = _rows(vn.mesh5, fw * 2, fh * 2, fx0 * 2, fz0 * 2, n1 * 2, 0) if vn.mesh5 is not None else None
        occ = opn = 0
        for j in range(n1):
            q = j + P; r = raw[q]; u, d_ = raw[q - 1], raw[q + 1]
            deep = r & (r >> 1) & (r << 1) & (r >> 2) & (r << 2) & u & d_ & raw[q - 2] & raw[q + 2] & (u >> 1) & (u << 1) & (d_ >> 1) & (d_ << 1)
            if deep and vn.free is not None:   # round an object the map knows exactly the metal counts, not the growth
                for a in range(-P, P + 1): f = free[q + a]; deep &= ~(f | (f >> 1) | (f << 1) | (f >> 2) | (f << 2))
            wet = 0
            if amph and vn.wetf is not None and r:   # (a swimmer: water is open ground)
                for a in range(n1):
                    if (r >> (a + P)) & 1 and vn.wetf(vn.x0 + fx0 + a + 0.5, vn.z0 + fz0 + j + 0.5): wet |= 1 << a
            b = _dbl((((deep | slip[q]) >> P) & full) & ~wet); rr = _dbl((r >> P) & full); o1 = _dbl((((~r | free[q]) & ~slip[q]) >> P & full) | wet)
            for s in (0, 1):
                k = 2 * j + s - hz
                if not 0 <= k < W: continue
                m = b | ((mesh[2 * j + s] if vn.mesh_open else mesh[2 * j + s] & rr) if mesh is not None else 0)
                occ |= ((m >> hx) & fw2) << (k * W); opn |= ((o1 >> hx) & fw2) << (k * W)
        for (bx, bz, sn, cs, x0, x1, z0, z1) in boxes:   # other vehicles: their footprint in their own frame
            R = math.hypot(max(abs(x0), abs(x1)), max(abs(z0), abs(z1))) + 0.3; ia, ib = int((bx - R - self.ox) * 2), int((bx + R - self.ox) * 2) + 1; ja, jb = int((bz - R - self.oz) * 2), int((bz + R - self.oz) * 2) + 1
            for j in range(max(0, ja), min(W, jb + 1)):
                for i in range(max(0, ia), min(W, ib + 1)):
                    dx, dz = self.ox + i * 0.5 + 0.25 - bx, self.oz + j * 0.5 + 0.25 - bz; a, b = dx * sn + dz * cs, dx * cs - dz * sn
                    if z0 - 0.2 <= a <= z1 + 0.2 and x0 - 0.2 <= b <= x1 + 0.2: occ |= 1 << (j * W + i)
        for (bx, bz, r) in discs:
            for j in range(max(0, int((bz - r - self.oz) * 2)), min(W, int((bz + r - self.oz) * 2) + 1)):
                for i in range(max(0, int((bx - r - self.ox) * 2)), min(W, int((bx + r - self.ox) * 2) + 1)):
                    if math.hypot(self.ox + i * 0.5 + 0.25 - bx, self.oz + j * 0.5 + 0.25 - bz) <= r + 0.2: occ |= 1 << (j * W + i)
        self.occ, self.opn = occ, opn
    def grid(self, h, lv):
        """the cells where the middle of a hull of heading h (index) touches something at level lv"""
        q = self.C.get((h, lv))
        if q is not None: return q
        a = math.radians(h * HD); sn, cs = math.sin(a), math.cos(a); cut = (0.0, 0.35, 0.7)[lv - 1]; x0, x1, z0, z1 = self.fp[0] + cut, self.fp[1] - cut, self.fp[2] + cut, self.fp[3] - cut
        nl, nw = max(2, int((z1 - z0) / 0.5) + 1), max(2, int((x1 - x0) / 0.5) + 1); off = set()
        for i in range(nl + 1):
            al = z0 + (z1 - z0) * i / nl
            for k in range(nw + 1):
                if 0 < i < nl and 0 < k < nw and (i + k) % 2: continue
                la = x0 + (x1 - x0) * k / nw; off.add((int(math.floor((al * sn + la * cs) * 2.0 + 0.5)), int(math.floor((al * cs - la * sn) * 2.0 + 0.5))))
        o = self.occ; q = 0
        for dx, dz in off:
            s = dz * W + dx; q |= (o >> s) if s >= 0 else (o << -s)
        self.C[(h, lv)] = q; return q
    def level(self, i, j, h):
        b = j * W + i
        if not (self.grid(h, 1) >> b) & 1: return 0
        if not (self.grid(h, 2) >> b) & 1: return 1
        return 2 if not (self.grid(h, 3) >> b) & 1 else 3
    def gridm(self, h, gm):
        """s8t429 PULLOFF: the cells where the middle of a hull of heading h stands in the marked cells gm (a big integer as occ)"""
        q = self.C.get((h, "gm"))
        if q is None: o = self.occ; self.occ = gm; self.C.pop((h, 9), None); q = self.C[(h, "gm")] = self._raw(h); self.occ = o
        return q
    def _raw(self, h):
        k = self.C.pop((h, 1), None); q = self.grid(h, 1); self.C.pop((h, 1), None)
        if k is not None: self.C[(h, 1)] = k
        return q
    def rise(self, hp, ax, az, bx, bz, d):
        """s8t500: what the climb from a to b (d metres) costs a vehicle of prices hp (brainlib/hillspeed.py); steep ground down = most of the way back up"""
        r = (self.height(bx, bz) - self.height(ax, az)) / d; b = _hs500.rise_bin(abs(r))
        return 0.0 if not b else hp[b] * d if r > 0.0 else hp[b] * d * DROP_K if b >= 3 else 0.0
    def height(self, x, z):
        k = (int(x * 2.0), int(z * 2.0)); y = self.H.get(k)
        if y is None: y = self.H[k] = self.vn.ground(x, z)
        return y
    def run(self, x, z, hull, kd, g=1.0, avoid=(), prefer=(), ban=(), go=ESC_GO_M, gm=None, nodes=None, heur=None, hp=None):
        """generator (a yield every 24 poses); its value: [(gear, turn -1 / 0 / 1, metres, x, z, heading at its end)] or None"""
        k = KTURN[kd] * min(1.15, max(0.6, g)); st_t = math.radians(HD) / k; n_t = max(1, int(round(st_t / 0.7))); moves = []
        for sg in (1, -1): moves += [(sg, 0, 0.75, 1), (sg, 1, st_t, n_t), (sg, -1, st_t, n_t)]
        self.H = {}; hp = None if hp is None or self.vn.k(x, z) in (getattr(self.vn, "ubr", None) or ()) else hp   # (on a bridge the ground says nothing)
        hi = int(round(hull / HD)) % NH; i0, j0 = int((x - self.ox) * 2), int((z - self.oz) * 2); s0 = (i0, j0, hi); l0 = self.level(i0, j0, hi)
        op = [(0.0, 0, x, z, math.radians(hi * HD), s0, l0, 0, 0)]; G = {s0: 0.0}; prev = {}; shut = set(); cnt = n = 0; end = None
        while op:
            _f, _c, px, pz, ph, s, lv, sg0, t0 = heapq.heappop(op)
            if s in shut: continue
            shut.add(s); n += 1; gs = G[s]; self.n = n
            if math.hypot(px - x, pz - z) >= go and lv == 0 and (self.opn >> (s[1] * W + s[0])) & 1 and (gm is None or not (self.gridm(s[2], gm) >> (s[1] * W + s[0])) & 1) and not any(math.hypot(px - q[0], pz - q[1]) < 5.0 for q in avoid): end = s; break
            if n > (nodes or ESC_NODES): break
            if n % 24 == 0: yield
            for sg, t, d, m_ in moves:
                qx, qz, h, l1, bad = px, pz, ph, lv, False; dh = t * math.radians(HD) / m_; ds = d / m_ * sg
                for _ in range(m_):
                    qx += math.sin(h + dh * 0.5) * ds; qz += math.cos(h + dh * 0.5) * ds; h += dh; i, j = int((qx - self.ox) * 2), int((qz - self.oz) * 2)
                    if not (14 <= i < W - 14 and 14 <= j < W - 14): bad = True; break
                    l2 = self.level(i, j, int(round(math.degrees(h) / HD)) % NH)
                    if l2 > l1: bad = True; break
                    l1 = l2
                if bad or (ban and any(q[3] == sg and q[4] == t and math.hypot(px - q[0], pz - q[1]) < 1.0 and abs(wrap(math.degrees(ph) - q[2])) < 20.0 for q in ban)): continue
                ns = (i, j, int(round(math.degrees(h) / HD)) % NH)
                if ns in shut: continue
                c = d * (1.0 if sg > 0 else 1.15) + 1.2 * l1 + (0.25 if t else 0.0)
                if sg0 and sg != sg0: c += 2.0
                elif sg0 and t != t0: c += 0.4
                if hp is not None: c += self.rise(hp, px, pz, qx, qz, d)
                rr = math.hypot(qx - x, qz - z)
                if prefer and rr > 3.0 and not any(abs(wrap(hd_of(qx - x, qz - z) - p)) < 40.0 for p in prefer): c += 0.6 * d
                ng = gs + c
                if ng < G.get(ns, 1e9) - 1e-6: G[ns] = ng; prev[ns] = (s, sg, t, d, qx, qz, math.degrees(h)); cnt += 1; heapq.heappush(op, (ng + (max(0.0, go - rr) if heur is None else heur(qx, qz)), cnt, qx, qz, h, ns, l1, sg, t))
        if end is None: return None
        out = []
        while end != s0: p = prev[end]; out.append(p[1:]); end = p[0]
        out.reverse(); m = []; a = 0
        for q in out:
            if m and m[-1][0] == q[0] and m[-1][1] == q[1] and (q[1] == 0 or a < 9): m[-1] = (q[0], q[1], m[-1][2] + q[2]) + q[3:]; a += 1
            else: m.append(q); a = 1
        return m


class Escape:
    def __init__(self, crew): self.c = crew; self.n_log = 0; self.t_loop = 0.0; self.used = 0.0

    def _log(self, s):
        if self.n_log < 160: self.n_log += 1; self.c.ctx.log(s)

    def _fp(self, v): return tuple(((self.c.vdata.get((v.get("name") or "").lower()) or {}).get("footprint") or (-1.3, 1.3, -2.8, 2.9))[:4])

    def _around(self, v, x, z):
        """other vehicles within reach: boxes for HullSearch"""
        out = []; c = self.c; y = v.get("y") or 0.0
        for r_, o in c.veh.v.items():
            if r_ == v.get("root") or o.get("x") is None or not c.veh.alive(o) or abs(o["x"] - x) > 22.0 or abs(o["z"] - z) > 22.0 or abs((o.get("y") or 0.0) - y) > 3.5: continue
            fx, fz = o.get("fx") or 0.0, o.get("fz"); fz = 1.0 if fz is None or (fz == 0.0 and fx == 0.0) else fz; n = math.hypot(fx, fz) or 1.0; hb = c.plane_hull(o) if hasattr(c, "plane_hull") else None
            fp = (c.vdata.get((o.get("name") or "").lower()) or {}).get("footprint") or (-1.5, 1.5, -3.2, 3.2)
            for b in (hb or [tuple(fp[:4])]): out.append((o["x"], o["z"], fx / n, fz / n) + tuple(b))
        return out

    def _object(self, v, sp, x, z, hull, push):
        """what it pushed against: a disc in front of that end of the hull; the second one at the same end: its whole width"""
        fp = self._fp(v); e = (fp[3] + ESC_OBJ_R + 0.3) if push > 0 else (fp[2] - ESC_OBJ_R - 0.3); h = math.radians(hull); s, c = math.sin(h), math.cos(h); ox, oz = x + s * e, z + c * e
        two = any(math.hypot(q[0] - ox, q[1] - oz) < 2.0 for q in sp["obj"])
        for la in ((0.0,) if not two else (fp[0] * 0.8, 0.0, fp[1] * 0.8)): sp["obj"].append((ox + c * la, oz - s * la, ESC_OBJ_R))
        del sp["obj"][:-18]

    def begin(self, i, v, st, x, z, hull, push, now, nl):
        """-> True: a way out is looked for / driven (st['esc'])"""
        if not ON or self.c.vn is None: return False
        sp = st.get("wayout_sp")
        if sp is None or math.hypot(x - sp["x"], z - sp["z"]) > ESC_SPOT_M or now - sp["t"] > ESC_SPOT_S: sp = st["wayout_sp"] = dict(x=x, z=z, t=now, n=0, obj=[], ends=[], ban=[], bad=0)
        sp["t"] = now; self.c.ctx.inc("esc_begin"); self._object(v, sp, x, z, hull, push)
        st["wayout"] = dict(n=0, again=0, t0=now, x0=x, z0=z, push=push); self._look(i, v, st, x, z, hull); return True

    def leave(self, i, v, st, x, z, hull, now):
        """s8t495 VUNDER: a way out from here though nothing was pushed against (no object in front of the hull) -> True"""
        if not ON or self.c.vn is None: return False
        sp = st.get("wayout_sp")
        if sp is None or math.hypot(x - sp["x"], z - sp["z"]) > ESC_SPOT_M or now - sp["t"] > ESC_SPOT_S: sp = st["wayout_sp"] = dict(x=x, z=z, t=now, n=0, obj=[], ends=[], ban=[], bad=0)
        sp["t"] = now; self.c.ctx.inc("esc_leave"); st["wayout"] = dict(n=0, again=0, t0=now, x0=x, z0=z, push=1.0); self._look(i, v, st, x, z, hull); return True

    def _look(self, i, v, st, x, z, hull, stage=0):
        """starts a search; stage 0 = not to where an earlier try ended, 1 = anywhere, 2 = with the newest objects only"""
        c = self.c; e = st["wayout"]; sp = st["wayout_sp"]; vd = c.vdrv; kd = vd.kind(v)[0] if vd is not None else "track"; g = vd.gain(v) if vd is not None else 1.0; dm = getattr(c, "dmem", None)
        if stage == 0 and not sp["ends"]: stage = 1
        if stage == 2: sp["obj"] = sp["obj"][-1:]
        if stage != 1 or e.get("hs") is None or e["hs_xz"] != (x, z, hull): e["hs"] = HullSearch(c.vn, x, z, self._fp(v), bool(c.amphibious(v)), self._around(v, x, z), sp["obj"]); e["hs_xz"] = (x, z, hull); self.c.ctx.inc("vunder_mask", 1 if _vu.mask(e["hs"], c.vn, v.get("y"), bool(c.amphibious(v))) else 0)   # s8t495 VUNDER (1)
        e["job"] = e["hs"].run(x, z, hull, kd, g, sp["ends"][-4:] if stage == 0 else (), (dm.outs(x, z)[:2] if dm is not None and stage == 0 else ()), sp["ban"][-12:], hp=self._price(v)); e["stage"] = stage; e["ms"] = e.get("ms", 0.0); e["mv"] = None

    def _price(self, v):
        h = getattr(self.c, "hill", None); return h.price(v.get("name")) if h is not None else None
    def _slowk(self, v):
        h = getattr(self.c, "hill", None); return _slow500.slow_k(h.flat(v.get("name"))) if h is not None else 1.0
    def _slice(self, i, v, st, x, z, hull, now):
        """a piece of the search -> True when its moves are known"""
        e = st["wayout"]; t0 = time.perf_counter()
        if now != self.t_loop: self.t_loop = now; self.used = 0.0
        mv = "wait"
        while self.used + (time.perf_counter() - t0) * 1000.0 < SLICE_MS:
            try: next(e["job"])
            except StopIteration as q: mv = q.value; break
        ms = (time.perf_counter() - t0) * 1000.0; self.used += ms; e["ms"] += ms; self.c.ctx.inc("esc_ms", int(ms * 10))
        if mv == "wait": return False
        if mv is None and e["stage"] < 2 and not (e["stage"] == 1 and len(st["wayout_sp"]["obj"]) < 2): self._look(i, v, st, *e["hs_xz"], stage=e["stage"] + 1); return False
        sp = st["wayout_sp"]; how = "search" if mv else "gear"; sp["n"] += 1; self.c.ctx.inc("esc_" + how); sg0 = e["push"]
        if not mv:   # no chain of moves is known: the gear that did not fail, then the other, straight or on one lock
            k = sp["bad"]; sp["bad"] += 1; sg = -1 if sg0 > 0 else 1
            if k % 4 >= 2: sg = -sg
            t = (0, 0, 1, -1, -1, 1)[k % 6]; mv = [(sg, t, 6.0, x, z, hull + 60.0 * t)]
        e["mv"] = list(mv); e["job"] = None; e["sk"] = self._slowk(v); self._start(e, x, z, hull, now)
        self._log(f"VESCAPE bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f} by {how} {e['stage']} ({e['hs'].n} poses, {e['ms']:.0f} ms, try {sp['n']} here, objects {len(sp['obj'])}): " + ", ".join(("fwd" if m[0] > 0 else "back") + ("" if m[1] == 0 else " right" if m[1] > 0 else " left") + f" {m[2]:.1f}" for m in mv[:9]))
        e["ms"] = 0.0; return True

    def _start(self, e, x, z, hull, now):
        m = e["mv"][0]; e.update(tm=now, px=x, pz=z, ph=hull, pt=now, until=now + min(ESC_MAX_S, 2.5 + m[2] * 0.9) * e.get("sk", 1.0), gone=0.0, lx=x, lz=z)

    def drive(self, i, v, st, x, z, hull, now):
        """-> (steer, throttle) while st['esc'] stands; ends it"""
        e = st["wayout"]; sp = st["wayout_sp"]; st["back_until"] = now + 0.3; st["why"] = "escape"; spd = st.get("spd", 0.0)
        if now - e.get("tl", now) > 3.0: st.pop("wayout", None); st["back_until"] = 0.0; return 0.0, 0.0   # something else drove it meanwhile
        e["tl"] = now
        if e.get("job") is not None:
            if now - e["t0"] > ESC_ALL_S: self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
            if not self._slice(i, v, st, x, z, hull, now): return 0.0, 0.0
        sg, t, L, ex, ez, eh = e["mv"][0]; e["gone"] += math.hypot(x - e["lx"], z - e["lz"]); e["lx"], e["lz"] = x, z
        done = (wrap(eh - hull) * t - max(0.0, st.get("hrate", 0.0) * t) * 0.25 < 3.0 or e["gone"] > 1.8 * L + 1.0) if t else L - e["gone"] <= (0.4 if len(e["mv"]) == 1 else 0.15 * spd + 0.1)
        if done:
            e["mv"].pop(0)
            if not e["mv"] and math.hypot(x - e["x0"], z - e["z0"]) >= ESC_OUT_M: self.finish(i, v, st, x, z, now, True); return 0.0, 0.0
            if not e["mv"] or math.hypot(x - ex, z - ez) > 1.6:   # off the planned pose: look again from here
                e["again"] += 1
                if e["again"] > ESC_AGAIN: self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
                self._look(i, v, st, x, z, hull); return 0.0, 0.0
            self._start(e, x, z, hull, now); sg, t, L, ex, ez, eh = e["mv"][0]
        if math.hypot(x - e["px"], z - e["pz"]) >= ESC_NOPROG_M or abs(wrap(hull - e["ph"])) > 10.0: e["px"], e["pz"], e["ph"], e["pt"] = x, z, hull, now
        if now - e["pt"] > ESC_NOPROG_S and now - e["pt"] < _slow500.MAX_S and _slow500.goes(now - e["pt"], math.hypot(x - e["px"], z - e["pz"]), abs(wrap(hull - e["ph"]))): self.c.ctx.inc("esc_slow"); slow = True   # s8t500 SLOWMOVE: this move goes, slowly
        else: slow = False
        if now > e["until"] or (now - e["pt"] > ESC_NOPROG_S and not slow):
            if math.hypot(x - e["x0"], z - e["z0"]) >= ESC_GO_M * 0.9: self.finish(i, v, st, x, z, now, True); return 0.0, 0.0
            if now - e["pt"] > ESC_NOPROG_S and not slow:   # this move does not go from this pose, whatever is in its way
                sp["ban"].append((x, z, hull, sg, t)); self.c.ctx.inc("esc_blocked")
                if t == 0: self._object(v, sp, x, z, hull, sg)
            e["n"] += 1; e["push"] = float(sg)
            if now - e["t0"] > ESC_ALL_S * e.get("sk", 1.0) or e["n"] >= ESC_OPTS: self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
            self._look(i, v, st, x, z, hull); return 0.0, 0.0
        er = wrap(eh - hull)
        if t: s = float(t) * min(1.0, 0.35 + abs(er) / 25.0)
        else: s = max(-0.6, min(0.6, er / 25.0)) if abs(er) > 3.0 else 0.0
        return s * self.c._sign(v, sg), (float(sg) if spd < ESC_V else 0.0)

    def finish(self, i, v, st, x, z, now, ok):
        e = st.pop("wayout", None) or {}; sp = st["wayout_sp"]; x0, z0 = e.get("x0", sp["x"]), e.get("z0", sp["z"]); d = math.hypot(x - x0, z - z0); st["back_until"] = 0.0; st["stuck"] = None; ok = ok and d >= ESC_OUT_M
        self.c.ctx.inc("esc_ok" if ok else "esc_fail"); sp["ends"].append((x, z))
        if ok:
            dm = getattr(self.c, "dmem", None)
            if dm is not None: dm.way_out(x0, z0, hd_of(x - x0, z - z0))
            st["wayout_zone"] = (x0, z0, now + ESC_ZONE_S)
        if self.c.vdrv is not None and (st.get("vd") or {}).get("lw", 99.0) >= 8.0:   # the arcs go round what it met here (not in a lane: rule at vdrive.bump)
            ob = st.setdefault("vd", {}).setdefault("objs", []); ob += [[q[0], q[1], now + 45.0, 1] for q in sp["obj"][-9:] if math.hypot(q[0] - x, q[1] - z) > 4.5]; del ob[:-24]
        st["goal"] = None; st["path"] = None; st["job"] = None
        self._log(f"VESCAPE bot{i} {v.get('name')} {'OUT' if ok else 'no way'} after {now - e.get('t0', now):.0f} s: {d:.0f} m from ({x0:.0f},{z0:.0f}), blocked {e.get('n', 0)} times")

    def extra(self, st, ex, now):
        """the route search's extra cost with the spot this vehicle just left made dear"""
        q = st.get("wayout_zone")
        if q is None: return ex
        if now > q[2]: st.pop("wayout_zone", None); return ex
        vn = self.c.vn; cells = set(); n = int(ESC_ZONE_R // vn.c) + 1
        for a in range(-n, n + 1):
            for b in range(-n, n + 1):
                if math.hypot(a * vn.c, b * vn.c) <= ESC_ZONE_R:
                    k = vn.k(q[0] + a * vn.c, q[1] + b * vn.c)
                    if k is not None: cells.add(k)
        def f(k):
            e = ex(k) if ex else 0.0
            return None if e is None else e + (ESC_ZONE_COST if k in cells else 0.0)
        if ex is None or getattr(ex, "d", None) is not None: f.d = ("zone", cells, ESC_ZONE_COST, getattr(ex, "d", None))   # s8t442 SECONDCORE
        return f
