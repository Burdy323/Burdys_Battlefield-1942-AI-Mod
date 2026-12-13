"""v36 (user 2026-10-27 21:17: brain bots ignore a human running through them; perception only knew AI bots).
FACTS (bf42tool humanfind/humanpos 21:22-21:26, Stalingrad): 32 player objects (vt 0x8C44B0); exactly ONE has byte P+0xA8 == 0 (id 255,
team [P+0xAC] = 2 = the user's side); [P+0x64] = its soldier body (vt 0x8EB128, [body+0x418] == P) and the body position followed the
user's run + jumps. Bot chain (HANDOFF 10-26 22:51, VERIFIED): soldier [sol+0x3C] = body, [body+0x418] = player P.
This module finds P by scanning near a bot's P, tells the DLL ('humanp', DLL v76: S row then carries the human position, aimt 20000 aims
at it live), and re-checks P / its body once per second (body changes on respawn; not a soldier body while dead / in a vehicle)."""
import struct, time

PLAYER_VT, BODY_VT = 0x8C44B0, 0x8EB128
PM_VT = 0x8FDE10   # 2026-10-31: PlayerManager vtable (exe ctor 0x57B7E0), global [0x97D76C]
SEARCH_EVERY_S, CHECK_EVERY_S = 2.0, 1.0
STALE_S = 0.5   # [D] v59z219: no state packet for this long = the game is not answering
CHECK_MISS_MAX = 2   # v58w [D]: explicit bad checks in a row before the player object is dropped (missing replies: 3x this)   # DESIGN (v36z4: 10 -> 2 s, one 16 MB window per search)
WIN_OFFS = [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6]   # v36z4: 16 MB windows around the bot's P (r32/r33: the human P 0x12983498 lay
# in a window with 9 player objects, the bots' window had 23; found only after 1.7-2.4 min)
LAST_P_FILE = "human_p.txt"   # v36z4: r32 and r33 found the same P 0x12983498 -> try the last one first (validated by _check)
# s8t345 (DISCUSS_WITH_BURD 2026-12-04 section 8 'the human search can freeze the brain': with no local player (a dedicated server) the PlayerManager
# path fails every time and _search fell back to a memory scan with a blocking 1 s wait + blocking 0.3 s peeks, every 2 s - the brain stood still 1 s in
# 2, its bots made 3-4 kills a round instead of 11-14). Switch humanasync: the search runs as a generator (_search_g) driven by tick() like the check -
# never a wait in the main loop; after a full round of scan windows without a unique find, no scan for SCAN_REST_S. Switch humanscan 0: never scan
# memory (the PlayerManager path only - for dedicated servers). The player object's id (+0x70) is kept as ctx.human_pid (hits / humanrec / radio).
HUMAN_ASYNC = HUMAN_SCAN = True
try:
    from . import switches as _sw45
    HUMAN_ASYNC = _sw45.flag("humanasync", True); HUMAN_SCAN = _sw45.flag("humanscan", True)
except Exception: pass
SCAN_REST_S = 60.0   # [D] s8t345
SCAN_BOTS = 16       # [D] s8t345: bots whose player object is asked per search (all at once; the blocking search stopped after 20 failures)

