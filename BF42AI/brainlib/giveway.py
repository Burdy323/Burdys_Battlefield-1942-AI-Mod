"""brainlib/giveway.py - s8t429 PULLOFF: a vehicle in another one's way drives aside (switch pulloff)

USER 2026-12-12: 'there still are some pretty bad traffic jams, especially around one lane bridges' + 'noticed an APC just sitting in the middle of the runway'.
FACTS [V replay 20261212-112636 + log, EoD Operation Hastings]: the T63 (1690,1300) left the lane westward while the T54 wanted in eastward - both stood nose to
nose at its mouth 70 s, backing straight and coming back, with 13 m of open ground beside them; Razorback's 65 m lane (1186,576)-(1141,625) held 6 vehicles for
3 minutes, because those that waited for it stood at (1141,625), in the way of those that came out; an M125 mortar carrier stood 87 s on the US take-off line
(1449,129), a point of its retreat route, and another 60 s empty; every rule so far only backs off straight (vdrive.jam / way_out) or waits (gate).
RULES [D]:
 (1) MEET: two brain-driven vehicles that hold each other up: the one with more room round it (then the lower root) looks for the nearest pose whose hull is
     clear of the other one's way - its route, GW_LOOK_M ahead, as wide as it is + GW_PAD_M each side - with the hull search of escape.py (forward, back, turns,
     every map object and vehicle), drives there and stands until the other has passed (GW_HOLD_S at most). It finds none -> the other one looks; neither ->
     the one with the shorter way back along its own track (the points it drove over, GW_TRAIL_M at most) backs out of the lane and pulls off there; none -> vdrive's rules.
 (2) MOUTH: one that waits at a narrow stretch (vdrive gate) and stands in the way of the one coming out pulls off too.
 (3) ASIDE: one that stands without a route in another one's way is sent aside.
 (4) STRIP: a ground vehicle that stands GW_STRIP_S on a runway / take-off line drives off it; crew._in_way keeps batteries and retreat points off them."""
import math, time
from . import switches as _sw
from . import escape as _esc
ON = _sw.flag("pulloff", True)
# s8t490 RUNWAIT. FACT [V soak 12-21 05:19:49-05:19:58, FH Alpenfestung]: a Go-229 on its take-off run (32 m/s, along z 1824) flew into its own Panther, which came off the tank park beside the runway and turned into the strip (1144,1812) -> (1134,1816.6):
# both hit, the pilot dead after 8 s (two more jets died 6 s into their run in the rounds before). The plane looks for vehicles BEFORE its run (air.runway_vehicle), nobody looked during it. RULE [D]: while a plane of the own team runs up (phase takeoff,
# faster than RW_V, not yet RW_H high) a vehicle at most RW_AHEAD_M ahead of it whose hull is about to enter the strip its wings sweep (within its stopping distance + RW_PAD) stops at the edge; one that is in it by less than RW_IN_M
# and drives further in backs out; one that is on its way across drives on. At most RW_MAX_S at a time. Switch runwait
RUNWAIT_ON = _sw.flag("runwait", True); RW_V, RW_H, RW_AHEAD_M, RW_PAD, RW_IN_M, RW_MAX_S, RW_SPAN = 1.5, 4.0, 240.0, 2.0, 4.0, 25.0, 6.5
GW_LOOK_M, GW_PAD_M, GW_HOLD_S, GW_ALL_S, GW_FAIL_S = 38.0, 0.6, 22.0, 45.0, 25.0   # [D]
GW_TRAIL_M, GW_TRAIL_STEP, GW_OPEN_M = 70.0, 2.0, 10.0   # [D]
GW_STRIP_S, GW_STRIP_HW, GW_NODES, GW_TRIES = 7.0, 8.0, 9000, 3   # [D]
GW_LANE_M, GW_LANE_S, GW_CLR_S = 250.0, 60.0, 20.0   # [D] s8t435 LANEBOOK (rules at brainlib/lanebook.py): the way of one at the far end of a lane; how long a vehicle stands aside for its turn
wrap = _esc.wrap


