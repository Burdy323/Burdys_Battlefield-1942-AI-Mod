"""v29: medics heal themselves and allies (user rule 2026-10-26: 'medics have MEDKITS (MedPack) - heal self and allies').
Facts (static, BF1942.exe, 2026-10-27; game files Objects.rfa):
  - The game finds the healing item BY TEMPLATE NAME: 0x4F6060.. looks up "Detonator"/"MedPack"/"RepairPack" and stores their type ids
    in the soldier template (+0x358 / +0x35C / +0x360). So 'the item named MedPack' is the game's own rule, not a guess from a class name.
  - Soldier input event 6 (= Fire, input slot 8) in 0x4F8C40: current item type == [tpl+0x35C] and item ammo > [item tpl+0x3A8]
    -> 0x4F87B0 (heal). Heal = area query around the medic with radius [soldier tpl+0x3AC]; the FIRST other soldier (same template
    type) within that radius whose armor component (key 0xC4A4) has current < max gets vt[0xD0](-[tpl+0x390]); if none, the medic
    itself (current < max) gets vt[0xD0](-[tpl+0x394]). Enemies cannot be healed (user, 2026-10-27 13:31) - so enemies
    inside the radius do not block healing; only same-team bots (hits.team) are counted as targets.
  - CommonSoldierData.inc: healDistance 10.0, healFactor 0.25, selfHealFactor 0.15 (which offset holds which: +0x3AC radius is
    VERIFIED by the code (query radius + distance test); +0x390 ally / +0x394 self follow from the code order - values read live below).
  - MedPack AI template: maxRange 2.5, weaponFire PIFire, itemIndex 5. MedPack: magType 1 ('healing type'), magSize 1800, roundOfFire 10.
UNKNOWN (measured by this module): how often event 6 is raised while Fire is held vs pulsed, i.e. the real heal rate.
  -> sessions alternate HOLD / PULSE and log measured HP/s per target."""
import math, struct, time
from .core import CTL_MS

MIN_DEFICIT = 3.0      # DESIGN CHOICE (v29, tunable): start healing only when someone lacks >= 3 HP (10 % of a soldier's 30)
RADIUS_MARGIN = 1.0    # DESIGN CHOICE: stay 1 m inside the game's heal radius (positions are the bots' position points)
HEAL_MAX_S = 20.0      # DESIGN CHOICE: one session at most 20 s (then hand back; a new session may start)
NO_GAIN_S = 6.0        # DESIGN CHOICE: end the session if no tracked target gained HP for 6 s after the MedPack is in hand
SWITCH_MAX_S = 6.0     # item switches took ~5-7 presses (HANDOFF v23) - give up after 6 s
URGENT_FRAC = 0.5     # DESIGN CHOICE (v29b, user 13:38): during a fight from cover, heal only when someone in reach is below 50 %
HIT_ABORT_HP = 1.0     # medic lost >= 1 HP during a heal = he is under fire (the threat can hit him) -> back to the gun at once
POSE_RESEND_S = 1.0    # item presses clear the ctlx overrides (items._clear) -> re-send the cover pose while healing in cover
POSE_SLOTS = {"stand": (0, 0), "crouch": (1, 0), "prone": (0, 1)}   # same as fight.py (Crouch slot 29, Lie slot 28)
NO_GAIN_BAN_S = 20.0  # DESIGN CHOICE (v29c): after a 'no HP gain' session, skip that target for this medic for 20 s (run 13:52:
                      # bot14 tried bot60 twice, 0 HP each - the game heals the FIRST hurt soldier in its own list, maybe another one)
HIT_COOLDOWN_S = 10.0  # DESIGN CHOICE (v30b, user 14:35: medic looped MedPack <-> gun after being shot): after a hit-abort, no new heal
                       # for 10 s and never while the medic's own HP keeps dropping (being shot = fight, not heal)
