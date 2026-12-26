"""drivemem.py - s8t427 (USER 2026-12-11: 'bots routinely getting stuck, driving awkwardly, colliding with objects ... There should be enough data to make
sure this does not happen' + 'Let's do all of them'). Two things that were missing: a SCORE of the driving of every round, and a MEMORY of the places where
vehicles crash or get stuck that outlives the 15 s of vdrive.BUMP_S and the round.

FACTS [V replays 20261211-145649 / -155705 / -181305 + 41 logs, scratchpad t427]: about 2 impacts / km and 20 hard slowings / km on Hastings, most with nothing the
map lists, widely spread: few places are hit 3+ times in three rounds, so what pays is the memory of the places that HOLD vehicles:
781 VSTUCK, 473 of them the 4th or later try at one spot, 67 % at 12 places of 25 m; the same car (Willy) in the player's hands 0.6 impacts / km and
1.1 hard slowings / km, in the bots' 2.7 and 3.6.

Track (one per vehicle, ten samples a second - the same code reads a replay, tools/drivescore.py) finds:
  crash     the speed (median of 0.4 s, 5 m/s at least) falls IMP_DV m/s within 0.2 s and stays below half of what it was (no teleport, the vehicle lives); full
            reverse throttle takes 1.2-1.5 m/s off per 0.1 s [V replays, raw.py]: 2.6 m/s in that time
  hard      HARD_DV m/s lost within 0.5 s, not a crash
DriveMem:
  places    Maps/<level>/drive_places.json: [x, z, crashes, stucks, passes, vehicles / rounds that had them, ways out]. A crash counts at the hull's front (rear when
            reversing), not when another vehicle was there; a hull's middle that drives over a place = a pass.
  solid()   PL_SOLID_N crashes by PL_WHO_N different vehicles / rounds and more crashes than passes -> an object for vdrive's arcs (not inside a lane: there
            it would shut the way), every bot, every round [D]
  dear      the route search pays for the cells round a place (vnav.dear): crashes a little, a place that held vehicles TRAP_N times a lot (TRAP_COST per m
            within TRAP_R) - a detour when there is one, never a wall [D]
  ageing    a round of AGE_MIN_S or more in which nothing happened there takes a share off (PL_FADE): a wrong place dies out by itself [D]
  score     DRIVESCORE lines (every SCORE_S and at the round's end) + one line per round in drive_history.jsonl: per kind (car / track) and driver (bots /
            player): minutes, km, m/s, crashes / stucks / hard slowings per km, the share below 1 m/s with a route
Switches: drivescore, crashmem."""
import json, math, os, re, time
from . import switches as _sw
SCORE_ON = _sw.flag("drivescore", True)
MEM_ON = _sw.flag("crashmem", True)
DT_S = 0.1
IMP_DV, IMP_V, HARD_DV, IMP_COOL_S, HARD_COOL_S = 4.0, 5.0, 3.0, 3.0, 2.0
V_MAX = 45.0                          # m/s: more = a teleport / respawn, the track starts again
PL_R, PL_CELL = 2.5, 4.0              # m: crashes this near are one place; index cell
PL_SOLID_N, PL_WHO_N, PL_R_OBJ = 3, 2, 0.9
PL_PASS_M, PL_PASS_V = 0.9, 2.5       # a hull's middle this near at this speed drives over it
PL_LANE_M = 8.0                       # a place in a lane narrower than this is no object (only dear)
TRAP_N, TRAP_R, TRAP_COST, TRAP_STEP = 4, 8.0, 6.0, 0.6   # stucks that make a trap; cells this near pay min(TRAP_COST, TRAP_STEP x stucks) per m
GATE_EXT_M = 3.0                      # s8t428 GATELEARN
CRASH_COST = 0.8                      # per m on a solid place's own cells
PL_FADE, AGE_MIN_S, PL_MAX = 0.8, 300.0, 600
SCORE_S = 300.0
CHECK_S = 3.0                         # FACT [V after.py]: 46 of 495 such stops on Hastings were vehicles that died or lost their crew
ROLES = ("tank", "td", "apc", "jeep", "arty")


