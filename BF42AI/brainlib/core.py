"""Bridge to the DLL (UDP 127.0.0.1:42420 -> replies/state on :42421) and state shared by all modules.
Facts (HANDOFF.md): state packet 'S' with 'B' rows; rayx skips the caster's body (soldier+0x3C); position point ~1.0 m above ground."""
import itertools
import math, os, select, socket, struct, sys, time

DLL = ("127.0.0.1", 42420)
POSE_HOLD_S = 0.8   # v48g DESIGN: pose arbiter - at most one pose change per bot per this many seconds (latest request wins)
CTL_MS = 1000   # v29c: ctl hold time. Was 300 ms, but brain loops reach 436-509 ms (run 13:52) -> ctl lapsed between ticks and the native
                # plan resumed (HANDOFF: 'ctl ms=400 lapsed ... native plan resumed'); item changes under HEAL came 0.1-0.4 s after the last ctl
EYE, CHEST = 0.6, 0.3          # above the position point -> eye ~1.6 m, chest ~1.3 m above ground
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# s8t347 PEEK AUDIT (USER 2026-12-05 'Lets do ... 6' - the memory-read rule of BF42AI_review_of_DISCUSS_WITH_BURD.md; rule text: ARCHITECTURE.md 0b).
# FACT [V code]: every raw game-memory read is ctx.send('peek <tag> <addr> <len>'); the DLL answers 'peek <tag> <addr> <hex>' or 'peek <tag> <addr> ERR
# unreadable' (bf42ai.c), and the ~50 reading places in 16 modules dropped an ERR without a word. Now send() remembers each peek with the module that
# asked; an ERR reply, or no reply within PEEK_LOST_S, logs ONE 'PEEKFAIL <module>:<tag prefix>' line per place and brain life and is counted
# (peek_fail, peek_fail_<module>; FIRECNT). Switch peekaudit (1).
PEEK_LOST_S = 10.0   # [D] the DLL answers a peek in the same frame; 10 s without a reply = lost (a layer that does not answer it)
try:
    from . import switches as _sw347; PEEK_AUDIT = _sw347.flag("peekaudit", True)
except Exception: PEEK_AUDIT = True
PEEK_QUIET_S = 2.0   # [D] s8t348: state packets for this long after a peek, and still no answer = lost (rule at _peek_note)
TX_SHARE, TX_WAIT_TOP_S = 8.0, 0.012   # s8t512 SENDCOST. FACT [V player's logs 2026-12-27, Wine]: 22 - 32 datagrams a loop (13 here), the slow-loop looks found the brain in sendto 254 of 476 times
# (404 of 6153 here), 'pre' 60 - 105 ms a loop (7 - 11 here). [U: the cost of one send there was not measured - TIMING prints it now]. RULE [D]: a command waits TX_SHARE x the mean cost of a
# send for company, between TX_WAIT_S and TX_WAIT_TOP_S - a cheap send (8 us here) changes nothing, a dear one takes at most about 1/8 of the time
TX_WAIT_S, TX_MAX_B, TX_ASKS = 0.0015, 1300, 10   # [D] s8t436 CMDBATCH (rule at _tx): longest wait of a command, bytes per datagram, questions to the DLL
try: CMDBATCH_ON = _sw347.flag("cmdbatch", True)
except Exception: CMDBATCH_ON = True
try: PEEK_QUIET = _sw347.flag("peekquiet", True)
except Exception: PEEK_QUIET = True
# s8t490 STALESTEER. FACT [V server Alpenfestung 2026-12-21 05:28:30-05:28:55: bot52 left a Sherman105 (driver, last steer +1) at 05:28:17 and ran circles of 1.5 m round
# his point for 25 s, under plain ctl and under the vector drive alike; each step pointed ~40 deg to the right of his heading]: a driver's steer is a ctlx override of input
# slot 0, which on foot is the sideways step; the DLL's ctlWrite lays the overrides over the 'mv' strafe and keeps them until 'ctl ms 0' (release) or 'ctlx -1'. The order
# to get out sends 'ctlx 0 0' = no sideways step at all: the strafe half of every 'mv' (fights, dodging) was dead for such a man; one thrown out / rowed out got nothing.
# RULE: the vehicle's overrides (steer 0, 1, 2, coax 23) go when a man leaves his seat, and before the first walk order on foot that finds one. Switch stalesteer
STEER_SLOTS = (0, 1, 2)
try: STALESTEER_ON = _sw347.flag("stalesteer", True)
except Exception: STALESTEER_ON = True
def _peek_site(mod, tag):
    """'<module>:<tag letters>' - the tag's leading letters (max 3) name the reading place inside its module (tags carry ids / addresses after them)"""
    n = 0
    while n < len(tag) and n < 3 and tag[n].isalpha(): n += 1
    return f"{mod}:{tag[:n] or '?'}"

def wrap(a): return (a + 180) % 360 - 180
BODY_VT = "0x008EB128"          # soldier body collision object vtable (VERIFIED v44/v45 bodycheck)
# s8t347 PERSON ROWS (DLL v105r personRows, switch humanrows): every other human player is a B row with index PERSON_ROW0 + player id and
# b['person'] True. Such a row is SEEN / HEARD / FOUGHT like a soldier (perception, threat, fight targets, hits) but is never one of the
# brain's bots: a loop that hands out jobs / kits / seats / spawns / probes, learns from what the brain chose, or sends a command with the
# row's index must skip it (person_row, or ab.controlled). The DLL refuses every bot-index command for it (a 'botrep err' reply).
PERSON_ROW0 = 1000
def occupied(v):
    """s8t347 (DLL v105s): anyone in vehicle dict v - bots / the local player 'H' (v['crew']) or other human players (v['pcrew'], person rows);
    crew stays bots + 'H' for code that takes a driver / gunner / member from it"""
    return bool(v and (v.get("crew") or v.get("pcrew")))
def person_row(i, b=None):
    """s8t347: True for another human player's row (index >= PERSON_ROW0, also while the player is dead and has no row), or a row marked person"""
    try:
        if int(i) >= PERSON_ROW0: return True
    except (TypeError, ValueError): pass
    return bool(b and b.get("person"))
TIGHT_SPACING_M = 1.0         # v59z77 (USER 2026-11-12: 'say it's the only piece of cover in an open area and can fit a number of bots, maybe there should be an exception to make it
# 0.5 meters?'): a bot that found NO cover spot with COVER_SPACING_M looks once more among the spots that rule turned down, with this spacing - cover is shared where it is scarce,
# nothing changes where there is enough. 1.0 m [D] = shoulder to shoulder; 0.5 m would put the bodies in contact and take the room for the sidestep a bot in cover fires from.
COVER_SPACING_M = 2.5         # v59z76 (USER 2026-11-12 on the 5 m rule: 'none of the bots appeared to be in cover. Forego the spacing rule when cover is involved'): spots IN COVER
# (fight.find_spot fire / cover pose spots, peek spots behind objects, terrain cover, cover.py) keep the old 2.5 m; SPACING_M 5 m is for bots in the open (strafe legs, open moves)
SPACING_M = 5.0               # DESIGN CHOICE (v17, tunable): no spot within this distance of another bot or of its move target. v59z75 2.5 -> 5.0 (USER Tobruk test
# s8t144: 'a few instances of German bots clumped up very close to each other whilst advancing on the first line ... about 5-6 standing up in a 5 meter
# radius in combat'; FACT [V code]: fight / strafe / firing-spot spacing was 2.5 m - a 5 m circle holds a dozen such spots; [V replay d8hmhsud5e] a
# human on foot has a team mate within 5 m 4 % of the time; defenders already keep DEF_SPACING_M 7 m)
COVER_NEAR_M = 3.0             # DESIGN CHOICE (v16, tunable): cover = blocker within this distance of the spot, not near the threat

