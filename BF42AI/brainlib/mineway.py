"""s8t432 MINEWAY (USER 2026-12-12 Wake test: 'Axis tanks seem to lag behind on advancing ... the mines being placed by the axis - in which case, the axis
engineers should remove the mines so the tanks can advance, or the tanks should figure out how to go around them').
FACTS [V Wake bf42brain.log 15:56-16:13 + offline replay of the planner with that round's mines]: the second Japanese Chi-ha (bot22, born 16:05:27) got
  'no path' 48 s at its spawner and from 16:06:32 to the end of the round (6.5 min) at (1117,1183) / (1192,1174); scorecard: Axis tanks still 75 % of the
  time. Own mines lay on the causeway x 1120-1260, one 4 m planner cell wide: without mines every point is reached (1584-3675 expansions), with ONE mine
  none is, whatever the radius (6.8 / 5 / 4 / 3.2 m) - no way round there. No engineer came although 7 were near: engineer.blocking() asks for a mine
  3-40 m straight ahead of the hull, the tank stood 80 m short of it with no route.
RULE [D] (switch mineway):
  - a mine is dear, not a wall, for a vehicle's route (CORE_X per metre near it, RIM_X on the rim of its cells = a detour up to about 200 m wins);
    smoothing keeps off the mines the route went round; a mine laid on a route after it was planned -> planned once again;
  - mines left on the route within ASK_M are asked to be cleared (ctx.mine_clear: engineer.want_disarm, kitsel); the vehicle drives up and waits
    STOP_M + STOP_T x speed short of the first one (the blast reaches 4 m) until it is gone;
  - MINEROOM (switch mineroom). FACTS [V sim Wake s432on2 + offline on the real maps]: the tank waited 14-19 m short of the mine IN the causeway's gateway
    (1121,1182), 6 m wide: its hull shut it, from 70 of 90 places behind it no way for a man exists; engineer bot8 circled 95 s beside it, 4 more gave up,
    the mine lay to the end. RULE [D]: it waits at the place nearest to the mine where the foot map leaves ROOM_M beside the hull (at most ROOM_FAR_M
    back on its route); standing without room it backs out along its own track (BACK_S at a time, BACK_N times) until there is room;
  - nobody on it after SELF_S: a driver with a wrench clears it himself when it is quiet (the crew.selfrep way out and back);
  - a request stands while its vehicle fights or waits for other reasons (keep, up to KEEP_S);
  - nobody on it after GIVEUP_S, or still mined after TOTAL_S: mines are walls again for this vehicle for HARD_S (another goal may be open); they stay asked for.
0 = as before (mines are walls, 'no path')."""
import math
from . import switches as _sw
try: ON = _sw.flag("mineway", True)
except Exception: ON = True
try: ROOM_ON = _sw.flag("mineroom", True)
except Exception: ROOM_ON = True
CORE_X, RIM_X, CORE_M = 15.0, 4.0, 5.5   # [D] added cost per metre: cells within CORE_M of a mine / the rest of its blocked cells (6.8 m)
HIT_M, LANE_M = 4.0, 2.4                 # [D] a mine lies on the route: closer than crew.MINE_R or than the lane crew.mine_ahead watches (0.6 x size + LANE_M)
ASK_M = 200.0                            # [D] route metres ahead that are looked at
STOP_M, STOP_T, HYST_M = 14.0, 1.6, 6.0  # [D]
SELF_S, GIVEUP_S, HARD_S = 12.0, 120.0, 90.0   # [D]
FRESH_S, HOLD_S, KEEP_S, TOTAL_S = 15.0, 60.0, 60.0, 240.0             # [D] a request lives this long after its vehicle's last word / after a give-up or while its driver walks
CACHE_S, LOG_N = 0.3, 40
ROOM_M, ROOM_OUT_M, ROOM_FAR_M, ROOM_STEP_M, ROOM_KEEP_S = 1.5, 5.0, 60.0, 2.0, 30.0   # [D] free strip beside the hull / looked for this far out / along the route / step / a place found stands this long
BACK_S, BACK_N, BACK_BEHIND_M = 2.0, 10, 9.0   # [D]


