"""v59z53f ROUND SUMMARY + LOG ROTATION (USER s8t103: 'Lets do 1-3, and I can leave the game running overnight ... From there, you can analyze
the data'). At every new round (tickets.py reset hook, live tickets [V s8t99-s8t103]) [D]:
  1. ROUNDSUM line in bf42brain.log + one JSON line in rounds.jsonl (BF42AI folder): round number, minutes, tickets start / end / loss per minute,
     winner (the team with tickets left; both left = more of its own start left), final point owners, captures, deaths, AT share of the living
     soldiers per team, ship main-gun shots (all / at shore targets), landings ok / failed / bad beaches, stuck events, deck stalls, spawn
     explorations, free captures, unreachable vehicle objectives, commander doctrines and learning scores.
  2. commander learning: save() then new_match() (cmdlearn.py) - each round is one match for the doctrine scores.
  3. bf42brain.log is closed, renamed to logs/bf42brain_<date>_<time>_r<n>.log, gzipped in a background thread (the raw file is removed),
     and a fresh bf42brain.log is opened; only the newest KEEP_LOGS archives are kept.
Counter deltas come from ctx.stats (cumulative over the brain run)."""
import gzip, json, os, shutil, threading, time

KEEP_LOGS = 200     # [D] archives kept in logs/ (~1-2 MB each gzipped)
KEEP_DLL, DLL_SZ_S = 40, 10.0   # [D] v59z194 BF42AI.log copies kept in logs/ / how often its size is read
# s8t490 DLLLOGSRC. FACT [V logs/ 2026-12-21]: 22 of the 40 kept BF42AI_*.log.gz were the same file - on a dedicated server the DLL writes server/BF42AI.log, the copy took the
# game's old BF42AI.log every round and pushed the logs of the user's own rounds out of the 40. RULE: the log written last is the live one; a server round's copy is named
# BF42AIsrv_* and has its own count. Switch dlllogsrc
try:
    from . import switches as _sw490; DLLLOGSRC_ON = _sw490.flag("dlllogsrc", True)
except Exception: DLLLOGSRC_ON = True
# s8t490 DLLLIVE. FACT [V logs/ 12-21]: the server restarts at every new map and the new DLL empties BF42AI.log; a round that ends by time has no team at 0 tickets, so the copy came at the brain stop, 30 s too late:
# 4 of 4 archived server logs held only the first 24 lines of the NEXT round (no FLY / FLYFEED line of a finished one). RULE: on a server a copy every DLL_LIVE_S, and a much smaller file never replaces it. Switch dlllive
DLLLIVE_ON = _sw490.flag("dlllive", True) if DLLLOGSRC_ON else False
DLL_LIVE_S = 60.0   # [D] ~650 kB of text a round, ~10 ms in a background thread
def dll_log(here):
    """-> (path, name prefix of its archive) of the DLL log that is being written: the game's or the dedicated server's"""
    a = os.path.join(here, "BF42AI.log"); b = os.path.join(here, "server", "BF42AI.log")
    try: srv = DLLLOGSRC_ON and os.path.exists(b) and (not os.path.exists(a) or os.path.getmtime(b) > os.path.getmtime(a))
    except OSError: srv = False
    return (b, "BF42AIsrv_") if srv else (a, "BF42AI_")
DELTA_PREFIX = ("killedby_", "hd_t", "fd_", "hits_team", "hwalk_", "human_", "tank_drv_", "crew_close_flee", "crew_pack_flee", "crew_main_cluster", "gun_at_plane_skip", "fm_order_yield",
                "pocket_", "ferry_beach_", "ferry_exit_",   # v59z225 (s325_mimo2 FACT [V brain.log]: no pocket_ / ferry_beach_nowalk / ferry_exit_ counter in any line - the pocket rule, the landing refusals and the exit watch could not be audited per round)
                "vlearn_pass", "steerab_")   # v59z55; v59z57: human learning + v59z56 checks; v59z195: steering A/B (crew.STAB_*)
DELTA_KEYS = ("crew_hit", "crew_miss", "air_fire_ticks", "air_start", "react_n", "react_ms", "react_aslow", "crew_main_shots", "crew_shore_shots", "crew_shore_friend_skip", "ferrytest_trip_ok", "ferrytest_trip_fail", "ferrytest_trip_beached", "ferry_beach_bad",
              "ferry_bad_beach_skip", "ferry_avoid_repick", "stuck", "hold_slot_unreach", "ship_overboard", "spawnsel_explore", "spawnsel_craft_unreach",
              "cmd_freecap", "crew_obj_unreach_skip", "crew_spread_cap", "crew_breakout", "cp_changes", "deaths_team1", "deaths_team2", "crew_arty_shots",
              "kitsel_pref", "kitsel_standing", "obj_pick_none")


