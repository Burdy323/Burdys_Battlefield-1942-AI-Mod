"""s8t470 TURNLEARN: how tightly each plane type really turns, learned as the game is played (switch turnlearn, 0 = off).

USER 2026-12-19 (after the s8t469 TURNWELL fix): 'As we did for the plane bomb aiming, is there anyway for the AI in the mod to learn as it plays
regarding flying habits/movement?' -> 'Build it'.
FACTS [V replay_20261219-184625 + bf42brain.log]: the edge guard plans a turn with the textbook rate g tan(bank) / v (bounds.turn); the bot P47D /
B26 turns at 30 deg ran 9-11 deg/s against 7.7 reckoned (x 1.3); the user's B26 turned 19-30 deg/s at 40-62 deg, climbing. The bank a type can
hold near the ground was a hand-set number (LOWTURN 35, then 55 from the Ju-52's s8t467 trace), and the time from lift-off until a plane may bank
(the DLL levels the wings under 20 m) was not known at all (~3.5 s here).
WHAT IS LEARNED [D], per mod and plane template, saved across rounds:
  bot table  (turn_learned.json): from the DLL's flight reports of every bot plane in FLYTO (mode 2) over MIN_H, every STEP_S: speed band (V_BAND),
             |bank| band (B_BAND) -> samples n, mean turn rate (deg/s, the flight path's), mean climb rate vy (m/s); steady bank only (STEADY_DEG),
             the turn the same way as the bank. Running means, n capped at N_CAP (newer flights keep a say).
  lift-off lag (same file): seconds from the departure climb's start (lift-off) to TW_H0 over the ground - when the DLL lets the wings bank.
  human table (turn_human.json, written by tools/turnlearn.py): the same bands from the local player's flights in the round's replay (bank from the
             plane's quaternion) - started by round_end on the round's replay in its own process (the game loop is not held up).
HOW IT IS USED (brainlib/air.py, rules there): kf(tpl, v, bank) = the bot table's rate / the textbook rate -> the edge guard's turn reckoning;
hold_top(tpl, v) = the top of the steepest bank band in which this type still held height (mean vy >= HOLD_VY) in either table -> raises the
heavy low-turn cap and the steep border bank (never lowers them); lag(tpl) -> the departure turn's reckoning; explore(tpl, v) -> a FLYTO high up may bank
EXPLORE_BANK when that band has too few samples (bots only learn the banks they fly); more(tpl) -> degrees added to this type's border banks
(lesson(): a border turn that still went out of bounds teaches a STEEPER turn next time - USER: 'They don't need strict bank limits - they just
need to know how to turn better' - BORDERLEARN's wider margin then waits until MORE_MAX is reached)."""
import json, math, os, sys, time
try:
    from . import switches as _sw
    ON = _sw.flag("turnlearn", True)
except Exception: ON = True
FILE_BOT, FILE_HUM = "turn_learned.json", "turn_human.json"
V_BAND, B_BAND = 5.0, 10.0                 # [D] speed band m/s, bank band deg
MIN_H, MIN_SPD, STEP_S, STEADY_DEG = 25.0, 15.0, 0.5, 8.0   # [D] samples: over MIN_H, faster than MIN_SPD, every STEP_S, bank steady within STEADY_DEG
MIN_N, HUM_MIN_N, N_CAP = 8, 4, 400        # [D] samples before a band is used (bot / human), running-mean cap
HOLD_VY = -1.0                             # [D] m/s: a band whose mean climb rate is at least this held its height
KF_MIN, KF_MAX = 0.6, 2.5                  # [D] the learned / textbook turn-rate factor is kept in this range
LAG_MIN_N, LAG_H = 2, 20.0                 # [D] lift-offs before the lag is used; height of the DLL's wings-level band (= air.TW_H0)
EXPLORE_H, EXPLORE_BANK, EXPLORE_N = 150.0, 70.0, 8   # [D] high-up FLYTO turns bank this far while its band has fewer samples
HUM_WAIT_S = 12.0                          # [D] the replay study waits this long after the round end (the game still writes the file)
try:
    from . import switches as _sw509; TEACH_ON = _sw509.flag("turnteach", True)   # s8t509 (rule at lesson)