class Track:
    """the last seconds of one vehicle's way; step() -> None | 'crash' | 'hard' (decided 0.4 s after it happened)"""
    __slots__ = ("q", "t_imp", "t_hard", "km", "s", "slow", "n", "ev")
    def __init__(self):
        self.q = []; self.t_imp = self.t_hard = -1e9; self.km = 0.0; self.s = 0.0; self.slow = 0.0; self.n = 0; self.ev = None
    def step(self, t, x, z, hd, routed=True):
        q = self.q
        if q:
            dt = t - q[-1][0]
            if dt < DT_S * 0.95: return None
            r = math.hypot(x - q[-1][1], z - q[-1][2]) / dt
            if dt > 0.5 or r > V_MAX: q.clear(); q.append((t, x, z, hd, 0.0)); return None
            self.km += r * dt / 1000.0; self.s += dt
            if routed and r < 1.0: self.slow += dt
            q.append((t, x, z, hd, r))
            if len(q) > 14: del q[0]
        else: q.append((t, x, z, hd, 0.0)); return None
        if len(q) < 13: return None
        v = [p[4] for p in q]
        # the drop in the middle of the window: sample m against m - 2 (0.2 s), the 4 before it against the 5 after it
        m = len(q) - 5
        pre = sum(sorted(v[m - 5:m - 1])[1:3]) * 0.5
        if t - self.t_imp > IMP_COOL_S and pre >= IMP_V and min(v[m - 2], 1.15 * pre) - v[m] >= IMP_DV and v[m + 1] < 0.55 * pre:
            if sum(v[m:m + 5]) / 5.0 < 0.5 * pre:
                self.t_imp = self.t_hard = t; self.n += 1; p, o = q[m], q[m - 3]; self.ev = dict(t=p[0], x=p[1], z=p[2], hd=p[3], v=pre, mx=p[1] - o[1], mz=p[2] - o[2]); return "crash"
        if t - self.t_hard > HARD_COOL_S:
            a, b = sum(v[m - 3:m]) / 3.0, sum(v[-3:]) / 3.0   # 0.5 - 0.6 s apart, each the mean of three
            if a - b >= HARD_DV and a < 40.0: self.t_hard = t; self.ev = None; return "hard"
        return None


def new_row(): return dict(s=0.0, km=0.0, slow=0.0, crash=0, veh=0, stuck=0, hard=0, n=0)


def row_text(r):
    k = max(0.05, r["km"])
    return f"{r['s'] / 60.0:.0f} min {r['km']:.1f} km {1000.0 * r['km'] / max(1.0, r['s']):.1f} m/s, per km: crash {r['crash'] / k:.2f} (vehicles {r['veh'] / k:.2f}) stuck {r['stuck'] / k:.2f} hard {r['hard'] / k:.2f}, below 1 m/s {100.0 * r['slow'] / max(1.0, r['s']):.0f} %"


