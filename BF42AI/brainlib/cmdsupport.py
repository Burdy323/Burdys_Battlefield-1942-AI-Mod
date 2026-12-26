"""v59z42 COMMANDER PHASE 2 + PLAYER ORDERS (mixin of commander.Commander).
USER 2026-11-08: 'Phase 2 ... reinforcing squads that are losing men, and requests for planes, artillery and armour - start this before our next
test'; radio messages that match the situation ('we need reinforcements' -> the squad that comes says 'Roger that'); the player's radio commands
(follow me, take cover, request reinforcements, request a pick up ...) picked up by the AI; everything map / mod independent.
Every value [D]. Uses: radio.py (ids [V]), crew vehicle states (cmd_goal / pickup, crew.py), ctx air_req / arty_req (air.py / crew.arty_gunner).
- LOSSES per squad: member alive -> dead transitions in the last LOSS_WIN_S. A squad with a task that lost REINF_DEATHS (or has <= REINF_FRAC of
  its members alive on foot) while enemies are near it calls REINFORCEMENT (team radio, its leader); the nearest squad on a quiet task is sent to
  the same point for HELP_S and its leader answers ROGER.
- SUPPORT every SUP_S per team: the squad point with the most known enemies (>= SUP_MIN_ENEMIES): AIR_SUPPORT if the team has a crewed plane
  (pilot answers ROGER; air.bomb_target attacks the request first), ARTILLERY_SUPPORT if a crewed artillery piece (its crew answers ROGER;
  crew.arty_gunner prefers targets there); known enemy armour within SUP_ARMOUR_M of a squad point -> ANTITANK_SUPPORT and the nearest own tank
  drives there (cmd_goal), its driver answers ROGER.
- SPOTTING: a squad leader reports new enemy infantry (INF_SPOT_M) / armour (ARM_SPOT_M) / planes (AIR_SPOT_M) near the squad, once per kind per
  SPOT_GAP_S. ORDERS: a squad given a new point says ATTACKING / DEFENDING (local radio).
- PLAYER (radio from player id 255, same team): FOLLOW ME / STICK TOGETHER -> the nearest men follow (v59z219; slots around a point FOLLOW_BACK_M behind
  the player, re-slotted when he moves FOLLOW_MOVE_M) for FOLLOW_S; HOLD POSITION -> following squads hold where they are (HOLD_S); GO / ATTACKING ->
  orders cleared; TAKE COVER -> own bots within COVER_R_M take cover from the nearest known enemy; REINFORCEMENT -> the nearest free squad comes to
  the player's position (ASSIST_S); PICKUP -> the nearest own jeep / APC with a brain driver and a free seat drives to him; AIR / ARTILLERY
  SUPPORT -> on the known enemies nearest him (<= REQ_R_M); APC / ANTITANK SUPPORT -> the nearest own tank comes. Answer: ROGER or NEGATIVE."""
import math
from .core import occupied   # s8t347 (DLL v105s pcrew)
HCMD_KEEP_S = 5.0   # [D] v59z100: see human_tick
GETIN_CRAFT_S = 40.0   # [D] v59z219: time limit of a GET IN walk / swim to a landing craft
from . import switches as _sw   # s8t429
FOLLOWRIDE_ON = _sw.flag("followride", True); FOLLOWRIDE_M, FOLLOWRIDE_EVERY_S = 90.0, 6.0   # s8t429 (rule at _follow_ride) [D]
GETIN_R_M, GETIN_FOOT_N, BAIL_R_M = 60.0, 3, 30.0   # [D] v59z98: player GET IN / BAIL OUT (see _human_cmd)
try:
    from . import switches as _sw32
    ABANDON_ON = _sw32.flag("paxfire", True)   # s8t332: the player's ABANDON (53) from a vehicle = BAIL OUT (switch paxfire, with crew.py's passenger exits)
except Exception: ABANDON_ON = True
# s8t368 MEDICCALL (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log 01:32:09]: 'RADIO HUMAN says MEDIC (40, local)', counters cmd_player_medic 1 /
# cmd_player_ignored 3, no CMD PLAYER MEDIC line, no HEALGO to the player; [V code] _human_cmd had no 'medic' branch. RULE [D] (switch mediccall): the
# nearest own medic bot (MedPack in his items) on foot, not busy (REPAIR_BUSY), within MEDIC_CALL_M of the player walks to him (HEALGO tj 'H') and heals
# with the MedPack (brainlib/medic.py start_player); roger, or negative when there is none (counters cmd_player_medic_go / cmd_player_medic_none).
# 0 = as before (ignored).
try: MEDIC_CALL_ON = _sw32.flag("mediccall", True)
except Exception: MEDIC_CALL_ON = True
MEDIC_CALL_M, MEDIC_CALL_S = 60.0, 40.0

# v59z219: the dead stay in their squad (commander.ROW_KEEP_S), so every death counts now (before: 47 of ~596 on FH Omaha) - 3 -> 9 deaths, and few men left
# only after REINF_FRAC_S
LOSS_WIN_S, REINF_DEATHS, REINF_FRAC, REINF_GAP_S, HELP_S, REINF_NEAR_M, REINF_FRAC_S = 60.0, 9, 0.4, 60.0, 90.0, 150.0, 20.0
SUP_S, SUP_MIN_ENEMIES, SUP_ARMOUR_M, REQ_S, CMD_GOAL_S = 15.0, 5.0, 200.0, 60.0, 90.0
SUP_SAME_M = 40.0   # [D] v59z120: a live armour order within this of the requesting point = already answered
SUP_ASK_M = 300.0   # [D] v59z148: a squad asks for armour only with a member on foot this close to the enemy vehicle
SUP_TANKS_MAX = 3   # [D] v59z120c: at most this many tanks sent to one enemy vehicle
INF_SPOT_M, ARM_SPOT_M, AIR_SPOT_M, SPOT_GAP_S = 120.0, 200.0, 300.0, 45.0
FOLLOW_S, FOLLOW_PICK_M, FOLLOW_BACK_M, FOLLOW_MOVE_M, HOLD_S, ASSIST_S, COVER_R_M, REQ_R_M, PICKUP_R_M = 180.0, 150.0, 8.0, 25.0, 120.0, 120.0, 40.0, 250.0, 500.0   # v59z46: FOLLOW_MOVE_M 15 -> 25
# v59z219 PLAYER ORDERS BELONG TO MEN (USER 2026-12-01 'the bots stop responding'. FACTS [V 8 rounds]: 49 of 51 GO presses had no effect and no answer;
# FOLLOW / STICK went to one squad (2-4 of its men near), was ignored by paratroopers for 240 s (def_pos asked para_obj first) and by men with the 40 s
# 'unreachable position' mark, answered by a leader 362 m away (local radio is shown within 70 m), and stayed on up to 180 s after the player died (9 of
# 11: 4-76 s after the order)): FOLLOW_MEN men nearest the player (FOLLOW_NEAR_M, whatever their squads) get the order; it wins over every squad rule and
# ends when the player is dead FOLLOW_LOST_S, jumps FOLLOW_JUMP_M (respawned) or flies, for a man who respawns farther than FOLLOW_BACKIN_M; the nearest
# man within ANSWER_M answers; GO also sends on men near him who halt in fire-and-movement positions (GO_SKIP_S)
FOLLOW_MEN, FOLLOW_LOST_S, FOLLOW_JUMP_M, FOLLOW_BACKIN_M, ANSWER_M, GO_SKIP_S, ORDER_RETRY_S = 8, 2.0, 100.0, 150.0, 70.0, 30.0, 10.0
# s8t436 FOLLOWSWIM (USER 2026-12-13, Op Hastings: 'When you have a group following you and decide to swim across a body of water as opposed to run, they seem to
# stop following you as opposed to following you across the body of water'). FACTS [V replay + bf42brain.log 23:52-23:53]: the player swam (1680,740) ->
# (1677,771) in 18 s; order_for gave None while he was in deep water; bot45, 40-50 m behind, reached the bank at (1671,740): 'was holding ... (ORDER: following
# the player) in the water -> travels to the point, squad position ignored 40 s' and turned round; bot9 at 23:37: 'the way crosses deep water - to land, waits
# for a ride'; bots 7 and 21 took fixed guns while they were under the follow order. RULE [D] (switch followswim): the player's footsteps on foot are kept
# (a point per TRAIL_GAP_M, TRAIL_KEEP points, TRAIL_S); a follower within TRAIL_NEAR_M of them who has a swum stretch still ahead goes along them - the same way
# in, across and out - and stays TRAIL_BACK_M (+ TRAIL_RANK_M per man) behind; farther men come to the spot where the player went in; none of the 'no
# swimming' rules counts for them; a man who follows takes no fixed gun and no vehicle of his own. 0 = as before.
FOLLOWSWIM_ON = _sw.flag("followswim", True)
TRAIL_GAP_M, TRAIL_KEEP, TRAIL_S, TRAIL_NEAR_M, TRAIL_AHEAD_M, TRAIL_BACK_M, TRAIL_RANK_M, TRAIL_JUMP_M = 2.0, 150, 240.0, 35.0, 5.0, 5.0, 2.0, 15.0
ASSIST_MAX_M = 390.0   # [D] v59z219: no squad is called to the player from farther (bf42brain.ORDER_DIRECT_M 400: an order position is walked to from 400 m)
FOLLOW_NEAR_M = 80.0   # [D] v59z46: the follow pick counts squad members this near the player
ROGER_BOT_S, ROGER_TEAM_S = 20.0, 4.0   # [D] v59z52 roger dedup
REPAIR_CALL_M, REPAIR_CALL_S = 250.0, 150.0   # [D] v59z52: player REPAIRS radio - nearest free engineer this close, its job this long
REPAIR_BUSY = ("FIGHT", "FMOVE", "GREN", "HEAL", "HEALGO", "REPAIR", "BOARD", "UNDERFIRE", "VFIGHT", "SWIM")
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")
TANK_ROLES = ("tank", "td")
CALL_KEYS = ("antitank", "air", "arty", "apc", "naval", "reinforcement", "inf_spotted", "armor_spotted", "air_spotted", "ship_spotted", "unit_spotted", "scout_spotted")
CALL_R_M, CALL_GAP_S = 150.0, 60.0   # [D] v59z46: one call of a kind per team per 150 m per minute


