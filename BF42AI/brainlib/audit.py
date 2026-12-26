"""v38 runtime auditor (user 02:03: an auditor that makes sure every part works). Checks invariants every tick; each violation type is
counted, its first LOG_N cases are logged as 'AUDIT <code> ...', and report() writes one 'AUDIT' summary line per run (kept in bf42runs.log).
Codes (each is a bug class seen this session):
  A1 Reload (ctlx slot 24) held > RELOAD_MAX_S              A2 bot in a brain plan but no ctl/mv sent for > CTL_LAPSE_S (native takes over)
  A3 plan state stuck (FMOVE > tmax+2 s, GREN > 5 s, HOLD > 10 s, MOVE > 25 s, HEAL > 30 s)
  A4 fight target dead for > 1 s                           A5 target on the bot's own team
  A6 brain loop > LOOP_MAX_S                               A7 FIGHT with a non-firearm (not knife/grenade) in hand > 3 s
  A8 Crouch/Lie override still non-zero after the bot was handed back (> 2 s)
  A9 FIGHT with the magazine unknown (no game count, no shot count) > 10 s
v38b bot-vs-bot checks (user 10:46: find bugs without the human involved; run with brainteam.txt 'both'):
  B1 'stare': FIGHT, target visible, no trigger press for > 4 s while not reloading / ducking / switching
  B2 trigger pressed >= 15 times since the last round left the magazine (game count known) - the DLL gate or the weapon blocks every shot
  B3 FMOVE/MOVE with throttle but < 0.3 m moved in 3 s (stuck)
  B4 FIGHT, target visible, yaw error > 60 deg for > 2 s (facing away)
  B5 item switch requested but not done after 3 s          B6 HEAL while its own eyes saw an enemy < 1 s ago"""
import time
from . import switches as _sw
RELOAD_MAX_S, CTL_LAPSE_S, LOOP_MAX_S, LOG_N = 6.0, 1.2, 0.4, 5
STUCK = {"GREN": 5.0, "HOLD": 10.0, "MOVE": 25.0, "HEAL": 30.0}
# s8t369 NODRIVESTUCK (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACTS [V bf42brain.log]: 'AUDIT B3 bot62 OBJ moved < 0.3 m in 3 s (objective The_Airfield)
# [nodrive] drv 8.7s ago' 13:37:43 - the airfield building walkers (nav3d DLL 'wp' follower, 65 N3FAIL) were never driven by the Mover, so move.py's stuck test
# (throttle + < 0.3 m in 1.5 s) never booked them in the stuck ledger (brainlib/stuckaudit.py). RULE [D] (switch nodrivestuck): a B3 window ([nodrive] or
# [nothr]: a FMOVE / MOVE / OBJ plan that moved < 0.3 m in 3 s with nobody driving / no throttle) books two stuck events (= its 3 s) at his spot in the
# ledger (ctx.stuckaudit), not for a man on a ship deck (no fixed spot) - counter selfaudit_nodrive. 0 = as before.
NODRIVE_STUCK_ON = _sw.flag("nodrivestuck", True)
# s8t500 RIDEWAIT. FACTS [V FH_Crete server round 04:22, crete1.log]: the ledger booked 37.2 % of the time on foot as stuck, 2292 events, of which 32 were men who pushed without moving; 1130 windows were men who waited for a Ju-52
# (crew.wet_hold: 21 of them in minute 1, 2 in minute 10; 49 landed by parachute). Their places took every trial of the self-audit (cells to avoid round the airfield), the map's real jams got none. RULE [D]: a man whom
# wet_hold held within the window (ctx.waiting) waits on purpose - no B3, no stuck event; the ledger drops what it had set where men wait (Ledger.waited). Counter selfaudit_ridewait. Switch ridewait
RIDEWAIT_ON = _sw.flag("ridewait", True)
# s8t509 AUDITTRUE. FACTS [V 10 Amiens server rounds, 45-50 logged cases per code]: A2 452 in all, 39 of 50 of them men waiting beside the road they had just cleared for a vehicle (yield_); A1 33 of 41 with a known weapon were rifles that take 7-10 s to load
# (limit 6 s for all); B1 23 of 45 had no sight of the target for 4 s, or were loading. RULE (switch audittrue): the limit of A1 is the weapon's own loading time + RELOAD_ADD_S; a man who made way needs no order; B1 counts from the moment he sees the target
AUDITTRUE_ON = _sw.flag("audittrue", True); RELOAD_ADD_S = 1.5