TERRAIN_NEAR_M = 12.0          # v53h DESIGN (offline Tobruk, 2688 spot / 120 m threat pairs around the 7 points: a terrain rise hides a crouched eye within 6 m in 4 %,
                               # within 15 m in 15 %; prone 21 % / 35 % - the cover is gradual crests, the heightmap is 4 m) (USER 2026-11-01: rely more on terrain elevation for cover - Tobruk's cover is mostly ditches / rises): a TERRAIN hit
                               # (vt 0x00000000) counts as cover up to this distance from the spot (objects keep COVER_NEAR_M)
TERR_FLOOR_M = 1.5             # v53h [D]: a bot whose position point is > this above the terrain stands on a floor / roof -> candidates keep its height
def blocked(res): return res is not None and res[0] != 0   # a hit before the end of the (shortened) ray
def cover_hit(res, near=COVER_NEAR_M):
    """Blocked close to the ray start by terrain or a non-soldier object. Blockers far away (near the threat) or soldier bodies
    move or vanish when either side moves a little, so they are not cover (v15 counted any hit: bots took 'cover' in the open).
    v53h: terrain hits count up to max(near, TERRAIN_NEAR_M)."""
    if not blocked(res) or (len(res) >= 3 and res[2] == BODY_VT): return False
    return res[1] <= near or (len(res) >= 3 and res[2] == "0x00000000" and res[1] <= max(near, TERRAIN_NEAR_M))
def ground_dy(ctx, b, cx, cz):
    """v53h (USER: terrain as cover): terrain height at (cx, cz) minus the terrain height under the bot (ctx.terr = the level's vnav.bin heights) - candidate
    spots are placed at the bot's own height ABOVE THE TERRAIN (before v53h: at the bot's absolute height, so a spot in a dip was tested in the air and a
    spot on a rise underground). 0 without heights, outside them, or when the bot stands on a floor / roof (> TERR_FLOOR_M above the terrain)."""
    T = getattr(ctx, "terr", None)
    if T is None: return 0.0
    hb = T.h_in(b["x"], b["z"]); hc = T.h_in(cx, cz)
    if hb is None or hc is None or b["y"] - hb > TERR_FLOOR_M: return 0.0
    return hc - hb
class VDict(dict):
    """s8t442 SAMEWORK: a dict that counts its changes (v) - results made from it are kept until the next change (crew.known_enemies)"""
    __slots__ = ("v",)
    def __init__(self, *a, **k): dict.__init__(self, *a, **k); self.v = 0
    def __setitem__(self, k, x): self.v += 1; dict.__setitem__(self, k, x)
    def __delitem__(self, k): self.v += 1; dict.__delitem__(self, k)
    def pop(self, *a): self.v += 1; return dict.pop(self, *a)
    def popitem(self): self.v += 1; return dict.popitem(self)
    def clear(self): self.v += 1; dict.clear(self)
    def update(self, *a, **k): self.v += 1; dict.update(self, *a, **k)
    def setdefault(self, k, d=None): self.v += 1; return dict.setdefault(self, k, d)
def terrain_lip(ctx, x, z, tx, tz, eye_up, ty_eye, dmax=TERRAIN_NEAR_M):
    """v53h: heightmap check - from a spot (x, z) with an eye eye_up m above its terrain toward a point (tx, ty_eye, tz): distance (m) of the first
    terrain sample within dmax (1 m steps) that rises above the sight line, else None (also without heights)"""
    T = getattr(ctx, "terr", None)
    if T is None: return None
    h0 = T.h_in(x, z)
    if h0 is None: return None
    ey = h0 + eye_up; L = math.hypot(tx - x, tz - z)
    if L < 1.0: return None
    ux, uz = (tx - x) / L, (tz - z) / L; n_ = int(min(dmax, L - 1.0))
    if n_ >= 24 and hasattr(T, "line_over"):   # s8t442 SAMEWORK (profile: 1437 of 1444 height reads a frame on Hastings came from here, 7 % of the brain's work - a gun's line over up to 400 m, metre by metre): the same samples in one go
        r_ = T.line_over(x, z, ux, uz, n_, ey, ty_eye - ey, L)
        if r_ is not NotImplemented: return r_
    for d in range(1, n_ + 1):
        hs = T.h_in(x + ux * d, z + uz * d)
        if hs is not None and hs > ey + (ty_eye - ey) * d / L: return float(d)
    return None
def bearing(b, x, z): return math.degrees(math.atan2(x - b["x"], z - b["z"]))
def aim_hd(b):
    """v40: the GUN yaw (DLL v80, weapon matrix W+0x94/+0x9C; r60/r61: rounds follow it, not the body heading) when known, else the body."""
    g = b.get("ghd"); return b["hd"] if g is None else g   # v41l: aimw 0 + body heading tested in c2: rounds -14.6 deg off (vs +2.6 aimw 1) -> reverted
    # v41o (aimw 0 + body heading again, e1-e3 vs d7-d9): hits/pulse 0.043 vs 0.031 (noisy) but rounds > 2 deg off target 48-79% vs 33-40%
    # (rounds at fixed -60/+42 deg off the body go fully wide) -> reverted; DLL v87 logs the launch-matrix source object.

RAY_FLUSH_MAX = 64   # [D] v59z16: rays sent per brain tick (64 x ~60 us = ~4 ms of the game's frame)
# v59z106 + DLL v104j RAYS BUDGETED BY TIME (USER 2026-11-15 Guadalcanal: stutter - 'I did'). FACTS [V BF42AI.log DLLCOST, last session,
# 36 x 10 s]: for ~100 s the DLL hit its 6 ms command budget in EVERY state interval (311-320 'deferred' per 10 s; 4.8 / s over the session,
# Market Garden 0.4-0.8) while the brain sent FEWER rays than usual (555 / s against 847 / s in a quiet stretch): 5377 rays cost 1324 ms =
# 246 us per ray, 8 x the usual 28-32 us (single rays up to 1.3 ms). A count limit (RAY_FLUSH_MAX, RAY_HALF) assumes every ray costs the
# same. Which rays were the dear ones is NOT known - the DLL counted only totals. NOW: the DLL returns each ray's cost ('us=' in the reply);
# ray_flush spends from a time budget (RAY_US_PER_S of game-thread time per second, burst RAY_BUCKET_US) at the running mean cost and
# settles the difference when the reply arrives; a dear stretch then gets fewer rays (the oldest wait, 0.5 s old ones are dropped as
# before) and not a slower game. RAYCOST every 10 s names the callers by cost with their mean ray length - the source can then be fixed
# where it is. With a DLL that sends no 'us=' nothing changes (mean stays RAY_US_SEED: the count limits rule). [D values: 45 ms / s is
# 2.3 x the usual ray load and a third of the bad stretch; with ~25 ms / s of other commands the DLL stays under half its budget.]
RAY_US_PER_S, RAY_BUCKET_US, RAY_US_SEED, RAY_MIN_PER_FLUSH, RAYCOST_EVERY_S = 45000.0, 6000.0, 30.0, 2, 10.0
RAY_CHEAP_US = 80.0   # [D] v59z108: a caller whose rays cost less than this on average is never held back by the time budget (sight lines 13-14 us, cover / fight probes 4-5 us [V]; the dear ones 400-750 us)
# s8t334 SEARCH RAYS IN THEIR OWN QUEUE (USER FH Foy 2026-12-03: 'Bots seemed to be a little slower in close range engagements'). FACTS [V r334 analysis A]:
# the ray bus ran at 1422 rays/s (minute peak 1843 of ~1894); the fight-start search rays went from 262/s to 965/s (fight.py run_pending, s8t333's
# far fights) and the sight rays fell from 327/s to 215/s; ray_async_missing x12.75, up to 28 % of a minute's sight checks unanswered (SPOTDIST).
# [V sim s334_foy_fix, first try]: one sort by (prio, cheap) over the whole queue with a hold loop cost ~10 ms per flush (loops 8130 vs 11379 in
# 10.4 min, react 25.9 vs 11.4 ms) and starved the searches (fsearch_stale 517 vs 23). NOW [D]: ray_submit(prio=2) (fight-start searches) queues in
# rq2; ray_flush sends the normal queue (prio 0 / 1, the old order and cost) up to its limit minus the searches' share (RAY_LOW_SHARE of the flush,
# at least RAY_LOW_FLOOR, while searches wait), then the searches oldest first into what is left; their stale head is dropped each flush.
# Switch 'rayprio' (bf42brain; 0 = one queue as before).
RAY_PRIO, RAY_LOW_FLOOR, RAY_LOW_SHARE = True, 6, 0.4
DEDUP_CMDS, DEDUP_S = frozenset(("ctl", "wp", "mv", "aimt", "aim")), 0.25   # v59z175: identical stateful commands per bot inside DEDUP_S are not re-sent (send)
BOT_CMDS = frozenset(("ctl", "ctlx", "mv", "wp", "use", "jump", "aim", "aimt", "aimpw", "fly", "sel", "place", "spawnpref", "kitpref", "gunseat",
                      "pull", "alt", "radio", "chat", "dpose", "gheat", "vwake"))   # v59z54: commands whose 2nd token is the bot row
