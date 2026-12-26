"""s8t479 ASSUMPTION CHECKS (USER 2026-12-20 'work through all six', item 3): the facts the code relies on, checked live every round.

FACTS [V HANDOFF s8t466-s8t478]: a big share of the bugs were a 'fact' that is not always true - the driver row's heading is the hull's (it is
the TURRET's in the M19 / SdKfz222 / Sherman 105: s8t477), one player = one brain row (the DLL put one player on two rows flying one B26: s8t478),
an object id is one vehicle (the game reuses a dead Puma's object for a new M10: s8t475), an unarmed pilot seat = a transport (FH Jumplight:
s8t467). Each was found after a user saw its effect. Nothing checked them.

RULE [D] (switch assume, default 1 = log only, nothing steered): every CHECK_S:
  heading   a driven land vehicle moving >= MOVE_MS whose STEERING heading (vehicles.hull_hd = what crew.drive steers by) is 45-135 deg off its
            travel 3 checks in a row -> 'ASSUME heading <template>' (once per template per round)
  rowdup    two bot rows with the same player id / soldier object 2 checks in a row -> 'ASSUME rowdup'
  drivedup  two bot rows whose B 25 (= the vehicle root only in the driver seat) name the same vehicle -> 'ASSUME drivedup'
  reuse     a vehicle root whose template changed -> 'ASSUME reuse' (the game reuses objects - knowledge keyed by id goes stale)
  teamflip  a living bot (same soldier object) whose team changed -> 'ASSUME teamflip'
Counters assume_<name> (PEEKDBG prefix assume_), lines capped per round. The per-mod data side (role census) is tools/rolecensus.py."""
import math

CHECK_S = 2.0      # [D]
FLIP_S = 6.0       # [D] s8t490: a changed side must hold this long to be reported. s8t509: the code measured how long the OLD side had held. FACT [V w546-w552]: every teamflip / rowdup of 5 rounds fell into the first 1-4 s
#                    after a spawn wave (each 20 s): a dead man's row shows the soldier object the game has given to someone else until the DLL links the row anew -> both checks wait FLIP_S; shorter ones only count (assume_row_brief)
MOVE_MS = 2.5      # [D] travel heading trusted from this speed
SIDE_LO, SIDE_HI = 45.0, 135.0   # [D] neither forward nor reverse
STRIKES = 3        # [D]
LOG_CAP = 40       # [D] ASSUME lines per round


def _ad(a, b): return (a - b + 180.0) % 360.0 - 180.0
# s8t480 SECOND SOAK: 'heading' fired on pivots and hard turns (12:01:25-31 bot35 Sherman105mm B-hd 117 -> -159 in 6 s while it started, 'ASSUME
# heading ... 126 deg'; PantherG 95 -> 159 in 5 s at 12 m/s, '73 deg') - the travel over the 2-4 s window follows the turn. NOW: a turn of more
# than TURN_MAX between the samples is skipped (counter assume_heading_turn), else the mean heading is compared. 'reuse' (31 in 2 rounds) is
# handled since vehicles.VEHREUSE (s8t475) + crew.VSREUSE (s8t480): counted assume_reuse_handled, no line. Switch headturn (0 = as before).
from . import switches as _sw480
HEADTURN_ON = _sw480.flag("headturn", True)
HANDLED_REUSE = HEADTURN_ON
TURN_MAX = 25.0   # [D]
def _reuse_handled():
    try:
        from . import vehicles as _v, crew as _c
        return bool(getattr(_v, "VEHREUSE_ON", False) and getattr(_c, "VSREUSE_ON", False))
    except Exception: return False


