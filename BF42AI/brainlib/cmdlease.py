"""s8t479 COMMAND LEASE CHECK (USER 2026-12-20 'work through all six', item 6): one owner per bot per tick - who else is steering him?

FACTS [V memory / HANDOFF]: several old bugs were two modules driving one bot in the same tick - the post-loop objective sweep re-stepping a bot
another module had stepped (s8t282: froze the ladder top walk), a nav3d session stepped by the OBJ branch AND bld_rescue (s8t336), a gun-field seat
taking over a BOARD plan (s8t351). Each was found by hand from its effect.
RULE [D] (switch lease, default 1 = log only, nothing blocked): ctx.send is wrapped; for the movement commands (MOVE_CMDS) the sending module is the
first caller outside core.py / move.py (module:function that DECIDED; move.py's own function is kept as detail). Two different deciding functions (also two in bf42brain.py: the s8t282 sweep was one)
sending different REAL moves (_steer: holds / releases / clears are not counted) to one bot inside one brain loop -> counter lease_conflict, 'LEASE botN A then B: <cmd A> | <cmd B>' (the
first LOG_PER_PAIR per module pair per round) and 'LEASESUM' at the round end (pairs by count). The later command is the one the game keeps.
0 = ctx.send untouched (as before)."""
import collections, os, sys
try:
    from . import switches as _sw480
    LEASECHAN_ON = _sw480.flag("leasechan", True)
except Exception: LEASECHAN_ON = True

MOVE_CMDS = ("ctl", "mv", "wp", "fly", "jump", "ddrv")   # [D] commands that move a bot (aim / use / seat / ctlx slots are not movement)


def _steer(k):
    """[V REFERENCE 4.2] a REAL move: ctl i thr look ms with thr or look != 0 and ms > 0; wp i ms .. with ms > 0; mv i x z speed ms with speed
    and ms != 0. Holds / releases / clears (ctl i 0 0 400, wp i 0 0) are housekeeping - the s8t479 sim showed the main tick clearing 'wp'
    after every module's hold, ~all of the first LEASE lines - not counted."""
    try:
        f = [float(x) for x in k[2:6]]
        if k[0] == "ctl": return len(f) >= 3 and f[2] > 0 and (f[0] != 0 or f[1] != 0)
        if k[0] == "wp": return bool(f) and f[0] > 0
        if k[0] == "mv": return len(f) >= 4 and f[2] != 0 and f[3] > 0
    except ValueError: return True
    return True
def _chan(k):
    """s8t480 LEASECHAN: what a real move writes. [V REFERENCE 4.2 + bf42ai.c input path] 'ctl i thr look ms' sets extThr AND extLook (a later
    ctl overwrites both); 'mv' is the omni move: slot 3 = mvThr(k, extThr) / slot 0 = mvStr(k, 0) follow the mv target, the look stays
    extLook. So mv + a ctl with thr 0 = legs by mv, head by ctl - two inputs, not two owners. SECOND SOAK FACT: 'bf42brain:_look_threat +
    bf42brain:underfire_step' 30075 / 59392 / 41905 / 37228 and 'fight:open_move + fight:engage' 2764-12010 per round were exactly that (by
    design: bf42brain.py v59z91b 'mv is an omni move, the look is its own command'). -> 'M' mv, 'C' / 'CT' ctl (T = throttle), 'X' the rest"""
    try:
        if k[0] == "mv": return "M"
        if k[0] == "ctl": return "CT" if float(k[2]) != 0 else "C"
    except (ValueError, IndexError): pass
    return "X"


def _clash(a, b):
    """two real moves from two modules in one loop that fight over one input"""
    if "X" in (a, b) or a[0] == b[0]: return True
    return "T" in a + b   # mv beside a ctl: only when the ctl drives the legs too


SKIP_FILES = ("core.py", "move.py", "cmdlease.py")
WRAP_NAMES = ("w_",)   # s8t480: bf42brain._slowcall_wrap's timing wrapper - the caller is the frame above it
LOG_PER_PAIR = 3   # [D]


_FN = {}   # s8t506: file path -> its short name (os.path.basename for every command sent was 1 % of the brain's time)
def _decider(depth_max=8):
    f = sys._getframe(2); inner = None
    for _ in range(depth_max):
        if f is None: break
        p_ = f.f_code.co_filename; fn = _FN.get(p_)
        if fn is None: fn = _FN[p_] = os.path.basename(p_)
        if fn in SKIP_FILES or (LEASECHAN_ON and f.f_code.co_name in WRAP_NAMES and fn == "bf42brain.py"):
            if inner is None and fn == "move.py": inner = f.f_code.co_name
            f = f.f_back; continue
        return f"{fn[:-3]}:{f.f_code.co_name}" + (f"/{inner}" if inner else "")
    return "?"


class Lease:
    def __init__(self, ctx):
        self.ctx = ctx; self.last = {}; self.pairs = collections.Counter(); self.said = collections.Counter()
        self.orig = ctx.send; ctx.send = self.send

    def _loop(self):
        st = self.ctx.stats; return st.get("t_loops", 0), getattr(self.ctx, "s_seq", 0)

    def send(self, cmd):
        try:
            k = cmd.split()
            if k and k[0] in MOVE_CMDS and len(k) > 1 and k[1].lstrip("-").isdigit() and _steer(k):
                i = int(k[1]); who = _decider(); lp = self._loop(); p = self.last.get(i)
                ch_ = _chan(k) if LEASECHAN_ON else "X"
                if p is not None and p[0] == lp and p[1].split("/")[0] != who.split("/")[0] and p[2] != cmd and _clash(p[3], ch_):
                    pair = (p[1].split("/")[0], who.split("/")[0]); self.pairs[pair] += 1; self.ctx.inc("lease_conflict")
                    if self.said[pair] < LOG_PER_PAIR:
                        self.said[pair] += 1; self.ctx.log(f"LEASE bot{i} {p[1]} then {who}: {p[2][:60]} | {cmd[:60]}")
                self.last[i] = (lp, who, cmd, ch_)
        except Exception: self.ctx.inc("lease_exc")
        return self.orig(cmd)

    def round_end(self, now, why="round"):
        top = self.pairs.most_common(10)
        self.ctx.log(f"LEASESUM {why}: " + (", ".join(f"{a} + {b} {n}" for (a, b), n in top) or "no bot steered by two modules in one loop"))
        self.pairs = collections.Counter(); self.said = collections.Counter()