def corridor(hs, line, r):
    """the cells of HullSearch hs within r of a polyline, as its big integer"""
    W = _esc.W; R = (r + 0.3) * 2.0; rows = [0] * W; n = int(R) + 1; sp = []
    for dj in range(-n, n + 1):
        if abs(dj) <= R: k = int(math.sqrt(max(0.0, R * R - dj * dj))); sp.append((dj, k, (1 << (2 * k + 1)) - 1))
    full = (1 << W) - 1
    for (ax, az), (bx, bz) in zip(line, line[1:]):
        L = math.hypot(bx - ax, bz - az); m = max(1, int(L / 0.7))
        for q in range(m + 1):
            f = q / m; i = int((ax + (bx - ax) * f - hs.ox) * 2); j = int((az + (bz - az) * f - hs.oz) * 2)
            if not (-n - 1 <= i < W + n + 1 and -n - 1 <= j < W + n + 1): continue
            for dj, k, msk in sp:
                if 0 <= j + dj < W: s = i - k; rows[j + dj] |= ((msk << s) if s >= 0 else (msk >> -s)) & full
    o = 0
    for j in range(W): o |= rows[j] << (j * W)
    return o


def off_way(line, need):
    """-> f(x, z): the metres a hull's middle still has to go to be `need` from the polyline (the search's estimate)"""
    sg = [(ax, az, bx - ax, bz - az, max(1e-9, (bx - ax) ** 2 + (bz - az) ** 2)) for (ax, az), (bx, bz) in zip(line, line[1:])]
    def f(x, z):
        m = 1e9
        for ax, az, ex, ez, L2 in sg:
            dx, dz = x - ax, z - az; t = (dx * ex + dz * ez) / L2; t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t; dx -= ex * t; dz -= ez * t; d = dx * dx + dz * dz
            if d < m: m = d
        return max(0.0, need - math.sqrt(m))
    return f


def touches(line, r, x, z, hull, fp):
    """the hull at (x, z) comes within r of the polyline (r = the other one's half width + pad)"""
    h = math.radians(hull); s, c = math.sin(h), math.cos(h); P = []
    for a in (fp[2], (fp[2] + fp[3]) * 0.5, fp[3]):
        for b in (fp[0], 0.0, fp[1]): P.append((x + s * a + c * b, z + c * a - s * b))
    for (ax, az), (bx, bz) in zip(line, line[1:]):
        ex, ez = bx - ax, bz - az; L2 = ex * ex + ez * ez
        for px, pz in P:
            f = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((px - ax) * ex + (pz - az) * ez) / L2))
            if math.hypot(px - ax - ex * f, pz - az - ez * f) < r: return True
        # the line through the hull without a sample near it
        for f in (0.0, 0.25, 0.5, 0.75, 1.0):
            dx, dz = ax + ex * f - x, az + ez * f - z; u = dx * s + dz * c; w = dx * c - dz * s
            if fp[2] - r < u < fp[3] + r and fp[0] - r < w < fp[1] + r: return True
    return False


