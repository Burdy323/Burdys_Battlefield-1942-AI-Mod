"""s8t362 CRAFTCARRY - a burning landing craft / boat out at sea is carried to its beach before its men get out: bf42brain.seat_exit_tick asks
CraftBurn.stay for every brain bot whose seat is in a VTLcvp-type craft below the bail line (switch craftcarry; rule and facts below)"""
import math, sys

# s8t362 CRAFTCARRY (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_190223_prev.log (Iwo) 18:59:08
# 'FERRY trip 9 lcvp transit -> run after 11.5 s: at the approach point' / 'FERRY bot22 Lcvp trip 9 run pos (692,872) hd 22 spd 16.3', beach
# (806,1002) ~155 m ahead]; [V same 18:59:09 'SEATEXIT bot22 leaves 0x1C4DE4F8 - vehicle health 33.3 % (burning below 34 %) (bseat 1 nest 0)'] +
# bot18 / bot39 (its nested gun / passenger seats) the same second, 'FERRYTEST trip 9 FAIL ... driver left the seat (out)'; [V same 18:59:11
# 'SWIM bot22 at (717.6,913.4) under fire (hit by 32)'], bot39 / bot22 VANISH 18:59:11-12 (dead); bot18 stood in the hull (an exit from a nested
# seat lands inside the boat): [V same 18:59:20 'LCEXIT bot18 stranded in Lcvp (no driver, ...) - takes the driver seat to drop the ramp (try 1)'
# / 'SEATEXIT bot18 leaves 0x1C4DE4F8 - vehicle health 16.4 %'] - an exit-walk takeover (ferry.py), not a BOARD plan, so crew.burning (BURNHP)
# never ran for it; dead 18:59:23. The burn: 33.3 -> 16.4 % in 11 s = 2.3 HP/s of 150 [V], data crit_loss 1.5 HP/s [V vehicles_bf1942.json lcvp
# hp 150 critical 50 crit_loss 1.5 ai_max_speed 14.5] -> ~20 s of burn left vs ~10 s to the beach at 16 m/s.
# [V bf42brain_20261206_215357_prev.log (Wake 12-06) 21:41:26 'SEATEXIT bot23 leaves 0x1C016588 - vehicle health 33.4 % (burning below 34 %)'] +
# five men, trip 2 in transit at (1422,1330), beach (1090,1262); that Daihatsu read 33.5 % at 21:42:05 and 33.7 % at 21:43:22 - it never burned
# (critical 50 / hp 150 = 33.3 %; the bail line is critical / hp + 0.5 %); trips 1 / 3 bailed while circling their approach (ORBIT, s8t361).
# Craft health bails per log [V tools: scratchpad t362/craftbails.py]: Iwo 12-07 1 craft (3 men + 1 re-entry, at sea ~155 m from its beach), Wake
# 12-07 0, Tobruk 0, Stalingrad 0 (no SEATEXIT line at all), Wake 12-06 4 craft (14 lines: 2 circling, 1 not burning on a 339 m route, 1 boarded
# again twice near land), Iwo 12-06 (2 rounds) 0.
# RULE [D]: a VTLcvp craft (not on its ship, someone at the wheel - a brain bot, a native driver or a human player) keeps every brain bot seated
# while (a) its ferry trip is in clear / transit / run with a beach: route left = the trip's route points + the beach; no trip (or none of this
# driver): the nearest dry sea.bin cell within CB_LAND_MAX_M, only when the craft floats at least CB_DEEP_M deep; (b) it moves (>= CB_STILL_MS;
# slower for up to CB_STILL_S, or within CB_NEAR_M of the trip's beach, it stays while the burn covers the ferry's grounded test + the ramp) and
# closes on that target (>= CB_PROG_MS over the last CB_PROG_MIN_S+ s; the first look: course within CB_HEAD_DEG of the next point); (c) burn
# left >= CB_ETA_F x time to go + CB_PAD_S - burn left = HP left / max(data crit_loss x CB_DATA_F while below critical, the HP loss measured over
# the burn phase of the last CB_RATE_WIN_S); not below critical and losing no HP = no burn. A trip in its ramp phase (beached / grounded) keeps
# them while the ramp goes down (what is left of the ramp hold + CB_RAMP_PAD_S of burn). Otherwise - or once given up (latched CB_GONE_S per craft,
# until its health rises CB_RISE_F = repaired / respawned) - the old rule: everyone out. Submarines / planes untouched (other vtypes)
# s8t362 review fixes. FACTS [V bf42brain_20261207_190223_prev.log 18:59:05-09 'GUNNER bot18 ... vhp 0.713' ... 'vhp 0.455' / 'vhp 0.404' /
# 'vhp 0.339'] - the Iwo craft lost ~9 %/s to hits right up to the bail, then [V 18:59:20 'vehicle health 16.4 %'] only 2.3 HP/s (the fire
# stopped); a hit rate that went on would have left ~3.5 s, not ~20 s. RULE [D] HITS: the HP loss over the last CB_HIT_WIN_S over EVERY
# sample (hits just above critical too) is a floor for the burn rate; only during the first CB_WATCH_S below critical, while that hit rate still
# leaves >= CB_WATCH_MIN_S, the men stay on the data rate to see whether the fire goes on (bounded exposure: <= CB_WATCH_S more than the old
# rule; the Iwo case - fire stopped - is still carried). RULE [D] SLOW: a slow mark older than CB_SLOW_GAP_S without a decision is stale
# (a new grace), a give-up drops the slow mark and the route history. RULE [D] HUMAN: the player counts as the craft's driver only when the
# DLL seat report says he sits in its driver seat (seatswap.human_drives) or crew.person_drives - 'H' riding as a passenger is nobody at the wheel

