"""v59r BRAIN-CHOSEN SPAWN POINT (USER 2026-11-05: respawn on 'the game's normal wave timer'; spawn point 'brains choosing. I.e. for infantry,
closer to the combat/a vehicle that it wants to board/a strategic point it deems fit, Naval spawns - closer to the landing craft if the AI wants
to get in a landing craft, closer to the planes if the AI wants to get in a plane, etc.').
FACTS [V static BF1942.exe, REFERENCE 'BRAIN-CHOSEN SPAWN']: [P+0xC4] = spawn GROUP id; the game picks a random valid point of the group
(0x485E20); DLL v103zf: 'spawngroups' -> 'spgrp <id> <team> <usable> x,y,z ...' (points learned from real spawns), 'spawnpref <row> <id> x y z'
-> at the spawn the group is set (if it is that team's and usable) and the pick keeps the sampled point nearest (x, z). The wave timer is the
game's (untouched). Works on every map: groups come from the game, targets from the map's control points / the brain's vehicles.
TARGET [D] (v59z39: replaced by the costed choice in _target - ship post / plane / landing craft / own land group): (1) a map with ships: an own landing craft hanging on an own ship with free seats (spread over the crafts by bot index);
(2) the bot's last objective control point if the team does not own it, else the nearest control point the team does not own (v59v: capturable
points only - crew.capturable, vehicles.json cp_capturable);
(3) none -> the game's own group and point. Planes: not a target yet (no brain plane controller - a pilot would only sit) [D]."""
import math
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .core import person_row   # s8t347

GROUPS_EVERY_S = 20.0   # [D] refresh of the group list (new points are learned at every spawn)
from . import spawntrap as _TRAP   # s8t490
SEL_EVERY_S = 1.0       # [D] preference refresh for dead bots (the DLL keeps one for 30 s)
RESEND_S = 10.0
JOB_BAD_S = 180.0            # [D] v59z41
JOB_NEAR_M = 120.0           # [D] v59z39: a vehicle job needs an own spawn point this near the vehicle
WAKE_JOB_M = 200.0           # [D] s8t453 VEHWAKE (rules at crew.VEHWAKE_ON): a vehicle that has stood empty (crew.veh_waking) is a job from own points this near
EXPLORE_S, EXPLORE_MAX, CRAFT_UNREACH_S = 20.0, 3, 60.0   # [D] v59z53c: spawn at an own group with no known point every 20 s, 3 tries per group / skip a craft men on deck could not reach for 60 s
SPAWN_JITTER_M = 40.0   # [D] v59z55: random walking-metre cost added per option per pick (variety)
LCT_COST = -60.0            # [D] s8t455 LCTSPAWN: before the empty tanks on land (VEH_COST)
JOB_S = 60.0                 # [D] v59z39: a spawn job reserves its seat this long (= crew.SPAWN_JOB_S)
LAND_CACHE_S = 5.0           # [D] land spawn cost cache per (team, point)
POST_COST, PLANE_COST = 120.0, 100.0   # [D] v59z52 (USER s8t97 favour land spawns): a missing ship post / a free plane cost this many walking metres (was -2 / -1 = always first: s8t97 25 of 66 US spawns went to PrinceOW gun posts)
VEH_COST, VEH_LIGHT_COST, GUN_COST, BLEED_SHIP_M = -3.0, 60.0, 40.0, 150.0   # [D] v59z52: empty own tank first; jeep / APC / artillery, a wanted map gun; ship / plane / craft surcharge while bleeding
# s8t409 OBJNOVEH (BoB round 2: 2 x 'SPAWNSEL botN t2 dead -> veh Britain_Factory_AI as driver at (1228,1728)' - the objective target rows that
# objmode adds to the vehicle table (vehicles.extra_rows, key 'objective') were offered as land vehicles). RULE: no spawn job on an objective row.
try:
    from . import switches as _sw409; OBJNOVEH_ON = _sw409.flag("objnoveh", True)
except Exception: OBJNOVEH_ON = True
CRAFT_K, CRAFT_OVERHEAD_M = 0.4, 150.0   # [D] landing craft cost = straight m x CRAFT_K + overhead (walking-metre equivalent)
CRAFT_FIXED_S, WALK_MS = 21.0, 2.5   # v59z48 [V s8t91 FERRY phase times / REFERENCE brain run 2.1-2.9 m/s] -> _craft_over
CRAFT_NOTASK_COST = 0.0      # [D] no squad task: a landing craft first (the v59r rule)
RIDE_NEAR_M = 250.0          # [D] v59z173: a landing craft / plane at rest this near a water-cut spawn point keeps it a land option (see _wet_cut)
ABSENT_S, ABSENT_MAX_S, DPICK_HOLD_S = 2.0, 60.0, 6.0   # [D] v59z101: see SpawnSel.tick
STANDING_S = 8.0             # [D] v59z45: standing spawn preference refresh for LIVING bots (the DLL keeps one 30 s)
HOLD_GID = -1                # v59z187: 'spawnpref <row> -1 ..' = DLL v105l keeps the AI dead (spawn hold)
GATE_NEAR_M, GATE_REL_S, HOLD_REPICK_S = 250.0, 30.0, 3.0   # [D] v59z187 _gate: a boat / man this near an own cut-off spawn point is 'at the base';
                             # a released dead bot counts as coming this long; a held dead bot is picked again this often
# s8t336 STATIONARY GUN VEHICLES ARE NO TRANSPORT (USER 2026-12-04 'Yes, look into them': the Foy stuck spots). FACTS [V r1-r6 logs; scratchpad t336 check:east,
# vgun_scan2.py]: 268 'SPAWNSEL ... -> veh Mortar as driver' jobs in five rounds (+ 48 Pak40) - each costed 61-74 against 331-398 m of walking, i.e. a
# stationary mortar priced like a ride, mostly for squads attacking the windmill; the spawn-job pin (crew._spawn_job_pick) boards it although free boards
# skip non-mobile vehicles; the man sat 25 s with nothing to fire at (3 of 74 idle leaves at the east guns fired a round, E13 0 of 60) and left - into the
# closed sandbag ring of the east Mortar E10 (1617.3,1056.7): 53 of 53 entries there, STUCKMAP (1610,1050) x551. RULE [D]: a non-mobile land vehicle that
# gunuse knows as a vehicle gun is a spawn job only while gunuse would man it - known enemies in its arc (arc_enemies), and when only the expected-approach
# reason holds, for the dead man's own squad - and not inside a point the enemy holds (gunuse.enemy_cp); a non-mobile vehicle gunuse does not know stays a
# job as before. Switch 'staticjob'.
try:
    from . import switches as _sw36; STATIC_REASON = _sw36.flag("staticjob", True); LCTSPAWN_ON = _sw36.flag("lctspawn", True)   # s8t455 LCTSPAWN (rules at crew.LCT_REEF_ON)
except Exception: STATIC_REASON = True
# s8t348 A SEATED MAN IS NOT DEAD (USER Iwo Jima co-op test 2026-12-06: 'Allied bots seem to not take the planes as frequently as they should').
# FACTS [V bf42brain.log 01:31-01:38]: bot9 VANISH 01:31:57 entering the Lcvp at the PrinceOW (the B row of a seated passenger goes, the V row lists
# him: 'crew [bot9:...]' 01:32:00), 'SPAWNSEL bot9 t2 dead -> plane Corsair as driver' 01:31:59 = the absent rule 2 s later, 'SPAWNJOB bot9 plane Corsair
# as driver not taken: bot on land/water ... 566 m ... 56 s after the job'; bot44 the same with the SBD (01:33:14 -> 01:34:10); 11 'not taken' jobs
# (2 planes, 9 landing craft seats) in 6.8 min; the 2026-12-02 Iwo round too (bot30, SBD). A job reserves its seat JOB_S. RULE [D] (switch seatedalive):
# a missing row whose bot a vehicle's crew list names is a living passenger - no absent pick; such a bot's pending dead pick and spawn job are dropped.
try: SEATED_ALIVE = _sw36.flag("seatedalive", True)
except Exception: SEATED_ALIVE = True
# s8t364 SHIPREP (USER 2026-12-07 Wake test: 'an engineer or two should spawn on the ship and repair it'; FACTS and RULES at engineer.SHIPREP_FRAC):
# a dead bot of a team whose ship with spawn points is below SHIPREP_FRAC, with fewer than SHIPREP_N repairers, gets a 'repair' post job on it
# (_shiprep, before every other choice); 'repair' jobs reserve no seat (_resv). Switch 'shiprep'.
try: SHIPREP_ON = _sw36.flag("shiprep", True)
except Exception: SHIPREP_ON = True
# s8t368 SOLOALIVE (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log]: 'SPAWNSEL bot62 t2 dead' 01:36:08, 2 s after his number-key seat change in a
# lone M3A1 (VANISH 01:36:06: the DLL relinks the soldier at the new seat, the V row did not list him - 'crew -' 01:36:35), so the seatedalive rule missed
# him. RULE [D] (switch soloseat, rule at soloswap SOLOSEAT_ON): a missing row of a bot in a running seat swap job (crew.solo.busy, at most
# soloswap.SOLO_BUSY_MAX_S after its start) is a living man - no absent pick ('last seen' kept fresh); review: not when his last hp read is 0 or his row
# has been gone over soloswap.SOLO_DEAD_GAP_S (the job is dropped, the absent clock runs from his last row). 0 = as before.
try: SOLOALIVE_ON = _sw36.flag("soloseat", True)
except Exception: SOLOALIVE_ON = True
# s8t368 EXITALIVE (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log]: 01:30:57 'GUNRELEASE bot4 leaves the Hatsuzuki gun' + 'VANISH bot4' (a seat
# exit drops the B row ~2 s), 01:30:59 'SPAWNSEL bot4 t1 dead -> craft Daihatsu as passenger' (a land Daihatsu 1256 m off) + 'KITSEL ... dead -> ASSAULT'
# while he stood on the Hatsuzuki deck (LADTRACE); the job then marked that Daihatsu spawn_job_bad ('not taken', crew._spawn_job_pick). RULE [D] (switch
# exitalive): a missing row of a bot with an exit order / seat use within EXIT_ALIVE_S (ctx.exit_t: crew.request_exit / _exit_tick, GUNRELEASE leave,
# BOARDSEAT entered) is a living man - no absent pick ('last seen' kept fresh, counter spawnsel_exit_alive); a spawn job made within EXIT_JOB_S of such a
# stamp marks no spawn_job_bad when not taken (crew, counter spawnjob_exit_nobad). 0 = as before.
try: EXIT_ALIVE_ON = _sw36.flag("exitalive", True)
except Exception: EXIT_ALIVE_ON = True
EXIT_ALIVE_S, EXIT_JOB_S = 4.0, 8.0