class RoundSum:
    def __init__(self, ctx, here, tickets, cps, nav, commander=None, kitsel=None, scorecard=None, level=None):
        self.ctx, self.here, self.tk, self.cps, self.nav, self.level = ctx, here, tickets, cps, nav, level
        self.cmd, self.kit, self.score = commander, kitsel, scorecard
        self.n = 1; self.t0 = time.time(); self.base = dict(ctx.stats); self.caps = {1: 0, 2: 0}; self.owner = {}
        self.jpath = os.path.join(here, "rounds.jsonl"); self.ldir = os.path.join(here, "logs")
        if tickets is not None: tickets.on_reset.append(self.round_end)

    def tick(self, now):
        own = getattr(self.cps, "owner", {}) or {}
        for c, o in own.items():
            if c in self.owner and self.owner[c] != o and o in (1, 2): self.caps[o] += 1
            self.owner[c] = o
        # v59z194 KEEP THE DLL LOG (s8t286: the round's BF42AI.log - DRVPROBE driving rows, census, FLY - was gone: the game restarted at the round end
        # 10:51:34 and the new DLL session rewrote the file before any analysis; the brain log only holds counters): a gzip copy in logs/ when a
        # team's live tickets reach 0 (the round is over; the restart follows within seconds) and at the brain stop if the file is not a newer
        # session's (smaller than the size seen last); the size is read every DLL_SZ_S
        if now - self.__dict__.get("_dsz_t", -1e9) >= DLL_SZ_S:
            self._dsz_t = now
            try: self._dsz = os.path.getsize(dll_log(self.here)[0])
            except OSError: pass
        if DLLLIVE_ON and now - self.__dict__.get("_dlv_t", now) >= DLL_LIVE_S and not self.__dict__.get("_dll_kept") and self.__dict__.get("_live") and dll_log(self.here)[1] == "BF42AIsrv_": self._dlv_t = now; self.keep_dll_log("live copy", quiet=True)
        self.__dict__.setdefault("_dlv_t", now)
        cur_ = getattr(self.tk, "cur", None) if self.tk is not None else None; st_ = getattr(self.tk, "start", None) if self.tk is not None else None
        if st_ and all(v_ > 0 for v_ in st_.values()): self._live = True   # v59z195: this brain session saw a live round (see final)
        if cur_ and st_ and all(v_ > 0 for v_ in st_.values()) and any(v_ <= 0 for v_ in cur_.values()) and not self.__dict__.get("_dll_kept"):
            self._dll_kept = True; self.keep_dll_log("tickets 0")

    def keep_dll_log(self, why, final=False, quiet=False):
        """v59z194 (rule in tick): gzip BF42AI.log -> logs/BF42AI_<round start>_r<n>.log.gz in a background thread (the newest KEEP_DLL kept)"""
        src, pre = dll_log(self.here)   # s8t490 DLLLOGSRC
        try: sz = os.path.getsize(src)
        except OSError: return
        if final and sz < self.__dict__.get("_dsz", 0) * 0.5:
            self.ctx.log(f"DLLLOG not kept at the brain stop: BF42AI.log is {sz} bytes, {self._dsz} before - a newer game session's"); return
        if DLLLIVE_ON and self.__dict__.get("_dlv_n") == self.n and sz < self._dlv_sz * 0.5:   # s8t490
            if not quiet: self.ctx.log(f"DLLLOG {why}: BF42AI.log is {sz} bytes, the live copy {self._dlv_sz} - a newer game session's, the copy stays")
            return
        self._dlv_n, self._dlv_sz = self.n, sz
        dst = os.path.join(self.ldir, pre + time.strftime("%Y%m%d_%H%M%S", time.localtime(self.t0)) + f"_r{self.n}.log.gz")
        def run_():
            try:
                os.makedirs(self.ldir, exist_ok=True)
                with open(src, "rb") as fi, gzip.open(dst + ".tmp", "wb", compresslevel=6) as fo: shutil.copyfileobj(fi, fo, 1 << 20)
                os.replace(dst + ".tmp", dst)
                arch = sorted(f for f in os.listdir(self.ldir) if f.startswith(pre) and f.endswith(".log.gz"))
                for f in arch[:-KEEP_DLL]: os.remove(os.path.join(self.ldir, f))
            except OSError as e: self.ctx.log(f"DLLLOG copy failed {e!r}")
        if not quiet: self.ctx.log(f"DLLLOG {why}: BF42AI.log ({sz} bytes) -> logs/{os.path.basename(dst)}")
        if final: run_()
        else: threading.Thread(target=run_, daemon=True).start()

    def _at_share(self):
        out = {}
        if self.kit is None: return out
        for t in (1, 2):
            al = [i for i, b in self.ctx.bots.items() if b.get("kind") in (1, 2) and self.kit.hits.team.get(i) == t and not self.kit.health.dead(i)]
            rs = [self.kit.bot_role(i) for i in al]; kn = [r for r in rs if r]
            out[t] = round(sum(1 for r in kn if r == "at") / len(kn), 2) if kn else None
        return out

    def final(self, now):
        """brain stop: the unfinished round's summary (partial, no learning save here - the stop code saves - no rotation)"""
        # v59z195 (s8t287 FACTS [V bf42brain.log 11:56:16]: a brain that started after the round end and never saw a round ('GAME GONE: no state
        # packet in 120 s since start') copied the new game session's 2767-byte BF42AI.log to logs/BF42AI_20261127_115413_r1.log.gz, and the
        # 'DLLLOG brain stop' / 'ROUNDREPORT' pair was written twice): once per brain stop, and the DLL log only after a live round in this session
        if self.__dict__.get("_final_t") is not None: return
        self._final_t = now
        if self.tk is not None and self.tk.cur: self.round_end(now, dict(self.tk.cur), dict(self.tk.start), partial=True)
        if not self.__dict__.get("_dll_kept"):   # v59z194 (see tick): the DLL log of this session, unless the round end already kept it
            if not self.__dict__.get("_live"): self.ctx.log("DLLLOG not kept at the brain stop: no live round in this brain session")
            else:
                self._dll_kept = True
                try: self.keep_dll_log("brain stop", final=True)
                except Exception as e: self.ctx.log(f"DLLLOG failed {e!r}")
        # v59z125 (USER 2026-11-17: 'the round did end' - FACT [V log]: team 1 reached 0 tickets at ~12:30:15, the user quit on the end screen at
        # 12:30:51; the round-end hook fires on the NEXT round's ticket reset, so neither the rotation nor the report ran): the round report of the
        # current log at every brain stop too (reports/bf42brain_report.txt; ~1 s for a 20 MB log)
        try:
            self.ctx.logf.flush()
            import sys as _s
            td_ = os.path.join(self.here, "tools")
            if td_ not in _s.path: _s.path.insert(0, td_)
            import roundreport as _rr
            nm_ = "bf42brain_stop_" + time.strftime("%Y%m%d_%H%M%S", time.localtime(self.t0))   # s8t509: its own name - 58 of the last 60 server rounds went to bf42brain_report.txt, and the next brain wrote over it 45 s later
            if time.time() - self.t0 < 120.0: self.ctx.log("ROUNDREPORT none at the brain stop: under 2 minutes"); return
            txt_, d_ = _rr.report(os.path.join(self.here, "bf42brain.log"), self.here, name=nm_)
            self.ctx.log(f"ROUNDREPORT bf42brain.log at the brain stop: {len(d_['flags'])} red flag(s) -> reports/{nm_}_report.txt")
            od_ = os.path.join(self.here, "reports"); L_ = sorted(f for f in os.listdir(od_) if f.startswith("bf42brain_stop_"))
            for f in L_[:-80]: os.remove(os.path.join(od_, f))   # 40 rounds
        except Exception as e: self.ctx.log(f"ROUNDREPORT failed {e!r}")

    def round_end(self, now, last, start, partial=False):
        S = self.ctx.stats; dur = time.time() - self.t0
        d = {k: S.get(k, 0) - self.base.get(k, 0) for k in DELTA_KEYS}
        for k in S:   # v59z55: kills by shooter team / kind (inf, armour, air, ship, veh), hits and trigger pulses per distance band per team
            if k.startswith(DELTA_PREFIX) and S.get(k, 0) != self.base.get(k, 0): d[k] = S[k] - self.base.get(k, 0)
        frac = {t: (last.get(t, 0) / start[t]) if start.get(t) else None for t in (1, 2)}
        if last.get(1, 0) > 0 and last.get(2, 0) <= 0: win = 1
        elif last.get(2, 0) > 0 and last.get(1, 0) <= 0: win = 2
        elif frac[1] is not None and frac[2] is not None: win = 1 if frac[1] > frac[2] else 2 if frac[2] > frac[1] else 0
        else: win = 0
        rec = dict(round=self.n, when=time.strftime("%Y-%m-%d %H:%M:%S"), level=self.level, minutes=round(dur / 60.0, 1),
                   tickets_start=start, tickets_end=last, winner=win, loss_pm={t: round((start.get(t, 0) - last.get(t, 0)) / max(dur / 60.0, 0.1), 1) for t in (1, 2)},
                   owners=dict(getattr(self.cps, "owner", {}) or {}), captures=dict(self.caps), at_share=self._at_share(), counts=d, partial=partial,
                   ab_mode=getattr(getattr(self.cmd, "ab", None), "mode", "both"))
        hr = getattr(self, "hrec", None)   # v59z55 human players (humanrec.py): compact per-human line; the full round -> humans_round.json
        if hr is not None:
            try: rec["humans"] = hr.round_end(partial=partial)
            except Exception as e: self.ctx.log(f"ROUNDSUM humans failed {e!r}")
        L = getattr(self.cmd, "learn", None) if self.cmd is not None else None
        if L is not None:
            try:
                rec["doctrine"] = {t: L.doc.get(t) for t in (1, 2)}
                rec["learn_score"] = {t: round(L.match_score(t, now)[0], 3) for t in (1, 2)}
            except Exception as e: self.ctx.log(f"ROUNDSUM learn score failed {e!r}")
        self.ctx.log("ROUNDSUM " + json.dumps(rec, separators=(",", ":")))
        try:
            with open(self.jpath, "a") as f: f.write(json.dumps(rec) + "\n")
        except OSError as e: self.ctx.log(f"ROUNDSUM write failed {e!r}")
        if partial: return
        if L is not None:   # 2. learning per round
            try:
                fp = L.save(now); self.ctx.log(f"CMDLEARN saved -> {fp} (round {self.n})"); L.new_match(now)
            except Exception as e: self.ctx.log(f"CMDLEARN round save failed {e!r}")
        self._rotate()   # 3.
        self.n += 1; self.t0 = time.time(); self.base = dict(S); self.ctx.rbase = dict(S); self.caps = {1: 0, 2: 0}; self._dll_kept = False   # v59z194
        self.ctx.log(f"ROUND {self.n} start (previous round archived in logs/)")

    def _rotate(self):
        ctx = self.ctx
        try:
            os.makedirs(self.ldir, exist_ok=True)
            cur = os.path.join(self.here, "bf42brain.log")
            dst = os.path.join(self.ldir, time.strftime("bf42brain_%Y%m%d_%H%M%S") + f"_r{self.n}.log")
            ctx.logf.flush(); ctx.logf.close(); os.replace(cur, dst)
            from . import logthread as _lt498; ctx.logf = _lt498.open_log(cur, "w")   # s8t498 LOGTHREAD
        except OSError as e:
            try: from . import logthread as _lt498; ctx.logf = _lt498.open_log(os.path.join(self.here, "bf42brain.log"), "a")
            except OSError: pass
            ctx.log(f"ROUNDSUM log rotation failed {e!r}"); return
        threading.Thread(target=self._gzip, args=(dst,), daemon=True).start()

    def _gzip(self, src):
        try:   # v59z124: the round report (tools/roundreport.py) reads the closed log first -> reports/<log>_report.txt / .json, history.jsonl
            import sys as _s
            td_ = os.path.join(self.here, "tools")
            if td_ not in _s.path: _s.path.insert(0, td_)
            import roundreport as _rr
            txt_, d_ = _rr.report(src, self.here)
            self.ctx.log(f"ROUNDREPORT {os.path.basename(src)}: {len(d_['flags'])} red flag(s) -> reports/ | " + " | ".join(f"[{f['area']}] {f['text'][:90]}" for f in d_["flags"][:6]))
        except Exception as e:
            self.ctx.log(f"ROUNDREPORT failed {e!r}")
        try:
            with open(src, "rb") as fi, gzip.open(src + ".gz", "wb", compresslevel=6) as fo: shutil.copyfileobj(fi, fo, 1 << 20)
            os.remove(src)
            arch = sorted(f for f in os.listdir(self.ldir) if f.startswith("bf42brain_") and f.endswith(".gz"))
            for f in arch[:-KEEP_LOGS]: os.remove(os.path.join(self.ldir, f))
        except OSError: pass