MEDPACK = "MedPack"    # template name the game itself uses (see above)
# s8t364 MEDEAGER (USER 2026-12-07 Wake test: 'Medics should also be more eager to heal themselves and their teammates'). FACTS [V logs/bf42brain_
#   20261207_221658_prev.log.gz, Wake 23.9 min]: heal sessions=118 (39 with the medic himself among the targets), 54 ended 'targets at full health' - a heal that
#   starts works; HEALGO 151 starts, 76 'aborted: sees N' (healgo_abort_seen), 49 reached; HEAL sessions ended 'aborted: sees N' 20+ times (the
#   log line stops at 20, heal_abort_seen). Every enemy in sight ends both, at any range: of the 7 aborts whose enemy distance the bot logged within
#   8 s, 4 were 82-125 m away ('HEALGO bot27 aborted: sees 46' 21:55:14 -> 'FLANKDECIDE bot27 ... (d 83 m' 21:55:14). A medic heals / walks to a
#   patient only when not seeing an enemy, the walk reaches 25 m (MEDSEEK_M; starts logged up to 'at 25.0 m' 21:54:33), and in a fight's cover
#   phase he heals only someone below URGENT_FRAC 50 %.
# RULES [D] (switch medeager; 0 = as before): (1) a heal / heal walk starts and goes on while the enemy in sight is at least REPAIR_ENEMY_M (40 m,
#   the v53l repair rule) away and the medic is in no danger (bf42brain _med_far = repair_ok); (2) the heal walk reaches SEEK_EAGER_M; (3) in a fight's
#   cover phase he heals when someone in reach (himself included) is below URGENT_EAGER_FRAC.
SEEK_EAGER_M, URGENT_EAGER_FRAC = 40.0, 0.70
try:
    from . import switches as _swmed
    MED_EAGER_ON = _swmed.flag("medeager", True)
except Exception: MED_EAGER_ON = True
# s8t367 MEDMOVE (USER 2026-12-08 Wake test: 'When bots are healing, they can move, and honestly they should unless they're in cover or following
# another unit they're healing'). FACTS [V code]: a HEAL session stood still for up to HEAL_MAX_S 20 s (ctl with Fire only, no 'mv'); the game
# heals within healDistance (10 m, tpl +0x3AC read live) of the medic, so a moving medic still heals whoever stays inside it. RULE [D] (switch
# medmove): a heal that does not come from a fight's cover phase (resume None, standing): (1) another patient in the session farther than
# MOVE_FOLLOW_M -> the medic walks after him (to MOVE_FOLLOW_M short of him); (2) else (alone or the patients close) he weaves in MOVE_LEG_M legs
# across the line to his threat / his heading, a new leg every MOVE_LEG_S; never on a ship / over water / into a wall cell or a crowd (no move
# then). A medic in cover (healing from a fight's cover pose) stays. 0 = as before
MOVE_FOLLOW_M, MOVE_LEG_M, MOVE_LEG_S, MOVE_STEP_M = 3.0, 2.5, 1.5, 0.5
try: MED_MOVE_ON = _swmed.flag("medmove", True)
except Exception: MED_MOVE_ON = True
# s8t367 MEDWALK (USER 2026-12-08: 'medics who are healing themselves should also continue towards their waypoint without stopping to heal themselves
# (unless they have a reason to stop such as taking cover)'). FACTS [V code]: bf42brain starts a HEAL plan from travel (idle52: OBJ / OBJHOLD / HOLD)
# whenever wants() lists anyone, the medic himself alone included - the HEAL plan replaces the OBJ plan and stands up to HEAL_MAX_S; the heal is
# Fire with the MedPack in hand (0x4F87B0, header) and the walk code sends 'ctl i thr look ms' every walking tick (move.py: wp follower / mv drive /
# ctl turn), whose Fire is 0. RULE [D] (switch medwalk): a self-only heal (wants() == [the medic]) of a medic in OBJ on foot (no building walk /
# climb / swim exit / seat) keeps the OBJ plan: walk_tick selects the MedPack while he walks, then core.Ctx.send adds Fire to his walk ctl
# (ctx.fire_ovl); a tick with no walk ctl (waiting) heals standing; it ends on a plan change (cover, fight, boarding ...), a hit, full health,
# HEAL_MAX_S, NO_GAIN_S, and switches back to the previous item. Heals of teammates keep the HEAL plan (medmove). 0 = as before
try: MED_WALK_ON = _swmed.flag("medwalk", True)
except Exception: MED_WALK_ON = True
# s8t498 MEDWALKKEEP. FACTS [V Kharkov 12-22 02:29 / Bocage 01:41, scratch medw.py]: 19 of 34 walking self-heals ended 'MedPack taken out of his hands' within 0.5-2 s and healed nothing (bot53 02:33:54-02:34:00: five in a row);
# fight.at_hold - asked every tick about a REMEMBERED target of a man who sees nobody - put the rifle back (its v29c rule 'not a firearm -> firearm'). RULE [D] (switch medwalkkeep): the main loop stamps 'keep' while the
# walking healer sees no enemy (or only a far one); at_hold leaves the MedPack alone then (True = no fight this tick). An enemy in sight: no stamp, the rifle comes back as before. Counter medwalk_pack_kept. 0 = as before
try: MEDWALKKEEP_ON = _swmed.flag("medwalkkeep", True)
except Exception: MEDWALKKEEP_ON = True
KEEP_S = 0.5   # [D] a stamp is good for that long (a slow brain cycle)
WALK_RESEL_MAX = 2   # [D] the walk code / an item rule took the MedPack out of his hands more often -> the walking heal ends
WALK_STAND_S = 0.6   # [D] review: his last ctl older than this (no walk ctl last tick = he waits) -> walk_tick sends a standing heal ctl
# s8t368 HEALWET (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log]: 'HEALGO bot21 -> hurt teammate bot51 12.4/30 at 12.6-13.8 m' six times
# 01:32:26-01:32:33, never reached; bot51 'HAZARD 55 s in deep water' 01:32:44, bot21 'SWIM ... in the water' 01:32:30; bot29 started the same target
# 01:32:47. RULE [D] (switch healwet): seek() skips a patient who is swimming (nav.swimming) and returns nothing while the medic swims (counter
# heal_wet_skip); a heal walk to a patient started or ended without reaching him within HEAL_RETRY_S is not started again (counter heal_retry_cool).
# 0 = as before.
try: HEAL_WET_ON = _swmed.flag("healwet", True)
except Exception: HEAL_WET_ON = True
HEAL_RETRY_S = 15.0
# s8t368 MEDICCALL (same test). FACTS [V log 01:32:09]: 'RADIO HUMAN says MEDIC (40, local)', cmd_player_medic=1 / cmd_player_ignored=3, no answer, no
# HEALGO to the player; [V code] cmdsupport._human_cmd has no 'medic' branch. RULE [D] (switch mediccall, rule in cmdsupport): the nearest own medic bot
# on foot within MEDIC_CALL_M walks to the player (HEALGO, tj 'H' = ctx.human_pos) and heals with the MedPack for PLAYER_HEAL_S once within his heal
# radius (the player's health is not read: no gain test, no ban); answers roger / negative. 0 = as before (ignored).
PLAYER_HEAL_S = 12.0
def walk_ok(nav, x0, z0, x1, z1):
    """s8t367: straight walk (x0,z0)->(x1,z1) stays on open dry walking-map cells (nav.grid 0, not wet / deep water); False when unknown"""
    if nav is None or getattr(nav, "grid", None) is None: return False
    n = max(1, int(math.hypot(x1 - x0, z1 - z0) / MOVE_STEP_M))
    for s in range(n + 1):
        x = x0 + (x1 - x0) * s / n; z = z0 + (z1 - z0) * s / n; k = nav._k(x, z)
        if k is None or nav.grid[k] or nav.is_wet(x, z): return False
    return True