class GiveWay:
    def __init__(self, crew): self.c = crew; self.n_log = 0; self._strips = None

    def _log(self, s):
        if self.n_log < 200: self.n_log += 1; self.c.ctx.log(s)

    # ---- the other one's way ----
    def line_of(self, ov, far=GW_LOOK_M):
        """[(x, z)...] the way vehicle ov wants to go (its position, then its route), or None without a route"""
        p = (self.c.vs.get(ov["root"]) or {}).get("path")
        if not p: return None
        ln = [(ov["x"], ov["z"])]; L = 0.0
        for q in p:
            d = math.hypot(q[0] - ln[-1][0], q[1] - ln[-1][1])
            if d < 0.3: continue
            if L + d > far: f = (far - L) / d; ln.append((ln[-1][0] + (q[0] - ln[-1][0]) * f, ln[-1][1] + (q[1] - ln[-1][1]) * f)); break
            ln.append((q[0], q[1])); L += d
        return ln if len(ln) > 1 else None

    def lane_wait(self, v, st, now):
        """s8t435 LANEBOOK: v stands aside at a one-lane stretch that is not its turn yet"""
        vd = self.c.vdrv; lb = getattr(vd, "lb", None)
        if lb is None: return False
        from . import vdrive as _vd
        return lb.aside(v, st, now, _vd.GATE_STOP_M, _vd.GATE_PAIR_M)

    def _hw(self, v): fp = self.c.esc._fp(v); return max(abs(fp[0]), abs(fp[1]))

    # ---- runways ----
    def strips(self, now):
        """[(x0, z0, x1, z1, half width)]: the runways of runways.json and the take-off lines planes have used"""
        q = self._strips
        if q is not None and now - q[0] < 20.0: return q[1]
        out = []; air = getattr(getattr(self.c, "naval", None), "air", None)
        if air is not None:
            try: rw = air.taxi_rwys() or []
            except Exception: rw = []
            for r in rw:
                if isinstance(r, dict) and r.get("x0") is not None: out.append((r["x0"], r["z0"], r["x1"], r["z1"], min(GW_STRIP_HW + 1.0, 0.5 * float(r.get("width") or 18.0))))
            for l in (getattr(air, "lines", None) or []):
                try: L = max(120.0, float(l.get("run") or 0.0) + 40.0); h = math.radians(float(l["hd"])); out.append((l["x"], l["z"], l["x"] + math.sin(h) * L, l["z"] + math.cos(h) * L, GW_STRIP_HW))
                except Exception: continue
        self._strips = (now, out); return out

    def on_strip(self, x, z, now, pad=0.0):
        """the strip (x, z) lies on, or None"""
        for s in self.strips(now):
            ex, ez = s[2] - s[0], s[3] - s[1]; L2 = ex * ex + ez * ez
            if L2 < 1.0: continue
            f = ((x - s[0]) * ex + (z - s[1]) * ez) / L2
            if -0.05 <= f <= 1.05 and abs((x - s[0]) * ez - (z - s[1]) * ex) / math.sqrt(L2) < s[4] + pad: return s
        return None

    def runwait(self, i, v, st, x, z, hull, thr, now):
        """s8t490 RUNWAIT -> the throttle for vehicle v (thr when no plane of its team is about to pass)"""
        air = getattr(getattr(self.c, "naval", None), "air", None)
        if not RUNWAIT_ON or air is None or thr == 0.0: return thr
        R = self.__dict__.get("_rw")
        if R is None or now - R[0] > 0.2 or now < R[0]:   # the planes on their run now
            q = []
            for k, s in list((getattr(air, "st", None) or {}).items()):
                if s.get("phase") != "takeoff" or s.get("taxi") is not None: continue
                p = self.c.veh.v.get(s.get("root"))
                if p is None or p.get("x") is None or (p.get("speed") or 0.0) < RW_V: continue
                h = (air.rep.get(k) or {}).get("h") if getattr(air, "rep", None) else None
                if h is not None and h > RW_H: continue
                try: b = air.af_box(s.get("tpl"))
                except Exception: b = None
                hd = s.get("dep_hd"); a = math.radians(hd) if hd is not None else math.atan2(p.get("fx") or 0.0, p.get("fz") if p.get("fz") is not None else 1.0)
                q.append((s.get("team"), p["x"], p["z"], math.sin(a), math.cos(a), max(abs(b[0]), abs(b[1])) if b else RW_SPAN, p, k))
            R = self._rw = (now, q)
        if not R[1]: return thr
        e = st.get("rwait")
        if e is not None and now - e[1] > 5.0: e = st["rwait"] = None
        if e is not None and now - e[0] > RW_MAX_S: e[1] = now; return thr
        fp = self.c.esc._fp(v); hw, hl = max(abs(fp[0]), abs(fp[1])), max(abs(fp[2]), abs(fp[3])); a = math.radians(hull); sx, sz = math.sin(a), math.cos(a); t = self.c.team(i); spd = v.get("speed") or 0.0
        for tm, px, pz, ux, uz, w, p, k in R[1]:
            if tm != t or p.get("root") == v.get("root"): continue
            dx, dz = x - px, z - pz; al = dx * ux + dz * uz; o = dx * uz - dz * ux   # metres ahead of the plane, metres right of its line
            if not (-2.0 < al < RW_AHEAD_M): continue
            sn = sx * uz - sz * ux; into = -(1.0 if o >= 0.0 else -1.0) * sn * (1.0 if thr > 0.0 else -1.0)   # > 0: this throttle takes it nearer to the line
            gap = abs(o) - (abs(sn) * hl + abs(sx * ux + sz * uz) * hw) - w
            if into < 0.05 or gap > RW_PAD + 1.2 * spd: continue
            if gap < -RW_IN_M: continue   # in the middle of it: across and out
            if e is None:
                e = st["rwait"] = [now, now]; self.c.ctx.inc("gv_runwait")
                if self.c.ctx.rn("gv_runwait") <= 40: self._log(f"RUNWAIT bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) {'stops' if gap > 0.0 else 'backs out'}: {p.get('name')} (bot{k}) takes off, {al:.0f} m away, {abs(o):.1f} m from its line")
            e[1] = now; self.c.ctx.inc("gv_runwait_ticks"); st["why"] = "runway"
            if gap <= 0.0: return -1.0 if thr > 0.0 else 1.0
            fw = v.get("vx", 0.0) * sx + v.get("vz", 0.0) * sz
            return 0.0 if abs(fw) < 1.5 else (-1.0 if fw > 0.0 else 1.0)
        return thr

    # ---- begin ----
    def free_to(self, v, st):
        """vehicle v can be sent aside: a ground vehicle of ours with a brain driver that drives no other chosen way"""
        c = self.c
        if not v.get("mobile", True) or v.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber") or "eli" in str(v.get("vtype")): return False
        if st.get("wayout") is not None or st.get("sx") or (c.amphibious(v) and c.nav is not None and hasattr(c.nav, "in_water") and c.nav.in_water(v["x"], v["z"])): return False
        return c.role(v) in ("tank", "td", "apc", "jeep", "arty")

    def begin(self, i, v, st, why, by, line, r, now, x=None, z=None, hull=None):
        """vehicle v (driver i, state st) looks for a pose clear of the polyline -> True"""
        if not ON or self.c.vn is None or self.c.esc is None or not self.free_to(v, st): return False
        x = v["x"] if x is None else x; z = v["z"] if z is None else z
        if hull is None: hull = math.degrees(math.atan2(v.get("fx") or 0.0, v.get("fz") if v.get("fz") is not None else 1.0))
        st["gvw"] = dict(ph="look", why=why, by=by, line=line, r=r, t0=now, x0=x, z0=z, n=0, tl=now); self.c.ctx.inc("gv_begin"); self.c.ctx.inc("gv_" + why)
        self._look(v, st, x, z, hull); return True

    def _look(self, v, st, x, z, hull):
        c = self.c; e = st["gvw"]; vd = c.vdrv; kd = vd.kind(v)[0] if vd is not None else "track"; g = vd.gain(v) if vd is not None else 1.0
        hs = _esc.HullSearch(c.vn, x, z, c.esc._fp(v), bool(c.amphibious(v)), c.esc._around(v, x, z), e.get("obj") or ())
        _esc._vu.mask(hs, c.vn, v.get("y"), bool(c.amphibious(v)))   # s8t495 VUNDER (1)
        e["hs"] = hs; e["pose"] = (x, z, hull); e["ph"] = "look"; e["ms"] = e.get("ms", 0.0)
        gm_ = corridor(hs, e["line"], e["r"])
        for l_, r_ in e.get("more") or (): gm_ |= corridor(hs, l_, r_)   # s8t435: clear of the first one's way as well
        e["job"] = hs.run(x, z, hull, kd, g, (), (), (e.get("ban") or [])[-8:], go=0.0, gm=gm_, nodes=GW_NODES, heur=off_way(e["line"], e["r"] + self._hw(v)))

    # ---- who gives way ----
    def failed(self, st, root, now): return now - (st.get("gvf") or {}).get(root, -1e9) < GW_FAIL_S

    def meet(self, i, v, st, d, ov, od, x, z, hull, waited, now):
        """vdrive.jam: v stands before ov (driver od, one of ours) -> 'go' (v gives way, st['gvw'] drives it), 'wait' (ov does), None (vdrive's own rules)"""
        c = self.c; s2 = c.vs.get(ov["root"])
        if not ON or c.esc is None or s2 is None or st.get("gvw") is not None: return None
        if s2.get("gvw") is not None:
            if self.again(od, ov, s2, v, st, now): return "wait"
            g2 = s2["gvw"]
            if getattr(c.vdrv, "lb", None) is not None and g2["ph"] == "hold" and now - g2.get("ag_t", now) > 4.0:   # it stands clear by the search and v still does not get by: v backs off / plans round it
                c.ctx.inc("gv_again_none"); g2["ag_t"] = now; return None
            c.ctx.inc("gv_wait"); return "wait"
        lm, lo = self.line_of(v), self.line_of(ov)
        if lm is None: return None
        f1, f2 = self.failed(st, ov["root"], now), self.failed(s2, v["root"], now); r1, r2 = self._hw(v) + GW_PAD_M, self._hw(ov) + GW_PAD_M
        if lo is None:   # (3) it stands there without a route
            if f2 or (ov.get("speed") or 0.0) > 0.5: return None
            return "wait" if self.begin(od, ov, s2, "aside", v["root"], lm, r1, now) else None
        vx, vz = v.get("fx") or 0.0, v.get("fz") or 1.0; opp = vx * (ov.get("fx") or 0.0) + vz * (ov.get("fz") or 1.0) < 0.35 or (s2.get("vd") or {}).get("hit") == v["root"]
        if not opp: return None   # a queue
        lw1, lw2 = d.get("lw", 99.0), (s2.get("vd") or {}).get("lw", 99.0); me = (min(3, int(lw1 / 4.0)), str(ov["root"])) > (min(3, int(lw2 / 4.0)), str(v["root"]))   # more room first, then the lower root
        order = ((1, f1), (2, f2)) if me else ((2, f2), (1, f1))
        for who, bad in order:
            if bad: continue
            if who == 1 and self.begin(i, v, st, "meet", ov["root"], lo, r2, now, x, z, hull): return "go"
            if who == 2 and self.begin(od, ov, s2, "meet", v["root"], lm, r1, now): return "wait"
        return None

    def again(self, od, ov, s2, v, st, now):
        """s8t435 LANEBOOK (FACT [bench multi.py]: two that stood aside for the lane held up the first two that came out of it, 50 s - each side waited for the other): ov stands
        aside and v is held up by it there -> it looks for a pose clear of v's way too (GW_TRIES times; none found -> it drives on with its own plan) -> True"""
        e = s2["gvw"]; ln = self.line_of(v)
        if getattr(self.c.vdrv, "lb", None) is None or e["ph"] != "hold" or e["why"] == "strip" or ln is None or now - e.get("ag_t", -1e9) < 3.0 or e.get("ag", 0) >= 2: return False
        r = self._hw(v) + GW_PAD_M; h = math.degrees(math.atan2(ov.get("fx") or 0.0, ov.get("fz") if ov.get("fz") is not None else 1.0))
        e["ag"] = e.get("ag", 0) + 1; e["ag_t"] = now; e["more"] = ([(e["line"], e["r"])] + (e.get("more") or []))[:2]; e["line"] = ln; e["r"] = r; e["by"] = v["root"]; e["n"] = 1; e["obj"] = None; e["ban"] = []
        self.c.ctx.inc("gv_again"); self._look(ov, s2, ov["x"], ov["z"], h); return True

    def mouth(self, i, v, st, d, x, z, hull, now):
        """vdrive gate: v waits for the one named in d['gate_by'] - not in its way"""
        if not ON or st.get("gvw") is not None or now - d.get("gw_chk", -1e9) < 0.7: return
        d["gw_chk"] = now; ov = self.c.veh.v.get(d.get("gate_by"))
        if ov is None or self.failed(st, ov["root"], now) or math.hypot(ov["x"] - x, ov["z"] - z) > (70.0 if self.c.vdrv.lb is None else GW_LANE_M): return
        ln = self.line_of(ov, 75.0 if self.c.vdrv.lb is None else GW_LANE_M)
        if ln is None: return
        r = self._hw(ov) + GW_PAD_M
        if touches(ln, r, x, z, hull, self.c.esc._fp(v)): self.begin(i, v, st, "mouth", ov["root"], ln, r, now, x, z, hull)

    def watch(self, i, v, st, x, z, hull, now):
        """(4) STRIP + the track driven (for a way back out of a lane)"""
        tr = st.setdefault("crumb", [])
        if not tr or math.hypot(x - tr[-1][0], z - tr[-1][1]) >= GW_TRAIL_STEP:
            if tr and math.hypot(x - tr[-1][0], z - tr[-1][1]) > 15.0: tr.clear()
            if len(tr) > 1 and st.get("cmd_thr", 0.0) < 0.0 and math.hypot(x - tr[-2][0], z - tr[-2][1]) < GW_TRAIL_STEP * 1.2: tr.pop()   # (backing over its own track)
            else: tr.append((x, z)); del tr[:-int(GW_TRAIL_M / GW_TRAIL_STEP) - 2]
        if not ON or st.get("gvw") is not None: return
        if (v.get("speed") or 0.0) > 0.6: st.pop("strip_t", None); return
        if now - st.get("strip_c", -1e9) < 1.0: return
        st["strip_c"] = now; s = self.on_strip(x, z, now, self._hw(v))
        if s is None: st.pop("strip_t", None); return
        t0 = st.setdefault("strip_t", now)
        if now - t0 < GW_STRIP_S or self.failed(st, "strip", now): return
        st["strip_t"] = now; ux, uz = s[2] - s[0], s[3] - s[1]; L = math.hypot(ux, uz) or 1.0; f = ((x - s[0]) * ux + (z - s[1]) * uz) / L; a, b = f - 30.0, f + 30.0
        ln = [(s[0] + ux / L * a, s[1] + uz / L * a), (s[0] + ux / L * b, s[1] + uz / L * b)]
        self.begin(i, v, st, "strip", "strip", ln, s[4], now, x, z, hull)

    # ---- drive ----
    def drive(self, i, v, st, x, z, hull, now):
        """-> (steer, throttle) while st['gvw'] stands"""
        c = self.c; e = st["gvw"]; st["back_until"] = now + 0.3; st["why"] = "gives way"; spd = st.get("spd", 0.0)
        if now - e["tl"] > 3.0 or now - e["t0"] > (GW_LANE_S + 20.0 if e.get("lane") else GW_ALL_S): self.finish(i, v, st, x, z, now, e["ph"] == "hold"); return 0.0, 0.0
        e["tl"] = now; c.ctx.inc("gv_ticks")
        if e["ph"] == "look":
            t0 = time.perf_counter(); mv = "wait"
            while (time.perf_counter() - t0) * 1000.0 < _esc.SLICE_MS:
                try: next(e["job"])
                except StopIteration as q: mv = q.value; break
            ms = (time.perf_counter() - t0) * 1000.0; e["ms"] += ms; c.ctx.inc("gv_ms", int(ms * 10))
            if isinstance(mv, str): return 0.0, 0.0
            e["job"] = None
            if mv is None:
                if e["n"] == 0 and not e.get("trail") and self._trail(v, st, x, z): e["ph"] = "trail"; e["pt"] = now; e["px"], e["pz"] = x, z; c.ctx.inc("gv_trail"); self._say(i, v, e, x, z, hull, f"no room here - backs {len(e['trail']) * GW_TRAIL_STEP:.0f} m along its track"); return 0.0, 0.0
                self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
            if e.get("obj") is None: self._say(i, v, e, x, z, hull, ", ".join(("fwd" if m[0] > 0 else "back") + ("" if not m[1] else " R" if m[1] > 0 else " L") + f" {m[2]:.1f}" for m in mv) or "stands clear already")
            if not mv:
                q_ = st.get("gv_clr")   # s8t435 (FACT [sim s435a 20:28:09-20:29:08]: a PT76 and an M35Open left one exit side by side; the PT76 'stands clear already' 8 times in 60 s, the truck never got by): clear by the
                st["gv_clr"] = (e["by"], now, x, z)   # search and held up all the same = no way aside: the other one is asked next (meet: failed). Not at a lane: there it waits for its turn
                if self.c.vdrv.lb is not None and e["why"] in ("meet", "aside") and q_ is not None and q_[0] == e["by"] and now - q_[1] < GW_CLR_S and math.hypot(q_[2] - x, q_[3] - z) < 1.0 and not e.get("lane") and not self.lane_wait(v, st, now):
                    c.ctx.inc("gv_clear_swap"); self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
                self._hold(e, now); return 0.0, 0.0
            e["mv"] = list(mv); e["ph"] = "move"; self._start(e, x, z, hull, now)
        if e["ph"] == "trail":
            tr = e["trail"]
            while tr and math.hypot(tr[0][0] - x, tr[0][1] - z) < 4.0: tr.pop(0)
            if math.hypot(x - e["px"], z - e["pz"]) > 1.0: e["px"], e["pz"], e["pt"] = x, z, now
            if not tr or now - e["pt"] > 3.5: e["n"] += 1; self._look(v, st, x, z, hull); return 0.0, 0.0
            er = wrap(math.degrees(math.atan2(tr[0][0] - x, tr[0][1] - z)) + 180.0 - hull)
            return max(-0.8, min(0.8, er / 25.0)) * c._sign(v, -1), (-1.0 if spd < 4.0 else 0.0)
        if e["ph"] == "hold":
            if e["why"] in ("mouth", "meet") and now - e["th"] < GW_LANE_S and self.lane_wait(v, st, now): e["lane"] = True; c.ctx.inc("lanebook_aside"); return 0.0, 0.0   # s8t435: until the lane is its turn
            if now - e["th"] > GW_HOLD_S or self.passed(v, st, e, x, z, now): self.finish(i, v, st, x, z, now, True)
            return 0.0, 0.0
        sg, t, L, ex, ez, eh = e["mv"][0]; e["gone"] += math.hypot(x - e["lx"], z - e["lz"]); e["lx"], e["lz"] = x, z
        done = (wrap(eh - hull) * t - max(0.0, st.get("hrate", 0.0) * t) * 0.25 < 3.0 or e["gone"] > 1.8 * L + 1.0) if t else L - e["gone"] <= (0.4 if len(e["mv"]) == 1 else 0.15 * spd + 0.1)
        if done:
            e["mv"].pop(0)
            if not e["mv"]:
                if touches(e["line"], max(0.5, e["r"] - 0.35), x, z, hull, c.esc._fp(v)) and e["n"] < GW_TRIES: e["n"] += 1; e.setdefault("obj", []); self._look(v, st, x, z, hull); return 0.0, 0.0
                self._hold(e, now); return 0.0, 0.0
            if math.hypot(x - ex, z - ez) > 1.6:
                e["n"] += 1
                if e["n"] > GW_TRIES: self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
                e.setdefault("obj", []); self._look(v, st, x, z, hull); return 0.0, 0.0
            self._start(e, x, z, hull, now); sg, t, L, ex, ez, eh = e["mv"][0]
        if math.hypot(x - e["px"], z - e["pz"]) >= 0.4 or abs(wrap(hull - e["ph_"])) > 8.0: e["px"], e["pz"], e["ph_"], e["pt"] = x, z, hull, now
        if now - e["pt"] > 2.2:   # it does not go that way
            e.setdefault("ban", []).append((x, z, hull, sg, t)); e["n"] += 1; c.ctx.inc("gv_blocked")
            if e["n"] > GW_TRIES: self.finish(i, v, st, x, z, now, False); return 0.0, 0.0
            e.setdefault("obj", []); self._look(v, st, x, z, hull); return 0.0, 0.0
        er = wrap(eh - hull)
        if t: s = float(t) * min(1.0, 0.35 + abs(er) / 25.0)
        else: s = max(-0.6, min(0.6, er / 25.0)) if abs(er) > 3.0 else 0.0
        return s * c._sign(v, sg), (float(sg) if spd < _esc.ESC_V else 0.0)

    def _start(self, e, x, z, hull, now): e.update(px=x, pz=z, ph_=hull, pt=now, gone=0.0, lx=x, lz=z)
    def _hold(self, e, now): e["ph"] = "hold"; e["th"] = now; self.c.ctx.inc("gv_hold")

    def _say(self, i, v, e, x, z, hull, s):
        ov = self.c.veh.v.get(e["by"]) or {}
        self._log(f"VGIVE bot{i} {v.get('name')} at ({x:.1f},{z:.1f}) hd {hull:.0f} {'is on a runway' if e['why'] == 'strip' else 'in the way of ' + str(ov.get('name')) + ' (' + e['why'] + ')'}: {s}")

    def _trail(self, v, st, x, z):
        """e['trail'] = its own track back to where the lane opens (nobody on it) -> True"""
        c = self.c; e = st["gvw"]; tr = [q for q in reversed(st.get("crumb") or []) if math.hypot(q[0] - x, q[1] - z) > 1.0]; out = []
        if c.vdrv is None or len(tr) < 3 or e["why"] == "strip": return False
        c.vdrv.map_(self._hw(v)); px, pz = x, z
        for q in tr:
            L = math.hypot(q[0] - px, q[1] - pz) or 1.0; ux, uz = (q[0] - px) / L, (q[1] - pz) / L; px, pz = q
            if any(r_ != v["root"] and o.get("x") is not None and c.veh.alive(o) and math.hypot(o["x"] - px, o["z"] - pz) < 5.0 and abs((o.get("y") or 0.0) - (v.get("y") or 0.0)) < 3.5 for r_, o in c.veh.v.items()): return False
            out.append(q); l_, r_ = c.vdrv.span(px, pz, -uz, ux, GW_OPEN_M)
            if l_ + r_ >= GW_OPEN_M and len(out) >= 3: e["trail"] = out + [(px + ux * 4.0, pz + uz * 4.0)]; return True
        return False

    def passed(self, v, st, e, x, z, now):
        """the one it gave way to has gone by / is gone"""
        if e["why"] == "strip": return now - e["th"] > 1.0
        ov = self.c.veh.v.get(e["by"])
        if ov is None or not self.c.veh.alive(ov) or self.c.driver_of(ov) is None: return True
        ln = self.line_of(ov); dx, dz = x - ov["x"], z - ov["z"]; d = math.hypot(dx, dz)
        if ln is None:
            e.setdefault("np", now); return now - e["np"] > 4.0
        e.pop("np", None)
        if d > 45.0: return True
        near = any(math.hypot(q[0] - x, q[1] - z) < 14.0 for q in ln[1:]) or d < 11.0
        if not near: return True
        ux, uz = ln[1][0] - ln[0][0], ln[1][1] - ln[0][1]; n = math.hypot(ux, uz) or 1.0
        return d > 6.5 and (dx * ux + dz * uz) / n < -4.0

    def finish(self, i, v, st, x, z, now, ok):
        e = st.pop("gvw", None) or {}; c = self.c; st["back_until"] = 0.0; st["stuck"] = None; c.ctx.inc("gv_ok" if ok else "gv_fail")
        if not ok: st.setdefault("gvf", {})[e.get("by")] = now
        d = st.setdefault("vd", {}); d.pop("man", None); d.pop("jam", None); d.pop("anc", None); d["jam_n"] = 0
        if ok and e.get("why") == "strip": st["halt_moved"] = now   # (it keeps standing where it is now)
        if st.get("path") is not None or st.get("job") is not None: st["path"] = None; st["job"] = None; st["goal"] = None
        self._log(f"VGIVE bot{i} {v.get('name')} {'done' if ok else 'found no way aside'} after {now - e.get('t0', now):.0f} s, {math.hypot(x - e.get('x0', x), z - e.get('z0', z)):.0f} m moved, search {e.get('ms', 0.0):.0f} ms")