from . import switches as _sw506r
# s8t506 RAIDHELP. FACT [V audit, all 9 such orders of 17 logs]: 'not busy' (few known enemies at its target) describes the squad on its way to an empty enemy point: 7 of 9 calls for help took that one, the raid point then drew another squad
# within 5-15 s - 6 times the one that had asked: foy 04:16:43 sq1 leaves cammobunker to reinforce sq2, 04:16:58 sq2 is sent to cammobunker. 5 of 7 raids there ended so, the point was never taken. RULE [D] (switch raidhelp): a raid squad is not
# called; the squad that asked keeps its point as long as the help is on its way (HELP_S; commander._plan). 0 = as before
RAIDHELP_ON = _sw506r.flag("raidhelp", True)
REINFBUSY_ON = _sw506r.flag("reinfbusy", True)   # s8t506: rule at _reinforce


class CommanderSupport:
    # ---------- helpers ----------
    def _say(self, i, key, now, why="", urgent=False):
        r = getattr(self, "radio", None)
        if r is None or i is None: return False
        if key in ("roger", "roger_l"):   # v59z52 (USER s8t97: 'Bots say Roger that too much (saying Roger that 5 times to one request support radio call)'. FACT [V s8t97]:
            # bot24 (tank driver) said ROGER 5x in 3 s at 22:56:00-03 and 5x at 22:57:00-04 - one armour request per squad, each answered): one ROGER per
            # bot per ROGER_BOT_S and one per team per ROGER_TEAM_S [D]
            rg = self.__dict__.setdefault("_roger", {}); tm_ = self.hits.team.get(i)
            if now - rg.get(("b", i), -1e9) < ROGER_BOT_S or now - rg.get(("t", tm_), -1e9) < ROGER_TEAM_S: self.ctx.inc("radio_dedup_roger"); return True
            rg[("b", i)] = now; rg[("t", tm_)] = now
        # v59z46 (USER s8t88: 'the radio commands come in bunches - usually it's every squad in a radius requesting something like tank support ...
        # only one squad calls it out within a small radius'): a request / spot report the team already made within CALL_R_M in the last CALL_GAP_S
        # is not repeated (True = covered: callers treat it as said)
        if key in CALL_KEYS:
            b = self.ctx.bots.get(i) or {}; x, z = b.get("x"), b.get("z")
            if x is not None:
                t = self.hits.team.get(i); rec = self.__dict__.setdefault("_calls", [])
                rec[:] = [c for c in rec if now - c[4] < CALL_GAP_S]
                if any(c[0] == t and c[1] == key and math.hypot(c[2] - x, c[3] - z) < CALL_R_M for c in rec): self.ctx.inc("radio_dedup_" + key); return True
                ok = r.say(i, key, now, why, urgent=urgent)
                if ok: rec.append((t, key, x, z, now))
                return ok
        return r.say(i, key, now, why, urgent=urgent)

    def _squad_foes(self, t, x, z, r, now):
        mem = (self.perc.mem.get(t) or {}) if self.perc is not None else {}
        return [(v[0], v[2]) for e, v in mem.items() if now - v[3] < 12.0 and math.hypot(v[0] - x, v[2] - z) < r]

    def _enemy_vehicles(self, t, now):
        out = []
        try:
            for v in (self.veh.known_for(t, now) if self.veh is not None else []):
                if self.crew.own_team(v) not in (None, 0, t) and occupied(v) and self.veh.alive(v): out.append(v)
        except Exception: pass
        return out

    def _set_task(self, t, s, nt, now, why):
        old = s["task"]; s["task"] = nt; s["t_task"] = now; self.ctx.inc("cmd_task_change")
        self.ctx.log(f"CMD t{t} sq{s['id']} -> {nt[0]} {nt[1]} | was {old[0] + ' ' + old[1] if old else 'none'} | {why}")
        for m in s["members"]:
            if self.ordered(m, now): continue   # v59z219
            pm = self.ctx.plan.get(m)
            if pm and pm.get("state") in ("OBJ", "OBJHOLD") and pm.get("cp") != nt[1]: self.release(m); self.ctx.inc("cmd_reroute")

    def _own_vehicles(self, t, roles):
        out = []
        for v in self.veh.v.values():
            try:
                if not self.veh.alive(v) or self.crew.own_team(v) != t: continue
                if self.crew.role(v) not in roles: continue
                drv = self.crew.driver_of(v)
                if not isinstance(drv, int): continue
                out.append((v, drv))
            except Exception: continue
        return out

    def _planes(self, t):
        out = []
        for v in self.veh.v.values():
            if v.get("vtype") not in PLANE_VT or not self.veh.alive(v): continue
            bots = [c for c in (v.get("crew") or []) if isinstance(c, int) and self.hits.team.get(c) == t]
            if bots: out.append((v, bots[0]))
        return out

    # ---------- losses / reinforcement ----------
    def _losses(self, t, now):
        for s in self.sq[t].values():
            alive = {m for m in s["members"] if m in self.ctx.bots and not self.health.dead(m)}   # v59z219: a row out of the game is dead
            prev = s.get("alive_prev")
            if prev is not None:
                for m in prev - alive:
                    if m in s["members"]: s.setdefault("dead_t", []).append(now); self.ctx.inc("cmd_squad_death")
            s["alive_prev"] = alive
            s["dead_t"] = [x for x in s.get("dead_t", []) if now - x < LOSS_WIN_S]

    def _needs_help(self, t, s, now):
        if not s["task"] or len(s["members"]) < 3: return None
        r = self._ref(s)
        al = sum(1 for m in s["members"] if self._foot(m) or (self.ctx.bots.get(m, {}).get("seated") == 1 and not self.health.dead(m)))   # s8t78 audit: riders are not losses
        if al > REINF_FRAC * len(s["members"]): s.pop("few_t", None)
        foes = self._squad_foes(t, r[0], r[1], REINF_NEAR_M, now) if r else []
        p = (self.pic.get(t) or {}).get(s["task"][1]) or {}
        if not foes and p.get("enemy_w", 0) < 1: s.pop("few_t", None); return None
        if len(s.get("dead_t", [])) >= REINF_DEATHS: return f"{len(s['dead_t'])} men lost in {LOSS_WIN_S:.0f} s"
        if al <= REINF_FRAC * len(s["members"]):
            if now - s.setdefault("few_t", now) >= REINF_FRAC_S: return f"{al} of {len(s['members'])} men left"
        return None

    # s8t506 REINFBUSY. FACT [V 13 server rounds]: 32 of 38 calls for reinforcements found 'no free squad': one known enemy anywhere near its own flag made a squad 'busy'. RULE [D] (switch reinfbusy): busy = at least 2 known
    # enemies there and at least half as many as it has men on foot. 0 = as before
    def _reinforce(self, t, now):
        S = self.sq[t]
        for s in list(S.values()):
            why = self._needs_help(t, s, now)
            if not why or now - s.get("reinf_t", -1e9) < REINF_GAP_S: continue
            s["reinf_t"] = now; cp = s["task"][1]; c = (self.nav.cps or {}).get(cp)
            if not c: continue
            best = None
            for q in S.values():
                if q is s or not q["members"] or sum(1 for m in q["members"] if self._foot(m)) < 3: continue
                if q.get("help") and now - q["help"][1] < HELP_S: continue
                if self.squad_ordered(q, now) or self._needs_help(t, q, now): continue
                if RAIDHELP_ON and q.get("raid") and q["task"] and q["task"][1] == q["raid"][0]: self.ctx.inc("cmd_reinf_raid_left"); continue   # s8t506 RAIDHELP
                if q["task"]:
                    pq = (self.pic.get(t) or {}).get(q["task"][1]) or {}
                    if pq.get("enemy_w", 0) > (0 if not REINFBUSY_ON else max(1.0, 0.5 * sum(1 for m in q["members"] if self._foot(m)) - 0.01)) and q["task"][1] != cp: continue   # busy with its own fight
                    if q["task"][1] == cp: continue   # already there
                rq = self._ref(q)
                d = math.hypot(rq[0] - c[0], rq[1] - c[1]) if rq else 1e9
                if best is None or d < best[0]: best = (d, q)
            self.ctx.inc("cmd_reinf_call"); said_ = self._say(s.get("leader"), "reinforcement", now, f"sq{s['id']} at {cp}: {why}", urgent=True)
            if best is None:
                self.ctx.log(f"CMD t{t} sq{s['id']} needs reinforcements at {cp} ({why}) - no free squad")
                oth = [q.get("leader") for q in S.values() if q is not s and q.get("leader") is not None and self._foot(q["leader"])]
                if oth and said_: self._say(oth[0], "negative", now + 0.01, "no squad free", urgent=True)
                continue
            d, q = best; own = (self.pic.get(t) or {}).get(cp, {}).get("owner") == t
            q["help"] = (s["id"], now); s["helped"] = (cp, now)   # s8t506 RAIDHELP: who asked for help stays, too
            q["way"] = ((cp, now), d if d < 1e8 else None)   # s8t506 GOWAY
            self._set_task(t, q, ("reinforce" if own else "attack", cp), now, f"reinforces sq{s['id']} at {cp} ({why}), {d:.0f} m away")
            self.ctx.inc("cmd_reinf_sent"); self._say(q.get("leader"), "roger", now + 0.01, f"sq{q['id']} coming to sq{s['id']}", urgent=True)

    # ---------- support requests ----------
    def _support(self, t, now):
        if now - self.__dict__.setdefault("_sup_t", {}).get(t, -1e9) < SUP_S: return
        self._sup_t[t] = now; S = self.sq[t]; pic = self.pic.get(t) or {}
        hot = None
        for s in S.values():
            if not s["task"]: continue
            p = pic.get(s["task"][1]) or {}
            e = max(p.get("enemy_w", 0.0), p.get("enemy", 0.0))
            if e >= SUP_MIN_ENEMIES and (hot is None or e > hot[0]): hot = (e, s, p)
        reqs = self.ctx.__dict__.setdefault("air_req", {}); areqs = self.ctx.__dict__.setdefault("arty_req", {})
        if hot:
            e, s, p = hot; L = s.get("leader"); x, z = p["x"], p["z"]
            foes = self._squad_foes(t, x, z, 150.0, now)
            if foes: x, z = sum(f[0] for f in foes) / len(foes), sum(f[1] for f in foes) / len(foes)
            pl = self._planes(t)
            if pl and now - (reqs.get(t) or (0, 0, -1e9))[2] > REQ_S:
                reqs[t] = (x, z, now, f"sq{s['id']} {s['task'][1]} ({e:.0f} enemies)"); self.ctx.inc("cmd_req_air")
                self.ctx.log(f"CMD t{t} AIR SUPPORT requested by sq{s['id']} on ({x:.0f},{z:.0f}): {e:.0f} known enemies near {s['task'][1]}")
                self._say(L, "air", now, "air support", urgent=True); self._say(pl[0][1], "roger", now + 0.01, "pilot", urgent=True)
            try:   # s8t436 HELISUP: a gunship of ours flies - the squad asks for it
                from . import heli as _hm
                from .radio import says
                a_ = self._air(); hq_ = self.__dict__.setdefault("_hsup_t", {})
                if _hm.HELISUP_ON and a_ is not None and now - hq_.get(t, -1e9) > REQ_S and any(q[1].get("sup") is None for q in _hm.gunships(a_, t)) and says(self.ctx, "RADIO_APC_SUPPORT"):
                    r_ = _hm.support_call(a_, t, x, z, L, now, f"sq{s['id']} {s['task'][1]}, {e:.0f} enemies")
                    if r_ is not None: hq_[t] = now; self._say(L, "apc", now, "helicopter support", urgent=True); self._say(r_[0], "roger", now + 0.01, "gunship pilot", urgent=True)
            except Exception as e_: self.ctx.inc("cmd_heli_sup_exc"); self.ctx.log(f"CMD helicopter support exception {e_!r}")
            ar = self._own_vehicles(t, ("arty",))
            if ar and now - (areqs.get(t) or (0, 0, -1e9))[2] > REQ_S:
                areqs[t] = (x, z, now, f"sq{s['id']} {s['task'][1]}"); self.ctx.inc("cmd_req_arty")
                self.ctx.log(f"CMD t{t} ARTILLERY requested by sq{s['id']} on ({x:.0f},{z:.0f})")
                self._say(L, "arty", now, "artillery", urgent=True); crew_ = [c for c in self.crew.crew_bots(ar[0][0])] or [ar[0][1]]
                self._say(crew_[-1], "roger", now + 0.01, "artillery crew", urgent=True)
        from .vehicles import HUNT_TYPES   # armour only (s8t76 sim: Stationary_Browning / Kubelwagen raised ANTITANK requests)
        # v59z120 (USER 2026-11-17: 'When bots request support, the tanks/arty constantly repositioning and being called repeatedly and rerouting?'
        # FACTS [V log 23:58-00:07 FH Fall Weiss]: 46 armour orders in 8.5 min; 19 of them against a truck (Opelblitz 9), a tractor (RedTractor 3)
        # or the Wz36 gun (7) - HUNT_TYPES has VTScoutCar for hunting, not for calling tanks; each squad whose point had enemy 'armour' within
        # SUP_ARMOUR_M took the NEAREST own tank every REQ_S, so squads at different points took the same tank: PanzerII bot5's commander goal
        # went (234,526) -> tank pairing (494,416) -> (162,778) -> (234,526) -> pairing -> (234,526) -> (162,778) -> pairing -> (234,526) in 4 min,
        # about every 15 s): no request for unarmoured vehicles; a tank carrying a live order ('cmd' / 'player', CMD_GOAL_S) for another point is
        # not taken - the nearest free tank is; a tank already ordered to this point is not re-ordered [D]
        ev = [v for v in self._enemy_vehicles(t, now) if v.get("vtype") in HUNT_TYPES and v.get("vtype") != "VTScoutCar"]
        # v59z120b (USER 2026-11-17: 'make it so nearby units don't request redundant support (i.e. don't request tanks 3 times for a single target
        # if only one tank is needed)'. FACT [V log 23:59:47]: 'ARMOUR to sq1 / sq3 / sq4 / sq5 at openbase_lumbermill_Cpoint: PanzerII 335 m away
        # vs Wz36' - four squads, one target, four orders in the same second): orders are kept PER ENEMY VEHICLE; a squad whose nearby enemy
        # vehicles are all covered asks for nothing and says nothing (cmd_req_armour_dup); a tank with a live order is not taken for another.
        # v59z120c (USER: 'if it is a more powerful tank compared to the friendly support tanks, extra tanks may be needed'): each tank sent covers
        # a share of its target - 1.0 when it kills the target in no more hits than the target needs to kill it, else (hits it needs to kill) /
        # (hits the target needs) the other way round; a target is covered at a share of 1.0, at most SUP_TANKS_MAX tanks; a tank that cannot
        # damage the target at all is not sent (_cover). [V vehicles_FH.json damage table, hits per kill]: 7tp gun on a Panzer II 8 (hp 109 ->
        # 14 hits), Panzer II gun on a 7tp 1 (109 hits); Tiger gun on a Sherman 17, Sherman gun on a Tiger 0 (front 53) -> no Sherman is sent
        ao = self.ctx.__dict__.setdefault("armour_ord", {}); own_ = {v["root"]: (v, d) for v, d in self._own_vehicles(t, TANK_ROLES)}
        def _live(o):
            if now - o[3] >= CMD_GOAL_S or o[0] not in own_: return False
            cg0 = self.crew.vstate(own_[o[0]][0]).get("cmd_goal")
            return cg0 is not None and self.crew.vstate(own_[o[0]][0]).get("cmd_goal_src") == "cmd" and math.hypot(cg0[0] - o[1], cg0[1] - o[2]) < SUP_SAME_M
        for k in [k for k in ao if k[0] == t]:
            ao[k] = [o for o in ao[k] if _live(o)]
            if not ao[k]: ao.pop(k, None)
        busy_ = {o[0] for k, L_ in ao.items() if k[0] == t for o in L_}
        def covered(v): return min(SUP_TANKS_MAX, len(ao.get((t, v.get("root"))) or ())) >= SUP_TANKS_MAX or sum(o[4] for o in ao.get((t, v.get("root"))) or ()) >= 1.0 - 1e-6
        for s in S.values():
            if not s["task"] or not ev: continue
            p = pic.get(s["task"][1]) or {}
            if not p: continue
            near = [v for v in ev if math.hypot(v["x"] - p["x"], v["z"] - p["z"]) < SUP_ARMOUR_M]
            if not near or now - s.get("at_req_t", -1e9) < REQ_S: continue
            # v59z148 (USER 2026-11-20 FH Fall Weiss pic: two Panzer IIs 'seemingly stalled out on the road on the way to the first polish cap point'.
            # FACTS [V log 22:44-22:48]: sq5's leader bot58 stood at the Axis spawn (781,153) when it said 'ANTITANK - Wz36 near openbasecammo'
            # (22:45:29) - the Wz36 at (205,588), ~720 m from it; three Panzer IIs fighting 100-134 m from openbase_lumbermill (the point sq1 / sq4
            # attacked, 'ARMOUR PUSH' on it 22:45:24) got the order for openbasecammo 543-603 m away; sq6 did the same from the spawn (790,152) vs a
            # 7tp at 22:47:30. The tanks' goals then flipped 52 times in 2.5 min between that far order (route north via (678,310)) and the local
            # fight (cover / seek / close), each return to the order a 30-35 k expansion re-plan (15 'no path' with other vehicles' footprints,
            # 11 ok), 64 % of their samples at <= 3 m/s within ~100 m of (740,470); two were knocked out there by M35 AT rifles (70-90 m)):
            # a squad asks for tanks only when one of its members is within SUP_ASK_M of the enemy vehicle - a squad still on its way is not
            # facing it, and its call pulled tanks out of the fight at the point being attacked [D]
            open_ = [v for v in near if not covered(v)]
            mem_ = [self.ctx.bots[m] for m in s.get("members", ()) if self._foot(m)]   # on foot: a rider's seat can be a plane over the point (sim)
            dm_ = {v.get("root"): min((math.hypot(b_["x"] - v["x"], b_["z"] - v["z"]) for b_ in mem_), default=1e9) for v in open_}
            open_ = [v for v in open_ if dm_[v.get("root")] <= SUP_ASK_M]
            if not open_ and any(not covered(v) for v in near): self.ctx.inc("cmd_req_armour_far"); continue   # nobody of this squad near the vehicle yet (asks again at the next check, SUP_S)
            if not open_: s["at_req_t"] = now; self.ctx.inc("cmd_req_armour_dup"); continue   # every enemy vehicle here already has enough tanks sent
            kl_ = getattr(self.crew, "killers", None); top_ = {v_["root"]: n_ for n_, v_ in kl_.top(t, now)} if kl_ is not None else {}   # s8t498 TOPKILLER: the one that knocks out our vehicles first
            tgt_ = min(open_, key=lambda v: (-top_.get(v.get("root"), 0), math.hypot(v["x"] - p["x"], v["z"] - p["z"])))
            if tgt_.get("root") in top_: self.ctx.inc("killer_armour")
            free = []
            for r_, (v, d) in own_.items():
                cg0 = self.crew.vstate(v).get("cmd_goal")
                if r_ in busy_ or (cg0 is not None and self.crew.vstate(v).get("cmd_goal_src") in ("cmd", "player") and now - cg0[2] < CMD_GOAL_S):
                    self.ctx.inc("cmd_req_armour_busy"); continue   # answering another enemy vehicle / ordered by the player
                c_ = self._cover(v, tgt_)
                if c_ <= 0.0: self.ctx.inc("cmd_req_armour_nohurt"); continue   # its gun cannot hurt this target
                free.append((math.hypot(v["x"] - p["x"], v["z"] - p["z"]), v, d, c_))
            s["at_req_t"] = now; self._say(s.get("leader"), "antitank", now, f"{tgt_.get('name')} near {s['task'][1]}", urgent=True); self.ctx.inc("cmd_req_armour")
            L_ = ao.setdefault((t, tgt_.get("root")), []); sent = 0
            for dd, v, drv, c_ in sorted(free, key=lambda q: q[0]):
                if covered(tgt_): break
                self.crew.vstate(v)["cmd_goal"] = (p["x"], p["z"], now); self.crew.vstate(v)["cmd_goal_src"] = "cmd"
                L_.append((v["root"], p["x"], p["z"], now, c_)); busy_.add(v["root"]); sent += 1
                if sent > 1: self.ctx.inc("cmd_req_armour_extra")
                self.ctx.log(f"CMD t{t} ARMOUR to sq{s['id']} at {s['task'][1]}: {v.get('name')} {dd:.0f} m away vs {tgt_.get('name')} - covers {c_:.2f} of it, "
                             f"{sum(o[4] for o in L_):.2f} with {len(L_)} tank(s) ({len(near)} enemy vehicles near, {len(near) - len(open_)} already covered or no squad member near) | nearest member {dm_.get(tgt_.get('root'), 0):.0f} m from it")
                self._say(drv, "roger", now + 0.01, "tank driver", urgent=True)
            if not L_: ao.pop((t, tgt_.get("root")), None)
            if not sent: self.ctx.inc("cmd_req_armour_none")

    def _cover(self, v, tgt):
        """v59z120c: share of enemy vehicle tgt that own tank v answers (0 = its main gun cannot hurt it, 1 = an equal or better match): hits to kill
        from the damage table (crew.face_dmg, area-weighted hull sectors; the better of front / side for the shot - a weaker tank wins by the flank)
        against the hits the target's gun needs on v's front [D]; unknown data -> 1.0 (the v59z120b behaviour: one tank)"""
        try:
            cr = self.crew; a_us, a_th = cr.main_att(v.get("name")), cr.main_att(tgt.get("name"))
            hp_us = float((cr.vdata.get((v.get("name") or "").lower()) or {}).get("hp") or 0.0); hp_th = float((cr.vdata.get((tgt.get("name") or "").lower()) or {}).get("hp") or 0.0)
            if a_us is None or not hp_us or not hp_th: return 1.0
            d_us = max(cr.face_dmg(a_us, tgt.get("name"), "front"), cr.face_dmg(a_us, tgt.get("name"), "side"))
            if d_us <= 0.0: return 0.0
            d_th = cr.face_dmg(a_th, v.get("name"), "front") if a_th is not None else 0.0
            if d_th <= 0.0: return 1.0
            n_us, n_th = hp_th / d_us, hp_us / d_th
            return 1.0 if n_us <= n_th else n_th / n_us
        except Exception: return 1.0

    # ---------- spotting / order radio ----------
    def _hspot(self):
        try:
            from . import heli as _hm
            from .radio import says
            return _hm.HELISUP_ON and self._air() is not None and says(self.ctx, "RADIO_SCOUT_SPOTTED")
        except Exception: return False
    def _spotting(self, t, now):
        from .vehicles import HUNT_TYPES
        ev = self._enemy_vehicles(t, now)
        for s in self.sq[t].values():
            L = s.get("leader")
            if L is None or not self._foot(L): continue
            b = self.ctx.bots[L]; sp = s.setdefault("spot", {})
            kinds = {"inf_spotted": bool(self._squad_foes(t, b["x"], b["z"], INF_SPOT_M, now)),
                     "armor_spotted": any(v.get("vtype") in HUNT_TYPES and math.hypot(v["x"] - b["x"], v["z"] - b["z"]) < ARM_SPOT_M for v in ev),
                     "air_spotted": any(v.get("vtype") in PLANE_VT and math.hypot(v["x"] - b["x"], v["z"] - b["z"]) < AIR_SPOT_M for v in ev)}
            if self._hspot():   # s8t436: 'Enemy helicopter spotted'
                from . import heli as _hm
                hs_ = [v for v in ev if math.hypot(v["x"] - b["x"], v["z"] - b["z"]) < AIR_SPOT_M and _hm.is_heli(self._air(), v)]
                kinds["scout_spotted"] = bool(hs_)
                if hs_: kinds["air_spotted"] = any(v.get("vtype") in PLANE_VT and v not in hs_ and math.hypot(v["x"] - b["x"], v["z"] - b["z"]) < AIR_SPOT_M for v in ev)
            for k, on in kinds.items():
                was = sp.get(k)
                if on and not (was and was[0]) and now - (was[1] if was else -1e9) > SPOT_GAP_S:
                    if self._say(L, k, now, f"sq{s['id']}"): self.ctx.inc("cmd_spot_" + k); sp[k] = (True, now)   # s8t78 audit: refused (radio gap) -> retried
                elif not on and was and was[0]: sp[k] = (False, was[1])

    def task_radio(self, s, nt, now):
        if nt: self._say(s.get("leader"), "attacking" if nt[0] == "attack" else "defending", now, f"sq{s['id']} {nt[0]} {nt[1]}")

    def support_tick(self, t, now):
        for fn in (self._losses, self._reinforce, self._support, self._spotting):
            try: fn(t, now)
            except Exception as e:
                self.ctx.inc("cmd_sup_exc")
                if self.ctx.rn("cmd_sup_exc") <= 5: self.ctx.log(f"CMD support {fn.__name__} failed {e!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])

    # ---------- player orders ----------
    def _hveh(self):
        """v59z100: the vehicle the player sits in (crew marker 'H', the HUMANVEH recorder's source) or None"""
        try: return next((v for v in self.veh.v.values() if "H" in (v.get("crew") or []) and self.veh.alive(v)), None)
        except Exception: return None
    def _hpos(self):
        # v59z100 (USER Market Garden tests 5 + 6: 'The Get In/Get Out radio commands still did not really work'. FACTS [V test 6 log]: the
        # player sat in a Kubelwagen 16:54:25-16:55:22 and called BAIL OUT 4x and GET IN 4x ('RADIO HUMAN says ...', radio_human_* = 4 / 4);
        # not one 'CMD PLAYER' line and no cmd_player_get_in / _bail_out counter followed: human_tick() returned before the handler because
        # the player's position was None. human.pos needs his SOLDIER body ([P+0x64] with the soldier vtable, DLL humanMat) - not there while
        # he sits in a vehicle [V counters: human_ticks 2824 of 4805 loops; U: the game's memory in a vehicle was not read]. The v59z98
        # handler was therefore never reached from a vehicle, in test 5 either): in a vehicle the player's position is his vehicle's
        h = self.human
        if h is not None and getattr(h, "pos", None): return (h.pos[0], h.pos[1], h.pos[2])
        v = self._hveh()
        return (v["x"], v.get("y", 0.0), v["z"]) if v is not None and v.get("x") is not None else None

    def _human_hd(self, now):
        p = self._hpos()
        if p is None: return 0.0
        hh = self.__dict__.setdefault("_hh", {"p": p, "hd": 0.0})
        if math.hypot(p[0] - hh["p"][0], p[2] - hh["p"][2]) > 2.0: hh["hd"] = math.degrees(math.atan2(p[0] - hh["p"][0], p[2] - hh["p"][2])); hh["p"] = p
        return hh["hd"]

    # v59z219: self.porder = row -> order dict(kind, until, t0, team, men (set of rows), x, z, brg, why)
    def ordered(self, i, now):
        """bot i is under a live player order"""
        o = (self.__dict__.get("porder") or {}).get(i)
        return o is not None and now <= o["until"]
    def squad_ordered(self, s, now):
        """half of the squad's men on foot or more are under a player order"""
        n = sum(1 for m in s["members"] if self.ordered(m, now) and not (self.__dict__.get("porder") or {}).get(m, {}).get("bot"))   # s8t374: field-job orders do not count
        return n > 0 and 2 * n >= sum(1 for m in s["members"] if self._foot(m))
    def following(self, i, now):
        """bot i is under the player's follow order (s8t436)"""
        o = (self.__dict__.get("porder") or {}).get(i)
        return o is not None and now <= o["until"] and o["kind"] == "follow"
    def awaits_heli(self, i, now):
        """bot i is under a 'meet the helicopter' field order (heli.gather, s8t436)"""
        o = (self.__dict__.get("porder") or {}).get(i)
        return o is not None and now <= o["until"] and o["kind"] == "heli"
    def _trail_tick(self, p, now):
        """s8t436 FOLLOWSWIM: the player's footsteps: list of (seq, x, z, wet, t)"""
        tr = self.__dict__.setdefault("_trail", [])
        if p is None or self.nav is None or self._hveh() is not None: tr.clear(); self.__dict__.get("_trk", {}).clear(); return
        if tr:
            d = math.hypot(p[0] - tr[-1][1], p[2] - tr[-1][2])
            if d > TRAIL_JUMP_M: tr.clear(); self.__dict__.get("_trk", {}).clear()
            elif d < TRAIL_GAP_M: return
        wet = bool(self.nav.swimming(p[0], p[2], p[1])) if hasattr(self.nav, "swimming") else False
        n = self.__dict__.get("_trn", 0) + 1; self._trn = n; tr.append((n, p[0], p[2], wet, now))
        while len(tr) > TRAIL_KEEP or (tr and now - tr[0][4] > TRAIL_S and len(tr) > 2): tr.pop(0)
    def _trail_at(self, i, b):
        """(index into the footsteps bot i is at, distance to it): the nearest one, never behind the one he had reached"""
        tr = self.__dict__.get("_trail") or (); k0 = self.__dict__.setdefault("_trk", {}).get(i, -1); best = None
        for k, q in enumerate(tr):
            if q[0] < k0: continue
            d = math.hypot(q[1] - b["x"], q[2] - b["z"])
            if best is None or d < best[1]: best = (k, d)
        return best
    def trail_goal(self, i, b, now, swims):
        """s8t436 FOLLOWSWIM -> (x, z, wait) the next of the player's footsteps for a follower with a swum stretch ahead of him (wait: close enough behind him), None =
        the ordinary follow rules"""
        if not FOLLOWSWIM_ON or not self.following(i, now): return None
        tr = self.__dict__.get("_trail") or ()
        if len(tr) < 2 or not any(q[3] for q in tr): return None
        o = self.porder[i]
        if o.get("air"): return None
        at = self._trail_at(i, b)
        if at is None or at[1] > TRAIL_NEAR_M: return None
        k = at[0]; last = max(j for j, q in enumerate(tr) if q[3])
        if k > last and not swims: return None   # across
        if at[1] < 6.0: self._trk[i] = tr[k][0]
        rank = sorted(o["men"]).index(i) if i in o["men"] else 0; back = TRAIL_BACK_M + TRAIL_RANK_M * rank
        L = 0.0; left = sum(math.hypot(tr[j + 1][1] - tr[j][1], tr[j + 1][2] - tr[j][2]) for j in range(k, len(tr) - 1))
        if left <= back and at[1] < 6.0 and last >= len(tr) - 2: return (b["x"], b["z"], True)   # he is in the water just ahead
        if at[1] > TRAIL_AHEAD_M: return (tr[k][1], tr[k][2], False)   # onto the footsteps first
        for j in range(k, len(tr) - 1):
            L += math.hypot(tr[j + 1][1] - tr[j][1], tr[j + 1][2] - tr[j][2])
            if L >= TRAIL_AHEAD_M: return (tr[j + 1][1], tr[j + 1][2], False)
        return (tr[-1][1], tr[-1][2], False)
    def _bank(self, i):
        """s8t436: the dry footstep where the player went into the water, for a follower who is still on that side; None = no water between"""
        tr = self.__dict__.get("_trail") or (); b = self.ctx.bots.get(i)
        if not FOLLOWSWIM_ON or not tr or b is None or b.get("x") is None or not any(q[3] for q in tr): return None
        at = self._trail_at(i, b)
        if at is None: return None
        for j in range(at[0], len(tr)):
            if tr[j][3]: return tr[max(0, j - 1)]
        return None
    def order_for(self, i, now):
        """-> the position tuple of bot i's player order (commander.def_pos form), None without one"""
        o = (self.__dict__.get("porder") or {}).get(i)
        if not o: return None
        if now > o["until"]: self.end_order(o, "time"); return None
        vn = getattr(self.crew, "vn", None)
        if o["kind"] == "follow":
            p = self._hpos()
            if p is None or o.get("air"): return None
            bk_ = self._bank(i)
            if bk_ is not None and not bk_[3]: return (bk_[1], bk_[2], vn.height(bk_[1], bk_[2]) if vn else p[1], self._human_hd(now), "ORDER: following the player into the water")   # s8t436 FOLLOWSWIM
            hd = self._human_hd(now); x, z = p[0] - FOLLOW_BACK_M * math.sin(math.radians(hd)), p[2] - FOLLOW_BACK_M * math.cos(math.radians(hd))
            def bad_(x_, z_):   # off the walking map, blocked, deep water (not a deck over it)
                k = self.nav._k(x_, z_)
                return k is None or self.nav.grid[k] or (hasattr(self.nav, "in_water") and self.nav.in_water(x_, z_) and k not in (getattr(self.nav, "deck", None) or ()))
            if bad_(x, z):
                x, z = p[0], p[2]
                if bad_(x, z): return None   # nothing to stand on by him: the men go on with their own points until there is
            return (x, z, vn.height(x, z) if vn else p[1], hd, "ORDER: following the player")
        return (o["x"], o["z"], vn.height(o["x"], o["z"]) if vn else 0.0, o["brg"], f"ORDER: {o['kind']} ({o.get('why', '')})")
    def give_order(self, men, now, **kw):
        """a player order for these rows (an older order of theirs ends for them)"""
        po = self.__dict__.setdefault("porder", {}); o = dict(t0=now, men=set(men), **kw)
        for m in men:
            q = po.get(m)
            if q is not None: q["men"].discard(m)
            po[m] = o; pm = self.ctx.plan.get(m)
            if pm and pm.get("state") in ("OBJ", "OBJHOLD", "WINHOLD", "WIN"): self.release(m)
        return o
    def drop_man(self, m):
        o = (self.__dict__.get("porder") or {}).pop(m, None)
        if o is None: return
        o["men"].discard(m); pm = self.ctx.plan.get(m)
        if pm and pm.get("state") == "OBJHOLD" and str(pm.get("dp_src") or "").startswith("ORDER"): self.release(m)
    def end_order(self, o, why):
        """s8t78 audit: a player order ended -> its holders (OBJHOLD at the order spot) re-pick (an attack squad's holders stood there for good)"""
        po = self.__dict__.setdefault("porder", {}); n = len(o["men"])
        for m in list(o["men"]):
            if po.get(m) is o: self.drop_man(m); self.ctx.inc("cmd_order_end_release")
        o["men"].clear(); o["until"] = -1e9
        self.ctx.log(f"CMD {'FIELD' if o.get('bot') else 'PLAYER'} order {o['kind']} ended ({why}), {n} men back to their squads")

    def _threat_brg(self, t, x, z, now, dflt=0.0):
        foes = self._squad_foes(t, x, z, 300.0, now)
        if not foes: return dflt
        f = min(foes, key=lambda q: math.hypot(q[0] - x, q[1] - z)); return math.degrees(math.atan2(f[0] - x, f[1] - z))

    def follow_tick(self, now):
        """every tick: orders that ended, men that left them, a following group re-slots when the player moved FOLLOW_MOVE_M"""
        po = self.__dict__.get("porder"); p = self._hpos()
        if FOLLOWSWIM_ON: self._trail_tick(p, now)
        if not po: return
        v = None; seen = set()
        for o in list(po.values()):
            if id(o) in seen: continue
            seen.add(id(o))
            if now > o["until"]: self.end_order(o, "time"); continue
            if o["kind"] == "follow":
                if p is None:
                    if now - o.setdefault("lost", now) > FOLLOW_LOST_S: self.end_order(o, "the player is dead")
                    continue
                o.pop("lost", None); pp = o.get("pp"); o["pp"] = (p[0], p[2])
                if pp is not None and math.hypot(p[0] - pp[0], p[2] - pp[1]) > FOLLOW_JUMP_M and not o.get("air"): self.end_order(o, "the player is somewhere else (respawned)"); continue
                if v is None: v = self._hveh() or {}
                if v.get("vtype") in PLANE_VT and (v.get("speed") or 0.0) > 15.0:
                    if not o.get("air"): self.end_order(o, "the player flies")
                    continue   # an order given in the air sleeps until he is out of the plane
                o.pop("air", None)
                if FOLLOWRIDE_ON: self._follow_ride(o, p, v, now)   # s8t429 FOLLOWRIDE
            for m in list(o["men"]):
                b = self.ctx.bots.get(m)
                if self.hits.team.get(m) not in (None, o.get("team")): self.drop_man(m); continue
                if b is None or b.get("x") is None: o.setdefault("gone", set()).add(m)
                elif m in o.get("gone", ()):
                    o["gone"].discard(m)
                    q = (p[0], p[2]) if o["kind"] == "follow" and p is not None else (o.get("x", b["x"]), o.get("z", b["z"]))
                    if math.hypot(b["x"] - q[0], b["z"] - q[1]) > FOLLOW_BACKIN_M: self.drop_man(m); self.ctx.inc("cmd_order_man_far")
            if not o["men"]: self.end_order(o, "nobody left"); continue
            if o["kind"] != "follow": continue
            a = o.get("anch")
            if a is None or math.hypot(p[0] - a[0], p[2] - a[1]) >= FOLLOW_MOVE_M:
                o["anch"] = (p[0], p[2])
                if a is not None:
                    for m in o["men"]:
                        pm = self.ctx.plan.get(m)
                        if pm and pm.get("state") == "OBJHOLD" and pm.get("defpos"): self.release(m); self.ctx.inc("cmd_follow_reslot")

    def _follow_ride(self, o, p, v, now):
        """s8t429 FOLLOWRIDE (USER 2026-12-12: 'I had 2 bots following me. I wanted them to board the huey with me'): the player sits in a vehicle that stands (or
        creeps) and has free seats -> the men who follow him get in too, as if he had called GET IN (again every FOLLOWRIDE_EVERY_S for those left)"""
        if not v or "H" not in (v.get("crew") or []): o.pop("ride", None); return
        if (v.get("speed") or 0.0) > 2.5 or now - (o.get("ride") or (None, -1e9))[1] < FOLLOWRIDE_EVERY_S: return
        if v.get("vtype") in PLANE_VT and not any(q.get("role") == "passenger" for q in (self.crew.seats(v) or [])[1:]): return   # a fighter has no seat for them
        first = (o.get("ride") or (None,))[0] != v["root"]; o["ride"] = (v["root"], now)
        men = {m for m in o["men"] if self._foot(m) and (self.ctx.plan.get(m) or {}).get("state") != "BOARD"}
        if not men or len(v.get("crew") or []) + len(v.get("pcrew") or []) >= len(self.crew.seats(v)): return
        if not any(self.ctx.bots.get(m) and math.hypot(self.ctx.bots[m]["x"] - v["x"], self.ctx.bots[m]["z"] - v["z"]) <= FOLLOWRIDE_M for m in men): return
        self.ctx.inc("cmd_follow_ride")
        if first: self.ctx.log(f"CMD PLAYER FOLLOW: the player got into {v.get('name')} - his men {sorted(men)} get in too")
        self._gi_only = men
        try: self._human_cmd(o.get("team"), p, "get_in", now)
        except Exception as e_:
            self.ctx.inc("cmd_follow_ride_exc"); self.ctx.log(f"CMD PLAYER FOLLOW ride failed {e_!r}")
        finally: self._gi_only = None

    def human_tick(self, now):
        r = getattr(self, "radio", None)
        if r is None: return
        q = self.__dict__.setdefault("_hq", [])
        if r.human_cmds: q.extend(r.human_cmds); r.human_cmds = []
        if not q: return
        h = self.human; t = getattr(h, "team", None); p = self._hpos()
        if t not in (1, 2):   # v59z100: the team of the vehicle he sits in, else the last team known
            v = self._hveh(); t = self.crew.own_team(v) if (v is not None and getattr(self, "crew", None) is not None) else None
        if t in (1, 2): self._ht = t
        else: t = self.__dict__.get("_ht")
        if t not in (1, 2) or p is None:
            # v59z100: an order is kept HCMD_KEEP_S for the player's position / team to be known, then dropped WITH a log line (was: dropped at once, silently)
            keep = [c for c in q if now - c[0] <= HCMD_KEEP_S]
            for c in q:
                if c not in keep: self.ctx.inc("cmd_player_dropped"); self.ctx.log(f"CMD PLAYER {c[1].upper()}: dropped - the player's {'team' if t not in (1, 2) else 'position'} is not known")
            self._hq = keep; return
        cmds = list(q); self._hq = []
        for _, name, fl in cmds:
            try: self._human_cmd(t, p, name, now)
            except Exception as e:
                self.ctx.inc("cmd_human_exc"); self.ctx.log(f"CMD player order {name} failed {e!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])

    def _heli_go(self, now, log):
        """s8t436 HELIGROUP (1): the player sits in a bot-flown helicopter that stands on the ground and says GO -> it lifts off at once"""
        from . import heli as _hm
        v = self._hveh(); a = self._air()
        if not _hm.HELIGROUP_ON or v is None or a is None or not _hm.is_heli(a, v): return False
        d = self.crew.driver_of(v); st = a.st.get(d) if d is not None else None
        if st is None or not st.get("heli") or st.get("phase") not in ("board", "pickup"): return False
        a.__dict__.setdefault("_hgo", {})[v["root"]] = now; self.ctx.inc("cmd_player_heli_go"); log(f"{v.get('name')} (bot{d}) takes off now"); self._say(d, "roger_l", now, urgent=True); return True
    def _nearest_squad(self, t, p, maxd, ok=lambda s: True):
        best = None
        for s in self.sq[t].values():
            if not s["members"] or not ok(s): continue
            L = s.get("leader")
            if L is None or not self._foot(L): continue
            b = self.ctx.bots[L]; d = math.hypot(b["x"] - p[0], b["z"] - p[2])
            if d <= maxd and (best is None or d < best[0]): best = (d, s)
        return best

    def _heli_support(self, t, p, now, log):
        """s8t436 HELISUP (rule at heli.HELISUP_ON): the player's radio 14 in a mod that calls it 'Requesting helicopter support' -> True (answered)"""
        from . import heli as _hm
        from .radio import says
        a = self._air()
        if not _hm.HELISUP_ON or a is None or not says(self.ctx, "RADIO_APC_SUPPORT"): return False
        r = _hm.support_call(a, t, p[0], p[2], "H", now, "player radio")
        if r is not None: log(f"helicopter support: gunship of bot{r[0]}, {r[1]:.0f} m away"); self._say(r[0], "roger", now, urgent=True); return True
        if not any(_hm.is_heli(a, v) and self.veh.alive(v) for v in self.veh.v.values()): return False   # a map without helicopters: the tank rule
        log("no own gunship with a bot pilot"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return True
    def _nearest_bot(self, t, p, maxd=200.0):
        best = None
        for j, b in self.ctx.bots.items():
            if b.get("kind") != 2 or self.hits.team.get(j) != t or not self._foot(j) or not self.ab.controlled(j): continue
            d = math.hypot(b["x"] - p[0], b["z"] - p[2])
            if d <= maxd and (best is None or d < best[0]): best = (d, j)
        return best[1] if best else None

    def _at_wheel(self, j):
        """s8t436 (FACT [V Op Hastings 23:47]: the pilot of a waiting Huey was taken as a follower): bot j drives / flies a vehicle (his row can look like a man on foot)"""
        try:
            v = self.crew.vehicle_of_bot(j); return v is not None and self.crew.driver_of(v) == j
        except Exception: return False
    def _air(self): return getattr(getattr(self.crew, "naval", None), "air", None)
    def _answer(self, t, p, key, now):
        """v59z219: the man on foot nearest the player within ANSWER_M says it (local radio is shown within 70 m); nobody there = nothing"""
        j = self._nearest_bot(t, p, ANSWER_M)
        if j is not None: self._say(j, key, now, urgent=True)
    def _human_cmd(self, t, p, name, now):
        self.ctx.inc("cmd_player_" + name); log = lambda m: self.ctx.log(f"CMD PLAYER {name.upper()}: {m}")
        if name in ("follow", "stick"):
            # v59z46 (USER s8t88: 'I used "follow me" a couple times and it did not seem to work'; FACT [V log]: sq5 was picked with its leader 104-119 m
            # away, then re-slotted 38x as the player moved 15 m steps); v59z219: the FOLLOW_MEN men nearest the player, whatever their squads
            ds_ = []; v_ = self._hveh() or {}; fl_ = v_.get("vtype") in PLANE_VT and (v_.get("speed") or 0.0) > 15.0
            if fl_: ds_ = [(0.0, j) for j in (v_.get("crew") or []) if isinstance(j, int) and self.hits.team.get(j) == t and self.ab.controlled(j)]   # in the air: the men aboard (FACT [V 23:51:54]: FOLLOW, then BAIL OUT from a C47)
            for j, bj in () if fl_ else self.ctx.bots.items():
                if not self._foot(j) or self.hits.team.get(j) != t or not self.ab.controlled(j) or self._at_wheel(j): continue
                if (self.ctx.plan.get(j) or {}).get("state") in ("BOARD", "DISARM", "MINE", "VEXP", "BREACH"): continue
                ds_.append((math.hypot(bj["x"] - p[0], bj["z"] - p[2]), j))
            ds_.sort(); near_ = [q for q in ds_ if q[0] <= FOLLOW_NEAR_M] or [q for q in ds_ if q[0] <= FOLLOW_PICK_M]
            if not near_: log("no man on foot within %.0f m" % FOLLOW_PICK_M); self._answer(t, p, "negative_l", now); return
            o = self.give_order([j for _, j in near_[:FOLLOW_MEN]], now, kind="follow", until=now + FOLLOW_S, team=t, air=fl_)
            log(f"{len(o['men'])} men {sorted(o['men'])} ({near_[0][0]:.0f}-{near_[min(len(near_), FOLLOW_MEN) - 1][0]:.0f} m away) follow the player for {FOLLOW_S:.0f} s"); self._answer(t, p, "roger_l", now)
        elif name == "hold":
            n = 0
            for o in {id(q): q for q in (self.__dict__.get("porder") or {}).values()}.values():
                if o.get("team") != t or o["kind"] != "follow": continue
                al = [self.ctx.bots[m] for m in o["men"] if self._foot(m)]
                rf = (sum(q["x"] for q in al) / len(al), sum(q["z"] for q in al) / len(al)) if al else (p[0], p[2])
                o.update(kind="hold", until=now + HOLD_S, x=rf[0], z=rf[1], brg=self._threat_brg(t, rf[0], rf[1], now, self._human_hd(now)), why="player: hold position"); n += len(o["men"])
                for m in o["men"]:
                    pm = self.ctx.plan.get(m)
                    if pm and pm.get("state") == "OBJHOLD" and pm.get("defpos"): self.release(m)
            log(f"{n} following men hold their position"); self._answer(t, p, "roger_l" if n else "negative_l", now)
        elif name in ("go", "attacking", "enemy_flag") and self._heli_go(now, log): return
        elif name in ("go", "attacking", "enemy_flag"):
            n = 0
            for o in {id(q): q for q in (self.__dict__.get("porder") or {}).values()}.values():
                if o.get("team") == t and not o.get("bot"): n += len(o["men"]); self.end_order(o, "player: " + name)   # s8t374: field-job orders (objfield, bot=True) are not the player's
            g_ = mv_ = 0
            if self._hveh() is None:   # v59z219: the player on foot - men near him who halt in a fire-and-movement position go on
                fm_ = getattr(self, "fm", None); sk_ = fm_.__dict__.setdefault("skip", {}) if fm_ is not None else {}
                for j, bj in self.ctx.bots.items():
                    if not self._foot(j) or self.hits.team.get(j) != t or not self.ab.controlled(j) or math.hypot(bj["x"] - p[0], bj["z"] - p[2]) > FOLLOW_NEAR_M: continue
                    pl_ = self.ctx.plan.get(j) or {}; s_ = self.squad_of(j)
                    if pl_.get("state") in ("OBJ", "BOARD", "MOVE", "FMOVE"): mv_ += 1   # he is going
                    if pl_.get("state") not in ("OBJHOLD", "HOLD") or not s_ or not s_["task"] or s_["task"][0] != "attack": continue
                    sv_ = (getattr(self.perc, "seen", None) or {}).get(j) if self.perc is not None else None
                    if sv_ and now - sv_[1] < 2.0: continue   # he sees an enemy: he fights
                    sk_[j] = now + GO_SKIP_S; self.release(j); g_ += 1
                self.ctx.inc("cmd_player_go_men", g_)
            log(f"{n} men back to their commander tasks, {g_} halted men sent on, {mv_} going already")
            key_ = "roger_l" if n or g_ or mv_ else ("negative_l" if name == "go" and self._hveh() is None else None)
            if key_: self._answer(t, p, key_, now)
        elif name == "take_cover":
            mem = (self.perc.mem.get(t) or {}) if self.perc is not None else {}   # s8t78 audit: keep the threat's height (was y 0 = under the terrain)
            foes = [(v[0], v[1], v[2]) for v in mem.values() if now - v[3] < 12.0 and math.hypot(v[0] - p[0], v[2] - p[2]) < 300.0]
            th = min(foes, key=lambda q: math.hypot(q[0] - p[0], q[2] - p[2])) if foes else None
            n = 0; first = None
            for j, b in self.ctx.bots.items():
                if b.get("kind") != 2 or self.hits.team.get(j) != t or not self._foot(j) or not self.ab.controlled(j): continue
                if math.hypot(b["x"] - p[0], b["z"] - p[2]) > COVER_R_M: continue
                tc = getattr(self, "take_cover", None)
                if tc is not None and tc(j, th, now): n += 1; first = j if first is None else first
            log(f"{n} bots within {COVER_R_M:.0f} m take cover" + (f" from ({th[0]:.0f},{th[2]:.0f})" if th else "")); self._say(first, "roger_l", now, urgent=True)
        elif name == "reinforcement":
            bs = self._nearest_squad(t, p, ASSIST_MAX_M, ok=lambda s: not self.squad_ordered(s, now) and not self._needs_help(t, s, now))
            if bs is None: log("no free squad"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
            d, s = bs; self.give_order([m for m in s["members"] if self._foot(m) and not self.ordered(m, now)], now, kind="assist", until=now + ASSIST_S, team=t, x=p[0], z=p[2], brg=self._threat_brg(t, p[0], p[2], now, self._human_hd(now)), why="reinforcing the player")
            log(f"sq{s['id']} ({d:.0f} m away) comes to the player at ({p[0]:.0f},{p[2]:.0f})"); self._say(s.get("leader"), "roger", now, urgent=True)
        elif name == "pickup":
            try:   # s8t423 HELICALL (rule at brainlib/heli.py HELICALL_ON): EoD / DC - a free own transport helicopter flies to him first
                from . import heli as _hm
                air_ = getattr(getattr(self.crew, "naval", None), "air", None)
                hc_ = _hm.call(air_, t, p[0], p[2], "H", now, "player radio PICKUP") if air_ is not None else None
            except Exception as e_: hc_ = None; self.ctx.inc("cmd_heli_call_exc"); log(f"helicopter call exception {e_!r}")
            if hc_ is not None:
                log(f"helicopter (bot{hc_[0]}, {hc_[1]:.0f} m away) flies to the player"); self._say(hc_[0], "roger", now, urgent=True); self.ctx.inc("cmd_player_pickup_heli"); return
            best = None
            for v, drv in self._own_vehicles(t, ("jeep", "apc")):
                free = len(self.crew.seats(v)) - len(v.get("crew") or []) - len(v.get("pcrew") or [])
                d = math.hypot(v["x"] - p[0], v["z"] - p[2])
                if free > 0 and d <= PICKUP_R_M and (best is None or d < best[0]): best = (d, v, drv)
            if best is None: log("no own jeep / APC with a free seat and a bot driver"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
            d, v, drv = best; st_ = self.crew.vstate(v); st_.pop("pk_at", None); st_["pickup"] = (p[0], p[2], now)   # s8t78 audit: a stale arrival time ended a 2nd pickup at once
            log(f"{v.get('name')} (bot{drv}, {d:.0f} m away) drives to the player"); self._say(drv, "roger", now, urgent=True)
        elif name in ("air", "arty"):
            foes = self._squad_foes(t, p[0], p[2], REQ_R_M, now)
            src = self._planes(t) if name == "air" else [(v, d) for v, d in self._own_vehicles(t, ("arty",))]
            if not foes or not src: log(("no known enemies within %.0f m" % REQ_R_M) if not foes else "no crewed " + ("plane" if name == "air" else "artillery")); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
            f = min(foes, key=lambda q: math.hypot(q[0] - p[0], q[1] - p[2])); grp = [q for q in foes if math.hypot(q[0] - f[0], q[1] - f[1]) < 40.0]
            x, z = sum(q[0] for q in grp) / len(grp), sum(q[1] for q in grp) / len(grp)
            self.ctx.__dict__.setdefault("air_req" if name == "air" else "arty_req", {})[t] = (x, z, now, "player request")
            log(f"on {len(grp)} known enemies at ({x:.0f},{z:.0f})"); self._say(src[0][1], "roger", now, urgent=True)
        elif name == "apc" and self._heli_support(t, p, now, log): return
        elif name in ("apc", "antitank"):
            tanks = [(math.hypot(v["x"] - p[0], v["z"] - p[2]), v, d) for v, d in self._own_vehicles(t, TANK_ROLES)]
            if not tanks: log("no own tank with a bot driver"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
            dd, v, drv = min(tanks, key=lambda q: q[0]); self.crew.vstate(v)["cmd_goal"] = (p[0], p[2], now); self.crew.vstate(v)["cmd_goal_src"] = "player"
            log(f"{v.get('name')} (bot{drv}, {dd:.0f} m away) comes to the player"); self._say(drv, "roger", now, urgent=True)
        elif name == "repairs":   # v59z52 (USER s8t97: 'Request repair radio command didn't work when I was in a tank'; FACT [V s8t97]: 'RADIO HUMAN says REPAIRS (54)' -> cmd_player_ignored)
            W = next((v for v in self.veh.v.values() if "H" in (v.get("crew") or []) and self.veh.alive(v)), None)
            eng = getattr(self, "engineer", None)
            if W is None or eng is None: log("the player is not in a vehicle" if W is None else "no engineer module"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
            best = None
            for j, b in self.ctx.bots.items():
                if b.get("kind") != 2 or self.hits.team.get(j) != t or not self._foot(j) or not self.ab.controlled(j): continue
                if eng.idx(j, "RepairPack") is None: continue
                pj = self.ctx.plan.get(j) or {}
                if pj.get("state") in REPAIR_BUSY: continue
                d = math.hypot(b["x"] - W["x"], b["z"] - W["z"])
                if d <= REPAIR_CALL_M and (best is None or d < best[0]): best = (d, j)
            if best is None: log(f"no free engineer within {REPAIR_CALL_M:.0f} m of the {W.get('name')}"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
            d, j = best
            if self.ctx.plan.get(j): self.release(j)
            self.ctx.plan[j] = dict(state="REPAIR", root=W["root"], t0=now, ph="walk", hp0=W.get("hp"), gain_t=None, best=W.get("hp"), vpos=(W["x"], W["z"]), max_s=REPAIR_CALL_S, why="player request")
            eng.claim[W["root"]] = j; self.ctx.inc("cmd_player_repair")
            log(f"engineer bot{j} ({d:.0f} m away) repairs the player's {W.get('name')} (hp {W.get('hp')})"); self._say(j, "roger", now, urgent=True)
        elif name == "medic" and MEDIC_CALL_ON:   # s8t368 MEDICCALL (rule at MEDIC_CALL_ON)
            med = getattr(self, "medic", None); best = None
            if med is not None and self._hveh() is None:
                for j, b in self.ctx.bots.items():
                    if b.get("kind") != 2 or self.hits.team.get(j) != t or not self._foot(j) or not self.ab.controlled(j): continue
                    if med.medpack_index(j) is None or (self.ctx.plan.get(j) or {}).get("state") in REPAIR_BUSY: continue
                    d = math.hypot(b["x"] - p[0], b["z"] - p[2])
                    if d <= MEDIC_CALL_M and (best is None or d < best[0]): best = (d, j)
            if best is None:
                self.ctx.inc("cmd_player_medic_none"); log("the player is in a vehicle" if med is not None and self._hveh() is not None else f"no free medic within {MEDIC_CALL_M:.0f} m")
                self._answer(t, p, "negative_l", now); return
            d, j = best; inv_ = med.items.inv.get(j) or {}; r_ = med.radius(inv_.get("body", 0)) if inv_ else None
            if self.ctx.plan.get(j): self.release(j)
            self.ctx.plan[j] = dict(state="HEALGO", tj="H", r=max(1.5, (r_ or 10.0) - 1.0), t0=now, max_s=MEDIC_CALL_S, why="player call")
            self.ctx.inc("cmd_player_medic_go"); log(f"bot{j} -> player {d:.0f} m"); self._say(j, "roger_l", now, urgent=True)
        elif name == "get_in":
            # v59z98 (USER Market Garden test 5: 'Get in didn't seem to work very well, but get out worked'. FACTS [V test 5 log + code]: the
            # player's radio reached the brain - 10 'RADIO HUMAN says GET_IN' in 31 s from a Kubelwagen at the Axis base, own men within
            # 30 m 6 -> 1 - but GET_IN (51) and BAIL_OUT (42) had no handler: both were counted 'cmd_player_ignored'). GET IN: the player's
            # vehicle has free seats -> that many of the nearest own bots on foot within GETIN_R_M get a BOARD plan for it (gunner seats
            # first, then passengers); the player on foot -> the nearest own bots on foot (up to GETIN_FOOT_N) take the nearest vehicle of
            # the team that stands empty within GETIN_R_M of him. A repeated call while bots are still walking to that vehicle adds nobody.
            from . import crew as _cm
            cr = self.crew
            W = next((v for v in self.veh.v.values() if "H" in (v.get("crew") or []) and self.veh.alive(v)), None)
            only_ = self.__dict__.get("_gi_only"); rm_ = GETIN_R_M if only_ is None else FOLLOWRIDE_M   # s8t429 FOLLOWRIDE: the player's followers only
            def foot_bots(x, z):
                out = []
                for j, b in self.ctx.bots.items():
                    if b.get("kind") != 2 or self.hits.team.get(j) != t or not self._foot(j) or not self.ab.controlled(j) or self._at_wheel(j): continue
                    if only_ is not None and j not in only_: continue   # s8t429 FOLLOWRIDE
                    if (self.ctx.plan.get(j) or {}).get("state") in ("BOARD", "REPAIR", "DISARM", "MINE", "VEXP"): continue
                    d = math.hypot(b["x"] - x, b["z"] - z)
                    if d <= rm_: out.append((d, j))
                return sorted(out)
            def send(j, V, seat):
                # v59z219 (USER GET IN at an Lcvp, Mimoyecques 23:59:43-00:00:26. FACTS [V log]: 8 of 8 accepted calls failed - 6 BOARD plans overwritten by
                # the exit walk (ferry.exiting), 2 of swimmers replaced by swim_board (no shore_craft in the plan)): the exit walk ends, a floating landing
                # craft's plan is a shore-craft plan (kept while swimming, the craft rules take the man over)
                if self.ctx.plan.get(j): self.release(j)
                self.ctx.plan[j] = dict(state="BOARD", root=V["root"], seat=seat, t0=now, tries=0, tu=0.0, path=None, goal=None, vpos=(V["x"], V["z"]), back=_cm.BOARD_REAR_M, tu_wall=1e18, why="player GET IN")
                nv_ = getattr(cr, "naval", None); fy_ = getattr(nv_, "ferry", None)
                if fy_ is not None: fy_.exiting.pop(j, None)
                (cr.__dict__.get("bailed") or {}).pop((j, V["root"]), None)
                if fy_ is not None and V.get("vtype") == "VTLcvp" and nv_.craft_ship(V) is None:
                    self.ctx.plan[j].update(shore_craft=V["root"], shore_team=t, tmax=GETIN_CRAFT_S); bj_ = self.ctx.bots.get(j) or {}
                    nv_.__dict__.setdefault("getin_t", {})[(j, V["root"])] = now + GETIN_CRAFT_S   # counted from the order (naval.getin_stays); note_shore_board sets the boarding time
                    if cr.bot_swimming(bj_): self.ctx.plan[j]["swimmer"] = True   # (hazards keeps such a plan in the water)
                    if bj_.get("x") is not None and not cr.reach_any(V, bj_, free_only=True):
                        sp_ = cr.swim_point(V, bj_)
                        if sp_ is not None: self.ctx.plan[j]["swim_pt"] = sp_
                self.ctx.inc("cmd_player_getin_bot")
            if W is not None:
                seats = cr.seats(W); coming = sum(1 for pj in self.ctx.plan.values() if pj.get("state") == "BOARD" and pj.get("root") == W["root"])
                free = len(seats) - len(W.get("crew") or []) - len(W.get("pcrew") or []) - coming
                if free <= 0: log(f"the player's {W.get('name')} has no free seat ({len(seats)} seats, crew {W.get('crew')}, {coming} bots on their way)"); return
                cands = foot_bots(W["x"], W["z"])[:free]
                if not cands: log(f"no own bot on foot within {GETIN_R_M:.0f} m of the player's {W.get('name')}"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
                for d, j in cands: send(j, W, "gunner" if len(seats) > 1 and any((q.get("weapons") for q in seats[1:])) else "passenger")
                log(f"{len(cands)} bot(s) {[j for _, j in cands]} board the player's {W.get('name')} ({free} free seats; nearest {cands[0][0]:.0f} m)"); self._say(cands[0][1], "roger", now, urgent=True)
            else:
                best = None
                for V in self.veh.v.values():
                    if not self.veh.alive(V) or occupied(V) or cr.own_team(V) not in (None, t) or V.get("speed", 0.0) > 1.0: continue
                    if cr.role(V) not in ("tank", "td", "apc", "jeep", "arty"): continue
                    d = math.hypot(V["x"] - p[0], V["z"] - p[2])
                    if d <= GETIN_R_M and (best is None or d < best[0]): best = (d, V)
                if best is None: log(f"the player is on foot and no empty vehicle of the team stands within {GETIN_R_M:.0f} m"); self._say(self._nearest_bot(t, p), "negative", now, urgent=True); return
                V = best[1]; cands = foot_bots(p[0], p[2])[:min(GETIN_FOOT_N, max(1, len(cr.seats(V)) - 1))]   # one seat is left for the player
                if not cands: log(f"no own bot on foot within {GETIN_R_M:.0f} m of the player"); return
                for n_, (d, j) in enumerate(cands): send(j, V, "gunner" if n_ == 0 and any(q.get("weapons") for q in cr.seats(V)[1:]) else "passenger")
                log(f"{len(cands)} bot(s) {[j for _, j in cands]} board the empty {V.get('name')} {best[0]:.0f} m from the player (the driver seat is left for him)"); self._say(cands[0][1], "roger", now, urgent=True)
        elif name == "bail_out" or (name == "abandon" and ABANDON_ON and self._hveh() is not None):
            # v59z98 BAIL OUT: every bot in the player's vehicle gets out (crew.request_exit); the player on foot -> the crews of own
            # vehicles within BAIL_R_M of him
            # s8t332 (FH Iwo 21:23 FACT [V log]: 'RADIO HUMAN says ABANDON (53, local)' at 21:23:05 from the beached LVT4 -> cmd_player_ignored): ABANDON
            # from a player in a vehicle = BAIL OUT for that vehicle [D]
            cr = self.crew
            W = next((v for v in self.veh.v.values() if "H" in (v.get("crew") or []) and self.veh.alive(v)), None)
            if name == "abandon": self.ctx.inc("cmd_player_abandon")
            vs = [W] if W is not None else [V for V in self.veh.v.values() if self.veh.alive(V) and cr.own_team(V) == t and math.hypot(V["x"] - p[0], V["z"] - p[2]) <= BAIL_R_M]
            out = [(j, V["root"]) for V in vs for j in (V.get("crew") or []) if isinstance(j, int) and self.hits.team.get(j) == t and self.ab.controlled(j)]
            for j, r_ in out: cr.__dict__.setdefault("bailed", {})[(j, r_)] = now   # v59z219: not offered that craft again for 60 s
            if len(vs) > 1:   # s8t428 APCCLOSE (5) (facts at crew.APCCLOSE_ON): 01:11:56 two APCs side by side - the crews sat in each other's 2 s later
                from .crew import APCCLOSE_ON as _acl
                for j, _ in out if _acl else ():
                    for V in vs: cr.__dict__["bailed"][(j, V["root"])] = now
            for j, r_ in out: cr.request_exit(j, "player BAIL OUT", now, root=r_); self.ctx.inc("cmd_player_bail_bot")   # v59z187: the vehicle it is for (naval._order_exit serves plane / boat seats)
            out = [j for j, _ in out]
            log(f"{len(out)} bot(s) {out} leave " + (f"the player's {W.get('name')}" if W is not None else f"{len(vs)} vehicle(s) within {BAIL_R_M:.0f} m of the player"))
        else:
            self.ctx.inc("cmd_player_ignored")