class DriveMem:
    def __init__(self, crew, here, level, ver=None):
        if ver is None:   # the version label = the highest v59zNNN named in switches.txt (every version adds its switches there)
            try: ver = "v59z%d" % max(int(q) for q in re.findall(r"v59z(\d+)", open(os.path.join(here, "switches.txt"), encoding="utf-8", errors="replace").read()))
            except (OSError, ValueError): ver = "?"
        self.c = crew; self.here = here; self.level = level; self.ver = ver; self.tr = {}; self.rows = {}; self.t0 = time.time(); self.t_log = self.t0; self.t_tick = 0.0; self.dirty = False
        self.path = os.path.join(here, "Maps", level, "drive_places.json") if level else None; self.pl = []; self.ix = {}; self.rid = int(self.t0) % 1000000; self.obj = []; self._objk = None; self.n_log = 0; self.last_pass = {}; self.live = True; self.pend = []; self.gates = {}; self.gk = {}
        if MEM_ON: self.load()

    # ---- the file ----
    def load(self):
        try: d = json.load(open(self.path, encoding="utf-8"))
        except (OSError, ValueError, TypeError): return 0
        for q in (d.get("places") or [])[:PL_MAX]:
            try: self._add(dict(x=float(q["x"]), z=float(q["z"]), h=float(q.get("h", 0)), s=float(q.get("s", 0)), p=float(q.get("p", 0)), who=[str(w) for w in q.get("who") or []][-12:], out=[[float(a), int(b)] for a, b in q.get("out") or []][:6], nh=0))
            except (KeyError, TypeError, ValueError): continue
        for g in d.get("gates") or []:   # s8t428 GATELEARN (rules at vnav.GATELEARN_ON; vnav opens the known ones at load)
            try: self.gates[tuple(float(q) for q in g[:4])] = [str(w) for w in g[4]][-12:]
            except (TypeError, ValueError, IndexError): continue
        self._dear(); return len(self.pl)
    def gate(self, r_, x, z, now):
        """s8t428 GATELEARN: did vehicle r_ just drive through a step the planner holds for a wall? gk = its last place on open ground of the 1 m map; back on
        open ground with a blocked metre between them = it went through: every closed step on that line (GATE_EXT_M longer at both ends) counts"""
        vn = self.c.vn
        if vn is None or not hasattr(vn, "shut_step") or not vn.fine_open(x, z): return
        g = self.gk.get(r_); self.gk[r_] = (now, x, z)
        if g is None: return
        dx, dz, dt = x - g[1], z - g[2], now - g[0]; L = math.hypot(dx, dz)
        if not 0.0 < dt < 2.0 or not 1.0 < L < 8.0 or not 1.0 <= L / dt <= 16.0: return
        n = int(L * 4)
        if all(vn.fine_open(g[1] + dx * f / n, g[2] + dz * f / n) for f in range(1, n)): return
        e = GATE_EXT_M / L; m = int((L + 2 * GATE_EXT_M) * 4); K = []
        for f in range(m + 1):
            q = -e + (1.0 + 2.0 * e) * f / m; k = vn.k(g[1] + dx * q, g[2] + dz * q)
            if k is not None and (not K or K[-1] != k): K.append(k)
        for a, b in zip(K, K[1:]):
            if not vn.shut_step(a, b): continue
            a, b = min(a, b), max(a, b); key = tuple(round(q, 1) for q in vn.xz(a) + vn.xz(b)); w = f"{self.rid}:{r_}"; W = self.gates.setdefault(key, [])
            if w in W: continue
            W.append(w); del W[:-12]; self.dirty = True; self.c.ctx.inc("drv_gate_seen")
            from . import vnav as _vn428
            if len(W) >= _vn428.GATE_N and _vn428.GATELEARN_ON:
                vn.open_gate(a, b); self.c.ctx.inc("drv_gate_open")
                self.c.ctx.log(f"VGATE the step ({key[0]:.0f},{key[1]:.0f}) - ({key[2]:.0f},{key[3]:.0f}) is open now: {len(W)} vehicles drove through what the map has as a wall")
    def save(self):
        if not (MEM_ON and self.path and self.dirty): return None
        rows = sorted(self.pl, key=lambda p: -(p["h"] + p["s"]))[:PL_MAX]
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"v": 1, "note": "s8t427 brainlib/drivemem.py: places where vehicles crashed (h) / got stuck (s) / drove over (p); who = vehicles and rounds; out = ways out that worked [heading, times]",
                           "gates": [list(k) + [w] for k, w in sorted(self.gates.items())][:400], "places": [dict(x=round(p["x"], 1), z=round(p["z"], 1), h=round(p["h"], 1), s=round(p["s"], 1), p=round(p["p"], 1), who=p["who"][-12:], out=p["out"][:6]) for p in rows if p["h"] + p["s"] >= 0.5]}, f, indent=0)
            os.replace(self.path + ".tmp", self.path); self.dirty = False; return self.path
        except OSError: return None
    def _add(self, p):
        self.pl.append(p); self.ix.setdefault((int(p["x"] // PL_CELL), int(p["z"] // PL_CELL)), []).append(p)
    def near(self, x, z, r=PL_R):
        """the nearest place within r m (and its distance), else None"""
        b = None; a0, c0 = int(x // PL_CELL), int(z // PL_CELL); n = int(math.ceil(r / PL_CELL))
        for a in range(a0 - n, a0 + n + 1):
            for c in range(c0 - n, c0 + n + 1):
                for p in self.ix.get((a, c), ()):
                    d = math.hypot(p["x"] - x, p["z"] - z)
                    if d <= r and (b is None or d < b[0]): b = (d, p)
        return b
    def _place(self, x, z, r=PL_R):
        b = self.near(x, z, r)
        if b is not None: return b[1]
        p = dict(x=x, z=z, h=0.0, s=0.0, p=0.0, who=[], out=[], nh=0); self._add(p); return p
    def _who(self, p, v):
        w = f"{self.rid}:{v.get('root')}"
        if w not in p["who"]: p["who"].append(w); del p["who"][:-12]
        p["nh"] += 1; self.dirty = True

    # ---- what happens on the road ----
    def crash(self, v, x, z, hd, sg, spd, what):
        """an impact at the hull's leading end; what = the other vehicle's name or None"""
        if what is not None or not MEM_ON: return
        fp = (self.c.vdata.get((v.get("name") or "").lower()) or {}).get("footprint") or [-1.3, 1.3, -2.8, 2.9]; e = (max(0.5, fp[3]) if sg > 0 else -max(0.5, -fp[2])) + 0.5 * sg
        h = math.radians(hd); px, pz = x + math.sin(h) * e, z + math.cos(h) * e; p = self._place(px, pz)
        n = p["h"] + p["s"]; p["x"] += (px - p["x"]) / (n + 1.0) if n else 0.0; p["z"] += (pz - p["z"]) / (n + 1.0) if n else 0.0   # (moves < its index cell's neighbourhood)
        p["h"] += 1.0; self._who(p, v); self._objk = None
        if self.solid(p): self._dear()
        if self.n_log < 120: self.n_log += 1; self.c.ctx.log(f"VCRASH {v.get('name')} at ({px:.1f},{pz:.1f}) from {spd:.0f} m/s - place: {p['h']:.0f} crashes, {p['s']:.0f} stucks, {p['p']:.0f} passes, {len(p['who'])} vehicles / rounds" + (" = an object now" if self.solid(p) else ""))
    def stuck(self, v, x, z, hd, sg, n):
        """a VSTUCK; n = how many in a row here -> the place"""
        k = self.kind(v); self.row("bots", k)["stuck"] += 1
        if not MEM_ON: return None
        h = math.radians(hd); ax, az = x + sg * math.sin(h) * 5.0, z + sg * math.cos(h) * 5.0   # (held by another vehicle: no place of the map)
        if any(r_ != v.get("root") and o.get("x") is not None and math.hypot(o["x"] - ax, o["z"] - az) < 6.0 for r_, o in self.c.veh.v.items()): return None
        p = self._place(x, z, 4.0); p["s"] += 1.0; self._who(p, v)
        if p["s"] >= TRAP_N: self._dear()
        return p
    def way_out(self, x, z, hd):
        """the heading by which a vehicle came free here - tried first next time"""
        if not MEM_ON: return
        b = self.near(x, z, 6.0)
        if b is None: return
        for q in b[1]["out"]:
            if abs((q[0] - hd + 180.0) % 360.0 - 180.0) < 25.0: q[1] += 1; b[1]["out"].sort(key=lambda a: -a[1]); self.dirty = True; return
        b[1]["out"].append([round(hd, 0), 1]); self.dirty = True
    def outs(self, x, z):
        b = self.near(x, z, 6.0) if MEM_ON else None
        return [q[0] for q in b[1]["out"]] if b is not None else []
    def solid(self, p): return p["h"] >= PL_SOLID_N and len(p["who"]) >= PL_WHO_N and p["h"] > p["p"]
    def objects(self, x, z, r=35.0):
        """the solid places round (x, z) for vdrive.obstacles: [(x, z)]"""
        if not MEM_ON: return ()
        k = (len(self.pl), self._objk is None)
        if self._objk is None:
            self.obj = []; vn = self.c.vn
            for p in self.pl:
                if not self.solid(p): continue
                w = min(sum(vn.span(p["x"], p["z"], a, b, 8.0)) or 99.0 for a, b in ((1.0, 0.0), (0.0, 1.0), (0.707, 0.707), (0.707, -0.707))) if vn is not None and hasattr(vn, "span") else 99.0
                if w >= PL_LANE_M: self.obj.append((p["x"], p["z"]))
            self._objk = k
        return [q for q in self.obj if abs(q[0] - x) < r and abs(q[1] - z) < r]
    def _dear(self):
        """the cells the route search pays for -> vnav.dear {cell: extra cost per m}"""
        vn = self.c.vn
        if vn is None or not MEM_ON: return
        d = {}
        for p in self.pl:
            if p["s"] >= TRAP_N and p["s"] > 0.5 * p["p"]: c_, r_ = min(TRAP_COST, TRAP_STEP * p["s"]), TRAP_R
            elif self.solid(p): c_, r_ = CRASH_COST, 2.0
            else: continue
            n = int(r_ // vn.c) + 1
            for a in range(-n, n + 1):
                for b in range(-n, n + 1):
                    x, z = p["x"] + a * vn.c, p["z"] + b * vn.c; k = vn.k(x, z)
                    if k is not None and math.hypot(a * vn.c, b * vn.c) <= r_: d[k] = max(d.get(k, 0.0), c_)
        vn.dear = d or None; self.c.ctx.stats["drivemem_dear"] = len(d)

    # ---- every loop ----
    def kind(self, v):
        vd = getattr(self.c, "vdrv", None)
        try: return "car" if vd is not None and vd.kind(v)[0] == "car" else "track"
        except Exception: return "track"
    def row(self, who, kind): return self.rows.setdefault(who + " " + kind, new_row())
    def tick(self, now):
        if not (SCORE_ON or MEM_ON) or now - self.t_tick < DT_S * 0.5: return
        self.t_tick = now; c = self.c; seen = set()
        if getattr(c.ctx, "frozen", False): self.tr.clear(); self.pend.clear(); return
        for r_, v in c.veh.v.items():
            if v.get("x") is None or not c.veh.alive(v): continue
            cr = v.get("crew") or ()
            if not cr or c.role(v) not in ROLES: continue
            dr = c.driver_of(v); who = "bots" if dr is not None else "player" if "H" in cr else None
            if who is None: continue
            seen.add(r_); t = self.tr.get(r_)
            if t is None or t[0] != who: t = self.tr[r_] = [who, Track(), 0.0, 0.0, 0.0]
            T = t[1]; st = c.vs.get(r_) or {}; x, z = v["x"], v["z"]; e = None
            if self.live:   # (the vehicle list comes twice a second; its brain driver's own row every loop)
                b_ = c.ctx.bots.get(dr) if dr is not None else None
                if who == "player":   # distance and time only: the exact score of the player's driving comes from the replay (tools/drivescore.py)
                    q = t[5:] or None
                    if v.get("t") is not None and (q is None or v["t"] > q[0] + 0.3):
                        if q is not None and v["t"] - q[0] < 1.5:
                            L = math.hypot(x - q[1], z - q[2])
                            if L / (v["t"] - q[0]) < V_MAX: T.km += L / 1000.0; T.s += v["t"] - q[0]; T.slow += (v["t"] - q[0]) * (L < 0.5)
                        t[5:] = [v["t"], x, z]
                elif b_ is None or b_.get("ox") is None or b_.get("hd") is None or math.hypot(b_["ox"] - x, b_["oz"] - z) > 12.0: continue
                else: x, z = b_["ox"], b_["oz"]; e = T.step(getattr(c.ctx, "t_frame", None) or now, x, z, b_["hd"], routed=bool(st.get("path")))   # s8t428: the frame's own time, not the loop's
            else: e = T.step(now, x, z, math.degrees(math.atan2(v.get("fx", 0.0), v.get("fz", 1.0))), routed=who == "player" or bool(st.get("path")))
            if MEM_ON: self.gate(r_, x, z, getattr(c.ctx, "t_frame", None) or now if self.live and who == "bots" else v.get("t") or now if self.live else now)   # s8t428 GATELEARN
            cc_ = getattr(c, 'climb', None)
            if cc_ is not None: cc_.sample(r_, v, x, z, float(st.get('cmd_thr') or 0.0) if who == 'bots' else None, now)   # s8t434 CLIMBCAP
            hs_ = getattr(c, "hill", None)
            if hs_ is not None and who == "bots" and self.live: hs_.sample(r_, v, x, z, math.radians(b_["hd"]), float(st.get("cmd_thr") or 0.0), bool(st.get("path")), getattr(c.ctx, "t_frame", None) or now)   # s8t500 HILLSPEED
            if T.s - t[3] > 1.0 or e:
                R = self.row(who, self.kind(v)); R["km"] += T.km - t[2]; R["s"] += T.s - t[3]; R["slow"] += T.slow - t[4]; t[2], t[3], t[4] = T.km, T.s, T.slow
                if e == "hard": R["hard"] += 1
                elif e == "crash":
                    ev = T.ev; h = math.radians(ev["hd"]); sg = 1.0 if ev["mx"] * math.sin(h) + ev["mz"] * math.cos(h) >= 0.0 else -1.0; self.pend.append((now + CHECK_S, r_, R, ev, sg, self.other(v, ev)))
            if MEM_ON and T.q and T.q[-1][4] > PL_PASS_V:
                b = self.near(x, z, PL_PASS_M)
                if b is not None and now - self.last_pass.get((r_, id(b[1])), -1e9) > 10.0: self.last_pass[(r_, id(b[1]))] = now; b[1]["p"] += 1.0; b[1]["nh"] += 0; self.dirty = True; self._objk = None
        for r_ in [q for q in self.tr if q not in seen]: del self.tr[r_]; self.gk.pop(r_, None)
        while self.pend and self.pend[0][0] <= now:   # a vehicle shot to a stop is no crash: it counts when it lives and is still manned CHECK_S later
            _t, r_, R, ev, sg, o = self.pend.pop(0); v = c.veh.v.get(r_)
            if v is None or r_ not in seen: c.ctx.inc("drv_crash_dead"); continue
            R["crash"] += 1; R["veh"] += o is not None; c.ctx.inc("drv_crash"); self.crash(v, ev["x"], ev["z"], ev["hd"], sg, ev["v"], o)
        if SCORE_ON and now - self.t_log >= SCORE_S: self.t_log = now; self.log("so far")
        cc_ = getattr(c, "climb", None)
        if cc_ is not None and now - cc_.t_save > 60.0: cc_.t_save = now; cc_.save()
        hs_ = getattr(c, "hill", None)
        if hs_ is not None and now - hs_.t_save > 60.0: hs_.t_save = now; hs_.save()
    def other(self, v, ev):
        """the vehicle an impact was with, else None"""
        L = math.hypot(ev["mx"], ev["mz"]) or 1.0; fx, fz = ev["mx"] / L, ev["mz"] / L; y = v.get("y") or 0.0
        for r_, o in self.c.veh.v.items():
            if o is v or o.get("x") is None or r_ == v.get("root"): continue
            dx, dz = o["x"] - ev["x"], o["z"] - ev["z"]; a, b = dx * fx + dz * fz, abs(dx * fz - dz * fx)
            if -1.0 < a < 9.0 and b < 4.5 and abs((o.get("y") or 0.0) - y) < 4.0: return o.get("name") or "?"
        return None
    def log(self, why):
        R = {k: r for k, r in sorted(self.rows.items()) if r["s"] > 30.0}
        if R: self.c.ctx.log(f"DRIVESCORE ({why}) " + " | ".join(f"{k}: {row_text(r)}" for k, r in R.items()) + f" | places {len(self.pl)}, objects {len(self.obj)}, traps {sum(p['s'] >= TRAP_N for p in self.pl)}")
    def round_end(self, now, why="round"):
        """the score line of the round -> log + drive_history.jsonl; the places age and are saved"""
        dur = now - self.t0; R = {k: r for k, r in self.rows.items() if r["s"] > 20.0}
        if SCORE_ON and R and dur > 60.0:
            self.log("round" if why == "round" else why)
            try:
                with open(os.path.join(self.here, "drive_history.jsonl"), "a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M"), ver=self.ver, level=self.level, min=round(dur / 60.0, 1), rows={k: {a: round(b, 2) for a, b in r.items() if a != "n"} for k, r in R.items()})) + "\n")
            except OSError: pass
        if MEM_ON and dur >= AGE_MIN_S and self.pl:
            for p in self.pl:
                if not p["nh"]: p["h"] *= PL_FADE; p["s"] *= PL_FADE; p["p"] *= PL_FADE; self.dirty = True
                p["nh"] = 0
            self.pl = [p for p in self.pl if p["h"] + p["s"] >= 0.5]; self.ix = {}; pl, self.pl = self.pl, []
            for p in pl: self._add(p)
            self._objk = None; self._dear()
        self.rows = {}; self.tr = {}; self.pend = []; self.t0 = self.t_log = now; self.rid = int(now) % 1000000; return self.save()