CRAFT_VTS = ("VTLcvp",)   # [V vehicles_*.json] every landing craft / boat / raft of the five mods (lcvp, daihatsu, riverboat, barkasse, sturmboot, elco80, type38, lct_mk5 ...)
CB_DATA_F = 1.6           # [U] Iwo 18:59:09-20 measured 2.3 HP/s vs data crit_loss 1.5 HP/s (that burn may hold hits) -> the data rate is scaled by this until the burn is measured
CB_HIT_WIN_S, CB_HIT_MIN_S = 1.0, 0.4    # [D] hit-rate floor: HP loss over the last 1 s of every sample, once at least 0.4 s of them is seen
CB_WATCH_S, CB_WATCH_MIN_S = 1.0, 2.0    # [D] first 1 s below critical: stay on the data rate while the hit rate still leaves >= 2 s (does the fire go on?)
CB_SLOW_GAP_S = 2.0       # [D] a slow mark not refreshed by a decision for this long is stale
CB_CRIT_LOSS_DEF = 1.5    # [V] crit_loss of most vehicles of the five mods - used when the data has none
CB_ETA_F, CB_PAD_S = 1.25, 4.0   # [D] safety margin: burn left >= 1.25 x time to the target + 4 s (ramp 2.5 s [ferry RAMP_S] + getting out)
CB_RATE_WIN_S, CB_RATE_MIN_S = 4.0, 1.0   # [D] HP loss measured over the last 4 s of the burn phase, once at least 1 s of it is seen
CB_PROG_WIN_S, CB_PROG_MIN_S = 3.0, 2.0   # [D] closing rate measured over the last 3 s, once at least 2 s of samples exist
CB_PROG_MS = 2.0          # [D] closing on the target slower than this = not carrying it there (circling / turned away)
CB_STILL_MS = 2.0         # [D] slower = stopped / stranded ...
CB_STILL_S = 3.5          # [D] ... for longer than this (ferry GROUND_S 3 s: a craft slowing on the sand / a reef gets its ramp phase first)
CB_NEAR_M = 40.0          # [D] within this of the trip's beach (ferry BEACH_NEAR_M): no closing test - the craft slows on the sand
CB_VMAX_F = 1.5           # [D] measured closing rate capped at ai_max_speed x this (a route point popped = a jump in the route left)
CB_HEAD_DEG = 75.0        # [D] first look (no closing history yet): course within this of the next target point
CB_DEEP_M = 1.5           # [D] a craft with no trip floats at least this deep = at sea (shallower: men wade out - the old rule)
CB_LAND_MAX_M, CB_LAND_STEP_M, CB_LAND_DEG = 600.0, 8.0, 15.0   # [D] nearest dry cell search (no trip): 24 bearings, 8 m steps
CB_LAND_CACHE_S = 1.0     # [D] that search once a second per craft
CB_GONE_S = 60.0          # [D] a craft given up stays given up this long (no stay / leave flip-flop between its men)
CB_RISE_F = 0.10          # [D] ... unless its health rises this much (repaired / the root respawned: roots are reused)
CB_RAMP_PAD_S = 2.0       # [D] ramp phase: burn left >= what is left of the ramp hold + this
CB_HIST_S = 8.0           # [D] samples kept per craft
CB_LOG_N = 40             # [D] CRAFTCARRY lines a round