class Human:
    def __init__(self, ctx):
        self.ctx = ctx; self.P = None; self.team = None; self.body = None; self.pos = None
        self._rep = {}; self._n = 0; self._next = 0.0; self._chk = 0.0; self._job = None; self._jw = None
        self._jk = None; self.hpid = None; ctx.__dict__["human_pid"] = None   # s8t345: kind of the running job ('search' / 'check'); the player id
        ctx.on("peek q", self._on); ctx.on("scan q", self._on)   # v36b: "peek u" is move.py's (prefix collision)
    def _on(self, data):
        p = data.split(); self._rep[p[1]] = p
    def _ask(self, kind, a, b, extra=""):
        self._n += 1; rid = f"q{self._n}"; self.ctx.send(f"{kind} {rid} {a:#x} {b:#x}{extra}")
        end = time.time() + (1.0 if kind == "scan" else 0.3)   # v36z4: r34 windows != 0 all returned 0 objects - reply timeout? (UNVERIFIED)
        while time.time() < end and rid not in self._rep: self.ctx.pump(min(end, time.time() + 0.02))
        return self._rep.pop(rid, None)
    def _peek(self, a, n):
        r = self._ask("peek", a, n)
        if not r or len(r) < 4 or r[3] == "ERR": return None
        try: return bytes.fromhex(r[3])
        except ValueError: return None
    def _u32(self, a):
        b = self._peek(a, 4); return struct.unpack("<I", b)[0] if b and len(b) == 4 else 0
    def _search(self):
        # 2026-10-31 (t96a: 64-player game, the window scan never found the human -> bots could not sense the user): the game's local player
        # = PlayerManager [0x97D76C] (exe 0x4C3FB9 registration; vt 0x8FDE10) -> vt[0x20] 0x4A1260 = [PM+0x54] (set via vt[0x24] 0x57A760 from the
        # id map). Live check (bf42tool humanpm): vt 0x8C44B0, P+0xA8 == 0, id 255, team 1. Window scan below = fallback only.
        lp0 = getattr(self, "last_P", None)   # v58w: the player object dropped last (s7t45: it was still the human's - census 'human 1')
        if lp0:
            blk0 = self._peek(lp0, 0xB0)
            if blk0 and len(blk0) == 0xB0 and struct.unpack_from("<I", blk0, 0)[0] == PLAYER_VT and blk0[0xA8] == 0:
                self.P = lp0; self.ctx.send(f"humanp {self.P:#x}"); self._check(); self.ctx.inc("human_found_last")
                self.ctx.log(f"HUMAN found again: player object {self.P:#x} still valid, team {self.team}"); return
        pm = self._u32(0x97D76C)
        if pm and self._u32(pm) == PM_VT:
            lp = self._u32(pm + 0x54)
            blk = self._peek(lp, 0xB0) if lp else None
            if blk and len(blk) == 0xB0 and struct.unpack_from("<I", blk, 0)[0] == PLAYER_VT and blk[0xA8] == 0:
                self.P = lp; self.ctx.send(f"humanp {self.P:#x}"); self._check(); self.ctx.inc("human_found_pm")
                self.ctx.log(f"HUMAN found via PlayerManager {pm:#x}: player object {self.P:#x} id {self._u32(self.P + 0x70)} team {self.team} body {self.body or 0:#x}"); return
            self.ctx.inc("human_pm_bad")
        P0 = 0; why = []; inf = sorted((b for b in self.ctx.bots.values() if b["kind"] == 2 and not b.get("person")), key=lambda b: b["sol"])   # s8t347: person rows hold a body, not an AI soldier
        for b in inf:
            if b["kind"] != 2: continue
            sol = int(b["sol"], 16)
            bo = self._u32(sol + 0x3C) if sol else 0
            if not bo or self._u32(bo) != BODY_VT: why.append(f"sol {b['sol']} body {bo:#x}"); continue
            P0 = self._u32(bo + 0x418)
            if P0 and self._u32(P0) == PLAYER_VT: break
            why.append(f"body {bo:#x} P {P0:#x}"); P0 = 0
            if len(why) >= 20: break   # v58w: was 4 - s7t45 the first 4 bots by soldier address were dead (body 0) every time
        if not P0:
            self.ctx.inc("human_noBotP")
            if self.ctx.rn("human_noBotP") <= 5: self.ctx.log(f"HUMAN search: no bot player object ({len(self.ctx.bots)} bots; {'; '.join(why[:4])}; replies {len(self._rep)} pending, asked {self._n})")
            return
        if not getattr(self, "_triedLast", False):
            self._triedLast = True
            try: lp = int(open(LAST_P_FILE).read().split()[0], 16)
            except (OSError, ValueError, IndexError): lp = 0
            if lp:
                blk = self._peek(lp, 0xB0)
                if blk and len(blk) == 0xB0 and struct.unpack_from("<I", blk, 0)[0] == PLAYER_VT and blk[0xA8] == 0:
                    self.P = lp; self.ctx.send(f"humanp {self.P:#x}"); self._check()
                    self.ctx.log(f"HUMAN found: last player object {self.P:#x} from {LAST_P_FILE} still valid, team {self.team}"); return
        w = WIN_OFFS[self.__dict__.get("_win", 0) % len(WIN_OFFS)]
        r = self._ask("scan", (P0 - 0x400000 + w * 0x1000000) & ~0xFFF, 0x1000000, f" {PLAYER_VT:#x}")
        hits = [int(h, 16) for h in " ".join(r).split(":", 1)[1].split()] if r and ":" in " ".join(r) else []
        cand = []
        for h in hits:
            blk = self._peek(h, 0xB0)
            if blk and len(blk) == 0xB0 and struct.unpack_from("<I", blk, 0)[0] == PLAYER_VT and blk[0xA8] == 0: cand.append(h)
        self.ctx.inc("human_searches")
        if len(cand) != 1:
            self.ctx.inc("human_notUnique"); self._win = self.__dict__.get("_win", 0) + 1
            if self.ctx.rn("human_notUnique") <= 15: self.ctx.log(f"HUMAN search window {w:+d} P0 {P0:#x} reply {'none' if r is None else 'ok'}: {len(hits)} player objects, {len(cand)} with P+0xA8 == 0 - none used")
            return
        self.P = cand[0]; self.ctx.send(f"humanp {self.P:#x}"); self._check()
        try: open(LAST_P_FILE, "w").write(f"{self.P:#x}\n")
        except OSError: pass
        self.ctx.log(f"HUMAN found (window {w:+d}, P0 {P0:#x}): player object {self.P:#x} id {self._u32(self.P + 0x70)} team {self.team} body {self.body or 0:#x} ({len(hits)} player objects)")
    @staticmethod
    def _u32b(b): return struct.unpack_from("<I", b, 0)[0] if b and len(b) >= 4 else 0
    @staticmethod
    def _is_hp(blk):
        """the local human's player object: player vtable and P+0xA8 == 0"""
        return bool(blk) and len(blk) >= 0xB0 and struct.unpack_from("<I", blk, 0)[0] == PLAYER_VT and blk[0xA8] == 0
    def _req_scan(self, a, n, val):
        self._n += 1; rid = f"qs{self._n}"; self.ctx.send(f"scan {rid} {a:#x} {n:#x} {val:#x}"); return rid   # 'qs': _drive waits up to 1 s for it
    def _found(self, P, counter):
        self.P = P; self.ctx.send(f"humanp {self.P:#x}"); self._chk = time.time()
        if counter: self.ctx.inc(counter)
    def _search_g(self):
        """s8t345 (switch humanasync): _search as a generator - yields lists of request ids, gets their replies back (None = missing); driven by _drive
        one round per tick, never waiting. Same steps and order as _search (last player object, PlayerManager, bot player object -> last-P file ->
        scan window); the bots' player objects are asked all at once per step instead of bot by bot."""
        lp0 = getattr(self, "last_P", None)
        if lp0:
            blk0 = self._bytes((yield [self._req(lp0, 0xB0)])[0])
            if self._is_hp(blk0):
                self._found(lp0, "human_found_last"); yield from self._check_g()
                self.ctx.log(f"HUMAN found again: player object {lp0:#x} still valid, team {self.team}"); return
        pm = self._u32b(self._bytes((yield [self._req(0x97D76C, 4)])[0]))
        if pm:
            r = yield [self._req(pm, 4), self._req(pm + 0x54, 4)]
            if self._u32b(self._bytes(r[0])) == PM_VT:
                lp = self._u32b(self._bytes(r[1]))
                blk = self._bytes((yield [self._req(lp, 0xB0)])[0]) if lp else None
                if self._is_hp(blk):
                    self._found(lp, "human_found_pm"); yield from self._check_g()
                    self.ctx.log(f"HUMAN found via PlayerManager {pm:#x}: player object {lp:#x} id {struct.unpack_from('<I', blk, 0x70)[0]} team {self.team} body {self.body or 0:#x}"); return
                self.ctx.inc("human_pm_bad")
        if not HUMAN_SCAN: self.ctx.inc("human_noscan"); return   # switch humanscan 0: the PlayerManager path only
        if self.__dict__.get("_scan_rest", 0.0) > time.time(): self.ctx.inc("human_scan_rest"); return
        sols = []
        for b in sorted((b for b in self.ctx.bots.values() if b["kind"] == 2 and not b.get("person")), key=lambda b: b["sol"]):   # s8t347
            try: s_ = int(b["sol"], 16)
            except (TypeError, ValueError): s_ = 0
            if s_: sols.append(s_)
            if len(sols) >= SCAN_BOTS: break
        P0 = 0
        if sols:
            bos = [self._u32b(self._bytes(x)) for x in (yield [self._req(s_ + 0x3C, 4) for s_ in sols])]
            bos = [bo for bo in bos if bo]
            if bos:
                r = yield [rq for bo in bos for rq in (self._req(bo, 4), self._req(bo + 0x418, 4))]
                p0s = [self._u32b(self._bytes(r[2 * k + 1])) for k in range(len(bos)) if self._u32b(self._bytes(r[2 * k])) == BODY_VT]
                p0s = [p for p in p0s if p]
                if p0s:
                    vts = yield [self._req(p, 4) for p in p0s]
                    P0 = next((p for p, x in zip(p0s, vts) if self._u32b(self._bytes(x)) == PLAYER_VT), 0)
        if not P0:
            self.ctx.inc("human_noBotP")
            if self.ctx.rn("human_noBotP") <= 5: self.ctx.log(f"HUMAN search: no bot player object ({len(self.ctx.bots)} bots, {len(sols)} soldiers asked)")
            return
        if not getattr(self, "_triedLast", False):
            self._triedLast = True
            try: lp = int(open(LAST_P_FILE).read().split()[0], 16)
            except (OSError, ValueError, IndexError): lp = 0
            if lp:
                blk = self._bytes((yield [self._req(lp, 0xB0)])[0])
                if self._is_hp(blk):
                    self._found(lp, None); yield from self._check_g()
                    self.ctx.log(f"HUMAN found: last player object {lp:#x} from {LAST_P_FILE} still valid, team {self.team}"); return
        wi_ = self.__dict__.get("_win", 0); w = WIN_OFFS[wi_ % len(WIN_OFFS)]
        r = (yield [self._req_scan((P0 - 0x400000 + w * 0x1000000) & ~0xFFF, 0x1000000, PLAYER_VT)])[0]
        hits = [int(h, 16) for h in " ".join(r).split(":", 1)[1].split()] if r and ":" in " ".join(r) else []
        cand = []
        if hits:
            rs = yield [self._req(h, 0xB0) for h in hits[:64]]
            cand = [h for h, x in zip(hits, rs) if self._is_hp(self._bytes(x))]
        self.ctx.inc("human_searches")
        if len(cand) != 1:
            self.ctx.inc("human_notUnique"); self._win = wi_ + 1
            if self.ctx.rn("human_notUnique") <= 15: self.ctx.log(f"HUMAN search window {w:+d} P0 {P0:#x} reply {'none' if r is None else 'ok'}: {len(hits)} player objects, {len(cand)} with P+0xA8 == 0 - none used")
            if self._win % len(WIN_OFFS) == 0:
                self._scan_rest = time.time() + SCAN_REST_S; self.ctx.inc("human_scan_rested")
                if self.ctx.rn("human_scan_rested") <= 3: self.ctx.log(f"HUMAN search: all {len(WIN_OFFS)} scan windows tried, no unique human player object - no scan for {SCAN_REST_S:.0f} s (a dedicated server has no local player; switch humanscan 0 never scans)")
            return
        self._found(cand[0], None); yield from self._check_g()
        try: open(LAST_P_FILE, "w").write(f"{self.P:#x}\n")
        except (OSError, TypeError): pass
        self.ctx.log(f"HUMAN found (window {w:+d}, P0 {P0:#x}): player object {cand[0]:#x} id {self.hpid} team {self.team} body {self.body or 0:#x} ({len(hits)} player objects)")
    # v48s (step 3 profile t96d: _check = 3 blocking peeks ~90 ms once per second): the check is a generator that yields peek request ids
    # and gets the replies back; tick() drives it without waiting (one round per reply), _check() drives it blocking (used by _search only).
    def _req(self, a, n):
        self._n += 1; rid = f"q{self._n}"; self.ctx.send(f"peek {rid} {a:#x} {n:#x}"); return rid
    @staticmethod
    def _bytes(r):
        if not r or len(r) < 4 or r[3] == "ERR": return None
        try: return bytes.fromhex(r[3])
        except ValueError: return None
    def _check_g(self):
        P = self.P; blk = self._bytes((yield [self._req(P, 0xB0)])[0])
        if self.P != P: return
        # v58w (USER 2026-11-02 s7t45: the last 15-30 s no bot shot at the user standing in the open). FACT s7t45: 23:44:11 'player object no longer
        # valid' after ONE late check reply (human_chk_late 1; the 0.3 s wait ran out -> blk None) while the DLL census still counted the human
        # (human 1 every 20 s); the re-search then failed for the rest of the round -> no human position = no sighting / aim. A MISSING reply is no
        # proof: keep P, count it, retry; drop P only on an explicit reply that is not the human's player object, CHECK_MISS_MAX times running.
        if not blk:
            self.miss = getattr(self, "miss", 0) + 1; self.ctx.inc("human_chk_miss")
            if self.miss < CHECK_MISS_MAX * 3: return   # replies late / lost: keep tracking with the last state
        elif len(blk) >= 0xB0 and struct.unpack_from("<I", blk, 0)[0] == PLAYER_VT and blk[0xA8] == 0: self.miss = self.bad = 0
        else:
            self.bad = getattr(self, "bad", 0) + 1; self.ctx.inc("human_chk_bad")
            if self.bad < CHECK_MISS_MAX: return
        if not blk or len(blk) < 0xB0 or struct.unpack_from("<I", blk, 0)[0] != PLAYER_VT or blk[0xA8] != 0:
            self.ctx.log(f"HUMAN player object {P:#x} no longer valid - searching again"); self.last_P = P; self.P = self.team = self.body = None; self.miss = self.bad = 0
            self.hpid = None; self.ctx.human_pid = None   # s8t345
            self.ctx.send("humanp 0"); return
        self.team = struct.unpack_from("<I", blk, 0xAC)[0]; bo = struct.unpack_from("<I", blk, 0x64)[0]
        self.hpid = struct.unpack_from("<I", blk, 0x70)[0]; self.ctx.human_pid = self.hpid   # s8t345: the tracked human's player id (vt[0x44] = [P+0x70], hits.py)
        if not bo: self.body = None; return
        r = yield [self._req(bo, 4), self._req(bo + 0x418, 4)]   # both at once (independent; one peek is capped at 1024 bytes)
        v = [self._bytes(x) for x in r]; u = [struct.unpack("<I", b)[0] if b and len(b) == 4 else 0 for b in v]
        if self.P == P: self.body = bo if u[0] == BODY_VT and u[1] == P else None
    def _check(self):
        g = self._check_g()
        try:
            rids = next(g)
            while True:
                end = time.time() + 0.3
                while time.time() < end and not all(x in self._rep for x in rids): self.ctx.pump(min(end, time.time() + 0.02))
                rids = g.send([self._rep.pop(x, None) for x in rids])
        except StopIteration: pass
    def _drive(self, now):
        """async check: start one per CHECK_EVERY_S, advance a round when all its replies are in (or after 0.3 s, missing = None);
        s8t345 (humanasync): with no player object known the job is the search (_search_g, one per SEARCH_EVERY_S; a scan reply waits up to 1 s)"""
        if self._job is None:
            if self.P is None:
                if now < self._next: return
                self._next = now + SEARCH_EVERY_S; self._jk = "search"; self._rep.clear(); self._job = self._search_g()   # clear: late replies of old jobs
            else:
                if now - self._chk < CHECK_EVERY_S: return
                self._chk = now; self._jk = "check"; self._job = self._check_g()
            try: self._jw = (next(self._job), now)
            except StopIteration: self._job = None
            return
        rids, t0 = self._jw
        lim_ = 1.0 if any(x.startswith("qs") for x in rids) else 0.3
        if not all(x in self._rep for x in rids) and now - t0 < lim_: return
        if now - t0 >= lim_: self.ctx.inc("human_chk_late" if self._jk == "check" else "human_search_late")
        try: self._jw = (self._job.send([self._rep.pop(x, None) for x in rids]), now)
        except StopIteration: self._job = None
    def tick(self, now):
        # v59z219 (FACT [V FH Omaha 23:06:02-23:06:13 + every round end]: while the game stood still the missing replies counted as misses, the player
        # object was dropped and _search waited out 0.3 s per peek - 11.4 s of the brain's loop, 10-20 s at round ends): nothing is asked while no state
        # packet came for STALE_S
        if time.time() - (getattr(self.ctx, "t_state", None) or 0.0) > STALE_S: self.ctx.inc("human_stale_skip"); self._job = None; return
        if HUMAN_ASYNC:   # s8t345: search and check both through _drive (no search started while no bot is in the game, as below)
            if self.P is None and self._job is None and not self.ctx.bots: self.ctx.inc("human_search_nobots")
            else: self._drive(now)
        elif self.P is None:
            # v59z193 (s8t285 FACT [V bf42brain.log 23:54:07-31, Anzio]: after the round 'HUMAN player object no longer valid', then a search
            # every 2 s with '0 bots' - each a blocking 0.6 s (peeks waiting out 0.3 s) = SLOW loops 'pre_books 616-619 ms'): no search while no
            # bot is in the game (nobody needs the human then; at a round start the first bots bring it within seconds)
            if now >= self._next and self.ctx.bots: self._next = now + SEARCH_EVERY_S; self._search()
            elif not self.ctx.bots: self.ctx.inc("human_search_nobots")
        else: self._drive(now)
        hp = getattr(self.ctx, "human_pos", None)
        self.pos = hp if (self.P and self.body and self.team in (1, 2)) else None
        # s8t347 (DISCUSS_WITH_BURD 'way B'): a person row with the tracked player's id (a layer that sends EVERY human as a row - the Windows DLL v105r
        # leaves the local player out) is that player: the row takes over, the single tracker stands down so that player is not seen twice
        if self.pos and self.hpid is not None and any(b.get("person") and b.get("pid") == self.hpid for b in self.ctx.bots.values()):
            self.pos = None; self.ctx.inc("human_is_row")
        if self.pos: self.ctx.inc("human_ticks")