class SpawnSel:
    def __init__(self, ctx, health, crew, cps, nav):
        self.ctx, self.health, self.crew, self.cps, self.nav = ctx, health, crew, cps, nav
        ctx.spawnsel = self   # v59z162: naval.deck_spawn reads 'sent' (the group each bot was sent to spawn in)
        self.groups = {}; self._pend = {}; self.sent = {}; self._gt = -1e9; self._st = 0.0; self._log = {}; self._landc = {}
        ctx.on("spgrp", self._on)

    def _on(self, data):
        p = data.split()
        if len(p) >= 2 and p[1] == "end":
            self.groups = self._pend; self._pend = {}
            if "held" in p:   # v59z187: DLL v105l 'spgrp end N points M held H calls C'
                try: self._dll_held = int(p[p.index("held") + 1])
                except (ValueError, IndexError): pass
            if self.ctx.stats.get("spawnsel_groups_logs", 0) < 3:
                self.ctx.inc("spawnsel_groups_logs")
                self.ctx.log(f"SPAWNSEL groups {len(self.groups)}: " + "; ".join(f"{g} t{v['team']}{'' if v['ok'] else ' (not usable)'} {len(v['pts'])} pts"
                                                                       for g, v in sorted(self.groups.items())))
            return
        try:
            gid, team, ok = int(p[1]), int(p[2]), int(p[3])
            pts = [tuple(float(c) for c in q.split(",")) for q in p[4:] if q.count(",") == 2]
        except (ValueError, IndexError): return
        self._pend[gid] = dict(team=team, ok=ok, pts=pts)

    # v59z39 (USER s8t73 Iwo Jima: 'the commander doesn't put enough emphasis on spawning bots at the beach capture point ... the Allies routinely get
    # crushed because they're too busy flanking around the island. If you want to flank, the landing craft should land closer to where they want
    # to go'; 'Bots that spawn close to the landing crafts on ships should enter the landing crafts, bots that spawn close to the planes board the
    # planes'. FACT [V s8t73 log]: 12 US spawns 'landing craft' (rule 1 came first even after the US held sandBase). Now every way to the squad's
    # point is costed and the cheapest wins [D values]: own LAND spawn group = walking metres from its nearest point to the task point; LANDING
    # CRAFT = straight metres craft -> task point x CRAFT_K + CRAFT_OVERHEAD_M (Lcvp 14.5 m/s top speed vs ~4 m/s on foot + loading / beaching);
    # a missing SHIP POST (driver / AA gunner, crew.wants_seat) and a free PLANE (no pilot) come first. A ship / plane / craft choice is a JOB
    # (ctx.spawn_job[i] = (root, seat, kind, t)) that crew.want_board honours after the spawn; jobs reserve their seat for other dead bots.
    def _resv(self, now, skip):
        r = {}
        for j, jb in (self.ctx.__dict__.get("spawn_job") or {}).items():
            if j != skip and now - jb[3] < JOB_S and not (SHIPREP_ON and jb[1] == "repair"): r.setdefault(jb[0], []).append(jb[1])   # s8t364: a repair job holds no seat
        return r

    def _shiprep(self, i, t, now):
        """s8t364 SHIPREP (switch shiprep; rules at engineer.SHIPREP_FRAC): -> a _target answer sending dead bot i to repair an own ship, or None"""
        nv = getattr(self.crew, "naval", None)
        if nv is None: return None
        from .engineer import SHIPREP_FRAC, SHIPREP_N, shiprep_men
        best = None; bad = self.ctx.__dict__.get("spawn_job_bad") or {}
        for v in nv.ships_now():
            if not self.crew.veh.alive(v) or self.crew.own_team(v) != t or now - bad.get(v["root"], -1e9) < JOB_BAD_S: continue   # a job there spawned a man far away lately
            f = self.crew.veh.frac(v)
            if f is None or f >= SHIPREP_FRAC or not self._near_own(t, v["x"], v["z"]): continue
            n_ = len(shiprep_men(self.ctx, v["root"], now, skip=i))
            if n_ < SHIPREP_N and (best is None or f < best[0]): best = (f, v, n_)
        if best is None: return None
        ks_ = getattr(self.ctx, "kitsel", None)
        if ks_ is not None and hasattr(ks_, "role_idx") and ks_.role_idx(t, "engineer", i) is None: self.ctx.inc("eng_shiprep_nokitteam"); return None
        f, v, n_ = best
        self.ctx.__dict__.setdefault("spawn_job", {})[i] = (v["root"], "repair", "post", now)
        self.ctx.__dict__.setdefault("shiprep", {})[i] = (v["root"], now)
        self._plan_set(i, (0.0, v["root"], "repair", "post", v["x"], v["z"], v.get("name")), now, True); self.ctx.inc("eng_shiprep_job")
        return (v["x"], v["z"]), f"post {v.get('name')} as repair engineer (ship hp {100 * f:.0f} %, {n_} of {SHIPREP_N} repairers)", None

    def _objrep(self, i, t, now):
        """s8t371 OBJECTIVE MAPS (brainlib/objmode.py): -> a _target answer sending dead bot i to spawn by the most damaged own target as a repair
        engineer (the ship-repair job: seat 'repair', kind 'post' -> kitsel's engineer kit), at most objmode.REPAIR_N per target, or None"""
        from .objmode import REPAIR_N
        om = self.ctx.objmode
        need = om.repair_need(t)
        if not need: return None
        ks_ = getattr(self.ctx, "kitsel", None)
        if ks_ is not None and hasattr(ks_, "role_idx") and ks_.role_idx(t, "engineer", i) is None: self.ctx.inc("objmode_rep_nokit"); return None
        jobs = self.ctx.__dict__.get("spawn_job") or {}
        for f, name, x, z, key in need:
            n_ = sum(1 for j, p in (self.ctx.plan or {}).items() if j != i and p and p.get("state") == "REPAIR" and p.get("root") == key)
            n_ += sum(1 for j, jb in jobs.items() if j != i and jb[0] == key and jb[1] == "repair" and now - jb[3] < JOB_S)
            if n_ >= REPAIR_N: continue
            self.ctx.__dict__.setdefault("spawn_job", {})[i] = (key, "repair", "post", now)
            self._plan_set(i, (0.0, key, "repair", "post", x, z, name), now, True); self.ctx.inc("objmode_rep_job")
            return (x, z), f"repair engineer by {name} (hp {100 * f:.0f} %, {n_} of {REPAIR_N} repairers)", None
        return None

    def _land(self, t, cp, now):
        """-> (walking m, group id) of the own usable land spawn group nearest (walking) to point cp, cached LAND_CACHE_S"""
        k = (t, cp); c = self._landc.get(k)
        if c and now - c[0] < LAND_CACHE_S: return c[1]
        best = None
        # v59z60 (USER s8t130: 'make sure the bot spawner doesn't only go by closest distance but ideal attack route/defend route when choosing a spawn
        # location ... sometimes it may make sense to choose a further spawn point/a ship with a landing craft if you're going for a certain waypoint
        # and want to flank around the enemy and avoid combat'): when the team's least-exposure field to the point exists (threat.py: walking cost +
        # exposure to known / probable enemies), a land group's cost is that field's value in walking metres - an exposed route costs more, so a
        # farther group, a ship or a landing craft to another beach can win [D]
        tf_ = (getattr(getattr(self, "threat", None), "f", None) or {}).get((t, cp))
        tg_ = self._tgroups(); wet_ = 0
        for g, v in self.groups.items():
            if v["team"] != t or not v["ok"] or g in tg_: continue   # v59z136: a transport plane's own spawn group is not a land spawn (air.spawn_opt)
            for px, _, pz in v["pts"]:
                if self._wet_cut(px, pz, cp) and not self._ride_near(t, px, pz, now): wet_ += 1; continue   # v59z173 (see _wet_cut)
                d = self.nav.dist(cp, px, pz)
                if d is not None and tf_ is not None:
                    kk_ = self.nav._k(px, pz)
                    if kk_ is not None and tf_[kk_] < 65535: d = max(d, tf_[kk_] / 10.0); self.ctx.inc("spawnsel_land_threat")
                kz_ = getattr(self, "kz", None)   # v59z214: + the team's kill zones on the walk (killzone.py)
                if d is not None and kz_ is not None:
                    kc_ = kz_.land_cost(t, cp, px, pz)
                    if kc_ > 0.0: d += kc_; self.ctx.inc("spawnsel_land_kz")
                if d is not None and self.__dict__.get("trap") is not None: d += self.trap.cost(t, g, px, pz, (getattr(self.nav, "cps", None) or {}).get(cp), now)   # s8t490 SPAWNTRAP (rules in spawntrap.py)
                if d is not None and (best is None or d < best[0]): best = (d, g)
        if wet_: self.ctx.inc("spawnsel_land_wet_skip", wet_)
        self.__dict__.setdefault("_wetc_last", {})[k] = wet_ > 0 and best is None
        self._landc[k] = (now, best); return best

    # v59z173 ISLAND BASE (USER 22:58 quick test: 'For Mimoyecques and maps like it ... can you make it so bots dont spawn on the island if there aren't
    # any free vehicles available? ... the bots are sitting idle on the main cap island waiting for a vehicle to spawn instead of spawning on a newly
    # captured point, or spawning in the C47'. FACTS [V bf42brain.log 22:45-22:58]: 172 'WETHOLD ... t2 ... crosses 504 m of deep water - waits on land
    # for a boat / plane seat' lines; 46 Allied dead picks: 8 'via land group 9 (1749-1889 m walk)' = the island base (the walking distance swims the
    # sea), 5 'objective ...' picks the game put on group 9, 'objective ... group 100' = the C47's spawn group (the game seats them in it).
    # RULE [D]: an own land spawn point whose straight line to the task point crosses WET_CROSS_M or more of deep water (crew.wet_hold's measure)
    # is no land option unless a ride waits near it - an own landing craft / plane at rest within RIDE_NEAR_M with a free seat after the reserved
    # jobs; with every own group cut off that way and no ship / plane / vehicle job, the bot spawns into an own transport plane with a free seat
    # (flying first, then parked: air.trans_seat_opt) - a parked one fills and takes off sooner.
    def _wet_cut(self, px, pz, cp):
        from brainlib.crew import WET_CROSS_M
        iw = getattr(self.nav, "in_water", None); c = (getattr(self.nav, "cps", None) or {}).get(cp)
        if iw is None or c is None: return False
        k = (round(px), round(pz), cp); m = self.__dict__.setdefault("_wetm", {})
        if k not in m:
            # v59z192 (s8t283 sim Market_Garden s1: 'SPAWNGATE t1 gated (no own spawn point with a dry way to a point to take)' all round,
            # spawnsel_land_wet_skip 1464 - the straight lines to the allied points cross the river, the walking routes cross the bridges with 0 deep-water
            # cells; facts at crew._wet_cross): a finite metric walking distance from the spawn point's dry cell = a dry way -> not cut
            from brainlib.crew import dry_route
            if dry_route(self.nav, cp, px, pz): m[k] = False; self.ctx.inc("spawnsel_dry_route"); return False
            n = int(math.hypot(c[0] - px, c[1] - pz) // 4.0)
            m[k] = (sum(1 for j in range(1, n) if iw(px + (c[0] - px) * j / n, pz + (c[1] - pz) * j / n)) * 4.0 if n > 1 else 0.0) >= WET_CROSS_M
        return m[k]
    def _ride_near(self, t, px, pz, now):
        from brainlib.naval import CRAFT_VT
        from brainlib.air import PLANE_TYPES
        res = self._resv(now, None)
        for W in self.crew.veh.v.values():
            if not self.crew.veh.alive(W) or self.crew.own_team(W) not in (t, None) or (W.get("speed") or 0.0) > 2.0: continue
            if math.hypot(W["x"] - px, W["z"] - pz) > RIDE_NEAR_M: continue
            if not (CRAFT_VT.get(W.get("vtype")) == "lcvp" or W.get("vtype") in PLANE_TYPES): continue
            if len(W.get("crew") or []) + len(W.get("pcrew") or []) + len(res.get(W["root"], [])) < len(self.crew.seats(W)): return True
        return False

    # v59z187 TRANSPORT-GATED SPAWNS (USER 2026-11-25 00:14 Mimoyecques test: 'Too many allied bots are still spawning at the main base ... if they're
    # all spawned in without boats, when I capture an axis point none of them can get to it and we subsequently lose the point. Bots instead should
    # hold their spawns on this map (and maps like it aka impossible to get to the enemy points without a vehicle) when there are no modes of
    # transportation available, and only spawn in sufficient #'s to fill said transports/planes, and otherwise wait for a capture point to be taken so
    # they can flood the main island. Ideally on this map, they'd be only spawning in the C47 continuously/the two fighter planes if there are no boats
    # available at the main base and there are no axis points captured'). FACTS [V bf42brain.log 00:14-00:27]: 77 Allied dead picks, 71 of them group 9
    # (the island base) - 'squad .. attack X' with no land group (all cut by water, v59z173) and no free C47 seat, so the goal fallback let the game's
    # nearest group take them; SCORECARD Allied men avg ashore 21.5, boat_wait 0.4, plane 2.1; 255 WETHOLD lines. RULE [D]: a team is GATED while no own
    # usable land spawn group (known points, transport groups excluded) has a straight way without WET_CROSS_M of deep water to any capturable point it
    # does not hold (_wet_cut). Gated, a dead bot takes, in order: a seat job (plane / ship post / map gun / craft; a land vehicle on the cut-off base
    # is dropped), a seat in an own transport plane (air.trans_seat_opt, flying first), a base spawn while BUDGET > 0, else it is HELD (DLL v105l:
    # spawnpref group -1 keeps it dead) and picked again every HOLD_REPICK_S. BUDGET = free seats of own landing craft at rest within GATE_NEAR_M of a
    # base spawn point (after reserved jobs) - own men on foot within GATE_NEAR_M of those points (minus the ones walking to a plane) - dead bots
    # released to the base in the last GATE_REL_S that have not spawned yet. A capture with a dry way ends the gate (its group is learned by the
    # first spawn there: _explore runs before the gate). Living bots' standing preferences are 'hold' while the budget is 0 (an unseen death waits).
    def _gate(self, t, now):
        """-> None (team t not gated) or the pass's dict(budget, seats, waiting, pend, pts) - computed once per selection pass, budget spent by picks"""
        gc = self.__dict__.setdefault("_gates", {})
        g0 = gc.get(t)
        if g0 is not None and g0[0] == self._st: return g0[1]
        res_ = None
        try: res_ = self._gate_calc(t, now)
        except Exception as e:
            self.ctx.inc("spawnsel_gate_exc")
            if self.ctx.rn("spawnsel_gate_exc") <= 3: self.ctx.log(f"SPAWNGATE t{t} failed {e!r}")
        gc[t] = (self._st, res_); return res_
    def _gate_calc(self, t, now):
        if getattr(self.nav, "in_water", None) is None or self.cps is None: return None
        cpd = getattr(self.nav, "cps", None) or {}; cap = getattr(self.crew, "capturable", None)
        tgt_ = [n for n in cpd if (cap is None or n in cap) and self.cps.owned_by(n) != t]
        if not tgt_: return None
        tg_ = self._tgroups(); pts = []
        for g, v in self.groups.items():
            if v["team"] != t or not v["ok"] or g in tg_: continue
            for px, _, pz in v["pts"]:
                if any(not self._wet_cut(px, pz, n) for n in tgt_): return None   # a dry way from an own spawn point -> not gated
                pts.append((px, pz))
        if not pts: return None
        near = lambda x, z: any(math.hypot(x - px, z - pz) < GATE_NEAR_M for px, pz in pts)
        from brainlib.naval import CRAFT_VT
        res = self._resv(now, None); seats = 0
        for W in self.crew.veh.v.values():
            if CRAFT_VT.get(W.get("vtype")) != "lcvp" or not self.crew.veh.alive(W) or self.crew.own_team(W) not in (t, None): continue
            if (W.get("speed") or 0.0) > 2.0 or not near(W["x"], W["z"]): continue
            seats += max(0, len(self.crew.seats(W)) - len(W.get("crew") or []) - len(W.get("pcrew") or []) - len(res.get(W["root"], [])))
        from brainlib.air import PLANE_TYPES
        waiting = 0
        for j, b in self.ctx.bots.items():
            if b.get("kind") not in (1, 2) or person_row(j, b) or self.crew.team(j) != t or self.health.dead(j) or b.get("x") is None: continue   # s8t347
            if b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0") or not near(b["x"], b["z"]): continue
            pj = self.ctx.plan.get(j) or {}
            if pj.get("state") == "BOARD" and (self.crew.veh.v.get(pj.get("root")) or {}).get("vtype") in PLANE_TYPES: continue   # walking to a plane seat, not a boat seat
            waiting += 1
        rel = self.__dict__.setdefault("_grel", {})
        for j in list(rel):
            bj = self.ctx.bots.get(j)
            if now - rel[j] > GATE_REL_S or (bj is not None and bj.get("kind") in (1, 2) and not self.health.dead(j)): rel.pop(j, None)
        pend = len(rel)
        return dict(budget=seats - waiting - pend, seats=seats, waiting=waiting, pend=pend, pts=pts)

    def _tgroups(self):
        a_ = getattr(getattr(self.crew, "naval", None), "air", None)
        try: return a_.trans_groups() if a_ is not None else {}
        except Exception as e: self.ctx.inc("spawnsel_tg_exc"); return {}
    def _explore(self, t, now):
        """v59z53c (USER s8t100: 'the allied bots never got past the beach and ... stopped spawning on the beach'. FACT [V s8t100 log]: the US held
        sandBase 00:30:43-00:44:54, yet 0 of 28 US spawn picks used its group (6): the DLL learns a group's points only when someone spawns there,
        every choice here needs known points, so a group taken during the round was never used): an own usable group with no known point gets one
        dead bot (EXPLORE_S apart, EXPLORE_MAX tries per group); the DLL picks the point inside the group and learns it [D]"""
        tr = self.__dict__.setdefault("_ex", {})
        tg_ = self._tgroups(); pg_ = self.ctx.__dict__.get("pilot_groups") or ()
        for g, v in sorted(self.groups.items()):
            if v["team"] != t or not v["ok"] or v["pts"] or g in tg_: continue   # v59z136: never a random first spawn on a transport plane
            if g in pg_: continue   # v59z230: a plane-only ship's group (shipresv) - only plane / post picks spawn there
            if LCTSPAWN_ON and g in self._lct_groups(): continue   # s8t455 LCTSPAWN: men go aboard for a wheel / a tank only (_lct_opts), never to look round on an empty deck
            n_, t_ = tr.get(g, (0, -1e9))
            if n_ >= EXPLORE_MAX or now - t_ < EXPLORE_S: continue
            tr[g] = (n_ + 1, now); self.ctx.inc("spawnsel_explore"); return g
        return None

    def _static_reason(self, v, t, i, now):
        """s8t336 (STATIC_REASON): True when the non-mobile vehicle v is worth a spawn job for dead bot i of team t now"""
        gu = getattr(self, "gunuse", None)
        gi = (gu.__dict__.get("_vg_idx") or {}).get(v.get("root")) if gu is not None else None
        if gi is None: return True   # not a gunuse vehicle gun - as before
        try:
            inf = gu.info(gi, t)
            if not inf or gu.enemy_cp(t, inf["pos"][0], inf["pos"][2]): return False
            if hasattr(gu, "trap_shut") and gu.trap_shut(inf["pos"][0], inf["pos"][2]): self.ctx.inc("spawnsel_static_trap"); return False   # s8t337 (trapuse)
            if inf.get("kind") == "mg" and inf.get("direct") and self._slow_cannon(v):   # review s8t336: gunuse types towed AT guns 'mg' by shell speed (Pak40 / 6pdr /
                inf = dict(inf, kind="coast"); self.ctx.inc("spawnsel_static_cannon")      # 2pdr 0.375-0.425 /s, pitch to +25 [V vehicles_FH.json]) - its armour count is the cannon's (gunner.gun_kind calls it 'coast')
            if not gu.arc_enemies(inf, t, now): return False
            rf = getattr(gu, "reason_fn", None)
            return not (inf.get("exp") and rf is not None and not rf(t, inf, i, now))
        except Exception: self.ctx.inc("spawnsel_static_exc"); return True
    def _slow_cannon(self, v):
        """review s8t336: the gun vehicle's one seat fires only slower than gunner.CANNON_ROF and cannot elevate to AA_UP_MIN (gunner.gun_kind's slow-cannon test)"""
        try: from .gunner import CANNON_ROF as rof_max, AA_UP_MIN as up_min
        except Exception: rof_max, up_min = 2.0, 60.0
        s = (self.crew.data(v).get("seats") or [None])[0] or {}
        ws = s.get("weapons") or []; pmin = (s.get("pitch") or {}).get("min", 0.0) or 0.0
        return bool(ws) and max((w.get("rof") or 0.0) for w in ws) < rof_max and pmin > -up_min
    def _near_own(self, t, x, z, r=JOB_NEAR_M):
        """True if an own usable spawn group has a known point within r (JOB_NEAR_M) of (x, z) - else a job there would spawn the bot elsewhere"""
        return any(v["team"] == t and v["ok"] and any(math.hypot(px - x, pz - z) < r for px, _, pz in v["pts"]) for v in self.groups.values())

    def _land_bias(self, t):
        """v59z52 (USER s8t97: 'Instead of the sinking ship spawn rule, just have the commander favor land spawns more in certain instances as it's
        quicker to get to the objective'; 'ticket bleed should encourage more aggressive pushes and spawns'): extra walking metres on every ship /
        plane / landing-craft option while the team holds fewer points than the enemy (it bleeds tickets - commander.bleeding) [D]"""
        cm = getattr(self, "cmd", None)
        return BLEED_SHIP_M if (cm is not None and hasattr(cm, "bleeding") and cm.bleeding(t)) else 0.0
    def _craft_over(self, t):
        """v59z48 (USER s8t91: men sitting idle in the landing craft; FACT [V s8t91 FERRY lines]: loading 16-239 s, mean 77 s per trip; detach + clear +
        run + ramp ~21 s): the landing-craft overhead in walking metres = (this team's measured mean loading of its last 6 trips + CRAFT_FIXED_S) x
        WALK_MS, at least CRAFT_OVERHEAD_M - so a beach spawn wins when the boats wait long [D]"""
        fe = getattr(getattr(self.crew, "naval", None), "ferry", None)
        ml = fe.mean_load(t) if fe is not None and hasattr(fe, "mean_load") else None
        return CRAFT_OVERHEAD_M if ml is None else max(CRAFT_OVERHEAD_M, (ml + CRAFT_FIXED_S) * WALK_MS)
    def _ship_opts(self, i, t, now, cp, job=True):
        """-> list of (cost, root, seat, kind, x, z, name) for ship posts, planes and landing craft of team t"""
        nv = getattr(self.crew, "naval", None)
        if nv is None: return []
        from brainlib.naval import CRAFT_VT
        res = self._resv(now, i); out = []; cpos = (getattr(self.nav, "cps", None) or {}).get(cp) if cp else None
        bad = self.ctx.__dict__.get("spawn_job_bad") or {}
        res = dict(res, **{r_: ["bad"] for r_, t_ in bad.items() if now - t_ < JOB_BAD_S})   # v59z41: a vehicle whose job spawned the bot far away is skipped JOB_BAD_S
        for v in nv.veh.v.values():
            if not nv.is_ship(v) or not self.crew.veh.alive(v) or self.crew.own_team(v) != t or v["root"] in res: continue
            sk = self.crew.wants_seat(v, t, i)
            if sk in ("driver", "gunner") and self._near_own(t, v["x"], v["z"]): out.append((POST_COST + self._land_bias(t), v["root"], sk, "post", v["x"], v["z"], v.get("name")))
        own_ = self.cps.owner if self.cps is not None else {}; cpd = getattr(self.nav, "cps", None) or {}
        # v59z52 (USER s8t97: 'Make sure the commander values spawning units at positions to man certain emplacements & vehicles, even if it separates
        # the squad'): an empty own LAND vehicle (tank / TD / APC / jeep / artillery, >= 25 % health) near an own spawn group, and a map gun with enemies
        # in its arc (gunuse.wanted) near one, are spawn jobs too - a tank first (VEH_COST), the others in walking-metre costs [D]
        for v in nv.veh.v.values():
            ro = self.crew.role(v)
            if ro not in ("tank", "td", "apc", "jeep", "arty") or nv.is_ship(v) or not self.crew.veh.alive(v) or occupied(v) or v["root"] in res: continue
            if OBJNOVEH_ON and v.get("objective"): self.ctx.inc("spawnsel_objective_row"); continue   # s8t409 OBJNOVEH: 'SPAWNSEL ... -> veh Britain_Factory_AI as driver' - an objective target row is no vehicle
            if self.crew.own_team(v) != t or (self.crew.veh.frac(v) is not None and self.crew.veh.frac(v) < 0.25) or (v.get("speed") or 0.0) > 1.0: continue
            wk_ = hasattr(self.crew, "veh_waking") and self.crew.veh_waking(v, now) and self.crew.wake_place(v)   # s8t453 VEHWAKE (rules at crew.VEHWAKE_ON): a long-empty
            if not self._near_own(t, v["x"], v["z"], max(JOB_NEAR_M, WAKE_JOB_M) if wk_ else JOB_NEAR_M): continue   # vehicle is a job from own points within WAKE_JOB_M
            if hasattr(self.crew, "veh_useless") and self.crew.veh_useless(v, t, now): self.ctx.inc("spawnsel_veh_useless"); continue   # s8t374 VEHUSE (rule at crew.VEHUSE_ON)
            if getattr(self.crew, "soft", None) is not None and self.crew.soft.no_ride(i, v, t, "driver", now): self.ctx.inc("spawnsel_softride"); continue   # s8t504 SOFTRIDE
            if self.crew.refused.get(v["root"], -1e9) > now: self.ctx.inc("spawnsel_refused"); continue   # v59z156: under a long refusal (stuck abandon) - see the plane rule below
            if STATIC_REASON and not v.get("mobile") and not self._static_reason(v, t, i, now): self.ctx.inc("spawnsel_static_noreason"); continue   # s8t336
            out.append(((VEH_COST if ro in ("tank", "td") else VEH_LIGHT_COST), v["root"], "driver", "veh", v["x"], v["z"], v.get("name")))
        sub_ = getattr(nv, "sub", None)   # v59z60 (USER 2026-11-10 'add subs to the spawn chooser as a driver job'): an empty own sub whose own
        if sub_ is not None:              # spawn group (the vehicle's driver SpawnPoint, sub.SUBDATA) is listed usable for this team -> a driver job there
            from brainlib.sub import SUB_COST
            SUB_FORCE_COST = -1000.0   # v59z62j
            for v in nv.veh.v.values():
                if not sub_.is_sub(v): continue
                why_ = ("dead" if not self.crew.veh.alive(v) else "crew" if sub_.live_crew(v, skip=i) else "resv" if v["root"] in res else "team" if self.crew.own_team(v) != t
                        else "desig" if (not job and sub_.designee(v, t, now) != i) else None)   # v59z62j: crew = LIVING others; v59z61: a living bot's standing preference is the sub only for its designated next driver
                if why_:
                    self.ctx.inc(f"spawnsel_sub_skip_{why_}{'_job' if job else ''}")
                    if job and self.ctx.stats.get(f"spawnsel_sub_skip_{why_}_job", 0) <= 5: self.ctx.log(f"SUBSKIP bot{i} t{t} {v.get('name')}: {why_} (own team {self.crew.own_team(v)}, row team {v.get('team')}, crew {v.get('crew')})")
                    continue
                g_ = sub_.group_for(v, t, self.groups) or (sub_.group_for(v, t, self.groups, relaxed=True) if job else None)   # v59z62j: a dead bot's pick may name the group it frees
                if g_ is None: self.ctx.inc("spawnsel_sub_nogroup"); continue
                mine_ = sub_.last_drv.get((v.get("name"), t)) == i or sub_.desig.get(v["root"]) == i   # v59z62j (USER s8t128: 'Make sure bots spawn on the subs after they die
                # and then respawn'; sim FACT: the dead driver's pick took 'land group 1 (27 m walk)' - SUB_COST + land bias lost to a short walk): its last driver /
                # designee always takes an empty own sub
                out.append(((SUB_FORCE_COST if mine_ else SUB_COST + self._land_bias(t)), v["root"], "driver", "sub", v["x"], v["z"], v.get("name"), g_))
                if job and self.ctx.stats.get("spawnsel_sub_opt_log", 0) < 12: self.ctx.inc("spawnsel_sub_opt_log"); self.ctx.log(f"SUBOPT bot{i} t{t} {v.get('name')} group {g_} cost {out[-1][0]:.0f} (last driver {sub_.last_drv.get((v.get('name'), t))}, designee {sub_.desig.get(v['root'])})")
        gu = getattr(self, "gunuse", None)
        if gu is not None and hasattr(gu, "wanted"):
            for gi, gx, gz, ne in gu.wanted(t, now):
                k_ = f"gun{gi}"
                if k_ in res or not self._near_own(t, gx, gz, max(JOB_NEAR_M, gu.job_reach(gi))): continue   # s8t504 ARCWALK
                out.append((GUN_COST, k_, "gunner", "gun", gx, gz, f"gun {gi} ({ne} enemies in its arc)"))
        for W in nv.veh.v.values():
            kind = CRAFT_VT.get(W.get("vtype"))
            if kind not in ("plane", "lcvp") or not self.crew.veh.alive(W): continue
            S = nv.craft_ship(W)
            if kind == "plane":
                if occupied(W) or W["root"] in res or W.get("speed", 0.0) > 1.0: continue
                # v59z156 (FH Fall Weiss full round 22:06-22:38 [V log]: 28 'SPAWNSEL ... -> plane Pzl11 as driver at (172,709)' while that plane
                # stood refused (AIRRUNWAY 'no clear 220 m run' about every 1-2 min, same root 0x1EF63238) - the spawn job skipped crew.refused): a
                # plane under a long refusal (crew.refused set into the future: AIRRUNWAY RUNWAY_REFUSE_S) is no spawn option; the plain 60 s
                # cool-down after one bot's failed walk is not (a bot spawned beside the plane does not walk) [D]
                if self.crew.refused.get(W["root"], -1e9) > now: self.ctx.inc("spawnsel_refused"); continue
                if S is not None:
                    if self.crew.own_team(S) != t: continue
                    cs = nv.craft_seat(W, S, t, i, now)
                    if not cs or cs[0] != "driver": continue
                else:   # parked on land: team of the control point within 150 m (its airfield, crew.want_board rule)
                    if self.crew.plane_home_team(W, own_, cpd) != t: continue   # s8t372 PLANETEAM: else the team of the spawner it stands on
                if self._near_own(t, W["x"], W["z"]): out.append((PLANE_COST + self._land_bias(t), W["root"], "driver", "plane", W["x"], W["z"], W.get("name")))
            else:
                if S is None or self.crew.own_team(S) != t or "bad" in res.get(W["root"], []): continue
                if now - (self.ctx.__dict__.get("craft_unreach") or {}).get(W["root"], -1e9) < CRAFT_UNREACH_S: self.ctx.inc("spawnsel_craft_unreach"); continue   # v59z53c: men on deck could not reach it
                free = len(self.crew.seats(W)) - len(W.get("crew") or []) - len(W.get("pcrew") or []) - len(res.get(W["root"], []))
                if free <= 0 or nv.craft_seat(W, S, t, i, now) is None: continue
                if not self._near_own(t, W["x"], W["z"]): continue
                cost = (math.hypot(W["x"] - cpos[0], W["z"] - cpos[1]) * CRAFT_K + self._craft_over(t) + self._land_bias(t)) if cpos else CRAFT_NOTASK_COST
                out.append((cost, W["root"], "passenger", "craft", W["x"], W["z"], W.get("name")))
        if job and LCTSPAWN_ON:   # s8t455 LCTSPAWN
            try: out.extend(self._lct_opts(i, t, now, res))
            except Exception as e_x:
                self.ctx.inc("spawnsel_lct_exc")
                if self.ctx.stats.get("spawnsel_lct_exc", 0) <= 3: self.ctx.log(f"SPAWNSEL landing craft options failed {e_x!r}")
        if job and cpos is not None:   # s8t443 HELISPAWN (rule at heli.HELISPAWN_ON)
            try: out.extend(self._heli_opts(i, t, now, cpos, res))
            except Exception as e_x:
                self.ctx.inc("spawnsel_heli_exc")
                if self.ctx.stats.get("spawnsel_heli_exc", 0) <= 3: self.ctx.log(f"SPAWNSEL helicopter options failed {e_x!r}")
        return out

    def _lct_groups(self):
        """s8t455: the spawn groups of landing craft that carry vehicles of their own (naval.json: spawners + spawnpoints 'group')"""
        g = self.__dict__.get("_lctg")
        if g is None:
            nv = getattr(self.crew, "naval", None); g = set()
            for d in ((getattr(nv, "nd", None) or {}).get("ships") or {}).values():
                if d.get("vtype") == "VTLcvp" and d.get("spawners"): g |= {p.get("group") for p in d.get("spawnpoints") or [] if p.get("group") is not None}
            self._lctg = g
        return g
    def _lct_opts(self, i, t, now, res):
        """s8t455 LCTSPAWN (rules at crew.LCT_REEF_ON): -> spawn options aboard a landing craft that carries vehicles and has its own spawn group: its wheel while it is afloat with
        nobody driving, and every empty vehicle on its deck, bow first - afloat or landed (its deck spawner brings new ones)"""
        nv = self.crew.naval; cr = self.crew; out = []
        for W in nv.veh.v.values():
            if W.get("vtype") != "VTLcvp" or not cr.veh.alive(W) or nv.craft_ship(W) is not None: continue
            gs = sorted({p_.get("group") for p_ in (nv.sd(W).get("spawnpoints") or []) if p_.get("group") is not None}); g = next((q for q in gs if q in self.groups and self.groups[q]["team"] == t and self.groups[q]["ok"]), None)
            if g is None: continue
            M = sorted(cr._deck_mates({}, W), key=lambda q: -q[0])
            if not M: continue
            if any(c != "H" and cr.team(c) not in (t, None) for c in (W.get("crew") or [])): continue
            on = [j for j, b in self.ctx.bots.items() if b.get("x") is not None and b.get("kind") == 2 and b.get("veh") in (None, "0x00000000", "0") and abs(b["x"] - W["x"]) < 25.0 and abs(b["z"] - W["z"]) < 25.0
                  and cr.team(j) == t and cr.craft_under(b["x"], b.get("y"), b["z"]) is W]   # men on its deck who have no seat yet take the first jobs
            jobs = []
            if cr.driver_of(W) is None and not ("H" in (W.get("crew") or []) or W.get("pcrew")) and not cr.craft_landed(W, now): jobs.append(W)
            jobs += [o for _, o in M if cr.driver_of(o) is None and not occupied(o)]
            jobs = [o for o in jobs[len(on):] if o["root"] not in res]
            if jobs: o = jobs[0]; out.append((LCT_COST, o["root"], "driver", "lct", W["x"], W["z"], f"{o.get('name')} on {W.get('name')}" if o is not W else W.get("name"), g)); self.ctx.inc("spawnsel_lct_opt")
        return out

    def _heli_opts(self, i, t, now, cpos, res):
        """s8t443 HELISPAWN -> [(cost, root, 'passenger', 'heli', x, z, name)]: own unarmed transport helicopters whose bot pilot waits on the ground for
        men (phase 'board') beside an own spawn group, with a seat free after the crew, the walkers to it and the other spawn jobs (rule at heli.HELISPAWN_ON)"""
        from brainlib import heli as _hm
        nv = getattr(self.crew, "naval", None); air_ = getattr(nv, "air", None) if nv is not None else None
        if not _hm.HELISPAWN_ON or air_ is None or not hasattr(air_, "is_heli"): return []
        out = []; st_ = getattr(air_, "st", None) or {}
        for W in self.crew.veh.v.values():
            if not air_.is_heli(W) or not self.crew.veh.alive(W) or self.crew.own_team(W) != t or (W.get("speed") or 0.0) > 1.0 or self.crew.burning(W): continue
            ss_ = self.crew.seats(W) or []
            if not ss_ or (ss_[0].get("weapons") or []) or sum(1 for q in ss_ if q.get("role") == "passenger") < 2: continue   # a transport: unarmed pilot, 2+ passenger seats
            p_ = st_.get(self.crew.driver_of(W)) or {}
            if p_.get("phase") != "board" or p_.get("root") != W["root"]: continue   # its bot pilot waits on the ground for men
            if "bad" in res.get(W["root"], []) or now - self.crew.refused.get(W["root"], -1e9) < 60.0: continue
            dc_ = math.hypot(W["x"] - cpos[0], W["z"] - cpos[1])
            if dc_ < _hm.HELI_RIDE_MIN_M: continue
            cl_ = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"])
            if len(W.get("crew") or []) + len(W.get("pcrew") or []) + cl_ + len(res.get(W["root"], [])) >= len(ss_): continue
            if not self._near_own(t, W["x"], W["z"]): continue
            out.append((dc_ * _hm.HELI_SPAWN_K + _hm.HELI_SPAWN_OVER_M + self._land_bias(t), W["root"], "passenger", "heli", W["x"], W["z"], W.get("name")))
            self.ctx.inc("spawnsel_heli_opt")
        if getattr(_hm, "GUNSPAWN_ON", False):   # s8t447 GUNSPAWN (rules at heli.GUNSPAWN_ON): a gunship waiting on its pad for a gunner
            for W in self.crew.veh.v.values():
                if not air_.is_heli(W) or not self.crew.veh.alive(W) or self.crew.own_team(W) != t or (W.get("speed") or 0.0) > 1.0 or self.crew.burning(W): continue
                if not air_.has_guns(W): continue
                p_ = st_.get(self.crew.driver_of(W)) or {}
                if p_.get("phase") != "board" or p_.get("root") != W["root"]: continue
                if "bad" in res.get(W["root"], []) or now - self.crew.refused.get(W["root"], -1e9) < 60.0: continue
                gs_ = _hm.gun_seats(air_, W)
                cl_ = sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "BOARD" and p.get("root") == W["root"])
                if not gs_ or len(W.get("crew") or []) - 1 + cl_ + len(res.get(W["root"], [])) >= len(gs_): continue
                if not self._near_own(t, W["x"], W["z"]): continue
                out.append((_hm.HELI_GUNSPAWN_COST, W["root"], "gunner", "heli", W["x"], W["z"], W.get("name"))); self.ctx.inc("spawnsel_gunship_opt")
        return out

    def _plan_set(self, i, o, now, job):
        """v59z111 (USER 2026-11-15: pilot kits only for bots 'planning on piloting aircraft', crew kits only for bots 'planning on crewing
        vehicles'): the bot's spawn plan as kitsel reads it - ctx.spawn_plan[i] = (root, seat, kind, t, job) for a ship / plane / craft /
        vehicle / gun option (a dead bot's job or a living bot's standing pick), no entry for a land spawn. A changed plan sets
        ctx.spawn_plan_dirty: kitsel re-picks that bot's kit in the same loop pass, so the kit preference never lags the spawn preference"""
        d = self.ctx.__dict__.setdefault("spawn_plan", {}); old = d.get(i)
        if o is None:
            if old is not None: d.pop(i, None); self.ctx.__dict__["spawn_plan_dirty"] = True
            return
        if old is None or old[2] != o[3] or old[0] != o[1]: self.ctx.__dict__["spawn_plan_dirty"] = True
        d[i] = (o[1], o[2], o[3], now, bool(job))

    def _target(self, i, b, t, now, job=True):
        """-> ((x, z), why, forced group id or None); job=False (a living bot's standing preference): no seat reservation (ctx.spawn_job)"""
        cm = getattr(self, "cmd", None); goal = None
        if cm is not None:
            try: goal = cm.spawn_goal(i, t)
            except Exception as e: self.ctx.inc("spawnsel_cmd_exc"); self.ctx.log(f"SPAWNSEL commander goal failed {e!r}")
        cp = goal[1] if goal else None
        if job and SHIPREP_ON:   # s8t364 shiprep: an own ship with spawn points low on hp gets its repairers first
            (self.ctx.__dict__.get("shiprep") or {}).pop(i, None)   # a new death: an older repair errand of this bot no longer counts
            try: sr_ = self._shiprep(i, t, now)
            except Exception as e: sr_ = None; self.ctx.inc("eng_shiprep_exc"); self.ctx.log(f"SPAWNSEL ship repair failed {e!r}") if self.ctx.stats.get("eng_shiprep_exc", 0) <= 3 else None
            if sr_ is not None: return sr_
        if job and getattr(self.ctx, "objmode", None) is not None:   # s8t371 OBJECTIVE MAPS: a damaged own target gets repair engineers spawned by it
            try: or_ = self._objrep(i, t, now)
            except Exception as e: or_ = None; self.ctx.inc("objmode_rep_exc"); self.ctx.log(f"SPAWNSEL objective repair failed {e!r}") if self.ctx.stats.get("objmode_rep_exc", 0) <= 3 else None
            if or_ is not None: return or_
        ex_ = self._explore(t, now) if job else None
        if ex_ is not None:   # v59z53c: learn an own usable group nobody has spawned at yet (its points are only known after a spawn there); v59z53d: BEFORE the
            # ship / plane / craft options (s8t101 FACT: spawnsel_explore 0 - those options always won against the 'land' cost of known groups, so it never ran)
            (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None); self._plan_set(i, None, now, job)
            return (goal[0] if goal else (b.get("x") or 0.0, b.get("z") or 0.0)), f"explore group {ex_} (no known spawn point yet)", ex_
        try: opts = self._ship_opts(i, t, now, cp, job)
        except Exception as e: opts = []; self.ctx.inc("spawnsel_naval_exc"); self.ctx.log(f"SPAWNSEL ship options failed {e!r}")
        gate = self._gate(t, now); gwhy_ = ""   # v59z187 (note at _gate)
        if gate is not None and opts:   # a land vehicle on the cut-off base goes nowhere
            n0_ = len(opts); opts = [q for q in opts if not (q[3] == "veh" and any(math.hypot(q[4] - px, q[5] - pz) < GATE_NEAR_M for px, pz in gate["pts"]))]
            if len(opts) < n0_: self.ctx.inc("spawnsel_gate_veh_drop", n0_ - len(opts))
        land = self._land(t, cp, now) if cp else None
        air_ = getattr(getattr(self.crew, "naval", None), "air", None)   # v59z136: an own transport flying near the task point (air.spawn_opt)
        ao_ = None
        if job and air_ is not None: (air_.__dict__.get("_aj") or {}).pop(i, None)
        if job and air_ is not None and cp:
            try: ao_ = air_.spawn_opt(i, t, cp, self.groups, now)
            except Exception as e: self.ctx.inc("spawnsel_air_exc"); self.ctx.log(f"SPAWNSEL air option failed {e!r}")
        lo_ = [q for q in opts if q[3] == "lct"]
        if job and lo_:   # s8t455 LCTSPAWN: a craft with empty tanks aboard comes first - two or three men, then it is full
            o = min(lo_, key=lambda q: q[0]); self.ctx.__dict__.setdefault("spawn_job", {})[i] = (o[1], o[2], o[3], now); self.ctx.inc("spawnsel_job_lct"); self._plan_set(i, o, now, job)
            return (o[4], o[5]), f"{o[6]} as driver (a landing craft with tanks aboard)", o[7]
        tgt_air = ao_ is not None and len(ao_) > 4 and ao_[4]   # v59z160: a drop on the point the transport circles beats vehicle / ship options (air.spawn_opt)
        if job and gate is None and not (ao_ is not None and (land is None or ao_[0] < land[0])):
            # v59z188 THE PLANES STAY FILLED AFTER A CAPTURE (USER 2026-11-25 on v59z187's 'once you capture a point that can be reached on foot,
            # everyone spawns there': 'make sure it's not literally everyone, as bots should still be taking the C47s/planes'). [V code]: ungated, an
            # empty fighter is a job at PLANE_COST 100 (+ bleed bias) against the walk from the nearest land group, and a transport's passenger seats
            # are offered only as an air drop near the point (spawn_opt) - with a captured point beside the target both lose every time. Now a DEAD
            # bot (not a standing preference: a full plane would not seat an unseen respawn) takes an empty own fighter first, else a free seat of an
            # own transport plane (air.trans_seat_opt: free after pending air jobs, flying first) while the team has a point to take - a plane's
            # seats, so the rest still spawn at the captured point [D]
            # s8t443 HELISPAWN [V sim s8t443a: spawnsel_heli_opt 5, spawnsel_job_heli 0 - every dead bot near the base took an empty parked plane first]: a
            # transport helicopter waiting on its pad leaves within a minute, a parked plane waits - its seats come first when the ride beats his walk
            ho_ = [q for q in opts if q[3] == "heli" and (land is None or q[0] < land[0])]
            if ho_:
                o = min(ho_, key=lambda q: q[0]); self.ctx.__dict__.setdefault("spawn_job", {})[i] = (o[1], o[2], o[3], now)
                self.ctx.inc("spawnsel_job_heli"); self._plan_set(i, o, now, job)
                return (o[4], o[5]), f"heli {o[6]} as {o[2]} (a {'gunship' if o[2] == 'gunner' else 'transport helicopter'} waits; cost {o[0]:.0f}" + (f" vs land {land[0]:.0f} m" if land else "") + ")", None
            fo_ = [q for q in opts if q[3] == "plane"]
            if fo_:
                o = min(fo_, key=lambda q: q[0]); self.ctx.__dict__.setdefault("spawn_job", {})[i] = (o[1], o[2], o[3], now)
                self.ctx.inc("spawnsel_job_plane"); self.ctx.inc("spawnsel_fill_plane"); self._plan_set(i, o, now, job)
                return (o[4], o[5]), f"plane {o[6]} as {o[2]} (planes are filled first" + (f"; land {land[0]:.0f} m" if land else "") + ")", None
            cap_ = getattr(self.crew, "capturable", None)
            if air_ is not None and any((cap_ is None or n in cap_) and self.cps is not None and self.cps.owned_by(n) != t for n in (getattr(self.nav, "cps", None) or {})):
                try: so_ = air_.trans_seat_opt(i, t, self.groups, now)
                except Exception as e: so_ = None; self.ctx.inc("spawnsel_air_exc")
                if so_ is not None:
                    g_, W_ = so_; (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None); air_.air_job(i, cp, b.get("sol"), now, W_["root"])
                    self._plan_set(i, None, now, job); self.ctx.inc("spawnsel_fill_trans")
                    return (W_["x"], W_["z"]), f"seat in {W_.get('name')} (transport seats are filled first" + (f"; land {land[0]:.0f} m" if land else "") + ")", g_
        if ao_ is not None and (land is None or ao_[0] < land[0]) and (tgt_air or not any(q[0] <= ao_[0] for q in opts)):
            (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None); self._plan_set(i, None, now, job)
            air_.air_job(i, cp, b.get("sol"), now, ao_[5] if len(ao_) > 5 else None); self.ctx.inc("spawnsel_air")
            return ao_[2], f"{ao_[3]} (cost {ao_[0]:.0f}" + (f" vs land {land[0]:.0f} m" if land else "") + ")", ao_[1]
        if opts:
            # v59z55 (USER s8t107 #4 'be less predictable'): every option and the land spawn get 0..SPAWN_JITTER_M of random cost per pick [D] -
            # near-equal choices vary between deaths; clearly better ones still win
            import random as _rnd
            opts = [(q[0] + _rnd.uniform(0.0, SPAWN_JITTER_M),) + tuple(q[1:]) for q in opts]
            if land is not None: land = (land[0] + _rnd.uniform(0.0, SPAWN_JITTER_M),) + tuple(land[1:])
            m_ = min(q[0] for q in opts); ties = sorted((q for q in opts if q[0] <= m_ + 1.0), key=lambda q: q[1]); o = ties[i % len(ties)]   # cheapest; equal ones spread over bots (v59r)
            if land is None or o[0] < land[0]:
                if job: self.ctx.__dict__.setdefault("spawn_job", {})[i] = (o[1], o[2], o[3], now); self.ctx.inc("spawnsel_job_" + o[3])
                else: self.ctx.inc("spawnsel_standing_" + o[3])   # v59z60: standing preferences by kind (a living bot's next spawn)
                self._plan_set(i, o, now, job)   # v59z111
                return (o[4], o[5]), f"{o[3]} {o[6]} as {o[2]}" + (f" (cost {o[0]:.0f}" + (f" vs land {land[0]:.0f} m" if land else "") + f", {goal[2]})" if goal else ""), (o[7] if len(o) > 7 else None)   # v59z60: a sub job names its spawn group
        if gate is not None:   # v59z187: gated team - a transport plane seat, else a base spawn for a free boat seat, else HOLD
            so_ = None
            if air_ is not None:
                try: so_ = air_.trans_seat_opt(i, t, self.groups, now)
                except Exception as e: so_ = None; self.ctx.inc("spawnsel_air_exc")
            if so_ is not None:
                g_, W_ = so_
                if job: (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None); air_.air_job(i, cp, b.get("sol"), now, W_["root"])
                self._plan_set(i, None, now, job); self.ctx.inc("spawnsel_gate_seat" + ("" if job else "_standing"))
                return (W_["x"], W_["z"]), f"seat in {W_.get('name')} (gated: no own spawn point with a dry way to a point to take)", g_
            if gate["budget"] > 0:
                if job: gate["budget"] -= 1; self.__dict__.setdefault("_grel", {})[i] = now; self.ctx.inc("spawnsel_gate_base")
                gwhy_ = f" [gated: base spawn for a boat seat - {gate['seats']} free, {gate['waiting']} waiting, {gate['pend']} coming]"
            else:
                if job: (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None)
                self._plan_set(i, None, now, job); self.ctx.inc("spawnsel_hold" + ("" if job else "_standing"))
                return ((goal[0] if goal else (b.get("x") or 0.0, b.get("z") or 0.0)),
                        f"HOLD (gated: no own spawn point with a dry way to a point to take; boat seats at the base {gate['seats']}, men waiting {gate['waiting']},"
                        f" coming {gate['pend']}; no transport plane seat)", HOLD_GID)
        if cp and land is None and air_ is not None and self.__dict__.get("_wetc_last", {}).get((t, cp)):   # v59z173: every own land group cut off by water, no ride
            try: so_ = air_.trans_seat_opt(i, t, self.groups, now)
            except Exception as e: so_ = None; self.ctx.inc("spawnsel_air_exc")
            if so_ is not None:
                g_, W_ = so_
                if job: (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None); air_.air_job(i, cp, b.get("sol"), now, W_["root"])
                self._plan_set(i, None, now, job); self.ctx.inc("spawnsel_trans_seat" + ("" if job else "_standing"))
                return (W_["x"], W_["z"]), f"seat in {W_.get('name')} (own land groups cut off from {cp} by deep water, no ride waiting there)", g_
        if job: (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None)
        self._plan_set(i, None, now, job)   # v59z111: a land spawn - no restricted kit
        if goal:
            return goal[0], goal[2] + (f" via land group {land[1]} ({land[0]:.0f} m walk)" if land else "") + gwhy_, (land[1] if land else None)
        cpd = getattr(self.nav, "cps", None) or {}
        cap = getattr(self.crew, "capturable", None)   # v59v: only points that can change hands (s8t25: bots targeted AlliesBase_2, cp_capturable False)
        if cap is not None: cpd = {n: c for n, c in cpd.items() if n in cap}
        if cpd:
            own = lambda n: self.cps.owned_by(n) == t if self.cps is not None else False
            lo = self.ctx.__dict__.get("last_obj", {}).get(i)
            if lo in cpd and not own(lo): return (cpd[lo][0], cpd[lo][1]), f"objective {lo}" + gwhy_, None
            x, z = b.get("x"), b.get("z")
            only_ = getattr(self.ctx, "cp_only", None) or {}
            other = [(n, c) for n, c in cpd.items() if not own(n) and only_.get(n) in (None, 0, t)]   # v59z41
            if other and x is not None:
                n, c = min(other, key=lambda q: math.hypot(q[1][0] - x, q[1][1] - z))
                return (c[0], c[1]), f"nearest control point not held {n}" + gwhy_, None
        return None, "no target", None

    def tick(self, now):
        if now - self._gt > GROUPS_EVERY_S: self._gt = now; self.ctx.send("spawngroups")
        if now - self._st < SEL_EVERY_S: return
        self._st = now
        st_ = self.__dict__.setdefault("_stand", {})
        # v59z101 DEAD = NOT IN THE STATE PACKET (USER Market Garden test 7: 'Jeeps still tend to sit idle at the base. The allies were not using
        # the mustangs as much as they should after they respawned'. FACTS [V test 7 log]: 22 vehicle samples - the two Mustangs stood empty at
        # their spawn in 32 of 44, the Willys at the Allied base in 17 of 44, the Axis base Kubelwagen in 7 of 22. Spawn jobs: plane 45 made, 1
        # taken, 7 logged 'not taken'; land vehicle 114 made, 4 taken, 17 'not taken' - the bot stood 164-548 m from 'its' vehicle 3-5 s after
        # the job. A dead bot has NO row in the state packet, and this loop only walks rows: bot41 died 17:44:31, its row came back 17:44:48
        # already parachuting ('NAV3D bot41 in ... agl 113.9'), and only then 'SPAWNSEL bot41 t2 dead -> plane Mustang' was made - the game had
        # respawned it on its last STANDING preference. Each miss also marked the vehicle 'no jobs for 180 s' (crew spawn_job_bad).) NOW [D]:
        #   - a bot whose row is missing ABSENT_S..ABSENT_MAX_S is dead: it gets its pick and job THEN, from its last row;
        #   - that pick is kept (re-sent every RESEND_S, never re-drawn) until the bot has been back alive DPICK_HOLD_S - the instant after
        #     the respawn, when the new row still reads 'dead', no longer replaces the job with another.
        ab_ = self.__dict__.setdefault("_abs", {}); dp_ = self.__dict__.setdefault("_dpick", {}); rows = []
        self.ctx.__dict__["spawn_absent"] = ab_   # v59z113: kitsel gives a dead bot WITHOUT a row its kit preference too (bot -> [team, last row, last seen])
        for i, b in list(self.ctx.bots.items()):
            if b.get("kind") not in (1, 2) or person_row(i, b): continue   # s8t347: a human player's row - never a spawn job / seat hold / absent bot
            t_ = self.crew.team(i)
            o_ = ab_.get(i)
            if o_ is not None and now - o_[2] > 1.5 * SEL_EVERY_S + 0.5: self.ctx.__dict__.setdefault("row_back", {})[i] = now   # s8t368 DECKFRESH (rule at naval.DECK_FRESH_ON): an absent row came back
            if t_ in (1, 2): ab_[i] = [t_, b, now]
            rows.append((i, b, self.health.dead(i), False))
        for i, (t_, b0, tl) in list(ab_.items()):
            bb = self.ctx.bots.get(i)
            if bb is not None and bb.get("kind") in (1, 2): continue
            if SEATED_ALIVE:   # s8t348: seated, not dead (rule at SEATED_ALIVE); 'last seen' kept fresh every pass (kitsel reads the same table)
                try: sv_ = self.crew.vehicle_of_bot(i)
                except Exception: sv_ = None; self.ctx.inc("spawnsel_seated_exc")
                if sv_ is not None:
                    ab_[i][2] = now; self.ctx.inc("spawnsel_absent_seated")
                    if dp_.pop(i, None) is not None:
                        (self.ctx.__dict__.get("spawn_job") or {}).pop(i, None); self.ctx.inc("spawnsel_seated_job_drop")
                        # review s8t348: an air-drop / parked-pilot pick lives in air._aj (it books a transport seat TRANS_SPAWN_HOLD_S) - dropped too,
                        # unless he sits in that very plane (the pick worked: air.fall_check logs its outcome)
                        air_ = getattr(getattr(self.crew, "naval", None), "air", None); aj_ = (air_.__dict__.get("_aj") or {}) if air_ is not None else {}
                        if i in aj_ and aj_[i].get("root") != sv_.get("root"): aj_.pop(i, None); self.ctx.inc("spawnsel_seated_air_drop")
                        if self.ctx.rn("spawnsel_seated_job_drop") <= 20: self.ctx.log(f"SPAWNSEL bot{i} seated in {sv_.get('name')} - not dead: its spawn pick and job are dropped")
                    continue
            if SOLOALIVE_ON:   # s8t368 SOLOALIVE: in a seat swap job (his row and crew entry go while the DLL relinks him) - not dead
                so_ = getattr(self.crew, "solo", None)
                if so_ is not None and so_.busy(i, now):
                    # s8t368 review: dead (last hp read 0) or his row gone longer than a relink gap -> the job ends, the absent clock runs from his last row
                    lr_ = so_.row_lost(i, now) if hasattr(so_, "row_lost") else None
                    if self.health.dead(i) or lr_ is not None:
                        J_ = so_.jobs.pop(i, None) or {}; self.ctx.inc("spawnsel_absent_solo_dead")
                        if J_.get("root") is not None and isinstance(getattr(so_, "seat_t", None), dict): so_.seat_t[(i, J_["root"])] = now
                        ab_[i][2] = tl = min(tl, lr_ if lr_ is not None else J_.get("t_row", tl))
                    else: ab_[i][2] = now; self.ctx.inc("spawnsel_absent_solo"); continue
            if EXIT_ALIVE_ON and now - (self.ctx.__dict__.get("exit_t") or {}).get(i, -1e9) < EXIT_ALIVE_S:   # s8t368 EXITALIVE: just out of / into a seat - not dead
                ab_[i][2] = now; self.ctx.inc("spawnsel_exit_alive"); continue
            if now - tl > ABSENT_MAX_S: ab_.pop(i, None); dp_.pop(i, None); continue
            if now - tl >= ABSENT_S: rows.append((i, b0, True, True))
        if _TRAP.ON:   # s8t490 SPAWNTRAP
            try:
                if self.__dict__.get("trap") is None: self.trap = _TRAP.SpawnTrap(self.ctx)
                for i, b, dead, absent in rows: self.trap.row(i, ab_[i][0] if (absent and i in ab_) else self.crew.team(i), b, dead, self.groups, now)
            except Exception as e_:
                self.ctx.inc("spawntrap_exc")
                if self.ctx.stats.get("spawntrap_exc", 0) <= 3: self.ctx.log(f"SPAWNTRAP exception {e_!r}")
        for i, b, dead, absent in rows:
            d_ = dp_.get(i)
            if d_ is not None:
                if dead:
                    d_[1] = None; pv = self.sent.get(i)
                    air_ = getattr(getattr(self.crew, "naval", None), "air", None)
                    if pv and pv[0] == HOLD_GID and now - d_[0] >= HOLD_REPICK_S:   # v59z187: a held bot is picked again (a seat / boat / capture may have come)
                        dp_.pop(i, None); self.ctx.inc("spawnsel_hold_repick")
                    elif air_ is not None and not air_.air_pick_good(i, now):   # v59z178: the transport moved off the drop window -> pick again (air.spawn_opt)
                        (air_.__dict__.get("_aj") or {}).pop(i, None); dp_.pop(i, None); self.ctx.inc("spawnsel_air_repick")
                        if self.ctx.rn("spawnsel_air_repick") <= 30: self.ctx.log(f"SPAWNSEL bot{i} air drop dropped while waiting: the transport would no longer land it near its point - picks again")
                    else:
                        if pv and now - pv[3] >= RESEND_S: self.sent[i] = (pv[0], pv[1], pv[2], now); self.ctx.send(f"spawnpref {i} {pv[0]} {pv[1]:.1f} 0 {pv[2]:.1f}"); self.ctx.inc("spawnsel_resend")
                        continue
                if d_[1] is None: d_[1] = now
                if now - d_[1] < DPICK_HOLD_S: continue
                dp_.pop(i, None)
            if absent: self.ctx.inc("spawnsel_absent_pick")
            # v59z45 (s8t85 FACTS: 57 deaths, spawnsel 19 preferences, DLL SPAWNPREF applied 2x: bots respawned ~2 s after dying (bot38 VANISH 14:41:30,
            # SPAWNFIX 14:41:32, 'AB death' 14:41:32) - the death was seen after the respawn): LIVING bots get a STANDING preference every STANDING_S
            # (no seat reservation) so the DLL holds a fresh one whenever the game respawns them; a death seen in time still re-picks with jobs
            if not dead and (now - st_.get(i, -1e9) < STANDING_S + (i % 8) * 0.25): continue
            t = ab_[i][0] if (absent and i in ab_) else self.crew.team(i)
            if t not in (1, 2): continue
            if not dead: st_[i] = now
            tg, why, gf = self._target(i, b, t, now, job=dead)
            if tg is None: continue
            gid = 0; best = None
            if gf == HOLD_GID: gid = HOLD_GID   # v59z187: held - no group search
            elif gf in self.groups and not self.groups[gf]["pts"] and self.groups[gf]["team"] == t and self.groups[gf]["ok"]: gid, best = gf, None   # v59z53c explore: no point known
            if gf is not None and gf not in self.groups and "sub " in (why or ""):   # v59z62j (sim FACT: the sub groups are missing from the list while the seat is
                gid, best = gf, None; self.ctx.inc("spawnsel_sub_group_unlisted")         # held; the dead driver's pick fell back to 'group 101') -> name it, refresh the list
                if now - self._gt > 3.0 and now - self.__dict__.get("_gq", -1e9) > 3.0: self._gq = now; self.ctx.send("spawngroups")
            pg_ = self.ctx.__dict__.get("pilot_groups") or (); ship_job_ = (why or "").startswith(("plane ", "post "))   # v59z230 (shipresv)
            g2_ = None; pgs_ = self.ctx.__dict__.get("pilot_group_ship") or {}   # group -> (ship template, team) (shipresv)
            if ship_job_ and pg_:   # review s8t330: the plane-only ship whose hull holds the job's target (a plane on a land field never takes the carrier's group)
                gpf_ = self.ctx.__dict__.get("pilot_group_for")
                try: g2_ = gpf_(t, tg[0], tg[1]) if gpf_ else None
                except Exception: self.ctx.inc("spawnsel_pilot_group_exc")
            for g, v in (() if gid else ((gf, self.groups[gf]),) if gf in self.groups else self.groups.items()):
                if v["team"] != t or not v["ok"] or not v["pts"]: continue
                if g in pg_ and not (g2_ is not None and (pgs_.get(g) or (None,))[0] == (pgs_.get(g2_) or (None,))[0]): self.ctx.inc("spawnsel_pilot_group_skip"); continue   # v59z230: a plane-only ship's group - a plane / post pick on that ship only
                d = min(math.hypot(px - tg[0], pz - tg[1]) for px, _, pz in v["pts"])
                if best is None or d < best: best, gid = d, g
            if g2_ is not None and (not gid or gid not in pg_):   # v59z230: a plane / post on a plane-only ship - its group by name (no spawn there yet = no known point)
                if not gid or best is None or best > 60.0: gid, best = g2_, None; self.ctx.inc("spawnsel_pilot_group_named")
            if dead: dp_[i] = [now, None]   # v59z101: this pick stands until the bot lives again
            prev = self.sent.get(i)
            if prev and prev[0] == gid and abs(prev[1] - tg[0]) < 1.0 and abs(prev[2] - tg[1]) < 1.0 and now - prev[3] < RESEND_S: continue
            self.sent[i] = (gid, tg[0], tg[1], now); self.ctx.send(f"spawnpref {i} {gid} {tg[0]:.1f} 0 {tg[1]:.1f}"); self.ctx.inc("spawnsel_pref" if dead else "spawnsel_standing")
            if dead and now - self._log.get(i, -1e9) > 30.0:
                self._log[i] = now
                self.ctx.log(f"SPAWNSEL bot{i} t{t} dead -> {why} at ({tg[0]:.0f},{tg[1]:.0f}): group {'HOLD' if gid == HOLD_GID else (gid or 'game')}"
                             + ("" if gid == HOLD_GID else f" ({best:.0f} m from its nearest known point)" if best is not None else " (no known point in a usable own group)"))
        for t_, g_ in (self.__dict__.get("_gates") or {}).items():   # v59z187: gate state every 30 s while gated
            if g_[0] != self._st or g_[1] is None: continue
            gl_ = self.__dict__.setdefault("_glog", {})
            if now - gl_.get(t_, -1e9) < 30.0: continue
            gl_[t_] = now; G = g_[1]; self.ctx.inc("spawnsel_gate_logs")
            nh_ = sum(1 for j, s_ in self.sent.items() if isinstance(j, int) and s_[0] == HOLD_GID and self.crew.team(j) == t_)
            self.ctx.log(f"SPAWNGATE t{t_} gated (no own spawn point with a dry way to a point to take): boat seats at the base {G['seats']}, men waiting {G['waiting']},"
                         f" coming {G['pend']}, budget left {G['budget']}; hold preferences out {nh_} (dead + living); DLL rows held so far {self.__dict__.get('_dll_held', '?')}")