class CraftBurn:
    def __init__(self, ctx, crew):
        self.ctx = ctx; self.crew = crew
        self.hp = {}     # root -> [(t, health fraction)] (lowest reading of each tick)
        self.rem = {}    # root -> [key, [(t, metres to go)]]
        self.gone = {}   # root -> (t, why, fraction)
        self.dec = {}    # root -> (now, result) - one decision per craft per tick
        self.land = {}   # root -> (t, (x, z) or None)
        self.slow = {}   # root -> [first time below CB_STILL_MS, last decision that saw it slow]

    # ------------------------------------------------------------------ samples (every tick, any health)
    def note(self, v, f, now):
        """one tick of craft v with a brain bot aboard: its health reading f (his B-row vhp) and the route left of its ferry trip -> history"""
        r = v.get("root")
        if r is None: return
        fs = [q for q in (f, self._vfrac(v)) if isinstance(q, (int, float)) and 0.0 <= q <= 1.5]
        if fs:
            h = self.hp.setdefault(r, []); fn = min(fs)
            if h and h[-1][0] == now: h[-1] = (now, min(h[-1][1], fn))
            else:
                if h and fn > h[-1][1] + CB_RISE_F: del h[:]   # repaired / respawned: a new history
                h.append((now, fn))
            while h and now - h[0][0] > CB_HIST_S: h.pop(0)
        st = self._ferry_st(v)
        if st is not None and st.get("phase") in ("clear", "transit", "run"):
            q = self._route_left(v, st)
            if q is not None: self._note_rem(r, ("trip", st.get("n"), q[2]), q[0], now)
        if len(self.hp) > 150:   # housekeeping: craft not seen for a minute
            for k in [k for k, h in self.hp.items() if not h or now - h[-1][0] > 60.0]:
                for d_ in (self.hp, self.rem, self.slow, self.land, self.gone): d_.pop(k, None)

    def _note_rem(self, r, key, d, now):
        e = self.rem.get(r)
        if e is None or e[0] != key: e = self.rem[r] = [key, []]
        h = e[1]
        if h and h[-1][0] == now: h[-1] = (now, d)
        else: h.append((now, d))
        while h and now - h[0][0] > CB_HIST_S: h.pop(0)

    # ------------------------------------------------------------------ facts
    def _vfrac(self, v):
        try: return self.crew.veh.frac(v)
        except Exception: return None
    def _nv(self): return getattr(self.crew, "naval", None)
    def _ferry_st(self, v):
        nv = self._nv(); fe = getattr(nv, "ferry", None) if nv is not None else None
        if fe is None: return None
        return (getattr(fe, "st", None) or {}).get(v.get("root"))
    def _route_left(self, v, st):
        """-> (metres from the craft along the trip's route points to its beach, next point, beach) or None when the trip has no beach yet"""
        bc = st.get("beach") or {}; bb = bc.get("beach")
        if not bb: return None
        pts = []
        if st.get("phase") == "transit":
            pts = [p for p in (st.get("path") or []) if isinstance(p, (tuple, list)) and len(p) >= 2]
            if not pts and bc.get("app") and not st.get("app_hit"): pts = [bc["app"]]
        pts = pts + [bb]; x, z = v["x"], v["z"]; d = 0.0; px, pz = x, z
        for p in pts: d += math.hypot(p[0] - px, p[1] - pz); px, pz = p[0], p[1]
        return d, (pts[0][0], pts[0][1]), (round(bb[0]), round(bb[1]))
    def _land(self, v, now):
        """nearest dry sea.bin cell (depth <= 0.3, on the map) within CB_LAND_MAX_M of craft v, cached CB_LAND_CACHE_S -> (x, z) or None"""
        r = v.get("root"); c = self.land.get(r)
        if c is not None and now - c[0] < CB_LAND_CACHE_S: return c[1]
        nv = self._nv(); best = None
        try:
            side, cell = getattr(nv, "side", None), getattr(nv, "cell", None); w = float(side * cell) if (side and cell) else None
            x0, z0 = v["x"], v["z"]; a = 0.0
            while a < 360.0:
                sa, ca = math.sin(math.radians(a)), math.cos(math.radians(a)); d = CB_LAND_STEP_M
                while d <= CB_LAND_MAX_M and (best is None or d < best[0]):
                    x, z = x0 + sa * d, z0 + ca * d
                    if w is not None and not (0.0 <= x < w and 0.0 <= z < w): break   # naval.depth answers -99 off the map - not land
                    if nv.depth(x, z) <= 0.3: best = (d, (x, z)); break
                    d += CB_LAND_STEP_M
                a += CB_LAND_DEG
        except Exception: self.ctx.inc("seat_exit_craft_land_exc"); best = None
        out = best[1] if best else None
        self.land[r] = (now, out)
        return out
    def _player_drives(self, nv, v, now):
        """s8t362 HUMAN: the player sits in craft v's driver seat by the DLL seat report (seatswap.human_drives); no / stale report = no"""
        ss = getattr(nv, "seatswap", None) if nv is not None else None
        if ss is None: ss = getattr(getattr(self.crew, "naval", None), "seatswap", None)
        try: return bool(ss is not None and ss.human_drives(v, now))
        except Exception: return False
    def burn_left(self, v, f, now):
        """-> (seconds of burn left (inf = not burning, not losing HP), HP/s used, 'data' / 'measured' / 'none') for craft v at health fraction f"""
        d = self.crew.data(v) or {}
        hpm = float(d.get("hp") or v.get("hpmax") or 0.0)
        if hpm <= 0.0 or f is None: return None, None, "no data"
        crit = d.get("critical"); hp_ = f * hpm
        burning = bool(crit) and hp_ < float(crit)
        rate = float(d.get("crit_loss") or CB_CRIT_LOSS_DEF) * CB_DATA_F if burning else 0.0; src = "data" if burning else "none"
        h = [q for q in self.hp.get(v.get("root")) or [] if now - q[0] <= CB_RATE_WIN_S and (not burning or q[1] * hpm < float(crit) + 1e-6)]
        if len(h) >= 2 and h[-1][0] - h[0][0] >= CB_RATE_MIN_S:
            m = (h[0][1] - h[-1][1]) * hpm / (h[-1][0] - h[0][0])
            if m > rate: rate = m; src = "measured"
        if rate <= 0.05: return float("inf"), rate, src
        return max(0.0, hp_) / rate, rate, src
    def hits(self, v, f, now):
        """s8t362 HITS -> (HP/s lost over the last CB_HIT_WIN_S of every sample or None, time of the first sample of the current below-critical run or
        None (not burning / burning since before the history))"""
        d = self.crew.data(v) or {}
        hpm = float(d.get("hp") or v.get("hpmax") or 0.0); crit = d.get("critical")
        h_all = self.hp.get(v.get("root")) or []
        if hpm <= 0.0 or f is None or not h_all: return None, None
        h = [q for q in h_all if now - q[0] <= CB_HIT_WIN_S]; hr = None
        if len(h) >= 2 and h[-1][0] - h[0][0] >= CB_HIT_MIN_S:
            m = (h[0][1] - h[-1][1]) * hpm / (h[-1][0] - h[0][0])
            if m > 0.0: hr = m
        w0 = None
        if crit and f * hpm < float(crit):
            k = len(h_all)
            while k > 0 and h_all[k - 1][1] * hpm < float(crit) + 1e-6: k -= 1
            if k > 0: w0 = h_all[k][0] if k < len(h_all) else now   # k == 0: burning since before the history - no watch
        return hr, w0

    # ------------------------------------------------------------------ the decision
    def stay(self, i, b, v, now, f=None):
        """-> a reason string while bot i (seated in craft v, below the bail line) stays in it for now, else None (the old rule: out)"""
        if v is None or v.get("vtype") not in CRAFT_VTS or v.get("root") is None: return None
        r = v["root"]; c = self.dec.get(r)
        if c is not None and c[0] == now: return c[1]
        fs = [q for q in (f, self._vfrac(v)) + tuple((self.ctx.bots.get(m) or {}).get("vhp") for m in self.crew.crew_bots(v))
              if isinstance(q, (int, float)) and 0.0 <= q <= 1.5]
        fn = min(fs) if fs else None
        g = self.gone.get(r)
        if g is not None and (now - g[0] > CB_GONE_S or (fn is not None and g[2] is not None and fn > g[2] + CB_RISE_F)): self.gone.pop(r, None); g = None
        if g is not None: res = None
        else:
            res, why = self._decide(v, fn, now)
            if res is None: self._give_up(v, now, why, fn)
        self.dec[r] = (now, res)
        if len(self.dec) > 200:
            for k in [k for k, q in self.dec.items() if now - q[0] > 30.0]: self.dec.pop(k, None)
        return res

    def _give_up(self, v, now, why, fn):
        self.gone[v["root"]] = (now, why, fn); k = why.split(":")[0].split(" ")[0][:12]
        self.slow.pop(v["root"], None); self.rem.pop(v["root"], None)   # s8t362 SLOW: a later burn of this root starts afresh
        self.ctx.inc("seat_exit_craft_gone"); self.ctx.inc("seat_exit_craft_gone_" + k); self.ctx.inc("seat_exit_craft_gonelog")
        if self.ctx.rn("seat_exit_craft_gonelog") <= CB_LOG_N:
            self.ctx.log(f"CRAFTCARRY {v.get('name')} {v.get('root')} at ({v.get('x', 0):.0f},{v.get('z', 0):.0f}) health "
                         f"{'-' if fn is None else '%.1f %%' % (100 * fn)}: not carried - {why} -> its men get out (old rule)")

    def _decide(self, v, fn, now):
        """-> (reason, None) to stay, (None, why) to leave"""
        nv = self._nv()
        if nv is None: return None, "nonaval: no naval module"
        try:
            if nv.craft_ship(v) is not None: return None, "onship: on / hanging from its ship"
        except Exception: pass
        drv = self.crew.driver_of(v)
        hum = drv is None and (self.crew.person_drives(v) or ("H" in (v.get("crew") or []) and self._player_drives(nv, v, now)))
        if drv is None and not hum: return None, "nodriver: nobody at the wheel"
        bl, rate, src = self.burn_left(v, fn, now)
        if bl is None: return None, "nodata: no health / vehicle data"
        hr, w0 = self.hits(v, fn, now)   # s8t362 HITS: hits taken now (also just above critical) floor the burn rate
        if hr is not None and hr > (rate or 0.0):
            bh = max(0.0, fn * float((self.crew.data(v) or {}).get("hp") or v.get("hpmax") or 0.0)) / hr
            if w0 is not None and now - w0 < CB_WATCH_S and bh >= CB_WATCH_MIN_S:
                self.ctx.inc("seat_exit_craft_watch"); src = f"{src}, watching hits {hr:.1f} HP/s"
            else:
                self.ctx.inc("seat_exit_craft_hits"); bl, rate, src = bh, hr, "hits"
        st = self._ferry_st(v)
        if st is not None and (hum or st.get("drv") != drv): st = None   # a trip of another driver (the player took the wheel / a stale entry)
        ph = (st or {}).get("phase")
        fe = getattr(nv, "ferry", None); fm_ = sys.modules.get(type(fe).__module__) if fe is not None else None
        ramp_s = float(getattr(fm_, "RAMP_S", 2.5) or 2.5)
        if ph == "ramp" and not st.get("abort"):
            left = max(0.0, float(st.get("ramp_hold") or ramp_s) - (now - float(st.get("tph") or now)))
            if bl >= left + CB_RAMP_PAD_S:
                self.ctx.inc("seat_exit_craft_ramp")
                return f"its ramp goes down at the beach ({left:.1f} s, {self._bl_txt(bl, rate, src)})", None
            return None, f"ramp: {self._bl_txt(bl, rate, src)} for {left:.1f} s of ramp"
        if ph in ("unload", "detach") or (st is not None and st.get("abort")): return None, f"{ph or 'abort'}: trip phase {ph}"
        sp = float(v.get("speed") or 0.0)
        if st is not None and ph in ("clear", "transit", "run"):
            q = self._route_left(v, st)
            if q is None: st = None
            else:
                rem, nxt, bb = q; kind = "beach"; key = ("trip", st.get("n"), bb)
                sp = max(sp, float(st.get("spd") or 0.0))
        if st is None or ph not in ("clear", "transit", "run"):
            dep = nv.depth(v["x"], v["z"])
            if dep < CB_DEEP_M: return None, f"shallow: depth {dep:.1f} m, no trip"
            L = self._land(v, now)
            if L is None: return None, f"noland: no dry cell within {CB_LAND_MAX_M:.0f} m"
            rem = math.hypot(L[0] - v["x"], L[1] - v["z"]); nxt = L; kind = "land"; key = ("land", round(L[0] / 32.0), round(L[1] / 32.0))
            self._note_rem(v["root"], key, rem, now)
        r = v["root"]; hold_ = CB_STILL_S + ramp_s + CB_RAMP_PAD_S   # the ferry's grounded / beached test (GROUND_S 3 s, BEACH_STILL_S 1.5 s) + its ramp
        if sp < CB_STILL_MS:
            s_ = self.slow.get(r)
            if s_ is None or now - s_[1] > CB_SLOW_GAP_S: s_ = self.slow[r] = [now, now]   # s8t362 SLOW: a stale mark = a new grace
            else: s_[1] = now
        else: self.slow.pop(r, None)
        if r in self.slow or (kind == "beach" and rem <= CB_NEAR_M):   # slowing on the sand / a reef: the ferry beaches it and drops the ramp
            t0_ = self.slow[r][0] if r in self.slow else now
            if now - t0_ > CB_STILL_S: return None, f"stopped: {sp:.1f} m/s for {now - t0_:.1f} s, {rem:.0f} m from the {kind}"
            if bl < hold_: return None, f"margin: {self._bl_txt(bl, rate, src)} (needs {hold_:.0f} s to beach it and drop the ramp)"
            self.ctx.inc("seat_exit_craft_near")
            return f"lands it at the {kind} ({rem:.0f} m, {sp:.1f} m/s, {self._bl_txt(bl, rate, src)})", None
        e = self.rem.get(r); h = [q for q in (e[1] if e and e[0] == key else []) if now - q[0] <= CB_PROG_WIN_S]
        d_ = self.crew.data(v) or {}; vmax = float(d_.get("ai_max_speed") or 15.0) * CB_VMAX_F
        if len(h) >= 2 and h[-1][0] - h[0][0] >= CB_PROG_MIN_S:
            prog = (h[0][1] - h[-1][1]) / (h[-1][0] - h[0][0])
            if prog < CB_PROG_MS: return None, f"noclose: closing on the {kind} at {prog:.1f} m/s ({rem:.0f} m to go)"
            vgo = min(prog, vmax)
        else:
            vx, vz = v.get("vx"), v.get("vz")
            if vx is None or vz is None or math.hypot(vx, vz) < 0.5:
                n_ = math.hypot(v.get("fx") or 0.0, v.get("fz") or 0.0) or 1.0; vx, vz = (v.get("fx") or 0.0) / n_, (v.get("fz") or 0.0) / n_
            dx, dz = nxt[0] - v["x"], nxt[1] - v["z"]; dn = math.hypot(dx, dz); vn = math.hypot(vx, vz)
            if dn > 1.0 and vn > 1e-6:
                ang = math.degrees(math.acos(max(-1.0, min(1.0, (dx * vx + dz * vz) / (dn * vn)))))
                if ang > CB_HEAD_DEG: return None, f"away: course {ang:.0f} deg off the way to the {kind}"
            vgo = min(sp, vmax)
        eta = rem / max(vgo, CB_PROG_MS); need = CB_ETA_F * eta + CB_PAD_S
        if bl < need: return None, f"margin: {self._bl_txt(bl, rate, src)}, {rem:.0f} m to the {kind} = {eta:.0f} s (needs {need:.0f} s)"
        self.ctx.inc("seat_exit_craft_" + kind)
        return f"carries it to the {kind} ({rem:.0f} m at {vgo:.1f} m/s = {eta:.0f} s, {self._bl_txt(bl, rate, src)})", None

    @staticmethod
    def _bl_txt(bl, rate, src):
        if bl == float("inf"): return "not burning, no HP lost"
        return f"{bl:.0f} s of burn left at {rate:.1f} HP/s ({src})"