class Audit:
    def __init__(self, ctx, items, weapons, health, hits):
        self.ctx, self.items, self.weapons, self.health, self.hits = ctx, items, weapons, health, hits
        self.first = {}; self.n = {}; self.last_tick = None
    def _hit(self, code, key, msg, now, after=0.0):
        """violation 'code' for 'key' seen now; counted once per episode after it has lasted 'after' s."""
        k = (code, key); t0 = self.first.setdefault(k, now)
        if now - t0 < after or self.first.get((k, "done")): return
        self.first[(k, "done")] = True; self.n[code] = self.n.get(code, 0) + 1
        if self.n[code] <= LOG_N: self.ctx.log(f"AUDIT {code} {msg} (for {now - t0:.1f} s)")
    def _ok(self, code, key):
        k = (code, key); self.first.pop(k, None); self.first.pop((k, "done"), None)
    def _reload(self, i):
        try: return float((self.weapons.stats(i) or {}).get("reload") or 0.0)
        except Exception: return 0.0
    def tick(self, now):
        ctx = self.ctx
        if self.last_tick is not None and now - self.last_tick > LOOP_MAX_S:
            self.n["A6"] = self.n.get("A6", 0) + 1
            if self.n["A6"] <= LOG_N: ctx.log(f"AUDIT A6 brain loop took {now - self.last_tick:.2f} s")
        self.last_tick = now
        self._ph = not getattr(self, "_ph", False)   # v49u (t97m profile: audit 7% of the brain's time): the checks run every 2nd loop
        if not self._ph: return                        # (episodes are timed in seconds; the A6 loop-time check above runs every loop)
        self.tick_b(now)
        xs = getattr(ctx, "xs", {}); ctl_t = getattr(ctx, "ctl_t", {})
        for i, slots in xs.items():
            if str(slots.get(24, "0")) not in ("0", "0.0"): self._hit("A1", i, f"bot{i} Reload held", now, max(RELOAD_MAX_S, self._reload(i) + RELOAD_ADD_S) if AUDITTRUE_ON else RELOAD_MAX_S)
            else: self._ok("A1", i)
            posed = any(str(slots.get(s, "0")) not in ("0", "0.0") for s in (28, 29))
            if posed and i not in ctx.plan and i not in getattr(ctx, "pending", {}): self._hit("A8", i, f"bot{i} Crouch/Lie override left on after hand-back", now, 2.0)
            else: self._ok("A8", i)
        for i, pl in list(ctx.plan.items()):
            st = pl.get("state"); b = ctx.bots.get(i)
            last = ctl_t.get(i)
            ref = last[0] if last else pl.get("t0", now)   # v40h (a3: 'no ctl for 0.0 s' = a new plan before its first ctl in the same tick)
            if last and pl.get("t0") and pl["t0"] > ref: ref = pl["t0"]
            if b is not None and st in ("FIGHT", "FMOVE", "MOVE", "GREN", "HEAL", "OBJ", "OBJHOLD") and now - ref > CTL_LAPSE_S and not (AUDITTRUE_ON and pl.get("yield_")):
                self._hit("A2", i, f"bot{i} {st}: no ctl for {now - ref:.1f} s ({'never' if not last else 'since last'})", now)
            else: self._ok("A2", i)
            age = now - pl.get("t0", now) if pl.get("t0") else 0.0
            lim = (pl.get("tmax", 6.0) + 2.0) if st == "FMOVE" else STUCK.get(st)
            if lim and age > lim: self._hit("A3", (i, st, pl.get("t0")), f"bot{i} {st} for {age:.1f} s ({pl.get('why', '')})", now)
            if st == "FIGHT" and b is not None:
                tk = pl.get("cur_tb", b.get("tb") if b.get("tb") is not None else pl.get("tk"))   # v40l (a6: A4 read the stale fight-start target after a switch)
                if isinstance(tk, int) and self.health.dead(tk): self._hit("A4", i, f"bot{i} fights dead bot{tk}", now, 1.0)
                else: self._ok("A4", i)
                if isinstance(tk, int) and self.hits.team.get(tk) is not None and self.hits.team.get(tk) == self.hits.team.get(i):
                    self._hit("A5", (i, tk), f"bot{i} targets teammate bot{tk}", now)
                cur = self.weapons.template_of(i); w = self.weapons.db.get(cur or "")
                mi = self.weapons.melee_index(i)
                nonfire = cur is not None and not (isinstance(w, dict) and w.get("cells")) and not cur.startswith("Grenade") and not (mi is not None and mi == self.items.current(i))
                if nonfire: self._hit("A7", i, f"bot{i} FIGHT holding {cur}", now, 3.0)
                else: self._ok("A7", i)
                mg = self.weapons.mag_of(i); sc = getattr(getattr(self, "fighter", None), "shots", {}).get(i)
                if mg is None and not (sc and self.weapons.stats(i) and self.weapons.stats(i).get("mag")): self._hit("A9", i, f"bot{i} magazine unknown ({cur})", now, 10.0)
                else: self._ok("A9", i)
    def tick_b(self, now):
        ctx = self.ctx; perc = getattr(self, "perc", None)
        for i, pl in list(ctx.plan.items()):
            st = pl.get("state"); b = ctx.bots.get(i)
            if b is None: continue
            busy = ctx.rl_until.get(i, 0) > now or pl.get("ducked") or i in self.items.want
            vs_ = self.__dict__.setdefault("vis0", {})   # s8t509: since when he sees him without a break
            if st == "FIGHT" and pl.get("vis") and pl.get("nofire") != "novis" and not busy: vs_.setdefault(i, now)
            else: vs_.pop(i, None)
            if st == "FIGHT" and pl.get("vis") and not busy and now - (max(pl.get("t0", now), vs_.get(i, now)) if AUDITTRUE_ON else pl.get("t0", now)) > 4.0:
                if now - pl.get("fire_t", pl.get("t0", now)) > 4.0: self._hit("B1", i, f"bot{i} sees target {b.get('tb')} but no trigger press (err {pl.get('err', 0):+.0f}, item {self.weapons.template_of(i)}, last no-fire reason {pl.get('nofire')}, reasons since last press {pl.get('nfc')})", now)
                else: self._ok("B1", i)
            else: self._ok("B1", i)
            if st == "FIGHT" and pl.get("pulses_nr", 0) >= 15 and self.weapons.mag_of(i) not in (None, "0", "?"):
                self._hit("B2", i, f"bot{i} {pl['pulses_nr']} presses, no round fired (mag {self.weapons.mag_of(i)}, {self.weapons.template_of(i)})", now)
            else: self._ok("B2", i)
            if st == "FIGHT" and pl.get("vis") and abs(pl.get("err", 0)) > 60: self._hit("B4", i, f"bot{i} target visible but yaw err {pl.get('err', 0):+.0f}", now, 2.0)
            else: self._ok("B4", i)
            if st in ("FMOVE", "MOVE", "OBJ"):   # v41: objective travel audited too
                h = self.__dict__.setdefault("mvpos", {}).get(i)
                if h is None or h[2] != pl.get("t0"): self.mvpos[i] = (now, (b["x"], b["z"]), pl.get("t0"), pl.get("nthr", 0))
                elif now - h[0] >= 3.0:
                    self.ctx.inc(f"mvwin_{st}")   # v41: denominator - 3 s movement windows per state (B3 rate = b3win / mvwin)
                    if ((b["x"] - h[1][0]) ** 2 + (b["z"] - h[1][1]) ** 2) ** 0.5 < 0.3:
                        self.ctx.inc(f"b3win_{st}")
                        mv_ = getattr(self.ctx, "mover", None); ld = mv_.lastdrv.get(i) if mv_ else None
                        tg = pl.get("target")   # v41v: why no movement (driven? throttle? target distance? pose?)
                        why = (f"drv {'%.1fs ago' % (now - ld[0]) if ld else 'never'} n {pl.get('n')} nthr {pl.get('nthr')} dlast {pl.get('dlast')} "
                               f"pose {b.get('pose')} tgt {'-' if not tg else '%.1f,%.1f' % tg} unstick {bool(pl.get('unstick'))}")
                        dthr = pl.get("nthr", 0) - (h[3] if len(h) > 3 else 0)
                        kind = "nodrive" if not ld or now - ld[0] > 1.0 else ("nothr" if dthr <= 0 else "push")
                        if RIDEWAIT_ON and kind != "push" and now - (getattr(self.ctx, "waiting", None) or {}).get(i, -1e9) <= 3.0: kind = "ridewait"
                        self.ctx.inc(f"b3kind_{st}_{kind}")
                        sa_ = getattr(self.ctx, "stuckaudit", None)
                        if kind != "ridewait": self._hit("B3", (i, pl.get("t0")), f"bot{i} {st} moved < 0.3 m in 3 s ({pl.get('why', '')}) [{kind}] {why}", now)
                        else:
                            self.ctx.inc("selfaudit_ridewait")
                            if sa_ is not None and b.get("x") is not None and hasattr(sa_, "waited"): sa_.waited(b)
                        if NODRIVE_STUCK_ON and kind in ("nodrive", "nothr") and sa_ is not None and b.get("x") is not None and b.get("veh") in (None, "0x00000000", "0"):   # s8t369 NODRIVESTUCK
                            nv_ = getattr(getattr(self.ctx, "naval", None), "on_ship", None)
                            if not (nv_ is not None and nv_(b) is not None):
                                try: sa_.stuck(i, b, pl, now); sa_.stuck(i, b, pl, now); self.ctx.inc("selfaudit_nodrive")
                                except Exception: self.ctx.inc("selfaudit_exc")
                    self.mvpos[i] = (now, (b["x"], b["z"]), pl.get("t0"), pl.get("nthr", 0))
            if st == "HEAL" and perc is not None:
                sv = perc.seen.get(i)
                if sv and now - sv[1] < 1.0: self._hit("B6", (i, pl.get("t0")), f"bot{i} healing while it sees {sv[0]}", now)
        for i, w in list(self.items.want.items()):
            b = self.ctx.bots.get(i)
            if not b or b.get("kind") != 2 or self.items.current(i) is None:self.__dict__.get("want_t", {}).pop((i, w[0]), None); continue   # a13: dead/vehicle bots can't switch (3/5 B5 were VANISH)
            t0 =self.__dict__.setdefault("want_t", {}).setdefault((i, w[0]), now)
            if now - t0 > 3.0: self._hit("B5", (i, w[0], t0), f"bot{i} item {w[0]} not selected after 3 s (holding {self.items.current_name(i)})", now)
        for k in [k for k in self.__dict__.get("want_t", {}) if k[0] not in self.items.want or self.items.want[k[0]][0] != k[1]]: self.want_t.pop(k)
    def summary(self):
        return "AUDIT " + (" ".join(f"{k}={v}" for k, v in sorted(self.n.items())) or "clean")