def keep_log(src, dst, wait=5.0):
    """s8t500 LOGKEEP: the last brain's log goes to logs/ before this one opens its own. FACT [V Amiens server round 2026-12-22 13:09:50]: the old brain's port was
    free a moment before Windows let go of its log file: the move failed once, was given up, and the new log overwrote a whole round. Now: again for `wait` s, then a copy"""
    t = time.time() + wait
    while True:
        try: os.replace(src, dst); return "moved"
        except PermissionError:
            if time.time() > t: break
            time.sleep(0.05)
    import shutil; shutil.copyfile(src, dst); return "copied"


class Ctx:
    """Everything modules share: live bot table, per-bot plans, stats, logging, DLL I/O."""
    def __init__(self, logname="bf42brain.log"):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 42421)); self.sock.settimeout(0.005)   # v36t: 20 -> 5 ms (run 23:18 TIMING: pump avg 36 ms with PUMP_S 15 ms)
        try: self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)   # v48r: 4 MB - large merged ray batches lost replies (t96b: 4 batches, 0.5 s each)
        except OSError: pass
        # v59z91 (USER 2026-11-13: 30 unattended Market Garden rounds; FACT [V]: the game restarts its process at every round change, a new brain
        # starts and this open() overwrote the last round's log - of 30 rounds only the last one's log existed, logs/ had no file of that day;
        # roundsum's own rotation only runs when ONE brain sees the round change): the previous brain's log is moved to
        # logs/bf42brain_<its last write>_prev.log(.gz) first (gzip in a background thread, the newest 200 archives are kept)
        try:
            lp_ = os.path.join(HERE, logname)
            if logname == "bf42brain.log" and os.path.exists(lp_) and os.path.getsize(lp_) > 200000:
                import gzip as _gz, shutil as _sh, threading as _th
                ld_ = os.path.join(HERE, "logs"); os.makedirs(ld_, exist_ok=True)
                dst_ = os.path.join(ld_, time.strftime("bf42brain_%Y%m%d_%H%M%S", time.localtime(os.path.getmtime(lp_))) + "_prev.log")
                keep_log(lp_, dst_)
                def _pack(src=dst_, d=ld_):
                    try:
                        with open(src, "rb") as fi, _gz.open(src + ".gz", "wb", compresslevel=6) as fo: _sh.copyfileobj(fi, fo, 1 << 20)
                        os.remove(src)
                        arch = sorted(f for f in os.listdir(d) if f.startswith("bf42brain_") and f.endswith(".gz"))
                        for f in arch[:-200]: os.remove(os.path.join(d, f))
                    except OSError: pass
                _th.Thread(target=_pack, daemon=True).start()
        except Exception: pass
        from . import logthread as _lt498; self.logf = _lt498.open_log(os.path.join(HERE, logname), "w")   # s8t498 LOGTHREAD
        import atexit; atexit.register(self.tx_flush)   # s8t436: the last commands (bots handed back) leave with the process
        self.bots, self.rays, self.plan, self.stats = {}, {}, {}, {}
        from . import planspin as _ps498   # s8t498 PLANSPIN (rules there)
        if _ps498.PLANSPIN_ON: self.plan = _ps498.PlanTable(self)
        self.rbase = {}   # s8t335: the counters at this round's start (roundsum) - rn(k) = this round's count, for per-round log caps
        self.speed = {}           # v21c: botIdx -> measured ground speed m/s while driven (move.py), used for FMOVE timeouts
        self.botrep = {}          # botIdx -> dict of the latest botrep fields (mag, weap, ...)
        self.botrep_seq = {}      # v36z2: botIdx -> count of botrep replies (id() of a dict can be reused by CPython)
        self.rl_until = {}        # v36z2: botIdx -> time the Reload hold (slot 24) ends; per bot, survives plan changes
        self.handlers = []        # extra (prefix, fn(data)) reply handlers registered by modules
        self.posed = set()        # v16: bots whose Crouch/Lie override may be non-zero (must be stood up before release)
        self.pending = {}         # v16: botIdx -> time to send the final release (after the stand-up writes landed)
    def crowded(self, i, x, z, r=SPACING_M, splash=True):
        """v17 (user 2026-10-26 screenshot: bots bunched on one rubble pile): True if another infantry bot stands within r of (x, z)
        or a plan of another bot targets a point within r. Team is not known, so all infantry count.
        v59z227 (brainlib/splash.py, switch splashsp): a bot standing in a fresh splash zone of its enemies tests r x SPLASH_SPACING_K (capped 8 m);
        splash=False = the normal r (the cover searches' second pass when every spot failed the wide test - the USER 2026-11-12 cover rule)."""
        sp_ = self.__dict__.get("splash") if splash else None
        if sp_ is not None: r = sp_.spacing(i, r)
        r2 = r * r
        for j, b in self.bots.items():
            if j != i and b["kind"] == 2 and (b["x"]-x)**2 + (b["z"]-z)**2 < r2: return True
        for j, pl in self.plan.items():
            t = pl.get("target")
            if j != i and t and (t[0]-x)**2 + (t[1]-z)**2 < r2: return True
        return False
    def log(self, msg):
        self.logf.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
        if not self.__dict__.get("log_buffered"): self.logf.flush()   # v59z179: in the main loop the log is flushed once per loop (log_flush; sim profile: 1.6 flushes per loop, 0.24 ms each)
    def log_flush(self):
        try: self.logf.flush()
        except (OSError, ValueError): pass
    def inc(self, k, n=1): self.stats[k] = self.stats.get(k, 0) + n
    def rn(self, k):
        """s8t335 (FACT [V r335 analyses A-C]: ctx.stats is never reset between rounds - the log caps of RETFIRE, STUCKPOS, STILL, FIREDBG, HUMANNEAR, the
        under-fire wood / cover lines etc. ran out in round 1 of a 6-round session, the user's round 6 had none): this round's count of counter k"""
        return self.stats.get(k, 0) - self.__dict__.get("rbase", {}).get(k, 0)
    POSE_ID = {"stand": 1, "crouch": 2, "prone": 3}
    def set_pose(self, i, name):
        """v41m (DLL v86 'dpose'): the game's own pose controller 0x7438E0 presses Lie/Crouch for its desired pose B+0x22C (it overwrites
        input Lie every frame - c1 pin: Lie slot 0 while the brain held 1). The brain sets the desired pose; flush_pose resends it."""
        v = self.POSE_ID[name]; wp = self.__dict__.setdefault("want_pose", {}); pend = self.__dict__.setdefault("pose_pending", {})
        if wp.get(i, (None,))[0] == v: pend.pop(i, None)   # v48g: the latest request wins - back to the current pose cancels a pending change
        else:
            t_last = self.__dict__.setdefault("pose_chg_t", {}).get(i)
            if t_last is not None and time.time() - t_last < POSE_HOLD_S:   # v48g POSE ARBITER (user: crouch/stand flicker; fight stand:97 vs
                pend[i] = name; self.inc("pose_held"); return                # engage:399 flips < 1 s): one change per POSE_HOLD_S, latest wins
            pend.pop(i, None)
            pc = self.__dict__.setdefault("pose_chg_t", {}); now = time.time(); t0 = pc.get(i)
            import sys as _s; f = _s._getframe(1); g = f.f_back; src = f"{f.f_code.co_name}:{f.f_lineno}" + (f"<{g.f_code.co_name}:{g.f_lineno}" if g else "")   # v41q: which code path asked (logging)
            ps = self.__dict__.setdefault("pose_src", {}); prev = ps.get(i); ps[i] = src
            if i in wp and t0 is not None:   # v41n: interval between wanted-pose changes per bot (all paths), logging
                dt = now - t0; self.inc("pose_iv_" + ("lt05" if dt < 0.5 else "lt1" if dt < 1.0 else "lt2" if dt < 2.0 else "ge2"))
                if dt < 1.0:
                    self.inc(f"poseflip_{prev}>{src}".replace(" ", ""))
                    if self.stats.get("poseflip_n", 0) < 200:
                        self.inc("poseflip_n"); self.log(f"POSEFLIP bot{i} {wp[i][0]}->{v} after {dt:.2f} s | {prev} -> {src}")
            pc[i] = now; wp[i] = (v, 0.0)
        self.flush_pose(time.time(), only=i)
    def flush_pose(self, now, only=None):
        pend = self.__dict__.setdefault("pose_pending", {})
        if only is None:
            for i, name in list(pend.items()):   # v48g: apply a held pose change once the bot's hold time is over
                if time.time() - self.__dict__.setdefault("pose_chg_t", {}).get(i, 0.0) >= POSE_HOLD_S: pend.pop(i, None); self.set_pose(i, name); self.inc("pose_held_applied")
        wp = self.__dict__.setdefault("want_pose", {})
        for i, (v, t) in list(wp.items()):
            if only is not None and i != only: continue
            if now - t >= 0.3: self.send(f"dpose {i} {v}"); wp[i] = (v, now); self.inc("dpose_sent")
    def foot_slots(self, i):
        """s8t490 STALESTEER (rule above): bot i is on foot - the overrides of a vehicle he drove are dropped, others stay. -> True: there was one"""
        xs = self.__dict__.get("xs", {}).get(i)
        if not xs or not STALESTEER_ON or not any(s in xs for s in STEER_SLOTS): return False
        old = {s: xs[s] for s in xs if s in STEER_SLOTS or s == 23}; keep = {s: x for s, x in xs.items() if s not in old and float(x) != 0.0}
        self.inc("stalesteer"); self.inc("stalesteer_on" if any(float(x) != 0.0 for x in old.values()) else "stalesteer_zero")
        if self.stats["stalesteer"] <= 40: self.log(f"STALESTEER bot{i} on foot with the vehicle's controls still set {old} - cleared")
        self._tx(f"ctlx {i} -1"); xs.clear()
        for s, x in keep.items(): self._tx(f"ctlx {i} {s} {x}"); xs[s] = x
        return True
    def send(self, cmd):
        k_ = cmd.split(" ", 1)[0]; sc_ = self.__dict__.setdefault("sendc", {}); sc_[k_] = sc_.get(k_, 0) + 1   # v59z14 SENDSTAT
        if k_ == "peek" and PEEK_AUDIT: self._peek_note(cmd)   # s8t347
        g_ = self.__dict__.get("bot_gate")   # v59z54 (USER s8t104: allied brain vs native axis): no per-bot command to a bot the brain does not control
        if g_ is not None and k_ in BOT_CMDS:
            try: i_ = int(cmd.split(" ", 2)[1])
            except (IndexError, ValueError): i_ = None
            if i_ is not None and not g_(i_):
                self.stats["ab_drop_" + k_] = self.stats.get("ab_drop_" + k_, 0) + 1; return
        if k_ in ("aim", "aimt"):   # v59z37: per-bot DLL aim expiry (move.py: the follower walks omni while aim is on, DLL v103zs)
            try:
                p_ = cmd.split(); ms_ = float(p_[5] if k_ == "aim" else p_[7]); a_ = self.__dict__.setdefault("aim_until", {})
                if k_ == "aim" and p_[2] == "0" and p_[3] == "0": ms_ = 0.0   # 'aim i 0 0 0 0' = stop
                a_[int(p_[1])] = time.time() + ms_ / 1000.0
            except (IndexError, ValueError): pass
        if cmd.startswith("mv "):             # v40d: last walk-to command per bot (rounds.py: is the bot moving when it fires, and which way)
            p = cmd.split()
            if len(p) >= 6 and p[4] != "0" and self.__dict__.get("xs"):   # s8t490 STALESTEER
                try:
                    i_ = int(p[1])
                    if (self.bots.get(i_) or {}).get("veh") in (None, "0x00000000", "0"): self.foot_slots(i_)
                except ValueError: pass
            f_ = self.__dict__.get("mv_filter")   # v54 (USER: avoid barbed wire / vehicles): every walk command passes brainlib/hazards.py
            if f_ is not None and len(p) >= 6 and p[4] != "0":
                try:
                    nx, nz = f_(int(p[1]), float(p[2]), float(p[3]))
                    if abs(nx - float(p[2])) > 1e-3 or abs(nz - float(p[3])) > 1e-3: p[2], p[3] = f"{nx:.2f}", f"{nz:.2f}"; cmd = " ".join(p)
                except (ValueError, IndexError): pass
            try: self.__dict__.setdefault("mv_last", {})[int(p[1])] = (time.time(), float(p[2]), float(p[3]), float(p[4]), int(p[5]))
            except (IndexError, ValueError): pass
        if k_ == "ctl" and self.__dict__.get("fire_ovl"):   # s8t367 medwalk (brainlib/medic.py MED_WALK_ON): a walking self-healer's walk ctl also holds Fire
            p_ = cmd.split()
            if len(p_) == 5 and p_[4] != "0":
                try:
                    i_ = int(p_[1])   # review: only while his plan is still the walk (the tick a plan changes, its walk / release ctl stays without Fire)
                    if i_ in self.fire_ovl and ((self.__dict__.get("plan") or {}).get(i_) or {}).get("state") == "OBJ": cmd = cmd + " 1 0"; self.stats["medwalk_fire_ctl"] = self.stats.get("medwalk_fire_ctl", 0) + 1
                except ValueError: pass
        if cmd.startswith("ctl "):            # v29c: last ctl per bot (and whether it handed the bot back: ms 0) for item-change diagnostics
            p = cmd.split(); self.ctl_t = getattr(self, "ctl_t", {}); self.ctl_t[int(p[1])] = (time.time(), len(p) > 4 and p[4] == "0"); self.__dict__.setdefault("ctl_thr", {})[int(p[1])] = p[2]   # s8t498: throttle for wpwatch.py
            if len(p) > 4 and p[4] == "0": self.__dict__.setdefault("xs", {}).pop(int(p[1]), None)   # DLL: ctl ms 0 clears ctlx overrides
        elif cmd.startswith("ctlx "):
            # v36z9: the DLL keeps at most 4 ctlx slots per bot ('ctlx err max 4 slots', bf42ai.c v54) and a slot written 0 still occupies
            # one. r39/r40 used 5 (Crouch 29, Lie 28, Reload 24, Walk 12, Run 13) -> the 5th write was refused (Reload: dry=10 in r40).
            # Track them; to add a 5th: clear all ('ctlx i -1') and re-send only the non-zero ones (a 0 already written stays in the input
            # slot - stand() comment, UNVERIFIED) plus the new one.
            p = cmd.split(); i, sl = int(p[1]), int(p[2]); xs = self.__dict__.setdefault("xs", {}).setdefault(i, {})
            if sl < 0: xs.clear()
            else:
                v = p[3]
                if sl not in xs and len(xs) >= 4:
                    keep = {k: x for k, x in xs.items() if float(x) != 0.0}
                    self.inc("ctlx_repack")
                    if len(keep) >= 4: self.inc("ctlx_full"); self.log(f"bot{i} ctlx full {keep} - slot {sl}={v} dropped") if self.stats["ctlx_full"] <= 20 else None; return
                    self._tx(f"ctlx {i} -1"); xs.clear()
                    for k, x in keep.items(): self._tx(f"ctlx {i} {k} {x}"); xs[k] = x
                xs[sl] = v
        if k_ in DEDUP_CMDS:
            # v59z175 SEND DEDUP (USER 2026-11-22: 'optimize so that the average loop time gets back down to around the original baseline goal (31ms)'. FACTS
            # [V 22:58 log TIMING]: pump 15 / pre 11 / vision 1 / plan 14 ms; SENDSTAT ~3000 commands/s (ctl 1221, wp 782, bodyw 765, peek 378); [V sim
            # profile] 134 sendto per tick): the same stateful command to the same bot inside DEDUP_S is not sent again - ctl holds CTL_MS 1000 ms, wp
            # WP_MS 700 ms, aimt / aim CTL_MS, mv its own ms, so a repeat changes nothing in the DLL. A 'wp' clears the DLL aim window (v105f: when a
            # follower starts) -> it re-arms the next aim / aimt; an aim / aimt re-arms the next wp (the resend clears that aim again, as before) [D]
            try: bi_ = cmd.split(" ", 2)[1]
            except IndexError: bi_ = None
            if bi_ is not None:
                dd_ = self.__dict__.setdefault("_dd", {}).setdefault(bi_, {}); now_ = time.time(); last_ = dd_.get(k_)
                if last_ is not None and last_[0] == cmd and now_ - last_[1] < DEDUP_S: self.stats["send_dedup"] = self.stats.get("send_dedup", 0) + 1; return
                dd_[k_] = (cmd, now_)
                if k_ == "wp": dd_.pop("aimt", None); dd_.pop("aim", None)
                elif k_ in ("aimt", "aim"): dd_.pop("wp", None)
        elif k_ in BOT_CMDS and self.__dict__.get("_dd"):   # any other per-bot command (fly, use, seat, ctlx ...) may change that bot's DLL state -> its next ctl / wp / aim goes out
            try: self._dd.pop(cmd.split(" ", 2)[1], None)
            except IndexError: pass
        self._tx(cmd)
    def _tx(self, cmd):
        """s8t436 CMDBATCH (DLL v106m; facts at its pktEnd): commands wait at most TX_WAIT_S / TX_MAX_B to share a datagram, one per line; pump() sends what is left
        before it waits. On only after the DLL has answered 'cmdbatch 1' (switch cmdbatch; an older DLL gets one datagram per command as before)"""
        if not self.__dict__.get("txb"): self.sock.sendto(cmd.encode(), DLL); return
        q = self._tq; t_ = time.perf_counter()
        if q and (self._tn + len(cmd) > TX_MAX_B): self.tx_flush(); q = self._tq
        if not q: self._tt = t_
        q.append(cmd); self._tn += len(cmd) + 1
        if t_ - self._tt > self._tw: self.tx_flush()
    _tw = TX_WAIT_S; _tc = 0.0   # s8t512 SENDCOST: how long a command waits for company; mean cost of a send [s]
    def tx_flush(self):
        q = self.__dict__.get("_tq")
        if q:
            self._tq = []; self._tn = 0; self.stats["tx_batches"] = self.stats.get("tx_batches", 0) + 1; b = "\n".join(q).encode(); t_ = time.perf_counter(); self.sock.sendto(b, DLL)
            d_ = time.perf_counter() - t_; self.stats["t_tx_us"] = self.stats.get("t_tx_us", 0) + int(d_ * 1e6); self._tc += 0.05 * (min(d_, 0.02) - self._tc); self._tw = min(TX_WAIT_TOP_S, max(TX_WAIT_S, TX_SHARE * self._tc))
    def _tx_ask(self, now):
        """state packets arrive: the DLL is asked up to TX_ASKS times whether it takes batches"""
        if CMDBATCH_ON and not self.__dict__.get("txb") and self.__dict__.get("_txn", 0) < TX_ASKS and now - self.__dict__.get("_txt", 0.0) > 2.0:
            self._txn = self.__dict__.get("_txn", 0) + 1; self._txt = now; self._tq = []; self._tn = 0; self.sock.sendto(b"cmdbatch 1", DLL)
    def _peek_note(self, cmd):
        """s8t347: remember a peek with the module that sent it (frame 2 = send's caller); every PEEK_LOST_S the unanswered ones are reported"""
        p = cmd.split()
        if len(p) < 4: return
        try: mod = sys._getframe(2).f_globals.get("__name__", "?").rsplit(".", 1)[-1]
        except ValueError: mod = "?"
        pend = self.__dict__.setdefault("_peekp", {}); now = time.time(); pend[p[1]] = (mod, p[2], now)
        if now - self.__dict__.get("_peekp_t", now) >= PEEK_LOST_S:
            for tag, (m_, a_, t_) in list(pend.items()):
                if now - t_ >= PEEK_LOST_S:
                    del pend[tag]
                    # s8t348 (USER Iwo Jima co-op test 2026-12-06; FACT [V log]: both peek_fail counts were 'no reply' during the quit freeze, when
                    # the DLL sent nothing at all): a peek is lost only when the DLL went on sending state packets after it (PEEK_QUIET_S) and the
                    # world is not frozen; else it is dropped unjudged (peek_quiet) [D] (switch peekquiet)
                    if PEEK_QUIET and (getattr(self, "frozen", False) or getattr(self, "t_state", 0.0) - t_ < PEEK_QUIET_S): self.inc("peek_quiet"); continue
                    self._peek_bad(m_, tag, a_, "no reply")
            self._peekp_t = now
        elif "_peekp_t" not in self.__dict__: self._peekp_t = now
    def _peek_reply(self, data):
        """s8t347: a peek answer - an ERR (unreadable address) is reported once per reading place"""
        p = data.split(None, 4)
        if len(p) < 3: return
        e_ = self.__dict__.get("_peekp", {}).pop(p[1], None)
        if len(p) >= 4 and p[3] == "ERR": self._peek_bad(e_[0] if e_ else "?", p[1], p[2], "unreadable")
    def _peek_bad(self, mod, tag, addr, why):
        site = _peek_site(mod, tag); self.inc("peek_fail"); self.inc("peek_fail_" + mod)
        seen = self.__dict__.setdefault("_peekbad", {}); seen[site] = seen.get(site, 0) + 1
        if seen[site] == 1: self.log(f"PEEKFAIL {site} {why} at {addr} (tag {tag}) - first failed memory read at this place; later ones are only counted (peek_fail_{mod})")
    def on(self, prefix, fn): self.handlers.append((prefix, fn)); self.__dict__.pop("_disp", None)   # v59z175: the per-first-word dispatch is rebuilt
    def frame_clock(self, data, now):
        """s8t428: t_frame = the time of the state packet's game frame, without the waiting time of the packet (up to one loop): 'S <n>' counts the DLL's frames
        (~33 ms); a clock that follows them - n x the measured frame length, pulled FC_PULL of the way to the arrival each packet; a jump sets it anew.
        FACT [V 2026-12-12]: speeds from loop times were out by up to a third over 0.1 s (81 'crashes' live, 36 in the replay of the same round)"""
        try: n = int(data[2:data.index(" ", 2)])
        except ValueError: return
        c = getattr(self, "_fc", None)
        if c is None or not 0 < n - c[0] <= 30 or abs(now - c[1] - (n - c[0]) * c[2]) > 0.25: self._fc = [n, now, 0.0333 if c is None else c[2], n, now]; self.t_frame = now; return
        t_ = c[1] + (n - c[0]) * c[2]; t_ += 0.05 * (now - t_); c[0], c[1] = n, t_
        if n - c[3] >= 90: c[2] = min(0.1, max(0.008, (now - c[4]) / (n - c[3]))); c[3], c[4] = n, now   # the frame length over the last ~3 s
        self.t_frame = t_
    def pump(self, until=0.0, stop_on_state=False):
        """Receive packets until 'until' or until nothing is waiting. v48o: stop_on_state = return as soon as a NEW state packet was
        processed and nothing else is queued (the loop runs in step with the DLL's per-frame state, DLL v96) - 'until' is then the cap."""
        s0 = getattr(self, "s_seq", 0); self.tx_flush()
        while True:
            # v59z175 (USER 2026-11-22: loop time back to ~31 ms. FACTS [V 22:58 log]: TIMING pump 15 / pre 11 / vision 1 / plan 14 ms, loop 43 ms while the
            # DLL sent a state packet every 33.1 ms (DLLCOST); [V code] with stop_on_state the pump returned only on a socket.timeout - a 5 ms quiet gap
            # AFTER the new state packet, longer while replies trickle in): once the new state packet is in, only what is already queued is read
            # (zero-wait select) and the pump returns when the queue is empty; later replies are read by the next pump (rays / replies are async) [D]
            if stop_on_state and getattr(self, "s_seq", 0) != s0 and not select.select([self.sock], [], [], 0)[0]: return
            try:
                raw_, adr_ = self.sock.recvfrom(65535); data = raw_.decode("ascii", "replace")
                # v59z89 + DLL v104f (USER 2026-11-13: no brain after a round change - the restarted game could not bind 42420 again): the DLL
                # may listen on 42430-42437 instead; commands go to the port its packets come FROM
                global DLL
                if adr_ != DLL and adr_[0] == "127.0.0.1" and (adr_[1] == 42420 or 42430 <= adr_[1] <= 42437):
                    self.log(f"BRIDGE the game's DLL sends from port {adr_[1]} (commands went to {DLL[1]}) - commands go to {adr_[1]} now"); DLL = (adr_[0], adr_[1]); self.inc("bridge_port_change"); self.txb = False; self._txn = 0
            except socket.timeout:
                if time.time() >= until or (stop_on_state and getattr(self, "s_seq", 0) != s0): return
                continue
            except OSError as e:      # Windows WSAECONNRESET on UDP: never let it kill the loop
                self.log(f"recv error {e!r}"); self.inc("recverr")
                if time.time() >= until: return
                continue
            if time.time() > until + 0.5: return
            for data in (data.split("\x01") if "\x01" in data else (data,)): self._packet(data)   # s8t436: the replies of one command batch share a datagram
    def _packet(self, data):
        """one packet of the DLL (s8t436: the body of pump)"""
        if data.startswith("S "):
            nb = {}; self.frame_clock(data, time.time())   # s8t428
            for p in (l.split() for l in data.splitlines()):
                if len(p) >= 6 and p[0] == "S":      # v36 (DLL v76): S <tick> <handle> x y z = human player position ('humanp') or '- - -'
                    self.human_pos = None if p[3] == "-" else (float(p[3]), float(p[4]), float(p[5]))
                    self.human_fwd = (float(p[6]), float(p[7])) if len(p) >= 8 and p[6] != "-" else None   # v58i (DLL v103f): human matrix forward x z
                    self.human_gun = (float(p[8]), float(p[9]), float(p[10])) if len(p) >= 11 and p[8] != "-" else None   # s8t495 (DLL v107c): forward of the gun of the seat he holds
                if len(p) >= 17 and p[0] == "B":
                    nb[int(p[1])] = dict(kind=int(p[3]), x=float(p[5]), y=float(p[6]), z=float(p[7]),
                        hd=math.degrees(math.atan2(float(p[8]), float(p[9]))), thr=p[10],
                        t=None if p[12] == "-" else (float(p[12]), float(p[13]), float(p[14])), lof=int(p[15]),
                        inp=p[2], sol=p[4], terr=None if len(p) < 18 or p[17] == "-" else float(p[17]),
                        ghd=None if len(p) < 20 or p[19] == "-" else float(p[19]),   # v40 (DLL v80): gun yaw from the weapon matrix
                        pose=int(p[20]) if len(p) > 24 else -1, seated=int(p[21]) if len(p) > 24 else -1,   # v40v (DLL v83): game state, read
                        cur=int(p[22]) if len(p) > 24 else -9, dying=int(p[23]) if len(p) > 24 else -1,     # every tick: pose 0/1/2 stand/crouch/prone,
                        owned=int(p[24]) if len(p) > 24 else 0,
                        veh=p[25] if len(p) > 25 else None, bpos=(p[26], p[27], p[28]) if len(p) > 28 else None,   # v49z (DLL v97): vehicle, body position
                        bseat=int(p[29]) if len(p) > 29 else 0,                                                       # v98: entered with 'use'
                        gun=None if len(p) <= 34 or p[30] == "-" else (float(p[30]), float(p[31]), float(p[32])),     # v99: MG gun direction
                        gyaw=None if len(p) <= 34 or p[33] == "-" else float(p[33]), gpitch=None if len(p) <= 34 or p[34] == "-" else float(p[34]),
                        glim=None if len(p) <= 38 or p[35] == "-" else (float(p[35]), float(p[36]), float(p[37]), float(p[38])),   # v99: yaw min/max, pitch min/max (min = max = 0: 360 deg)
                        gsign=-1 if len(p) > 39 and p[39] == "-1" else 1,          # v101: -1 = gun mounted reversed on its pitch bundle (tank MG42)
                        gnest=int(p[40]) if len(p) > 40 and p[40] in ("0", "1") else 0,   # v101: seat PCO hangs under a vehicle part (tank MG)
                        vhp=None if len(p) <= 41 or p[41] == "-" else float(p[41]),        # v101b: vehicle health fraction (armor component)
                        gammo=None if len(p) <= 42 or p[42] == "-" else int(p[42]),        # v101b: rounds left in the seat's gun, -1 unlimited
                        team=int(p[43]) if len(p) > 43 and p[43] in ("1", "2") else None,  # v53o (DLL v102m): team from the player object
                        gpos=None if len(p) <= 46 or p[44] == "-" else (float(p[44]), float(p[45]), float(p[46])),   # v53r (DLL v102q): gun world position
                        pid=int(p[47]) if len(p) > 47 and p[47].lstrip("-").isdigit() else None,   # v53t (DLL v102s): player id
                        ammo=int(p[48]) if len(p) > 49 and p[48].lstrip("-").isdigit() else None,   # v53w (DLL v102u): rounds left in the current weapon (-1 unlimited)
                        citem=int(p[49]) if len(p) > 49 and p[49].lstrip("-").isdigit() else None,
                        vgun=(float(p[51]), float(p[52]), float(p[53])) if len(p) > 53 and p[51] != "-" else None,   # s8t495 (DLL v107c): a player's vehicle gun
                        person=len(p) > 50 and p[50] == "1")   # s8t347 (DLL v105r personRows, DISCUSS_WITH_BURD 'way B'): a human player's row, never commanded (ab.controlled)
                    d_ = nb[int(p[1])]; d_["ox"], d_["oz"] = d_["x"], d_["z"]   # v53: fields 5/7 = the soldier object's matrix (a driver: the vehicle) before the seat replacement
                    # v50d (step 5 part 3): a SEATED soldier is where its body is (B 26-28), not at the vehicle matrix
                    if d_.get("veh") not in (None, "0x00000000", "0") and d_.get("bpos") and d_["bpos"][0] != "-":
                        d_["x"], d_["y"], d_["z"] = (float(v_) for v_ in d_["bpos"])                                            # seated (anim = in-vehicle), held item, b26d
            ro_ = self.__dict__.get("rowown")   # s8t509 ROWOWN: rows of dead men that show another bot's player go out
            if ro_ is None: from .rowown import RowOwn; ro_ = self.rowown = RowOwn(self)
            try: ro_.clean(nb, time.time())
            except Exception as e_:
                self.inc("rowown_exc")
                if self.stats.get("rowown_exc", 0) <= 3: self.log(f"ROWOWN exception {e_!r}")
            self.bots = nb; self.s_seq = getattr(self, "s_seq", 0) + 1; self.t_state = time.time(); self._tx_ask(self.t_state)   # v53m: last state packet (game-closed exit)
        elif data.startswith("botrep "):
            p = data.split()
            if len(p) < 2 or not p[1].isdigit():   # s8t347: 'botrep err' (an index the DLL refuses, e.g. a person row) - nothing to store
                self.inc("botrep_err")
            else:
                self.botrep[int(p[1])] = dict(kv.split("=", 1) for kv in p[2:] if "=" in kv); self.botrep_seq[int(p[1])] = self.botrep_seq.get(int(p[1]), 0) + 1
                for pre, fn in self.handlers:
                    if pre == "botrep": fn(data)
        elif data.startswith("cmdbatch ok"):   # s8t436
            if not self.__dict__.get("txb"): self.txb = True; self.log("CMDBATCH the DLL takes many commands per datagram")
        elif data.startswith("brainquit"):   # v59s: a newer brain asks this one to stop (map change / relaunch)
            self.quit_req = data.strip()
        elif data.startswith("ray ") and not data.startswith("ray k"):
            p = data.split(); self.rays[p[1]] = (int(p[2]), float(p[3]), p[11] if len(p) > 11 else "?")   # kind, dist, hit vtable (v44)
            if p[1].startswith("Dr") and len(p) > 10: self.__dict__.setdefault("ray_obj", {})[p[1]] = p[10]   # v59z198: door probes (breach.py) read the hit object's template
            if len(p) > 12 and p[12].startswith("us="):   # v59z106 + DLL v104j; v59z108 + DLL v104k: object / terrain share
                self._ray_cost(p[1], p[12][3:], p[13][3:] if len(p) > 14 and p[13].startswith("uo=") else None, p[14][3:] if len(p) > 14 and p[14].startswith("ut=") else None)
        else:   # v59z175 (sim profile with the pump: 19.8 M startswith = ~2800 per pump - every packet against all 55 prefixes): handlers per first word
            sp_ = data.find(" "); hd_ = data[:sp_] if sp_ >= 0 else data
            if hd_ == "peek" and PEEK_AUDIT: self._peek_reply(data)   # s8t347
            dsp_ = self.__dict__.setdefault("_disp", {}); hs_ = dsp_.get(hd_)
            if hs_ is None: hs_ = dsp_[hd_] = [(pre, fn) for pre, fn in self.handlers if hd_.startswith(pre) or pre.startswith(hd_ + " ") or pre == hd_]
            for pre, fn in hs_:
                if data.startswith(pre): fn(data); break
    # v48r NON-BLOCKING RAYS (USER: max tick rate). Modules submit rays during a tick; ray_flush() sends them all at the end of the tick; the
    # replies arrive with the next frame (the DLL answers before its state packet) and are taken next tick. Ids get a per-round prefix "A<seq>."
    # so a late reply can never be taken for a newer request.
    def ray_submit(self, reqs, prio=1):
        """reqs {key: (botIdx, start, vec)} -> {key: global id}; queued until ray_flush(); s8t334: prio 2 (fight-start searches) -> rq2 (RAY_PRIO)"""
        self.rseq = getattr(self, "rseq", 0) + 1; q = self.__dict__.setdefault("rq2" if (RAY_PRIO and prio >= 2) else "rq", {}); live = self.__dict__.setdefault("ray_live", {})
        gm = {k: f"A{self.rseq}.{k}" for k in reqs}; now = time.time()
        try: f_ = sys._getframe(1); src = f"{os.path.basename(f_.f_code.co_filename)[:-3]}:{f_.f_lineno}"   # v59z106: who asks (RAYCOST)
        except Exception: src = "?"
        meta = self.__dict__.setdefault("ray_meta", {})
        for k, g in gm.items():
            q[g] = reqs[k]; live[g] = now; v_ = reqs[k][2]; meta[g] = [src, math.sqrt(v_[0] * v_[0] + v_[1] * v_[1] + v_[2] * v_[2]), None]
        return gm
    def _ray_cost(self, rid, us, uo=None, ut=None):
        """v59z106: one ray's cost from the DLL - mean cost, the budget's settlement, the per-caller table; v59z108: mean cost PER CALLER"""
        try: us = float(us); uo = float(uo) if uo is not None else 0.0; ut = float(ut) if ut is not None else 0.0
        except ValueError: return
        d = self.__dict__; d["ray_ema"] = 0.95 * d.get("ray_ema", RAY_US_SEED) + 0.05 * us
        m = d.setdefault("ray_meta", {}).pop(rid, None); src = m[0] if m else "sync"
        se = d.setdefault("ray_src_ema", {}); se[src] = 0.9 * se.get(src, us) + 0.1 * us
        if m is not None and m[2] is not None: d["ray_bucket"] = d.get("ray_bucket", RAY_BUCKET_US) - (us - m[2])
        a = d.setdefault("ray_acc", {}).setdefault(src, [0, 0.0, 0.0, 0.0, 0.0]); a[0] += 1; a[1] += us; a[2] += (m[1] if m else 0.0); a[3] += uo; a[4] += ut
    def ray_flush(self, limit=None):
        """v59z16 (s8t45 DLLCOST [V]: ~60 us per ray on the game's main thread; single frames spent 19-23 ms on a ray burst = a visible hitch): at most
        RAY_FLUSH_MAX rays per tick (~4 ms in the DLL), the rest stay queued (oldest first) for the next ticks"""
        q = self.__dict__.get("rq"); q2 = self.__dict__.get("rq2")
        if not q and not q2: return
        n = 0; live = self.__dict__.setdefault("ray_live", {}); tnow = time.time()
        d_ = self.__dict__; meta = d_.setdefault("ray_meta", {}); se = d_.setdefault("ray_src_ema", {})   # v59z106: the time budget
        d_["ray_bucket"] = min(RAY_BUCKET_US, d_.get("ray_bucket", RAY_BUCKET_US) + (tnow - d_.get("ray_bt", tnow)) * RAY_US_PER_S); d_["ray_bt"] = tnow
        lim_ = RAY_FLUSH_MAX if limit is None else limit; res2 = 0; nd = 0
        if q2:   # s8t334: the searches' stale head (insertion order = age), then their share of this flush
            while q2:
                rid = next(iter(q2))
                if tnow - live.get(rid, tnow) <= 0.5: break
                q2.pop(rid, None); meta.pop(rid, None); self.inc("ray_flush_stale"); self.inc("ray_stale_low")
            if q2: res2 = min(len(q2), max(RAY_LOW_FLOOR, int(lim_ * RAY_LOW_SHARE)))
        # v59z108 (USER 2026-11-15: no capability for performance. FACT [V SPOTDIST / RAYCOST, the round on v59z106]: the one budget for all
        # rays cost 22-47 % of the SIGHT rays in the last 3 minutes while the time went to the vertical scan rays - 616-748 us each against
        # 14 us for a sight line): each ray is priced at ITS CALLER's mean cost; rays of cheap callers (<= RAY_CHEAP_US) always go, in order,
        # up to the count limit; only the dear callers' rays wait for the time budget (RAY_MIN_PER_FLUSH of them go regardless).
        if q:
            order = list(q.keys()); cost = {rid: max(1.0, se.get(meta[rid][0], RAY_US_SEED)) if rid in meta else RAY_US_SEED for rid in order}
            order.sort(key=lambda rid: cost[rid] > RAY_CHEAP_US)   # stable: cheap callers first, each group oldest first
            for rid in order:
                if tnow - live.get(rid, tnow) > 0.5: q.pop(rid, None); meta.pop(rid, None); self.inc("ray_flush_stale"); self.inc("ray_stale_dear" if cost[rid] > RAY_CHEAP_US else "ray_stale_cheap"); continue   # its asker has given up (timeouts 0.3-0.6 s)
                if n >= lim_ - res2:   # v59z100: limit = a share of the tick's burst (bf42brain RAY_HALF); s8t334: minus the searches' share
                    self.inc("ray_flush_deferred", len(q))
                    if res2: self.inc("ray_low_reserved", res2)
                    break
                est = cost[rid]
                if est > RAY_CHEAP_US:
                    if nd >= RAY_MIN_PER_FLUSH and d_["ray_bucket"] < est: self.inc("ray_flush_budget"); self.inc("ray_flush_budget_left", sum(1 for r_ in q if cost.get(r_, 0) > RAY_CHEAP_US)); break   # the dear rays' time is spent
                    nd += 1
                bi, st, v = q.pop(rid); n += 1; d_["ray_bucket"] -= est
                if rid in meta: meta[rid][2] = est
                self.send(f"rayx {rid} {bi} {st[0]:.3f} {st[1]:.3f} {st[2]:.3f} {v[0]:.3f} {v[1]:.3f} {v[2]:.3f}")
        if q2 and n < lim_:   # s8t334: the searches, oldest first, into what is left (their stale head is gone)
            n2 = 0
            for rid in list(itertools.islice(q2, lim_ - n)):
                est = max(1.0, se.get(meta[rid][0], RAY_US_SEED)) if rid in meta else RAY_US_SEED
                if est > RAY_CHEAP_US:
                    if nd >= RAY_MIN_PER_FLUSH and d_["ray_bucket"] < est: self.inc("ray_flush_budget"); break
                    nd += 1
                bi, st, v = q2.pop(rid); n += 1; n2 += 1; d_["ray_bucket"] -= est
                if rid in meta: meta[rid][2] = est
                self.send(f"rayx {rid} {bi} {st[0]:.3f} {st[1]:.3f} {st[2]:.3f} {v[0]:.3f} {v[1]:.3f} {v[2]:.3f}")
            self.inc("ray_low_sent", n2)
        self.inc("ray_async_sent", n); self.inc("ray_async_flushes")
    def ray_ready(self, gm): return all(g in self.rays for g in gm.values())
    def ray_take(self, gm, count=True):
        """-> {key: reply or None} and forget these ids. s8t334 (review): the ids not sent yet leave the queues too (a ray without its live stamp
        never went stale and took a search slot ahead of the live searches); count=False: a dropped search, no 'missing' count"""
        d = self.__dict__; live = d.setdefault("ray_live", {}); out = {}; q, q2, meta = d.get("rq"), d.get("rq2"), d.get("ray_meta"); nu = 0
        for k, g in gm.items():
            out[k] = self.rays.pop(g, None); live.pop(g, None)
            if (q and q.pop(g, None) is not None) or (q2 and q2.pop(g, None) is not None):
                nu += 1
                if meta is not None: meta.pop(g, None)
        if nu: self.inc("ray_unsent_dropped", nu)
        n = sum(v is None for v in out.values())
        if n and count: self.inc("ray_async_missing", n)
        return out
    def ray_gc(self, now):
        """drop late replies nobody waits for any more (every 2 s)"""
        if now - getattr(self, "_rgc", 0) < 2.0: return
        self._rgc = now; live = self.__dict__.setdefault("ray_live", {})
        for g in [g for g in self.rays if g.startswith("A") and g not in live]: self.rays.pop(g, None)
        for g in [g for g, t in live.items() if now - t > 5.0]: live.pop(g, None)
        meta = self.__dict__.get("ray_meta")
        if meta and len(meta) > 4000:   # v59z106: rays that never got a reply
            for g in [g for g in meta if g not in live]: meta.pop(g, None)
        acc = self.__dict__.get("ray_acc")
        if acc and now - getattr(self, "_rcl", 0) >= RAYCOST_EVERY_S:   # v59z106 RAYCOST: who spends the game thread's ray time
            dt = now - getattr(self, "_rcl", now - RAYCOST_EVERY_S); self._rcl = now; n = sum(a[0] for a in acc.values()); us = sum(a[1] for a in acc.values())
            top = sorted(acc.items(), key=lambda kv: -kv[1][1])[:5]
            self.log(f"RAYCOST {dt:.0f} s: {n} rays {us / 1000:.0f} ms ({us / max(1, n):.0f} us each, budget {RAY_US_PER_S * dt / 1000:.0f} ms, budget stops so far {self.stats.get('ray_flush_budget', 0)}, rays dropped old {self.stats.get('ray_flush_stale', 0)}) | "
                     + " | ".join(f"{k} {a[1] / 1000:.0f} ms / {a[0]} = {a[1] / a[0]:.0f} us (objects {a[3] / a[0]:.0f} + terrain {a[4] / a[0]:.0f}), mean length {a[2] / a[0]:.0f} m" for k, a in top))
            self.inc("ray_cost_ms", int(us / 1000)); acc.clear()
    def cast_batch(self, reqs):
        """reqs: {id: (botIdx, start(x,y,z), vec(x,y,z))} -> {id: (kind, dist) or None}. Sends all, then collects (max 0.5 s)."""
        for rid, (bi, st, v) in reqs.items():
            self.send(f"rayx {rid} {bi} {st[0]:.3f} {st[1]:.3f} {st[2]:.3f} {v[0]:.3f} {v[1]:.3f} {v[2]:.3f}")
        t0 = time.time(); end = t0 + 0.5
        while time.time() < end and not all(r in self.rays for r in reqs): self.pump(time.time() + 0.02)
        out = {r: self.rays.pop(r, None) for r in reqs}
        got = sum(v is not None for v in out.values()); self.inc("rayAsk", len(reqs)); self.inc("rayGot", got)
        self.ray_wait = getattr(self, "ray_wait", 0.0) + (time.time() - t0); self.ray_batches = getattr(self, "ray_batches", 0) + 1; self.ray_n = getattr(self, "ray_n", 0) + len(reqs)   # v40l: per-tick ray wait (SLOW loop log)
        if got < len(reqs): self.log(f"ray batch: {got}/{len(reqs)} replies in {1000*(time.time()-t0):.0f} ms")
        try:   # v48o: per-caller ray round trips (which modules wait for game frames - tick speed-up step 3)
            f_ = sys._getframe(1); k_ = f"rb_{os.path.basename(f_.f_code.co_filename)[:-3]}.{f_.f_code.co_name}"
            self.inc(k_ + "_n"); self.inc(k_ + "_rays", len(reqs)); self.inc(k_ + "_ms", int(1000 * (time.time() - t0)))
        except Exception: pass
        return out
    @staticmethod
    def eye_ray(b, tx, ty, tz, short=1.0):
        """Ray from the bot's eye to a target eye point, stopped 'short' m before it (so the target's own body is not the hit)."""
        eye = (b["x"], b["y"] + EYE, b["z"]); dx, dy, dz = tx - eye[0], ty + EYE - eye[1], tz - eye[2]
        d = math.sqrt(dx*dx + dy*dy + dz*dz)
        if d <= short + 0.5: return None, d
        k = (d - short) / d; return (eye, (dx*k, dy*k, dz*k)), d