from . import switches as _sw506m
MEDSEAT_ON = _sw506m.flag("medseat", True)   # s8t506: rule at Medic._seated


class Medic:
    def __init__(self, ctx, items, health, hits):
        self.ctx, self.items, self.health, self.hits = ctx, items, health, hits
        self.tpl = {}          # soldier template address -> (healFactor@0x390, selfHealFactor@0x394, healDistance@0x3AC)
        self._asked = {}       # body -> time a template read was asked
        self.session = 0
        self.body_tpl = {}     # body -> soldier template ([body+0x4C])
        self.ban = {}          # (medic, target) -> time until which the target is skipped
        self.hit_t = {}        # medic -> time of the last hit-abort / own HP drop seen
        self.last_end = {}     # v33d: medic -> time its last heal session ended
        self.last_hp = {}      # medic -> last own HP reading (to notice being shot outside a heal)
        self.wh = {}           # s8t367 medwalk: medic -> his walking self-heal session
        ctx.on("peek d", self._peek)
    # ---- facts read live ----
    def _peek(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        tag = p[1][1:]; raw = bytes.fromhex(p[3])
        if tag.startswith("b"):                                  # [body+0x4C] -> soldier template
            tpl = struct.unpack_from("<I", raw, 0)[0]
            if tpl: self.body_tpl[int(tag[1:], 16)] = tpl
            if tpl and tpl not in self.tpl: self.ctx.send(f"peek dt{tpl:x} {tpl + 0x390:#x} 0x20")
        elif tag.startswith("t"):
            tpl = int(tag[1:], 16); f = struct.unpack_from("<8f", raw, 0)
            self.tpl[tpl] = (f[0], f[1], f[7])
            self.ctx.log(f"MEDIC template {tpl:#x}: +0x390={f[0]:.3f} +0x394={f[1]:.3f} +0x3AC={f[7]:.2f} (expected healFactor 0.25 / selfHealFactor 0.15 / healDistance 10 from CommonSoldierData.inc)")
    def radius(self, body):
        """Heal radius for this medic's soldier template, or None until read (no guessing)."""
        v = self.tpl.get(self.body_tpl.get(body))
        if v: return v[2] if 0.5 < v[2] < 100 else None       # implausible value -> no healing (reported in the log)
        now = time.time()
        if now - self._asked.get(body, 0) > 5.0:
            self._asked[body] = now; self.ctx.send(f"peek db{body:x} {body + 0x4C:#x} 4")
        return None
    # ---- decisions ----
    def medpack_index(self, i):
        for ix, nm in self.items.by_index(i).items():
            if nm == MEDPACK: return ix
        return None
    def _hurt(self, j):
        h = self.health.hp.get(j)
        return h is not None and h[1] - h[0] >= MIN_DEFICIT and h[0] > 0
    def wants(self, i, b, now, urgent=False):
        """-> list of bots (incl. i) this medic should heal now, or None. Only bots with known health and team count.
        urgent=True (mid-fight): only if at least one of them is below URGENT_FRAC of max."""
        mi = self.medpack_index(i); inv = self.items.inv.get(i)
        h = self.health.hp.get(i)
        if h:                                                    # v30b: own HP dropped since the last check = under fire
            if h[0] < self.last_hp.get(i, h[0]) - 0.5: self.hit_t[i] = now
            self.last_hp[i] = h[0]
        if now - self.hit_t.get(i, -1e9) < HIT_COOLDOWN_S: return None
        if mi is None or not inv or i not in self.health.hp or self.health.hp[i][0] <= 0: return None
        r = self.radius(inv["body"])
        if r is None: return None
        team = self.hits.team.get(i); r_use = max(1.0, r - RADIUS_MARGIN); tg = []
        for j, o in self.ctx.bots.items():
            if j == i or o["kind"] != 2: continue
            d = math.dist((b["x"], b["y"], b["z"]), (o["x"], o["y"], o["z"]))
            if d > r_use: continue
            tj = self.hits.team.get(j)
            if tj is None or team is None or tj != team: continue   # only known teammates are targets (enemies cannot be healed - user)
            if self._hurt(j) and self.ban.get((i, j), 0) < now and not self._seated(j, o): tg.append(j)
        if self._hurt(i) and self.ban.get((i, i), 0) < now: tg.append(i)
        uf_ = URGENT_EAGER_FRAC if MED_EAGER_ON else URGENT_FRAC   # s8t364 medeager
        if urgent and not any(self.health.hp[j][0] < uf_ * self.health.hp[j][1] for j in tg): return None
        return tg or None
    def _seated(self, j, o):
        """s8t506 MEDSEAT. FACT [V 4 server rounds with medics]: 73 of 80 treatments without any gain were on men in a gun or vehicle, 0 of 206 with a gain; 122 of 542 heal walks went to such men (Bocage: six medics, 12
        sessions on one gunner). RULE [D] (switch medseat): no treatment for a man in a seat"""
        if not MEDSEAT_ON or not (o.get("veh") not in (None, "0x00000000", "0") or o.get("seated") == 1 or o.get("bseat") == 1): return False
        self.ctx.inc("heal_seated_skip"); return True
    def seek_range(self, base):
        """s8t364 medeager: the heal-walk reach (bf42brain MEDSEEK_M = base)"""
        return max(base, SEEK_EAGER_M) if MED_EAGER_ON else base
    def eager(self): return MED_EAGER_ON
    def seek(self, i, b, now, seek_m):
        """v52 (USER 2026-11-01: medics should put more priority on healing nearby soldiers): the nearest hurt teammate within seek_m that is
        OUTSIDE the game's heal radius (the game heals only within healDistance, 0x4F87B0) -> (botIdx, distance, radius) or None.
        Same target rules as wants(): known teammate, deficit >= MIN_DEFICIT, alive, not banned for this medic."""
        mi = self.medpack_index(i); inv = self.items.inv.get(i)
        if mi is None or not inv or i not in self.health.hp or self.health.hp[i][0] <= 0: return None
        if now - self.hit_t.get(i, -1e9) < HIT_COOLDOWN_S: return None
        r = self.radius(inv["body"])
        if r is None: return None
        team = self.hits.team.get(i); r_use = max(1.0, r - RADIUS_MARGIN); best = None
        nav_ = getattr(self.ctx, "nav", None) if HEAL_WET_ON else None   # s8t368 HEALWET (rule at HEAL_WET_ON)
        if nav_ is not None and nav_.swimming(b["x"], b["z"], b.get("y")): self.ctx.inc("heal_wet_skip"); return None
        go_ = self.__dict__.setdefault("go_t", {})
        for j, o in self.ctx.bots.items():
            if j == i or o["kind"] != 2 or team is None or self.hits.team.get(j) != team: continue
            if not self._hurt(j) or self.ban.get((i, j), 0) >= now or self._seated(j, o): continue
            if HEAL_WET_ON and now - go_.get((i, j), -1e9) < HEAL_RETRY_S: self.ctx.inc("heal_retry_cool"); continue
            if nav_ is not None and nav_.swimming(o["x"], o["z"], o.get("y")): self.ctx.inc("heal_wet_skip"); continue
            d = math.dist((b["x"], b["y"], b["z"]), (o["x"], o["y"], o["z"]))
            if r_use < d <= seek_m and (best is None or d < best[1]): best = (j, d, r_use)
        return best
    def go_note(self, i, j, now):
        """s8t368 HEALWET: a heal walk of medic i to patient j started / ended without reaching him (HEAL_RETRY_S cool-down in seek)"""
        if HEAL_WET_ON: self.__dict__.setdefault("go_t", {})[(i, j)] = now
    def go_reached(self, i, j):
        self.__dict__.setdefault("go_t", {}).pop((i, j), None)
    def start_player(self, i, b, now):
        """s8t368 MEDICCALL: a HEAL session for the player (not a bot row: his health is not read) - MedPack fire for PLAYER_HEAL_S while he is near"""
        self.start(i, b, [], now)
        pl = self.ctx.plan[i]; pl["ply"] = True; pl["why"] = "medic (player call)"; self.ctx.inc("heal_player_start")
    def start(self, i, b, tg, now, resume=None):
        """resume: the FIGHT plan this heal interrupts (fight from cover, cover phase) -> after the heal the bot fights again."""
        self.session += 1; mode = "HOLD"   # v29c: run 13:43 (30 sessions): HOLD 2.1 HP/s = PULSE 2.2 HP/s -> plain held fire
        prev = self.items.current(i)
        self.ctx.plan[i] = dict(state="HEAL", target=None, t0=now, why="medic", tg=tg, mode=mode, prev=prev, armed=None,
                                hp0={j: self.health.hp[j][:2] + (self.health.hp[j][2],) for j in tg}, gain_t=now, back=None,
                                resume=resume, hpose=(resume or {}).get("pose") or "stand", own0=self.health.hp[i][0], pt=0)
        self.ctx.inc("heal_sessions")
        self.ctx.log(f"bot{i} HEAL start #{self.session} mode {mode}: targets " + ", ".join(f"bot{j}{'(self)' if j == i else ''} {self.health.hp[j][0]:.1f}/{self.health.hp[j][1]:.0f}" for j in tg)
                     + f" | item {prev} -> MedPack {self.medpack_index(i)}" + (f" | interrupts a fight from cover (pose {self.ctx.plan[i]['hpose']})" if resume else ""))
    def update(self, i, b, pl, now):
        """HEAL tick. Returns True while the plan continues; False when it ended (caller releases the bot)."""
        ctx = self.ctx
        if pl["hpose"] != "stand" and now - pl["pt"] > POSE_RESEND_S:      # keep the cover pose (item presses clear ctlx overrides)
            pl["pt"] = now; ctx.set_pose(i, pl["hpose"]); ctx.posed.add(i)   # v41m (was ctlx 29/28)
        if pl["back"] is None:
            h = self.health.hp.get(i)
            if h and h[0] <= pl["own0"] - HIT_ABORT_HP:                     # being hit = the enemy is a threat right now
                ctx.inc("heal_abort_hit"); self.hit_t[i] = now; return self._end(i, pl, now, f"medic hit ({pl['own0']:.1f} -> {h[0]:.1f} HP): back to the gun")
        if pl["back"] is not None:                                   # switching back to the previous item
            if pl["prev"] is None or pl["prev"] < 1 or self.items.select(i, pl["prev"], now) or now - pl["back"] > SWITCH_MAX_S:
                return False
            ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return True
        mi = self.medpack_index(i)
        if mi is None: return self._end(i, pl, now, "MedPack no longer in the item list")
        if pl["armed"] is None:
            if self.items.select(i, mi, now): pl["armed"] = now; pl["gain_t"] = now; ctx.log(f"bot{i} HEAL MedPack in hand after {now - pl['t0']:.1f} s")
            elif now - pl["t0"] > SWITCH_MAX_S: return self._end(i, pl, now, f"MedPack not selected within {SWITCH_MAX_S:.0f} s")
            ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return True
        # measure: any tracked target gained HP since the session start?
        for j, (c0, mx, t0) in pl["hp0"].items():
            h = self.health.hp.get(j)
            if h and h[2] > pl.get("seen", {}).get(j, 0):
                pl.setdefault("seen", {})[j] = h[2]
                if h[0] > pl.setdefault("best", {}).get(j, c0) + 0.01: pl["best"][j] = h[0]; pl["gain_t"] = now
        left = [j for j in pl["tg"] if self._hurt(j) or (self.health.hp.get(j) and self.health.hp[j][0] < self.health.hp[j][1] - 0.01)]
        if pl.get("ply"):   # s8t368 MEDICCALL (rule at cmdsupport MEDIC_CALL_ON): the player - by time and distance only
            hp_ = getattr(ctx, "human_pos", None); r_ = self.radius((self.items.inv.get(i) or {}).get("body", 0)) or 10.0
            if now - (pl["armed"] or now) > PLAYER_HEAL_S: return self._end(i, pl, now, f"player healed {PLAYER_HEAL_S:.0f} s")
            if hp_ is None or math.dist((b["x"], b["y"], b["z"]), hp_) > r_ + 2.0: return self._end(i, pl, now, "player out of heal reach")
            left = ["H"]
        if not left: return self._end(i, pl, now, "targets at full health")
        if now - pl["t0"] > HEAL_MAX_S: return self._end(i, pl, now, f"{HEAL_MAX_S:.0f} s limit")
        if now - pl["gain_t"] > NO_GAIN_S and not pl.get("ply"):
            for j in pl["tg"]:
                if pl.get("best", {}).get(j) is None: self.ban[(i, j)] = now + NO_GAIN_BAN_S
            return self._end(i, pl, now, f"no HP gain for {NO_GAIN_S:.0f} s")
        if pl["mode"] == "HOLD": fire = 1
        else: pl["pz"] = not pl.get("pz", False); fire = 1 if pl["pz"] else 0
        if MED_MOVE_ON and pl.get("resume") is None and pl["hpose"] == "stand":
            try: self._move(i, b, pl, left, now)
            except Exception as e_:
                ctx.inc("medmove_exc")
                if ctx.stats.get("medmove_exc", 0) <= 3: ctx.log(f"MEDMOVE exception bot{i}: {e_!r}")
        ctx.inc("heal_fire_ticks", fire); ctx.send(f"ctl {i} 0 0 {CTL_MS} {fire} 0"); return True
    def _move(self, i, b, pl, left, now):
        """s8t367 medmove (rule at MED_MOVE_ON): follow a patient who walks off, else weave; 'mv' only to a checked spot"""
        ctx = self.ctx; nav = getattr(ctx, "nav", None)
        if nav is None or nav.is_wet(b["x"], b["z"]) or b.get("veh") not in (None, "0x00000000", "0") or b.get("seated") == 1: return   # a ship's deck / water / a seat
        oth = [(math.hypot(o["x"] - b["x"], o["z"] - b["z"]), j, o) for j in left if j != i for o in (ctx.bots.get(j),) if o and o.get("x") is not None]
        if oth:
            d, j, o = min(oth, key=lambda t_: t_[0])
            if d > MOVE_FOLLOW_M:
                f_ = (d - MOVE_FOLLOW_M) / d; g = (b["x"] + (o["x"] - b["x"]) * f_, b["z"] + (o["z"] - b["z"]) * f_)
                if walk_ok(nav, b["x"], b["z"], g[0], g[1]):
                    ctx.send(f"mv {i} {g[0]:.2f} {g[1]:.2f} 1 {CTL_MS}"); ctx.inc("medmove_follow"); pl["mg"] = None
                    if ctx.rn("medmove_follow_log") <= 20: ctx.inc("medmove_follow_log"); ctx.log(f"MEDMOVE bot{i} heals bot{j} {d:.1f} m away -> follows him")
                return
        g = pl.get("mg")
        if g is None or math.hypot(g[0] - b["x"], g[1] - b["z"]) < 0.6 or now >= pl.get("mg_t", 0.0):
            t_ = b.get("t"); hd_ = math.atan2(t_[0] - b["x"], t_[2] - b["z"]) if t_ else math.radians(b.get("hd") or 0.0)
            side = -pl.get("msd", 1); g = None
            inv_ = (getattr(getattr(self, "items", None), "inv", None) or {}).get(i); r_ = self.radius(inv_["body"]) if inv_ and inv_.get("body") else None
            r_use = max(1.0, r_ - RADIUS_MARGIN) if r_ else MOVE_FOLLOW_M   # review [7]: every patient stays inside the heal radius at the leg's end
            for s_ in (side, -side):
                a_ = hd_ + s_ * math.pi / 2; c_ = (b["x"] + math.sin(a_) * MOVE_LEG_M, b["z"] + math.cos(a_) * MOVE_LEG_M)
                if any(math.hypot(o_["x"] - c_[0], o_["z"] - c_[1]) > r_use for _, _, o_ in oth): continue
                if not ctx.crowded(i, c_[0], c_[1]) and walk_ok(nav, b["x"], b["z"], c_[0], c_[1]): g = c_; side = s_; break
            pl["msd"] = side; pl["mg"] = g; pl["mg_t"] = now + MOVE_LEG_S
            if g is None: ctx.inc("medmove_noroom"); return
            ctx.inc("medmove_legs")
        if g is not None: ctx.send(f"mv {i} {g[0]:.2f} {g[1]:.2f} 1 {CTL_MS}")
    # ---- s8t367 medwalk: self-heal on the move (rule at MED_WALK_ON) ----
    def walk_wanted(self, i, b, pl, tg):
        """True when this heal can run while the medic walks on (self only, OBJ plan on foot)"""
        if not MED_WALK_ON or not tg or list(tg) != [i] or pl is None or pl.get("state") != "OBJ": return False
        if pl.get("bld") or pl.get("climb") or pl.get("air") or pl.get("swim_exit"): return False
        return b.get("seated") != 1 and b.get("veh") in (None, "0x00000000", "0")
    def walk_start(self, i, b, now):
        h = self.health.hp.get(i)
        if not h: return False
        self.session += 1
        self.wh[i] = dict(n=self.session, t0=now, prev=self.items.current(i), armed=None, own=h[0], hp0=h[0], best=h[0], gain_t=now, back=None,
                          sol=b.get("sol"), resel=0)
        self.ctx.inc("medwalk_start")
        if self.ctx.rn("medwalk_start") <= 30: self.ctx.log(f"bot{i} MEDWALK start #{self.session}: heals himself {h[0]:.1f}/{h[1]:.0f} while walking on (item {self.wh[i]['prev']} -> MedPack {self.medpack_index(i)})")
        return True
    def walking(self, i): return i in self.wh
    def keep_pack(self, i, now):
        """s8t498 (rule at MEDWALKKEEP_ON): the main loop - this man sees no near enemy in this tick"""
        s = self.wh.get(i)
        if s is not None and MEDWALKKEEP_ON: s["keep"] = now
    def pack_kept(self, i, now):
        s = self.wh.get(i); return s is not None and s["back"] is None and now - s.get("keep", -1e9) < KEEP_S
    def walk_tick(self, i, b, now):
        """one tick of the walking self-heal; the caller's OBJ step runs after it (its ctl gets Fire through ctx.fire_ovl)"""
        s = self.wh.get(i)
        if s is None: return
        ctx = self.ctx; ovl = ctx.__dict__.setdefault("fire_ovl", {})
        if s["back"] is not None:   # switching back to the previous item
            ovl.pop(i, None)
            if s["prev"] is None or s["prev"] < 1 or self.items.select(i, s["prev"], now) or now - s["back"] > SWITCH_MAX_S: self.wh.pop(i, None)
            return
        h = self.health.hp.get(i)
        if b.get("sol") != s["sol"] or not h or h[0] <= 0: ovl.pop(i, None); self.wh.pop(i, None); ctx.inc("medwalk_end_dead"); return
        pl = ctx.plan.get(i); why = None
        if h[0] < s["own"] - HIT_ABORT_HP: why = f"medic hit ({s['own']:.1f} -> {h[0]:.1f} HP)"; self.hit_t[i] = now; ctx.inc("medwalk_end_hit")
        elif pl is None or pl.get("state") != "OBJ": why = f"plan now {(pl or {}).get('state')}"; ctx.inc("medwalk_end_plan")
        elif h[0] >= h[1] - 0.01: why = "full health"; ctx.inc("medwalk_end_full")
        elif now - s["t0"] > HEAL_MAX_S: why = f"{HEAL_MAX_S:.0f} s limit"; ctx.inc("medwalk_end_time")
        elif s["armed"] is not None and now - s["gain_t"] > NO_GAIN_S: why = f"no HP gain for {NO_GAIN_S:.0f} s"; self.ban[(i, i)] = now + NO_GAIN_BAN_S; ctx.inc("medwalk_end_nogain")
        s["own"] = max(s["own"], h[0])   # healing raises it; a drop of HIT_ABORT_HP from the best = shot
        if h[0] > s["best"] + 0.01: s["best"] = h[0]; s["gain_t"] = now
        mi = self.medpack_index(i)
        if why is None and mi is None: why = "MedPack no longer in the item list"
        if why is None and s["armed"] is None:
            ovl.pop(i, None)
            if self.items.select(i, mi, now): s["armed"] = now; s["gain_t"] = now; ctx.inc("medwalk_armed")
            elif now - s["t0"] > SWITCH_MAX_S: why = f"MedPack not selected within {SWITCH_MAX_S:.0f} s"
            else: return
        if why is None and self.items.current(i) != mi:
            s["armed"] = None; s["resel"] += 1; ovl.pop(i, None); ctx.inc("medwalk_reselect")
            if s["resel"] > WALK_RESEL_MAX: why = "MedPack taken out of his hands"
            else: return
        if why is not None: return self._walk_end(i, s, now, why)
        ovl[i] = now
        lc_ = (ctx.__dict__.get("ctl_t") or {}).get(i)   # review: no walk ctl last tick (he waits) -> heal standing; a walk ctl later in this tick wins
        if lc_ is None or time.time() - lc_[0] > WALK_STAND_S: ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0"); ctx.inc("medwalk_stand_ticks")
    def walk_stop(self, i, now, why):
        """s8t367 review [6]: end a walking self-heal (teammates to heal) - the HEAL plan takes over at the next heal check"""
        s = self.wh.get(i)
        if s is not None and s["back"] is None: self.ctx.inc("medwalk_end_mates"); self._walk_end(i, s, now, why)
    def _walk_end(self, i, s, now, why):
        ctx = self.ctx; ctx.__dict__.setdefault("fire_ovl", {}).pop(i, None); self.last_end[i] = now; h = self.health.hp.get(i)
        if s["armed"] is not None: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")   # review [5]: Fire off now - a held Fire (CTL_MS) must not reach the next item
        if h and h[0] > s["hp0"]: ctx.inc("heal_hp", h[0] - s["hp0"])
        if ctx.rn("medwalk_end_log") <= 30:
            ctx.inc("medwalk_end_log"); ctx.log(f"bot{i} MEDWALK end #{s['n']} ({why}) after {now - s['t0']:.1f} s: {s['hp0']:.1f} -> {(h or (0.0,))[0]:.1f} HP while walking")
        if s["prev"] is not None and s["prev"] >= 1 and s["prev"] != self.items.current(i): s["back"] = now
        else: self.wh.pop(i, None)
    def _end(self, i, pl, now, why):
        self.last_end[i] = now
        ctx = self.ctx; parts = []
        for j, (c0, mx, t0) in pl["hp0"].items():
            h = self.health.hp.get(j)
            if not h: parts.append(f"bot{j} ?"); continue
            dt = max(0.1, h[2] - (pl["armed"] or now)); gain = h[0] - c0
            parts.append(f"bot{j}{'(self)' if j == i else ''} {c0:.1f}->{h[0]:.1f}/{mx:.0f} ({gain:+.1f} HP, {gain / dt:+.2f} HP/s over {dt:.1f} s armed)")
            if gain > 0: ctx.inc("heal_hp", gain)
        ctx.log(f"bot{i} HEAL end {pl['mode']} ({why}) after {now - pl['t0']:.1f} s: " + "; ".join(parts))
        ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
        if pl["prev"] is not None and pl["prev"] >= 1 and pl["prev"] != self.items.current(i): pl["back"] = now; return True
        return False