except Exception: TEACH_ON = True
MORE_STEP, MORE_OUT_S, MORE_MAX, MORE_BACK, MORE_ROOM_M, BANK_TOP = 5.0, 3.0, 20.0, 1.0, 40.0, 80.0   # [D] lessons: a border turn that went
# outside -> this type's border banks MORE_STEP steeper (twice that when it stayed out over MORE_OUT_S or died out there), a turn that came within
# half the margin -> 0.4 x MORE_STEP; a turn that kept MORE_ROOM_M more than the margin -> MORE_BACK less; up to MORE_MAX; no bank over BANK_TOP


# s8t490 EDGEHOLD (switch edgehold; soak rounds 12-21 + the user's 01:00 round, FACTS [V FLY lines of BF42AI.log + turn_learned.json], FH Alpenfestung: 13-20 of 19-26 planes a round dead within 15 s of lift-off. The
# runways end 55-140 m from the border, so every departure turn went outside and taught 'steeper': all types but the Cub at +20 deg = 70-80 deg at 30-50 m over the ground. B26: h 50 bank +86 -> path -20 deg -> ground; its
# table says 80 deg = 22 deg/s and -6..-10 m/s, 60 deg = 22 deg/s and -0.5 m/s. Go-229 / Ar 234: the border speed 45 cut the throttle of a jet climbing at 57-64 m/s (DLL: over the order + 6 -> -1), it fell to 32 m/s -
# at 40 m/s it sinks 12 m/s, from 50 on it climbs). RULES [D]: (1) best_bank: a border turn's bank steps down BAND by band while the next lower one turns at least BB_RATE as fast, or while the type sinks faster in it than
# the height allows ((h - BB_FLOOR_M) / BB_T_S); after a band that sinks too fast an unmeasured one counts only up to BB_UNK deg; (2) hold_spd: the slowest speed at which the type held its height at HS_BANK deg or more, + HS_ADD
EDGEHOLD = True
try: EDGEHOLD = _sw.flag("edgehold", True)
except Exception: pass
BB_RATE, BB_FLOOR_M, BB_T_S, BB_UNK, BB_MIN, HS_BANK, HS_ADD, HS_MAX = 0.93, 25.0, 8.0, 60.0, 45.0, 50, 5.0, 60.0
def bkey(v, b): return f"{int(max(0.0, v) // V_BAND) * int(V_BAND)}|{int(min(abs(b), 89.9) // B_BAND) * int(B_BAND)}"
def wrapd(a): return (a + 180.0) % 360.0 - 180.0
def add(T, tpl, v, b, rate, vy):
    """one sample into table T (tpl -> {band key: [n, rate, vy]})"""
    c = T.setdefault(tpl, {}).get(bkey(v, b))
    if c is None: T[tpl][bkey(v, b)] = [1, round(rate, 2), round(vy, 2)]; return
    n = min(c[0], N_CAP - 1); c[1] = round((c[1] * n + rate) / (n + 1), 2); c[2] = round((c[2] * n + vy) / (n + 1), 2); c[0] = min(c[0] + 1, N_CAP)
def merge_file(path, mod, section, key="tables"):
    """write this mod's section into a per-mod json file (other mods kept), .tmp + replace"""
    allm = {}
    try:
        if os.path.exists(path): allm = json.load(open(path))
    except Exception: allm = {}
    if not isinstance(allm, dict): allm = {}
    allm[mod] = section
    tmp = path + ".tmp"
    with open(tmp, "w") as f_: json.dump(allm, f_, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, path)