class Assume:
    def __init__(self, ctx, crew=None):
        self.ctx, self.crew = ctx, crew; self.t = -1e9; self.vpos = {}; self.vhd = {}; self.strike = {}; self.said = set(); self.dup = {}; self.vname = {}; self.team = {}; self.flip = {}

    def _say(self, key, msg, name):
        ctx = self.ctx; ctx.inc(f"assume_{name}")
        if key in self.said or ctx.rn("assume_log") >= LOG_CAP: return
        self.said.add(key); ctx.inc("assume_log"); ctx.log(f"ASSUME {name} {msg}")

    def tick(self, now):
        ctx = self.ctx
        if getattr(ctx, "frozen", False) or now - self.t < CHECK_S: return
        self.t = now
        try: from brainlib.core import person_row
        except Exception: person_row = lambda i, b=None: False
        bots = {i: b for i, b in ctx.bots.items() if not person_row(i, b)}
        # rowdup / drivedup / teamflip
        by_pid, by_sol, by_drv = {}, {}, {}
        for i, b in bots.items():
            if b.get("dying") == 1: continue
            if b.get("pid") not in (None, -1): by_pid.setdefault(b["pid"], []).append(i)
            if b.get("sol") not in (None, "0", "0x00000000", "-"): by_sol.setdefault(b["sol"], []).append(i)
            if b.get("veh") not in (None, "0", "0x00000000", "-"): by_drv.setdefault(b["veh"], []).append(i)
            t0 = self.team.get(i)
            if t0 is not None and t0[0] == b.get("sol") and b.get("team") is not None and t0[1] is not None and t0[1] != b["team"]:
                f_ = self.flip.get(i)
                if f_ is None or f_[0] != (b.get("sol"), b["team"]): self.flip[i] = f_ = ((b.get("sol"), b["team"]), now); self.ctx.inc("assume_row_brief")
                if now - f_[1] < FLIP_S: continue   # s8t490: a new soldier on a dead one's address shows the other side for a while (soak 12-21: 5 of 5 reports; the brain drops such targets)
                self._say(("teamflip", i, b.get("sol")), f"bot{i} soldier {b.get('sol')} team {t0[1]} -> {b['team']} while alive", "teamflip")
            self.team[i] = (b.get("sol"), b.get("team"), now); self.flip.pop(i, None)
        dup_now = set()
        for nm, m in (("pid", by_pid), ("sol", by_sol)):
            for k, rows in m.items():
                if len(rows) > 1: dup_now.add((nm, k, tuple(sorted(rows))))
        for d in dup_now:
            if d not in self.dup: self.ctx.inc("assume_row_brief")
            if now - self.dup.get(d, now) >= FLIP_S: self._say(("rowdup",) + d, f"{d[0]} {d[1]} on rows {','.join('bot%d' % r for r in d[2])} (one player = one row broken)", "rowdup")
        self.dup = {d: self.dup.get(d, now) for d in dup_now}
        for root, rows in by_drv.items():
            if len(rows) > 1:
                v = (getattr(getattr(self.crew, "veh", None), "v", {}) or {}).get(root) if self.crew is not None else None
                if v is not None and v.get("root") == root:
                    self._say(("drivedup", root, tuple(sorted(rows))), f"vehicle {root} {v.get('name')} driven by {','.join('bot%d' % r for r in sorted(rows))}", "drivedup")
        # reuse + heading
        vv = (getattr(getattr(self.crew, "veh", None), "v", {}) or {}) if self.crew is not None else {}
        try: from brainlib.vehicles import hull_hd
        except Exception: hull_hd = None
        for root, v in list(vv.items()):
            nm = v.get("name")
            if nm and root in self.vname and self.vname[root] != nm:
                if HANDLED_REUSE and _reuse_handled(): self.ctx.inc("assume_reuse_handled")   # s8t480: vehicles.VEHREUSE + crew.VSREUSE start such a root again
                else: self._say(("reuse", root, self.vname[root], nm), f"object {root} was {self.vname[root]}, is now {nm} (knowledge kept by id goes stale)", "reuse")
            if nm: self.vname[root] = nm
            if hull_hd is None or v.get("x") is None: continue
            p = self.vpos.get(root); self.vpos[root] = (now, v["x"], v["z"])
            if p is None or now - p[0] > 4.0: continue
            dx, dz = v["x"] - p[1], v["z"] - p[2]; sp = math.hypot(dx, dz) / max(0.1, now - p[0])
            if sp < MOVE_MS: self.strike.pop(root, None); continue
            try:
                d = self.crew.driver_of(v); r = self.crew.role(v)
            except Exception: continue
            if d is None or r not in ("jeep", "apc", "arty", "tank", "td"): continue
            b = bots.get(d)
            try: sh = hull_hd(b, v, now, ctx)
            except Exception: sh = None
            if sh is None: continue
            tw_ = 0.0; ph_ = self.vhd.get(root); self.vhd[root] = (now, sh)
            if HEADTURN_ON and (ph_ is None or now - ph_[0] > 4.0): self.strike.pop(root, None); continue   # s8t509: it stood until now, its turn since then is not known [V w552-w554: 1-2 lines a round, the drive logs show no such heading]
            if HEADTURN_ON:   # s8t480: the travel over the window is the mean of the two headings; a hard turn is no fact
                tw_ = _ad(sh, ph_[1])
                if abs(tw_) > TURN_MAX: self.ctx.inc("assume_heading_turn"); self.strike.pop(root, None); continue
                sh = ph_[1] + tw_ / 2.0
            off = abs(_ad(sh, math.degrees(math.atan2(dx, dz))))
            if SIDE_LO <= off <= SIDE_HI:
                n = self.strike[root] = self.strike.get(root, 0) + 1
                if n >= STRIKES: self._say(("heading", nm), f"{nm} (role {r}) steering heading {off:.0f} deg off its travel at {sp:.1f} m/s - the code's heading is not the hull's | bot{d} ({p[1]:.1f},{p[2]:.1f}) -> ({v['x']:.1f},{v['z']:.1f}) in {now - p[0]:.1f} s, heading {sh:.0f}, turn {tw_:+.0f}, bot row {b.get('hd') if b else None}, hull axis ({v.get('fx')},{v.get('fz')})", "heading")
            else: self.strike.pop(root, None)
        for root in [r for r in self.vpos if r not in vv]: self.vpos.pop(root, None); self.strike.pop(root, None); self.vhd.pop(root, None)

    def round_end(self, now, why="round"):
        st = self.ctx.stats; self.ctx.log("ASSUMESUM " + why + ": " + (" ".join(f"{k[7:]}={self.ctx.rn(k)}" for k in sorted(st) if k.startswith("assume_") and k != "assume_log" and self.ctx.rn(k)) or "no assumption broken"))
        self.said = set()
