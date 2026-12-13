"""v59z53 LIVE TICKETS (USER s8t98: 'is there anyway for the commander to read tickets ... without needing the 30 second update, similar to how
it knows who controls what point instantaneously?' / 'Make sure this works on all maps and mods as well.').
EXE FACTS (static disassembly of BF1942.exe md5 b22b72718c79441fb12455951d398161, 2026-11-09) [V code, U in game]:
- console 'game.setCurrentNumberOfTickets team n' (exec 0x42B7C0) -> GameLogic interface vt[0xA0] (0x4A83B0) -> team = [0x97A0D8]->vt[0x10](team)
  -> 0x49FCD0 'mov [ecx+0x48], n (clamped >= 0)'. A soldier death (0x4AEA16) calls 0x49FCF0 'sub [ecx+0x48], 1' on the dead man's team (+0xAC).
- [0x97A0D8] = the team manager, made by the class factory with id 0xC4B8 (0x4830E6); its vtable 0x8DAEB0 (QueryInterface 0x4A1210 accepts 0xC4B8).
- its vt[0x10] (0x49FD10): team 1..2 -> manager + 0x10 + team * 0x50. So tickets team 1 = int at manager + 0xA8, team 2 = int at manager + 0xF8.
Engine code, not map or mod data: the same on every map and mod (team 1 = axis, team 2 = allies, as player +0xAC). Read with the DLL's existing
'peek' command once a second (one 0x100-byte read) - no DLL change. The vtable word is checked on every read; a mismatch = no live tickets
(commander falls back to the points-held proxy). Rates [D]: loss per minute over the last RATE_S; bleed = loss not explained by that team's deaths."""
import struct, collections

MGR_PTR, MGR_VT = 0x97A0D8, 0x8DAEB0
OFF = {1: 0xA8, 2: 0xF8}
POLL_S, RESOLVE_S, STALE_S = 1.0, 10.0, 5.0     # [D] read every second; re-read the manager pointer every 10 s (round restart may rebuild it [U])
RATE_S, RATE_MIN_S = 60.0, 20.0                   # [D] rate window / shortest window before rates count
RESET_UP = 5                                       # [D] tickets rising by more than this = a new round -> history restarts
LOG_S = 30.0                                       # [D] TICKETS log line period
TK_MAX = 1000000