def requests(ctx, t, now, live=None):
    """obj -> request of team t that still stands (live: the game's mine list)"""
    R = ctx.__dict__.get("mine_clear") or {}
    return {o: r for o, r in R.items() if r["team"] == t and (now - r["t"] < FRESH_S or now < r.get("hold", 0.0)) and (live is None or o in live)}


class MineWay:
    def __init__(self, crew):
        self.c = crew; self.ctx = crew.ctx; self.R = crew.ctx.__dict__.setdefault("mine_clear", {})
    def objs(self, t):
        """(obj, x, z, own) of the mines team t knows: its own (kind 1) and the enemy ones it spotted - the same set as crew.mines_for"""
        K = self.c.veh.mine_known.get(t, ())
        return [(o, m["x"], m["z"], m["team"] == t) for o, m in self.c.veh.mines.items() if (m["kind"] == 1 if m["team"] == t else o in K)]
    def soften(self, st, ex, mc, t, now):
        """the route search's cost with the mine cells mc dear instead of shut (not while a give-up stands)"""
        ob = self.objs(t); st["plan_mobj"] = {o[0] for o in ob}; st["mine_cost"] = None
        if not mc or now < st.get("mw_hard", 0.0): return ex
        core = set()
        for o in ob: core |= set(self.c.vn.cells_around(o[1], o[2], CORE_M))
        mf = st["mine_cost"] = lambda k: (CORE_X if k in core else RIM_X) if k in mc else 0.0
        self.ctx.inc("crew_mineway_soft"); f = lambda k: mf(k) if k in mc else (ex(k) if ex is not None else 0.0)
        mf.d = ("mine", mc, core, CORE_X, RIM_X); dx = getattr(ex, "d", None)   # s8t442 SECONDCORE: the same as data (brainlib/secondcore.py cost_of)
        if ex is None or dx is not None: f.d = ("soft", mc, mf.d, dx)
        return f
    def ahead(self, st, x, z, t, now, hit=HIT_M):
        """mines on the route ahead: [(route metres, obj, x, z, own)], nearest first"""
        pth = st.get("path"); c = st.get("mw_c")
        if c is not None and c[0] is pth and 0.0 <= now - c[1] < CACHE_S: return c[2]
        best = {}; ms = self.objs(t) if pth else []
        if ms:
            acc = 0.0; px, pz = x, z
            for p in pth:
                dx, dz = p[0] - px, p[1] - pz; L2 = dx * dx + dz * dz; L = math.sqrt(L2)
                if L > 1e-6:
                    for o, mx, mz, own in ms:
                        u = max(0.0, min(1.0, ((mx - px) * dx + (mz - pz) * dz) / L2)); a = acc + u * L
                        if 1.0 <= a <= ASK_M and math.hypot(mx - px - u * dx, mz - pz - u * dz) <= hit and (o not in best or a < best[o][0]): best[o] = (a, o, mx, mz, own)
                acc += L; px, pz = p[0], p[1]
                if acc > ASK_M: break
        out = sorted(best.values()); st["mw_c"] = (pth, now, out); return out
    def room(self, v, x, z, hx, hz):
        """does the foot map leave a strip of ROOM_M for a man beside this hull (centre x, z, heading hx, hz), the whole length of it?"""
        nv = getattr(self.c.eng, "nav", None)
        if nv is None: return True
        fp = (self.c.vdata.get((v.get("name") or "").lower()) or {}).get("footprint") or (-1.7, 1.7, -3.1, 3.1)
        if isinstance(fp[0], (tuple, list)): return True
        n = int(math.ceil((fp[3] - fp[2] + 2.0) / 1.0)); rows = [fp[2] - 1.0 + (fp[3] - fp[2] + 2.0) * q / n for q in range(n + 1)]; need = int(round(ROOM_M / 0.5))
        for edge, sg in ((fp[1], 1.0), (fp[0], -1.0)):
            run = 0
            for q in range(int(ROOM_OUT_M / 0.5)):
                lx = edge + sg * (0.5 + 0.5 * q); free = True
                for lz in rows:
                    k = nv._k(x + hz * lx + hx * lz, z - hx * lx + hz * lz)
                    if k is None or nv.grid[k]: free = False; break
                run = run + 1 if free else 0
                if run > need: return True
        return False
    def stop_at(self, v, st, x, z, b0, now):
        """how many route metres short of mine b0 to wait: STOP_M, or the nearest place before that with room beside the hull"""
        c = st.get("mw_d")
        if not ROOM_ON: return STOP_M
        if c is not None and c[0] == b0[1] and 0.0 <= now - c[2] < ROOM_KEEP_S: return c[1]
        D = STOP_M; S = []; acc = 0.0; px, pz = x, z; end = b0[0] - STOP_M
        for p in st.get("path") or ():
            dx, dz = p[0] - px, p[1] - pz; L = math.hypot(dx, dz)
            if L > 1e-6:
                q = math.ceil(acc / ROOM_STEP_M) * ROOM_STEP_M
                while q <= acc + L and q <= end: S.append((q, px + dx * (q - acc) / L, pz + dz * (q - acc) / L, dx / L, dz / L)); q += ROOM_STEP_M
            acc += L; px, pz = p[0], p[1]
            if acc > end: break
        for q, sx, sz, hx, hz in reversed(S):
            if end - q > ROOM_FAR_M: break
            if self.room(v, sx, sz, hx, hz): D = b0[0] - q; break
        if D > STOP_M + ROOM_STEP_M: self.ctx.inc("crew_mineway_room")
        st["mw_d"] = (b0[1], D, now); return D
    def make_room(self, i, v, st, w, b0, x, z, now):
        """standing in front of the mine: back out along the own track while no man gets past the hull -> True = reversing"""
        if not ROOM_ON or v.get("speed", 0.0) > 1.0 or now - w.get("room_t", -1e9) < 1.0: return False
        w["room_t"] = now; hx, hz = v.get("fx", 0.0), v.get("fz", 1.0); n = math.hypot(hx, hz) or 1.0; hx /= n; hz /= n
        if self.room(v, x, z, hx, hz):
            if w.get("backs"): w["stay"] = True
            return False
        if w.get("stay") or w.get("backs", 0) >= BACK_N: w["stay"] = True; return False
        for o in self.c.veh.v.values():   # a vehicle right behind
            dx, dz = o["x"] - x, o["z"] - z
            if o["root"] != v["root"] and -BACK_BEHIND_M < dx * hx + dz * hz < 0.0 and abs(dx * hz - dz * hx) < 3.0 and self.c.veh.alive(o): self.ctx.inc("crew_mineway_back_veh"); w["stay"] = bool(w.get("backs")); return False
        hull = math.degrees(math.atan2(hx, hz))
        if not self.c.came_from(st, x, z, hull, -1.0, now): self.ctx.inc("crew_mineway_back_no"); w["stay"] = bool(w.get("backs")); return False
        w["backs"] = w.get("backs", 0) + 1; st["back_until"] = now + BACK_S; st["back_why"] = "mineroom"; st["back_dir"] = -1.0; st["back_steer"] = 0.0
        self.ctx.inc("crew_mineway_back")
        if w["backs"] == 1: self._log(f"bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): no room for a man beside it - backs out of the narrow place")
        return True
    def keep(self, v, now):
        """the vehicle stands for another reason (a fight, a new route is searched): what it asked for stays asked for, KEEP_S long"""
        for r in self.R.values():
            if r["root"] == v["root"] and now - r["ta"] < KEEP_S: r["t"] = now
    def worker(self, o):
        """the bot that is on its way to clear mine o, or None"""
        e = self.c.eng; j = e.claim.get(o) if e is not None else None; p = self.ctx.plan.get(j) if j is not None else None
        return j if p and p.get("state") == "DISARM" and p.get("obj") == o else None
    def _log(self, s):
        if self.ctx.rn("crew_mineway_log") < LOG_N: self.ctx.inc("crew_mineway_log"); self.ctx.log("MINEWAY " + s)
    def tick(self, i, v, st, t, tgt, x, z, now):
        """-> True: wait here, the route ahead is mined"""
        bl = self.ahead(st, x, z, t, now, max(HIT_M, 0.6 * self.c.veh_size(v) + LANE_M)); w = st.get("mw"); inc = self.ctx.inc
        if not bl:
            st["mw_pts"] = ()
            if w is not None:
                st.pop("mw", None); inc("crew_mineway_clear"); self._log(f"{v.get('name')} at ({x:.0f},{z:.0f}): the road is clear after {now - w['t0']:.0f} s - on")
            return False
        if any(b[1] not in (st.get("plan_mobj") or ()) for b in bl):   # laid after this route was planned: is there a way round?
            st["path"] = None; st["job"] = None; st["goal"] = None; inc("crew_mineway_replan"); return True
        for a, o, mx, mz, own in bl:
            old = self.R.get(o)
            if old is None:
                inc("crew_mineway_ask"); self._log(f"bot{i} {v.get('name')} at ({x:.0f},{z:.0f}): {'own' if own else 'enemy'} mine {o} at ({mx:.0f},{mz:.0f}) on its route {a:.0f} m ahead, no short way round - engineers asked")
            self.R[o] = dict(t=now, ta=now, t0=(old or {}).get("t0", now), team=t, root=v["root"], name=v.get("name"), d=a, hold=(old or {}).get("hold", 0.0))
        for o in [o for o, r in self.R.items() if now - r["t"] > 300.0]: self.R.pop(o, None)
        st["mw_pts"] = {(round(b[2], 1), round(b[3], 1)) for b in bl}
        if w is not None and ROOM_ON:
            if st.get("back_why") == "mineroom" and st.get("back_until", 0) > now: return False   # reversing (crew.drive)
            if w.get("backs") and not w.get("stay"): return not self.make_room(i, v, st, w, bl[0], x, z, now)   # backed once: again, or stays here
        if w is not None and w.get("stay") and bl[0][0] < STOP_M + ROOM_FAR_M: pass   # backed out to this place: waits here
        elif bl[0][0] > self.stop_at(v, st, x, z, bl[0], now) + STOP_T * st.get("spd", 0.0) + (HYST_M if w is not None else 0.0): return False
        if w is None: w = st["mw"] = dict(t0=now, idle=now); inc("crew_mineway_wait")
        inc("crew_mineway_wait_ticks")
        if self.make_room(i, v, st, w, bl[0], x, z, now): return False
        if any(self.worker(b[1]) is not None for b in bl): w["idle"] = now; return True
        if now - w["idle"] > GIVEUP_S or now - w["t0"] > TOTAL_S:
            st["mw_hard"] = now + HARD_S; st.pop("mw", None); st["path"] = None; st["job"] = None; st["goal"] = None; inc("crew_mineway_giveup")
            for b in bl: self.R[b[1]]["hold"] = now + HOLD_S
            self._log(f"{v.get('name')} at ({x:.0f},{z:.0f}): still {len(bl)} mine(s) ahead after {now - w['t0']:.0f} s - looks for another goal"); return True
        e = self.c.eng
        if e is not None and e.idx(i, "RepairPack") is not None and self.c.selfrep_ok(i, v, st, t, now, tgt) and now - w["idle"] > SELF_S and v.get("speed", 0.0) < 1.0 and i not in self.c.selfrep:
            st["selfrep_t"] = now; self.c.selfrep[i] = dict(root=v["root"], t0=now, hp0=v.get("hp"), name=v.get("name"), mine=[b[1] for b in bl if b[0] < 60.0]); self.c.refused[v["root"]] = now + 30.0
            for b in bl: self.R[b[1]]["hold"] = now + HOLD_S
            inc("crew_mineway_self"); self._log(f"bot{i} {v.get('name')}: nobody else comes - the driver clears {len(self.c.selfrep[i]['mine'])} mine(s) himself")
            self.c.request_exit(i, f"clears the mines ahead of {v.get('name')}", now)
        return True
    def self_step(self, i, b, sr, now):
        """the driver on foot (crew.selfrep_step) -> '' while at work, else why it is over"""
        left = [o for o in sr["mine"] if o in self.c.veh.mines]
        if not left: return "cleared"
        if now - sr["t0"] > HOLD_S + 20.0: return "timeout"
        self.c.refused[sr["root"]] = now
        if now - sr.get("try_t", -1e9) < 0.5: return ""
        sr["try_t"] = now
        if self.c.eng is not None and self.c.eng.want_disarm(i, b, self.c.team(i), now, only=left): sr["foot_t"] = now; return ""
        return "nostart" if now - sr.setdefault("foot_t", now) > 6.0 else ""