class TurnLearn:
    def __init__(self, ctx, here, mod):
        self.ctx, self.here, self.mod = ctx, here, str(mod or "unknown").lower()
        self.pb, self.ph = os.path.join(here, FILE_BOT), os.path.join(here, FILE_HUM)
        self.bot, self.lagd, self.hum, self.mored = {}, {}, {}, {}; self.prev = {}; self.lag_seen = {}; self.new = {}; self.hum_mt = None; self._t_hum = 0.0
        try:
            d = (json.load(open(self.pb)) if os.path.exists(self.pb) else {}).get(self.mod) or {}
            self.bot = d.get("bot") or {}; self.lagd = d.get("lag") or {}; self.mored = d.get("more") or {}
        except Exception as e_: ctx.log(f"TURNLEARN {FILE_BOT} unreadable {e_!r} - starting empty")
        self._load_hum()
        ctx.log(f"TURNLEARN mod {self.mod}: {len(self.bot)} plane types with bot turns, {len(self.hum)} with the player's turns, {len(self.lagd)} lift-off lags "
                f"({FILE_BOT}, {FILE_HUM})" + "".join(f" | {t}: {self.text(t)}" for t in sorted(set(self.bot) | set(self.hum))[:6]))
    def _load_hum(self):
        try:
            mt = os.path.getmtime(self.ph) if os.path.exists(self.ph) else None
            if mt is None or mt == self.hum_mt: return
            self.hum_mt = mt; self.hum = (json.load(open(self.ph)).get(self.mod) or {}).get("hum") or {}
            self.ctx.inc("turnlearn_hum_load")
        except Exception as e_: self.ctx.inc("turnlearn_hum_exc"); self.ctx.log(f"TURNLEARN {FILE_HUM} unreadable {e_!r}")
    # ------------------------------------------------------------------ samples
    def tick(self, now, sorties, rep):
        """once per brain loop (air.tick): a sample per bot plane every STEP_S from its newest DLL flight report"""
        if not ON: return
        if now - self._t_hum > 30.0: self._t_hum = now; self._load_hum()   # tools/turnlearn.py may have written the player's turns
        for i, st in sorties.items():
            r = rep.get(i)
            if not r or r.get("off") or time.time() - r.get("t", 0.0) > 0.6: continue
            tpl = (st.get("tpl") or "").lower()
            if not tpl: continue
            h = r.get("h") or 0.0
            if st.get("dep_t") is not None and self.lag_seen.get(i) != st.get("dep_t") and h >= LAG_H:   # the lift-off lag, once per departure
                self.lag_seen[i] = st["dep_t"]; lg = now - st["dep_t"]
                if 0.0 <= lg <= 20.0:
                    c = self.lagd.get(tpl) or [lg, 0]; n = min(int(c[1]), 19); self.lagd[tpl] = [round((c[0] * n + lg) / (n + 1), 2), n + 1]; self.ctx.inc("turnlearn_lag")
            vx, vz = r.get("vx") or 0.0, r.get("vz") or 0.0; v = math.hypot(vx, vz); trk = math.degrees(math.atan2(vx, vz)); b = r.get("bank") or 0.0; t = r.get("t", 0.0)
            p = self.prev.get(i); root = st.get("root"); m = r.get("m")
            if p is not None and p[3] == root and t - p[0] < STEP_S: continue
            self.prev[i] = (t, trk, b, root, m, v)
            if p is None or p[3] != root or t - p[0] > 1.5 or m != 2 or p[4] != 2: continue
            if h < MIN_H or v < MIN_SPD or abs(b) >= 100.0 or abs(b - p[2]) > STEADY_DEG: self.ctx.inc("turnlearn_skip"); continue
            dt = t - p[0]; rate = wrapd(trk - p[1]) / dt; bm = 0.5 * (b + p[2])
            if abs(bm) >= 10.0 and rate * bm < 0.0: self.ctx.inc("turnlearn_skip_sign"); continue   # turning against the bank: a roll in progress
            add(self.bot, tpl, 0.5 * (v + p[5]), bm, abs(rate), r.get("vy") or 0.0); self.new[tpl] = self.new.get(tpl, 0) + 1; self.ctx.inc("turnlearn_sample")
    # ------------------------------------------------------------------ queries
    def _cell(self, T, tpl, v, b, nmin):
        tb = T.get(tpl) or {}
        for dv in (0.0, -V_BAND, V_BAND):   # this speed band, else a neighbour
            c = tb.get(bkey(v + dv, b))
            if c and c[0] >= nmin: return c
        return None
    def known(self, tpl):
        """this type has learned bot turn rates at some bank of 20 deg or more"""
        return ON and any(c[0] >= MIN_N and int(k.split("|")[1]) >= 20 for k, c in (self.bot.get(tpl) or {}).items())
    def kf(self, tpl, v, b):
        """learned / textbook turn rate at speed v and bank b (1.0 when not known)"""
        if not ON or abs(b) < 15.0: return 1.0
        c = self._cell(self.bot, tpl, v, b, MIN_N)
        if c is None: return 1.0
        f = c[1] / max(1e-3, math.degrees(9.81 * math.tan(math.radians(min(abs(b), 80.0))) / max(20.0, v)))
        return max(KF_MIN, min(KF_MAX, f))
    def hold_top(self, tpl, v):
        """the top of the steepest bank band (30 deg and up) in which this type held its height at about speed v (bots or the player), else None"""
        if not ON: return None
        best = None
        for T, nmin in ((self.bot, MIN_N), (self.hum, HUM_MIN_N)):
            for k, c in (T.get(tpl) or {}).items():
                vs, bs = (int(q) for q in k.split("|"))
                if bs < 30 or c[0] < nmin or abs(vs + 0.5 * V_BAND - v) > 1.5 * V_BAND or c[2] < HOLD_VY: continue
                top = bs + B_BAND
                if best is None or top > best: best = top
        return best
    def best_bank(self, tpl, v, b, h):
        """s8t490 EDGEHOLD (1): the bank to fly for a border turn that wants b deg at speed v, h m over the ground, from the bot table (b when it knows nothing about it)"""
        if not (ON and EDGEHOLD) or b < BB_MIN: return b
        lim = HOLD_VY - max(0.0, (h if h is not None else 0.0) - BB_FLOOR_M) / BB_T_S; q = float(b); bad = False
        while q - B_BAND >= BB_MIN - 0.5:
            c = self._cell(self.bot, tpl, v, q, MIN_N)
            if c is None:
                if not bad or q <= BB_UNK: return q
            elif c[2] >= lim:
                lo = self._cell(self.bot, tpl, v, q - B_BAND, MIN_N)
                if lo is None or lo[1] < BB_RATE * c[1] or lo[2] < c[2]: return q
            else: bad = True
            q -= B_BAND
        return q
    def hold_spd(self, tpl):
        """s8t490 EDGEHOLD (2): the slowest speed (m/s) at which this type held its height at HS_BANK deg or more, + HS_ADD, at most HS_MAX; None = not known"""
        if not (ON and EDGEHOLD): return None
        vs = [int(k.split("|")[0]) for k, c in (self.bot.get(tpl) or {}).items() if int(k.split("|")[1]) >= HS_BANK and c[0] >= MIN_N and c[2] >= HOLD_VY]
        return min(HS_MAX, min(vs) + 0.5 * V_BAND + HS_ADD) if vs else None
    def lag(self, tpl):
        c = self.lagd.get(tpl) if ON else None
        return float(c[0]) if c and c[1] >= LAG_MIN_N else None
    def explore(self, tpl, v):
        """a high FLYTO turn may bank EXPLORE_BANK: its band at this speed has fewer than EXPLORE_N bot samples"""
        if not ON: return False
        c = (self.bot.get(tpl) or {}).get(bkey(v, EXPLORE_BANK))
        return c is None or c[0] < EXPLORE_N
    def more(self, tpl):
        return float(self.mored.get(tpl, 0.0)) if ON and tpl else 0.0
    # s8t509 TURNTEACH (switch turnteach). FACT [V turn_learned.json]: attacking planes may cross the border for 3-5 s, and each such crossing taught 'bank 5 deg steeper' - 17 of 27 types stood at the +20 deg limit.
    # RULE: a crossing no longer than allowed (may) teaches nothing
    def lesson(self, tpl, real, out_s, mg, what, may=0.0):
        """a border turn's outcome: real = its least distance inside the border (None = the plane died out of bounds), out_s = seconds outside"""
        if not ON or not tpl: return
        o = float(self.mored.get(tpl, 0.0))
        if TEACH_ON and real is not None and 0.0 < out_s <= may: self.ctx.inc("turnlearn_allowed"); return   # s8t509
        if real is None or real < 0.0 or out_s > 0.0: n = o + MORE_STEP * (2.0 if (real is None or out_s > MORE_OUT_S) else 1.0)
        elif real < 0.5 * mg: n = o + 0.4 * MORE_STEP
        elif real > mg + MORE_ROOM_M: n = o - MORE_BACK
        else: return
        n = round(max(0.0, min(MORE_MAX, n)), 1)
        if n == o: return
        self.mored[tpl] = n; self.ctx.inc("turnlearn_more_up" if n > o else "turnlearn_more_down")
        if n > o or n == 0.0: self.ctx.log(f"TURNLEARN {tpl}: {what} -> its border turns bank {n:.0f} deg steeper from now on (was {o:.0f})")
    def text(self, tpl):
        """a short summary of a type's learned turns"""
        rows = {}
        for src, T in (("bot", self.bot), ("player", self.hum)):
            for k, c in (T.get(tpl) or {}).items():
                vs, bs = (int(q) for q in k.split("|"))
                if c[0] < (MIN_N if src == "bot" else HUM_MIN_N) or bs < 20: continue
                o = rows.get((src, bs))
                if o is None or c[0] > o[0]: rows[(src, bs)] = (c[0], c[1], c[2], vs)
        s = ", ".join(f"{src} {bs}-{bs + int(B_BAND)} deg {r[1]:.0f} deg/s vy {r[2]:+.1f} ({r[3]}-{r[3] + int(V_BAND)} m/s, n {r[0]})" for (src, bs), r in sorted(rows.items()))
        lg = self.lagd.get(tpl); mo = self.mored.get(tpl)
        return (s or "no band yet") + (f"; lift-off to {LAG_H:.0f} m {lg[0]:.1f} s (n {lg[1]})" if lg else "") + (f"; border banks +{mo:.0f} deg" if mo else "")
    # ------------------------------------------------------------------ round end
    def round_end(self, now, why="round"):
        if not ON: return
        try: merge_file(self.pb, self.mod, {"bot": self.bot, "lag": self.lagd, "more": self.mored})
        except Exception as e_: self.ctx.inc("turnlearn_save_exc"); self.ctx.log(f"TURNLEARN save failed {e_!r}")
        for tpl, n in sorted(self.new.items()): self.ctx.log(f"TURNLEARN {tpl}: +{n} samples this round -> {self.text(tpl)}")
        self.new = {}
        if why == "stop": return
        try:   # the player's flights in this round's replay: tools/turnlearn.py in its own process
            rd = os.path.join(os.path.dirname(self.here), "replays")
            fs = [os.path.join(rd, f) for f in os.listdir(rd) if f.startswith("replay_") and f.endswith(".ndjson")] if os.path.isdir(rd) else []
            def t0_(f):   # the replay's start time from its name (replay_YYYYMMDD-HHMMSS.ndjson)
                try: return time.mktime(time.strptime(os.path.basename(f)[7:22], "%Y%m%d-%H%M%S"))
                except ValueError: return None
            # this round's replay: written to in the last 180 s and started at least 60 s ago (a next round's new file is not it)
            fs = [(t0_(f), f) for f in fs if time.time() - os.path.getmtime(f) < 180.0]; fs = [q for q in fs if q[0] is not None and q[0] <= time.time() - 60.0]
            if not fs: self.ctx.log("TURNLEARN no replay of this round found (replays folder) - the player's turns are not studied"); return
            rp = max(fs)[1]; tool = os.path.join(self.here, "tools", "turnlearn.py")
            fl = (0x00004000 | 0x08000000) if os.name == "nt" else 0   # BELOW_NORMAL_PRIORITY_CLASS | CREATE_NO_WINDOW
            import subprocess
            subprocess.Popen([sys.executable, tool, rp, self.mod, "--local", "--wait", str(HUM_WAIT_S)], cwd=self.here, creationflags=fl,
                             stdout=open(os.path.join(self.here, "turnlearn_tool.log"), "a"), stderr=subprocess.STDOUT)
            self.ctx.inc("turnlearn_tool"); self.ctx.log(f"TURNLEARN studying the player's turns in {os.path.basename(rp)} (tools/turnlearn.py, own process, -> {FILE_HUM})")
        except Exception as e_: self.ctx.inc("turnlearn_tool_exc"); self.ctx.log(f"TURNLEARN tool start failed {e_!r}")