class Tickets:
    def __init__(self, ctx):
        self.ctx = ctx
        self.mgr = 0; self.t_res = -1e9; self.t_poll = -1e9; self.t_ok = -1e9; self.t_log = -1e9
        self.cur = {}; self.start = {}; self.hist = collections.deque()   # (now, t1, t2, deaths1, deaths2)
        self.bad_vt = 0
        self.on_reset = []   # v59z53f: callbacks fn(now, last tickets {1, 2}, start tickets {1, 2}) at a new round (round summary, learning, log rotation)
        ctx.on("peek k", self._peek)

    # ---- polling ----
    def tick(self, now):
        self.now = now
        if not self.mgr or now - self.t_res > RESOLVE_S:
            self.t_res = now; self.ctx.send(f"peek k0 {MGR_PTR:#x} 4")
        if self.mgr and now - self.t_poll >= POLL_S:
            self.t_poll = now; self.ctx.send(f"peek k1 {self.mgr:#x} 100")   # DLL peek length is HEX (0x100 bytes)
        if self.live() and now - self.t_log >= LOG_S:
            self.t_log = now
            r = {t: (self.loss_pm(t), self.bleed_pm(t)) for t in (1, 2)}
            self.ctx.log("TICKETS " + " | ".join(f"t{t} {self.cur[t]} (start {self.start.get(t)}) loss/min {r[t][0]:.1f} bleed/min {r[t][1]:.1f}"
                                                  for t in (1, 2)) + (f" | losing t{self.losing_team()}" if self.losing_team() else ""))

    def _peek(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": self.ctx.inc("tk_peek_err"); return
        tag = p[1]
        try: raw = bytes.fromhex(p[3])
        except ValueError: self.ctx.inc("tk_peek_err"); return
        if tag == "k0":
            m = struct.unpack_from("<I", raw, 0)[0]
            if m != self.mgr: self.ctx.log(f"TICKETS team manager {m:#x}"); self.mgr = m
        elif tag == "k1" and len(raw) >= 0xFC:
            vt = struct.unpack_from("<I", raw, 0)[0]
            if vt != MGR_VT:
                self.bad_vt += 1
                if self.bad_vt in (1, 10, 100): self.ctx.log(f"TICKETS vtable {vt:#x} != {MGR_VT:#x} at {self.mgr:#x} - no live tickets (proxy stays)")
                self.mgr = 0; return
            v = {t: struct.unpack_from("<i", raw, OFF[t])[0] for t in (1, 2)}
            if any(x < 0 or x > TK_MAX for x in v.values()): self.ctx.inc("tk_bad"); return
            now = getattr(self, "now", 0.0)
            if self.cur and any(v[t] > self.cur.get(t, 0) + RESET_UP for t in (1, 2)):
                self.ctx.log(f"TICKETS reset {self.cur} -> {v} (new round)")
                for fn in list(self.on_reset):   # v59z53f: before the new round's values replace the old ones
                    try: fn(now, dict(self.cur), dict(self.start))
                    except Exception as e: self.ctx.inc("tk_reset_exc"); self.ctx.log(f"TICKETS round-end hook failed {e!r}")
                self.hist.clear(); self.start = {}
            if not self.start: self.start = dict(v); self.ctx.log(f"TICKETS live: start t1 {v[1]} t2 {v[2]}")
            S = self.ctx.stats
            self.hist.append((now, v[1], v[2], S.get("deaths_team1", 0), S.get("deaths_team2", 0)))
            while self.hist and now - self.hist[0][0] > RATE_S: self.hist.popleft()
            self.cur = v; self.t_ok = now; self.ctx.inc("tk_reads")

    # ---- queries ----
    def live(self):
        return bool(self.cur) and getattr(self, "now", 0.0) - self.t_ok <= STALE_S

    def tickets(self, t):
        return self.cur.get(t) if self.live() else None

    def _win(self):
        if len(self.hist) < 2: return None
        a, b = self.hist[0], self.hist[-1]
        return (a, b) if b[0] - a[0] >= RATE_MIN_S else None

    def ready(self):
        return self.live() and self._win() is not None

    def loss_pm(self, t):
        w = self._win()
        if not w: return 0.0
        a, b = w; return max(0.0, (a[t] - b[t]) * 60.0 / (b[0] - a[0]))

    def bleed_pm(self, t):
        """loss per minute not explained by that team's deaths (each death costs at most 1 ticket [V code 0x4AEA16]) [D]"""
        w = self._win()
        if not w: return 0.0
        a, b = w; dd = max(0, b[2 + t] - a[2 + t])
        return max(0.0, ((a[t] - b[t]) - dd) * 60.0 / (b[0] - a[0]))

    def ttz(self, t):
        """minutes until the team's tickets reach 0 at the current loss rate (inf when not losing)"""
        tk, lp = self.tickets(t), self.loss_pm(t)
        if tk is None: return float("inf")
        if tk <= 0: return 0.0
        return tk / lp if lp > 0.05 else float("inf")

    def losing_team(self, f=0.85):
        """the team that runs out first (ttz < f x the other's) [D]; None when level or no rates"""
        if not self.ready(): return None
        z1, z2 = self.ttz(1), self.ttz(2)
        if z1 < z2 * f: return 1
        if z2 < z1 * f: return 2
        return None

    def frac(self, t):
        """tickets left as a share of this round's start (each team's own start: maps give the sides different counts); the last value read,
        stale or not (cmdlearn scores the match when the brain stops, after the game may have closed)"""
        tk, s0 = self.cur.get(t), self.start.get(t)
        return (tk / s0) if (tk is not None and s0) else None
