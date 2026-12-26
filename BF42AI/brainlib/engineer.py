"""v52 (step 6 item 2, USER 2026-11-01): engineers use the wrench (RepairPack), demolition kit (ExpPack + Detonator) and land mines.
FACTS (static trace 2026-11-01 + Objects.rfa / Game.rfa, REFERENCE 2.6):
  - Engineer kits: rifle, pistol, knife, RepairPack (itemIndex 6), Landmine (5, x4), Detonator (11), ExpPack (4, x4); German engineers have no
    grenade (commented out in the kit).
  - Repair = Fire with the RepairPack (soldier event 6 -> 0x4F8210): sphere query (mask 0x2000000) of radius max(repairDistance 2.0,
    disarmMinesDistance) around the soldier; picks the NEAREST object with an armor component whose team is 0 or the soldier's
    ([soldier+0x58C]), not destroyed, current < max HP, and whose distance <= its own radius (vt[0x44]) + repairDistance 2.0. With anim flag
    0x20 set (crouched [U which pose]) the same press DISARMS mines / packs instead -> repair standing.
  - ExpPack: thrown with Fire (velocity 6, fireDelay 0.4, splash radius 12, splash group 204: PanzerIV material 50 -> 3.5, infantry 12/4/4,
    explodes by itself after 240 s). AltFire with the ExpPack in hand selects the Detonator (soldier event 7 -> select 11, 0x4F8D94; USER:
    RMB); Fire with the Detonator = 0x539C00 on the ExpPack weapon (item 4) = detonate. DLL v102 'alt i ms' presses AltFire.
  - Landmine: thrown with Fire (velocity 3, fireDelay 0.4), lives 360 s, splash group 232: infantry 0 (soldiers never hurt), vehicles 100.
  - Map: Maps/<level>/vehicles.json tank_routes (Tank0Level0Map.raw paths from each team's vehicle spawners to every CP, tools/vehdata.py).
Mines laid by this module are kept per team in ctx.team_mines (USER: friendly vehicles must know them - used once the brain drives vehicles).
DESIGN [D]: thresholds and distances below."""
import math, time
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .core import CTL_MS
EXP_SEEK_EMPTY_M = 50.0  # [D] v52q: demo-charge seek range for an abandoned (crewless) enemy vehicle
REPAIR_FAIL_S = 120.0   # [D] v52q: a vehicle that gave no hp at 1 m is skipped by that team for this long
REPAIR_START, REPAIR_SEEK_M, REPAIR_STAND_M = 0.60, 40.0, 2.5   # [D] USER: 'once a vehicle hits 40-60 %'; seek range; stand-off from the centre
REPAIR_NO_GAIN_S, REPAIR_MAX_S, REPAIR_MOVED_M = 6.0, 60.0, 4.0
SHIP_REPAIR_START, SHIP_REPAIR_N = 0.9, 2   # [D] v59z28: repair a friendly ship below 90 % from its deck; engineers per ship (claims)
MINE_BASE_M, MINE_BASE_ALERT_M = 120.0, 250.0   # v53w (USER): no mines within 120 m of the own main base unless enemy vehicles are known within 250 m of it
EXP_SEEK_M, EXP_MAX_SPEED, EXP_THROW_M, EXP_PACKS = 50.0, 3.0, 5.0, 2   # v52h: 50 -> 30 m; v53l (USER): 30 -> 50 m with the flank-to-rear approach below
EXP_FRONT_DEG = 45.0          # v53l (USER: approach slow / stopped enemy armour from behind, using cover): start when outside its front cone (was 100 = side / rear only)
EXP_FLANK_M, EXP_FRONT_ARC = 18.0, 75.0   # [D] v53l: an engineer within EXP_FRONT_ARC of the vehicle's front walks first to a point EXP_FLANK_M to the vehicle's side
                                          # (his side), then to the rear; crouched while within 25 m of the vehicle (lower profile)   # [D] v52h: start only when the engineer is > 100 deg off the vehicle's hull heading (side / rear)   # [D] attack a crewed enemy vehicle this close / this slow; throw within; packs per attack
EXP_SAFE_EXTRA_M, EXP_RETREAT_M, EXP_HIT_M = 4.0, 20.0, 7.0              # [D] retreat to radius 12 (data) + 4 m; aim point; vehicle within 7 m of a pack = detonate
EXP_WAIT_S, EXP_MAX_S = 15.0, 60.0
MINE_SEEK_M, MINE_OURCP_M, MINE_SPACING_M, MINE_TEAM_MAX = 60.0, 90.0, 8.0, 16   # [D]; v58i (USER 2026-11-02: raise the mine limits): team max 8 -> 16
MINE_COOL_S, MINE_PER_TASK, MINE_SIDE_M = 45.0, 2, 2.5                   # [D]
AMB_VT = ("VTScoutCar", "VTApc", "VTArtillery", "VTLightTank", "VTHeavyTank", "VTArmoredCar", "VTTankHunter")   # land vehicles that drive [V crew.ROLE_BY_VTYPE]
AMB_MAX_T_S = 20.0   # [D] v59z62j: the vehicle reaches the spot within this
AMB_MIN_V, AMB_LAT_M, AMB_MIN_ALONG_M, AMB_SIDE_M, AMB_RUN_V, AMB_THROW_S, AMB_MARGIN_S = 2.0, 15.0, 8.0, 1.2, 5.0, 1.0, 0.5   # [D] v59z62g ambush mines
MINE_LAYERS_MAX = 4   # [D] v58i (USER: raise the limits): engineers laying mines at the same time (was 2)
MINE_OWNROUTE_M = 8.0   # [D] v59z26 (offline sim, both Stalingrad runs: 2 Soviet mines on the shared road cut every route of the team's own T34 /
# Willy - crew.py blocks MINE_R 4 m around own mines -> 'no path' all round): no own mine within 8 m (MINE_R + route point spacing 5 m - 1) of
# a point of an own-team tank route; enemy-only approaches stay mineable
OWNPATH_TICK_MS = 12.0   # [D] v59z138: own planner-path A* time per brain tick, all engineers together (sim Hellendoorn s8t222: 3000
#   expansions per call cost 50-80 ms and stood in 2 SLOW loops (0.20 / 0.24 s) while 131 paths were built)
OWNPATH_EXP = 3000   # [D] v59z26: tank-map A* expansions per want_mine call while the own planner paths are built
OWNPATH_FLY = 12   # [D] s8t442: own-path searches at the route helpers at the same time
MINE_SPAWN_CLEAR_M = 55.0   # [D] v52g: no own mines within this of a vehicle spawner (v59z63: any team, 40 -> 55 m) (s6t4: team-2 mines 25-30 m from its tank spawners)
DISARM_SEEK_M, DISARM_MAX_S, DISARM_WORK_S, DISARM_CROUCH_S = 40.0, 45.0, 8.0, 3.0   # [D] v52b
# [D] v52c (USER 2026-11-01): an OWN mine is disarmed only when it is in the way of a crewed friendly vehicle: the mine lies in a corridor ahead
# of the vehicle (direction of travel, or hull heading when slower than 1 m/s) 3..40 m ahead, <= 3.5 m to the side, and the engineer
# (~3 m/s on foot, brain runs 2.1-2.9 m/s) gets there before the vehicle does
OWN_AHEAD_MIN, OWN_AHEAD_MAX, OWN_SIDE_M, ENG_RUN_MPS = 3.0, 40.0, 3.5, 3.0
DET_CHECK_S, DET_PRESS_MAX = 2.5, 3   # [D] v52s: pack list polled every 1 s -> look 2.5 s after a detonate press; up to 3 presses
DRAW_S, CONFIRM_S, PRESS_MAX = 0.8, 1.2, 3   # [D] v52f (s6t3: 40 mine presses, 0 launches seen by the round recorder - pressed in the tick the item was
# selected): wait DRAW_S after the selection, then press; a press counts only when the round recorder sees this bot launch a slow projectile
# (< 20 m/s) within CONFIRM_S, else press again (max PRESS_MAX)
WALK_WP_M, WALK_NEAR_M = 1.5, 1.2
# s8t332 TIMED CHARGES (USER FH Foy 2026-12-02: no bot used a satchel all round - r332foy res_satchel; agent B). FACTS:
#   [V r332foy replay 20261202-214219 + its brain log] US satchel men stood 8-18 m from crewed German guns and went VCOVER: bot54 Mortar 8.4 m (4 deg
#     off its facing), bot50 Mortar 12.0 m (88 deg), bot61 Mortar 8.2 m (91 deg), bot55 Pak40 12.1 m (54 deg), bot39 Pak40 17.5 m (90 deg) / 12.1 m
#     (40 deg). VehFight.decide reached want_exp, which knew only an item named exactly 'ExpPack'. [V kits_*.json + itemuse] 52 FH kits carry a
#     timed charge; the base game / XPacks none (their engineers carry ExpPack + Detonator = the old path below, unchanged).
#   [V vehicles_FH.json items] Satchel / SatchelGer / SatchelBrit 6 m/s, fuse 9 s, splash radius 12, magSize 2 (slot 4); SatchelShort family fuse 4 s,
#     AI maxRange 10 (slot 5); Type99MagneticATGrenade fuse 8 s, magSize 3; Bangalore fuse 5 s, radius 15. Splash group 285 vs Mortar / Pak40 / Flak18
#     material 33 = 30, Sherman 38 = 20 (its front plate 46 = 5), LVT4 137 = 64; Bangalore 284 vs 33 = 10; rifles vs any of them 0.
#   [V vehicles_FH.json seats] Mortar pitch -86..-36 (36-86 deg up), yaw +-25, shell 100 m/s, gravityModifier 2 -> nearest reach ~49 m (g 14.2);
#     Pak40 pitch -20..12, yaw +-26; Flak18Artillery / Flak38 yaw 0..0 (the turn sits in another part [U]); Stationary_mg42 yaw +-60. No gun has
#     an AI maxSpeed or a drive ('mobile' False); the FH self-propelled guns (Priest, Brummbar, Jagdpanzer ...) are VTArtillery WITH a drive.
#   [V res_satchel] a satchel thrown about level lands ~2.7 m ahead of the launch point; engineer.press confirms a launch only when the round
#     recorder sees a slow round (< 20 m/s) of that bot (rounds.py throw_watch).
# RULES (switch timedcharge; 0 = only the ExpPack + Detonator path, exactly as before) [D unless marked]:
#   - a kit with no ExpPack uses an item itemuse classes 'timed_charge' (anti-armour, not selfkill, slot >= 4) with uses left (itemuse.charge_used,
#     shared with breach.py) and a damageMod >= TIMED_MIN_MOD against the target; a door / wire still waiting for a breacher within BREACH_KEEP_M
#     keeps the item breach.charge_item would use.
#   - targets: a CREWED enemy static gun (static_gun: not mobile, or a TIMED_STATIC_VTS type without a drive) at any speed, or a crewed vehicle at
#     <= EXP_MAX_SPEED (as before); within EXP_SEEK_M; one engineer per target (claim); outside the gun's cone (gun_cone: 0 for an indirect-only
#     gun whose nearest reach is beyond the man, half its traverse + EXP_ARC_PAD_DEG for a limited traverse, else EXP_FRONT_DEG; a vehicle keeps
#     EXP_FRONT_DEG off its hull).
#   - item: a static gun -> the longest fuse, SATCHEL_PER_GUN charge; a vehicle -> the shortest fuse that still lets him run out of the radius
#     (escape_s), SATCHEL_PER_VEH charges when the fuse leaves TIMED_NEXT_S for the second [U: 2 per tank].
#   - step: walk to SATCHEL_GOAL_M from the centre (a vehicle: round its flank to the rear as before), throw from SATCHEL_THROW_MAX_M or closer:
#     hold while an own bot / player is inside the charge's radius around the target (EXP_CLEAR_WAIT_S at most), aim SATCHEL_AIM_DEG, press until
#     the launch is confirmed, book the count, list the charge for the grenade dodge (dodge.add_charge, the thrower kept out by 'dodge_own'),
#     then run back along his own approach trail (breach.escape_route) to radius + EXP_SAFE_EXTRA_M; no detonator phases; launch + fuse +
#     TIMED_CHECK_PAD_S later the hp drop / destroyed / his distance is logged (VEXP ... timed check) and counted (vexp_timed_*).
#   - switch satchelempty (default 0 = USER rule v59z167 'no empty enemy vehicle is a target', vexp_skip_empty): 1 = an EMPTY enemy-side static gun
#     (never a vehicle that drives) is a target too, as the lowest-priority idle task (Engineer._decide), when it stands within EMPTY_CP_M of a
#     point the team holds or can take, or an enemy crewed it within EMPTY_RECENT_S [U: 'fired at the team' read as 'enemy crew in it lately'].
TIMED_MIN_MOD = 2.0              # [D spec] = grenade.GREN_VEH_MIN_MOD (the base game's grenade on a tank)
TIMED_STATIC_VTS = ("VTArtillery", "VTAAGun", "VTATGun", "VTStationaryMG", "VTDefGun")
TIMED_NOT_VTS = ("VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine", "VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")   # ships / planes
SATCHEL_THROW_M, SATCHEL_THROW_MAX_M = 3.75, 4.0   # [D spec 3.5-4 m] planned throw spot / the throw starts this close to the centre
SATCHEL_GOAL_M = SATCHEL_THROW_M - WALK_WP_M     # [D] walk goal (2.25 m): walk() stops within WALK_WP_M of it, so the man crosses 4 m on his way in
SATCHEL_LAND_M = 2.7             # [V res_satchel] lands this far along the throw
SATCHEL_AIM_DEG = -5.0           # [D spec: level .. -10 deg]
SATCHEL_PER_GUN, SATCHEL_PER_VEH = 1, 2   # [D spec] charges per static gun / per vehicle [U 2 per tank]
TIMED_NEXT_S = 1.5               # [D] the second charge leaves this long after the first (fireDelay 0.5 + draw / confirm)
ESC_REACT_S = 0.5                # [D] start of the run after the launch
EXP_CLEAR_WAIT_S = 8.0           # [D] = breach CLEAR_WAIT_S: longest hold for own men inside the radius
TIMED_CHECK_PAD_S = 0.5          # [D spec] the outcome is read this long after the fuse ends
TIMED_RUN_MAX_S = 12.0           # [D] a run that has not reached the safe distance by then stops (waits there)
IND_MIN_EL = 25.0                # [V gunner.IND_MIN_EL] a gun seat whose whole elevation range is this far up fires indirect only
EXP_ARC_PAD_DEG = 10.0           # [D] cone of a limited-traverse gun = half its traverse + this (Pak40 +-26 -> 36 deg)
EMPTY_CP_M, EMPTY_RECENT_S = 60.0, 60.0   # [D spec ~60 m] satchelempty: point distance / enemy crew in it this recently
BREACH_KEEP_M = 320.0            # [D] = breach.SEEK_M: a door / wire waiting for a breacher this close keeps the breach item
# s8t364 ENGEAGER (USER 2026-12-07 Wake test: 'Engineers should be more eager to repair damaged vehicles'). FACTS [V logs/bf42brain_20261207_221658_prev
#   .log.gz, Wake 23.9 min]: 8 REPAIR starts all round (repair_start=8) for 276 engineer kit picks (kitsel_engineer); every start was a vehicle at rest
#   <= 60 % within 40 m ('REPAIR bot43 -> AA_Allies t0 at 36 m, hp 59.3/100 (59 %)' 21:56:17, 'REPAIR bot47 -> Sherman t2 at 10 m, hp 48.5/100 (48 %)'
#   22:01:39); the 26 VEHS snapshots hold 30 damaged vehicle entries at rest between 60 and 90 % (never a target: REPAIR_START 0.60) against 12 at
#   rest below 60 %; tank drivers without a wrench sat damaged ('SELFREPDIAG bot2 Sherman health 0.58' 21:58:00, 'bot16 M3A1 health 0.47' 22:02:16,
#   'bot48 Chi-ha health 0.47' 22:08:33). repair_kept_far=935 counts TICKS of running repairs kept with a far enemy in sight (v53l), not refusals.
# RULE [D] (switch engeager; 0 = REPAIR_START / REPAIR_SEEK_M as before): a repair starts on an own vehicle at rest below EAGER_START within
#   EAGER_SEEK_M (nearest first; claims, refusals, the moved / no-gain rules unchanged).
EAGER_START, EAGER_SEEK_M = 0.80, 60.0
# s8t364 SHIPREP (USER 2026-12-07 Wake test: 'When a ship with a spawn point (i.e. Destroyer, Carrier, etc - not something like a landing craft) is
#   getting low on health, an engineer or two should spawn on the ship and repair it. After it is repaired, they can take a landing craft and
#   continue with their tasks'). FACTS [V same log]: Hatsuzuki (destroyer, team 1) hp 300 -> 85.7 from 22:01:31 to 22:03:26 ('SHIP bot0 Hatsuzuki ...
#   hp N'), 133.9 at 22:03:41 (the player entered it at 22:03:51, HUMANVEH), 69.8 by 22:04:11; no repair_start_ship all round. Three Japanese spawned
#   on it WITH the engineer kit ('KITSEL bot33 t1 dead -> ENGINEER (kit 4 Jap_Engineer) - ship post job (repairs)' 22:04:01, bot1 22:05:02, bot29
#   22:05:58) and each walked to a Daihatsu instead ('BOARD bot33 -> Daihatsu (lcvp, on Hatsuzuki) as driver' 22:04:24, bot1 22:05:24, bot29
#   22:06:04): the deck repair (want_repair ship branch, v59z28) is asked only AFTER crew.want_board in the main loop, and on bot1's first tick
#   ('SHIPHOLD bot1 on Hatsuzuki: nothing free to board' 22:05:23) it said no [U why: the kit list 0 s after the spawn not read yet?]. A spawn on
#   the ship came only from a gun post job (cost against the land walk).
# RULES [D] (switch shiprep; 0 = as before):
#   - spawnsel: a DEAD bot is sent to an own ship (naval.is_ship = carrier / destroyer / battleship, never a landing craft) with an own spawn group near
#     it (_near_own) below SHIPREP_FRAC of its hp while fewer than SHIPREP_N men repair it or are on their way (shiprep_men): spawn job (root,
#     'repair', 'post') - kitsel gives a post job the engineer kit; a 'repair' job reserves no seat (spawnsel._resv), so the gun / driver posts stay
#     offered to other dead bots; the lowest ship first; never for a team without an engineer kit; no spawn is held.
#   - main loop, before crew.want_board: ship_first - a man on such a ship's deck (fewer than SHIPREP_N repairers besides him, or his own repair job)
#     starts the deck repair at once; a repair-job man without a RepairPack in his item list waits SHIPREP_KIT_WAIT_S there; the repair ends at
#     SHIPREP_DONE of the hp ('full') or after SHIPREP_MAX_S, an hp rise between two readings counts as a gain (a ship under fire); then the normal
#     planning (want_board: posts, landing craft) takes him.
SHIPREP_FRAC, SHIPREP_N, SHIPREP_DONE, SHIPREP_MAX_S, SHIPREP_JOB_S, SHIPREP_KIT_WAIT_S = 0.60, 2, 0.95, 120.0, 90.0, 4.0
try:
    from . import switches as _sw32b
    TIMED_ON = _sw32b.flag("timedcharge", True)
    SATCHEL_EMPTY_ON = _sw32b.flag("satchelempty", False)
except Exception: TIMED_ON, SATCHEL_EMPTY_ON = True, False
# s8t374 OBJDEMO (USER Battle of Britain test 2026-12-08 21:26: 'If axis players bail out over the english island (where the targets are) they should
# ... run to the allied targets and throw demos on them to damage them (as I did with throwing demos through the door of the radar station at the end
# - that's where you damage radar stations/defguns with demos)'. FACTS [V bf42brain.log 21:27:43-21:32]: bot15 (Axis, bailed over the island) stood
# with no plan for 140 s (the round has no point to take), then walked to an AA gun and repaired the Allies' AA gun; [V replay]: the player's 2
# ExpPacks thrown from 7-9 m north of Clacton_RadarTower (its door) took 77 hp; the towers regain ~9 hp/s. RULES [D]: on an objective round an
# engineer with ExpPack + Detonator and packs left, an enemy target within OBJDEMO_M and fewer than OBJDEMO_N men on it (VEXP plans) gets a VEXP
# plan on that target (nearest, a damaged one counts nearer): walk to its DEMO SPOT (objmode.demo_spot: the human throw spot learned by
# tools/replaydemo.py, else its entry point, else 8 m on his side), throw EXP_PACKS packs at its origin OBJDEMO_PITCH deg up (the human threw 2-6 deg
# up), retreat, detonate (a static target never 'leaves the packs'); OBJDEMO_MAX_S for the whole job. First of the idle tasks. Switch objdemo.
OBJDEMO_M, OBJDEMO_N, OBJDEMO_MAX_S, OBJDEMO_SPOT_M, OBJDEMO_PITCH = 600.0, 2, 240.0, 1.5, 5.0
OBJDEMO_NEAR_M = 4.0
# s8t379 DEMOWALK (USER BoB quick test 2026-12-08 22:54. FACTS [V bf42brain.log]: every OBJDEMO run ended 'VEXP end botN: nopath after 0.0 s' - Clacton
# 231 / 396 m, East Harwick 82-92 m; [V code] engineer.walk -> nav.astar_xz max_exp 5000 on the 1 m walking grid). RULE [D]: the demo walk searches up
# to OBJDEMO_EXP expansions (crew's long walks use 40000). Switch demowalk.
OBJDEMO_EXP = 60000
# s8t407 WALKSNAP (BoB 18:36 FACTS [V bf42brain.log]: 32 'REPAIR end ... nopath' from 3 engineers (bot62 12, bot57 11, bot39 9) - East Harwick
# from 68-81 m and Felixstowe from 385-395 m, while others repaired both; all 8 stand points failed in the same second ('stands 22.0 m ...' x 8 at
# 18:41:26) = no search ran: nav.astar_start finds no open START cell (open_k snaps 3 m; bot62 'on an opened slope cell')). RULE [D]: when A*
# finds nothing and the walker's own cell is not open, the search starts from the nearest open cell within WALKSNAP_M (switch walksnap).
WALKSNAP_M = 12
try:
    from . import switches as _sw407; WALKSNAP_ON = _sw407.flag("walksnap", True)
except Exception: WALKSNAP_ON = True
# s8t400 OBJSTAND (USER BoB 2026-12-10: 'allied engineers did not seem to repair the factory'. FACTS [V bf42brain.log 14:55-15:12]: 1393 REPAIR
# starts on Britain_Factory_AI, 1398 'REPAIR end ... nopath after 0.1 s' (engineers 22-32 m from its centre), 0 arrivals; no log since
# s8t371 has a factory arrival; the towers were repaired from 6-7 m. CAUSE: the stand point is 5 m (objmode STAND_M) from the origin on the
# engineer's side - inside the factory's walls (blocked nav cells) - and the 3 side turns took one tick each). RULES [D] for an objective
# repair: the stand point is the first of two open nav cells going out from the origin toward the engineer (at least the old stand, at most
# OBJSTAND_MAX_M); after 3 sides without a path the stand moves OBJSTAND_PUSH_M farther out (up to OBJSTAND_PUSHES times) before 'nopath'.
# Switch objstand.
OBJSTAND_MAX_M, OBJSTAND_PUSH_M, OBJSTAND_PUSHES = 45.0, 8.0, 3
try:
    from . import switches as _sw400; OBJSTAND_ON = _sw400.flag("objstand", True)
except Exception: OBJSTAND_ON = True
# s8t416 RAIDCOVER (USER BoB test 23:22: 'Axis still couldn't blow up the factory in a timely fashion to win the round'. FACTS [V replay
# 232157]: all 4 towers down by 537 s; the Factory then fell 1000 -> 362 hp in 3 min (~240 hp/min, the repairers not there yet), then 2 engineers
# (objmode REPAIR_N, rotating - 6+ different British soldiers 20-40 m from its centre) gave it back ~4.5 hp/s each (520 hp in minute 13): damage
# 1230 hp vs repair 1231 hp; the Axis ran out of tickets at 14.9 min. The engineers kept repairing through every bomb run.) RULE [D]: an engineer
# repairing an objective leaves it while an enemy plane dives on that target (air.py ctx.air_raids: the dive's aim point within RAIDCOVER_TGT_M,
# the plane within RAIDCOVER_NEAR_M) - he runs RAIDCOVER_M from its centre on his own side, waits until RAIDCOVER_HOLD_S after the last raid
# report (the bombs' fall), then walks back; the cover time does not count against the repair time limit. Switch raidcover.
RAIDCOVER_M, RAIDCOVER_TGT_M, RAIDCOVER_NEAR_M, RAIDCOVER_HOLD_S = 45.0, 60.0, 900.0, 6.0
try: RAIDCOVER_ON = _sw400.flag("raidcover", True)
except Exception: RAIDCOVER_ON = True
# s8t380 DEMOROUTE (BoB 23:25 test: 43 of 53 VEXP ends still 'nopath after 0.0 s'. FACTS [V offline, Battle_of_Britain walking map]: from (518.7,1471.7)
# to the Clacton demo spot 94 m away A* needs > 60000 expansions (found at 400000, 0.59 s) - the wall penalties around the tower make the straight-line
# estimate weak). RULE [D]: the objective demo walk follows nav.path_to (coarse field toward the spot's cell, built in slices, shared, the same router
# the building walkers use); A* (OBJDEMO_EXP) only when it finds no route. Switch demoroute.
try: DEMOROUTE_ON = _sw32b.flag("demoroute", True)
except Exception: DEMOROUTE_ON = True
try: DEMOWALK_ON = _sw32b.flag("demowalk", True)
except Exception: DEMOWALK_ON = True
# s8t386 REPAIRGAIN + REPAIRROUTE (USER BoB test 00:55: 'Allied engineers don't seem to be repairing the radar stations'. FACTS [V replay_20261209-005502
# 'a' rows + soldier positions]: two engineers 0.4-0.7 m from East Harwick added 144 hp in 17 s (~8.5 hp/s) while bombs hit it, then [V bf42brain.log]
# 'REPAIR end: no hp gain for 6 s (hp 215.2)' - the gain test compared with the best hp seen, so bomb damage hid the repair; 25 of 33 REPAIR starts
# toward West Harwick from ~350 m ended 'nopath after 0.1 s' (A* 5000 expansions)). RULES [D]: a repair gain is any hp rise since the last tick
# (switch repairgain); the walk to an objective target follows nav.path_to like the demo walk (OBJDEMO_EXP, switch repairroute).
try: REPAIRGAIN_ON = _sw32b.flag("repairgain", True)
except Exception: REPAIRGAIN_ON = True
try: REPAIRROUTE_ON = _sw32b.flag("repairroute", True)
except Exception: REPAIRROUTE_ON = True   # review s8t374: the walk ended this near the spot (its path ends at the nearest open cell) = throw from there
try: OBJDEMO_ON = _sw32b.flag("objdemo", True)
except Exception: OBJDEMO_ON = True
try: ENG_EAGER_ON, SHIPREP_ON = _sw32b.flag("engeager", True), _sw32b.flag("shiprep", True)
except Exception: ENG_EAGER_ON, SHIPREP_ON = True, True
# s8t367 ENGWEAVE (USER 2026-12-08 Wake test: 'bots repairing can move and should zig zag left and right under fire whilst still repairing if not in
# cover whilst repairing'). FACTS [V code]: step_repair's work phase stood still pressing Fire until full / no gain / 60 s; the RepairPack works on
# a sphere around the engineer (0x4F8210, header), so a step along the hull keeps the repair going. RULE [D] (switch engweave): in the work phase
# of a land repair, under fire (perception.danger, re-read every ENGW_DG_S): (1) shooter position known (the hit row's shooter / the bot's target)
# -> walk round the vehicle to its far side from him (the hull = cover), at most ENGW_LEG_M per leg; within ENGW_COVER_DEG of that side = in
# cover, stand and repair; (2) shooter unknown -> zig-zag legs of ENGW_LEG_M along the hull, a new leg every ENGW_LEG_S. Legs keep the
# engineer's distance to the vehicle centre; only to open dry walking-map cells, never in a crowd; ship repairs (moving decks) stay as before.
# 0 = as before
ENGW_LEG_M, ENGW_LEG_S, ENGW_COVER_DEG, ENGW_DG_S = 1.8, 1.2, 50.0, 0.3
try: ENGWEAVE_ON = _sw32b.flag("engweave", True)
except Exception: ENGWEAVE_ON = True
# s8t368 REPAIRHULL (USER 2026-12-08 Wake quick test). FACTS [V bf42brain.log bot40 01:31:13-01:31:38]: 'LCEXIT off the boat', 'REPAIR bot40 -> Daihatsu
# ... 13 m', 'REPAIR at Daihatsu (4.0 m from its centre)' (inside the hull: Daihatsu extent z -6.8..+7.4), 'LCTRAP bot40 on foot inside Daihatsu ... walks
# out over the bow', again - five cycles in 25 s, 'CIRCLE bot40 -842 deg in 12 s ... plan REPAIR'. RULE [D] (switch repairhull): an engineer repairing a
# landing craft (VTLcvp) stands REPAIR_HULL_PAD_M outside its hull box on his side (no 'closer' 1 m try into the hull; counter repair_craft_outside),
# and ferry's LCTRAP watch leaves a man whose REPAIR plan is that craft alone (counter lctrap_repair_skip). Review: inside the hull box he never counts as
# arrived (repair_craft_outside_inhull) and the LCTRAP watch skips him only outside the hull box itself (in its margin). 0 = as before.
try: REPAIR_HULL_ON = _sw32b.flag("repairhull", True)
except Exception: REPAIR_HULL_ON = True
REPAIR_HULL_PAD_M = 0.8
# s8t368 REPAIRBEACH (USER 2026-12-08: "engineers shouldn't repair beached landing crafts as they no longer serve a purpose when they're beached").
# FACT [V bf42brain.log bot40 01:31:13-01:31:38]: five REPAIR starts on a beached Daihatsu in 25 s. RULE [D] (switch repairbeach): a landing craft
# (VTLcvp) that naval.beached() reads as lying at a beach (moored boats are not beached) is no repair target, and a running repair of one ends
# (counters repair_beach_skip / repair_beach_end). 0 = as before
try: REPAIR_BEACH_ON = _sw32b.flag("repairbeach", True)
except Exception: REPAIR_BEACH_ON = True
def shiprep_men(ctx, root, now, skip=None):
    """s8t364 SHIPREP: bots repairing ship root (a ship REPAIR plan on it), with a fresh repair spawn job for it, or sent to it (ctx.shiprep) - a set"""
    out = set()
    for j, p in list((ctx.plan or {}).items()):
        if j != skip and p and p.get("state") == "REPAIR" and p.get("ship") and p.get("root") == root: out.add(j)
    for j, jb in list((ctx.__dict__.get("spawn_job") or {}).items()):
        if j != skip and jb[0] == root and jb[1] == "repair" and now - jb[3] < SHIPREP_JOB_S: out.add(j)
    for j, a in list((ctx.__dict__.get("shiprep") or {}).items()):
        if j != skip and a[0] == root and now - a[1] < SHIPREP_JOB_S: out.add(j)
    return out
from . import legsight   # s8t493
from . import vehalert as _va   # s8t494
from . import itemuse
# s8t432 MINEWAY, the engineer's side (USER 2026-12-12 Wake test: 'the axis engineers should remove the mines so the tanks can advance', facts and the
# vehicle's side at brainlib/mineway.py). RULE [D] (switch mineway): a mine a vehicle asked for (ctx.mine_clear) is disarmed whatever way the vehicle
# faces, from up to ASK_SEEK_M (growing ASK_GROW_MPS from 40 m with the request's age: the nearest man goes first), ASK_MEN men per vehicle, also during the
# 45 s pause after laying mines; the time limit grows with the walk; an own mine beside it may go too (the game takes the nearest one); a man who
# failed at a mine leaves it ASK_AGAIN_S. 0 = as before
# s8t432 MINEKEEP (same note). FACTS [V log 15:58:43 'MINEPATHS team 1: 0 own planner paths'; V Maps/Wake/vehicles.json]: Wake's vehicle spawners
# belong to the US until Japan takes their point, the tank_routes of a level are those of the starting owners -> for the Japanese engineers the road
# their own Chi-has drive after a capture was only 'enemy vehicle route'. RULE [D] (switch minekeep): own routes = also from every tank / APC / car
# spawner that works for the team now (crew.mode_spawns / spawner_mine) to the KEEP_CPS nearest control points, and the routes its vehicles drive
# right now: no mine on them (mine_rej_ownroute). Ambush mines (want_ambush, USER s8t126) stay as they are. 0 = as before
# s8t432 MINEBRAVE. FACTS [V sim Wake s432on, the round's mines]: a tank waited from 16:33 to the end, 5 of 10 men sent to the mine were called off by an
# enemy anywhere in sight, 2 found no way over 100 m. USER rule of 2026-11-01 (any enemy in sight ends a DISARM) stays for mines nobody waits at.
# RULE [D] (switch minebrave): a man who clears a mine for a waiting vehicle follows the repair rule (USER v53l): he goes on, and may start, while the
# enemy he sees is farther than REPAIR_ENEMY_M and nobody is shooting at him. 0 = any enemy in sight ends it
from . import mineway as _mw432
MINEWAY_ON = _mw432.ON
try: MINEBRAVE_ON = _sw32b.flag("minebrave", True)
except Exception: MINEBRAVE_ON = True
try: MINEKEEP_ON = _sw32b.flag("minekeep", True)
except Exception: MINEKEEP_ON = True
ASK_SEEK_M, ASK_GROW_MPS, ASK_MEN, ASK_AGAIN_S, KEEP_CPS, ASK_ARRIVE_M = 160.0, 10.0, 2, 60.0, 4, 3.0

from . import switches as _sw506e
NOPATHNOTE_ON = _sw506e.flag("nopathnote", True)   # s8t506: two repair walks without a path -> the team leaves that vehicle alone for REPAIR_FAIL_S


class Engineer:
    def __init__(self, ctx, veh, items, weapons, nav, mover, perc, hits, cps, fm):
        self.ctx, self.veh, self.items, self.weapons, self.nav, self.mover = ctx, veh, items, weapons, nav, mover
        self.perc, self.hits, self.cps, self.fm = perc, hits, cps, fm
        self.claim = {}; self.cool = {}; self.packs_used = {}; self.mines_used = {}; self.last_team = {}; self.norepair = {}
        self.mines = ctx.__dict__.setdefault("team_mines", {1: [], 2: []})   # team -> [(x, z, t_placed, bot)] (ttl from data)
        ctx.on("alt ", lambda d: ctx.log("ALT " + d.strip()))
    # ---- helpers ----
    def _route_live(self, r):
        """v59z138: a route of a spawner with no team (tools/vehmap 'cp') stands for its team only while that team holds the CP; owner not read yet
        -> the CP's initial owner (vehicles.json cp_team). Routes without 'cp' (spawner with setTeam, replay drives) always."""
        c = r.get("cp")
        if not c: return True
        own = self.cps.owner if self.cps is not None else {}
        return (own.get(c) if own.get(c) is not None else (self.veh.mapd.get("cp_team") or {}).get(c)) == r["team"]
    def _route_sig(self):
        """v59z138: owner state of the CPs that own route spawners -> the own-route caches rebuild after a capture. Once per second at most
        (_mine_ok_own asks per candidate point; the CP owner poll is 1 s, brainlib/cps.POLL_S)"""
        now = time.monotonic(); c = getattr(self, "_rsig", None)
        if c is None or now - c[0] >= 1.0:
            c = self._rsig = (now, tuple(self._route_live(r) for r in (self.veh.mapd.get("tank_routes") or []) if r.get("cp"))
                              + (tuple(self._spawn_keys(1)) + (0,) + tuple(self._spawn_keys(2)) if MINEKEEP_ON else ()))   # s8t432
        return c[1]
    def _spawn_keys(self, t):
        """s8t432 MINEKEEP: (x, z, cp x, cp z) from every land vehicle spawner that works for team t now (one per 40 m) to the KEEP_CPS nearest points"""
        c_ = getattr(self, "crew", None); out = []
        if c_ is None or self.nav is None: return out
        L = self.__dict__.get("_lspawn")
        if L is None:
            from .crew import ROLE_BY_VTYPE
            vt = lambda s, q: (c_.vdata.get(str((s.get("templates") or {}).get(str(q)) or "").lower()) or {}).get("vtype")
            L = self._lspawn = [(s, q) for s in c_.mode_spawns() for q in (1, 2) if ROLE_BY_VTYPE.get(vt(s, q)) in ("tank", "td", "apc", "jeep")]
        P = sorted({(round(c[0], 1), round(c[1], 1)) for c in self.nav.cps.values()}); st = []
        for s, q in L:
            x, z = s["pos"][0], s["pos"][2]
            if q != t or any(math.hypot(x - a, z - b) < 40.0 for a, b in st) or not c_.spawner_mine(s, t): continue
            st.append((x, z))
            out += [(x, z, p[0], p[1]) for p in sorted(P, key=lambda p: math.hypot(p[0] - x, p[1] - z))[:KEEP_CPS] if math.hypot(p[0] - x, p[1] - z) > 40.0]
        return out
    def _live_paths(self, t, b):
        """s8t432 MINEKEEP: the stretches near soldier b of the routes the team's crewed vehicles drive now"""
        c_ = getattr(self, "crew", None); out = []
        for r, st in list(c_.vs.items()) if c_ is not None else ():
            v = self.veh.v.get(r); p = st.get("path")
            if not p or v is None or not occupied(v) or not self.veh.alive(v) or self.veh.vteam(v) != t: continue
            q = [(v["x"], v["z"])] + [(a[0], a[1]) for a in p]
            for a, e in zip(q, q[1:]):
                L2 = (e[0] - a[0]) ** 2 + (e[1] - a[1]) ** 2; u = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((b["x"] - a[0]) * (e[0] - a[0]) + (b["z"] - a[1]) * (e[1] - a[1])) / L2))
                if math.hypot(b["x"] - a[0] - u * (e[0] - a[0]), b["z"] - a[1] - u * (e[1] - a[1])) < MINE_SEEK_M + 20.0: out.append([a, e])
        return out
    def _own_paths(self, t, budget=OWNPATH_EXP, now=None):
        """v59z26: the crew planner's tank-map A* paths (no mines) from the start to the end of every own-team tank route, a slice of
        expansions per call -> list of polylines, or None while still building; [] without a tank map. FACT [V offline fixtest]: the
        tank_routes come from the game's Tank0Level0Map (another grid) - the planner's own paths can take another street (Stalingrad: a
        spot 22 m from every route point cut the PanzerIV route to RUSSIAN_CONTROLPOINT_CITY)."""
        c_ = getattr(self, "crew", None); vn = c_.vn if c_ is not None else None
        if vn is None: return []
        st = self.__dict__.setdefault("_opaths", {}).get(t); sig = self._route_sig()
        if st is not None and st.get("sig") != sig: st = None   # v59z138: a CP that owns route spawners changed hands
        if st is None:
            keys = []
            for r in (self.veh.mapd.get("tank_routes") or []):
                if r["team"] != t or len(r["pts"]) < 2 or r.get("src") or not self._route_live(r): continue   # v59z66: not the replay drives (their points count in _own_route_idx; a planner path per drive = 40 / 26 more plans on Tobruk)
                k = (r["pts"][0][0], r["pts"][0][1], r["pts"][-1][0], r["pts"][-1][1])
                if not any(math.hypot(k[0] - q[0], k[1] - q[1]) < 2.0 and math.hypot(k[2] - q[2], k[3] - q[3]) < 2.0 for q in keys): keys.append(k)
            if MINEKEEP_ON:   # s8t432
                for k in self._spawn_keys(t):
                    if not any(math.hypot(k[0] - q[0], k[1] - q[1]) < 30.0 and math.hypot(k[2] - q[2], k[3] - q[3]) < 40.0 for q in keys): keys.append(k); self.ctx.inc("mine_keep_keys")
            # v59z138: planner paths are team-free (start -> end on the tank map), kept per route key for the round in _opcache - a capture
            # (sig change) re-picks which keys are own and plans only keys never planned (sim Hellendoorn s8t222: 77 + 63 paths took ~2 min of
            # sliced A*; without the cache every capture of a route-spawner CP would redo it)
            cache = self.__dict__.setdefault("_opcache", {})
            st = self._opaths[t] = {"keys": keys, "todo": [k for k in keys if k not in cache], "job": None, "jk": None, "sig": sig}
        cache = self.__dict__.setdefault("_opcache", {})
        tk_ = getattr(self, "_optick", None); spent_ = tk_[1] if (tk_ is not None and now is not None and tk_[0] == now) else 0.0
        t0_ = time.perf_counter(); rc_ = getattr(vn, "rc", None); fly = st.setdefault("fly", [])
        if fly or (rc_ is not None and rc_.ready()):   # s8t442 SECONDCORE: OWNPATH_FLY paths at once at the route helpers, behind the vehicles' own routes (one a call would be one per 2 s)
            for q_ in list(fl_ for fl_ in fly):
                k, j = q_
                if vn.step(j, 1): cache[k] = list(j["path"]) if j["path"] else None; fly.remove(q_)
                elif j.get("loc") and st["job"] is None: st["job"], st["jk"] = j, k; fly.remove(q_)   # the helper is gone: on with it here
            while st["todo"] and st["job"] is None and len(fly) < OWNPATH_FLY and rc_ is not None and rc_.ready():
                k = st["todo"].pop()
                if k in cache: continue
                j = vn.start(*k)
                if j is None: cache[k] = None; continue
                j["low"] = True; vn.step(j, 1); fly.append((k, j))
            if fly and st["job"] is None: return None
        while budget > 0 and (st["job"] is not None or st["todo"]) and spent_ + (time.perf_counter() - t0_) * 1000.0 < OWNPATH_TICK_MS:
            if st["job"] is None:
                k = st["todo"].pop()
                if k in cache: continue   # planned meanwhile for the other team
                st["job"] = vn.start(*k); st["jk"] = k
                if st["job"] is None: cache[k] = None; continue
            j = st["job"]; n0 = j["n"]; done = vn.step(j, min(budget, 300)); budget -= max(1, j["n"] - n0)   # v59z138: 300-step chunks (time cap)
            if not done and j.get("rid") is not None: break   # s8t442: the route helper has it
            if done:
                cache[st["jk"]] = list(j["path"]) if j["path"] else None
                st["job"] = None
        if now is not None: self._optick = (now, spent_ + (time.perf_counter() - t0_) * 1000.0)
        if st["job"] is not None or st["todo"] or fly: return None
        if "paths" not in st: st["paths"] = [cache[k] for k in st["keys"] if cache.get(k)]
        if not st.get("logged"): st["logged"] = True; self.ctx.log(f"MINEPATHS team {t}: {len(st['paths'])} own planner paths")
        return st["paths"]
    def _own_route_idx(self, t):
        """v59z66: team t's tank-route points bucketed in MINE_OWNROUTE_M cells (built once per route list)"""
        R = self.veh.mapd.get("tank_routes") or []; c = self.__dict__.setdefault("_ridx", {}); e = c.get(t); sig = self._route_sig()
        if e is None or e[0] != len(R) or e[2] != sig:   # v59z138: + CP owner changes
            g = {}
            for r in R:
                if r["team"] != t or not self._route_live(r): continue
                for a, b in r["pts"]: g.setdefault((int(a // MINE_OWNROUTE_M), int(b // MINE_OWNROUTE_M)), []).append((a, b))
            e = c[t] = (len(R), g, sig)
        return e[1]
    def _mine_ok_own(self, x, z, t, own_paths):
        """v59z26: no own mine within MINE_OWNROUTE_M of an own tank-route point, or whose planner block (crew MINE_R + 0.71 cell) could
        touch a cell of an own planner path (segment distance < MINE_R + 1.5 cells)"""
        # v59z66 (USER: 'check and make sure the tick rate is still within our margins'. FACT [V Tobruk game log, v59z64]: 41 of 425 2-s windows held a
        # loop >= 200 ms (Iwo s8t132: 1 of 518), all in 'plan'; a MINE plan stood in 22 of the 30 logged SLOW lines. Profile [V sim Tobruk]: want_mine
        # 80 ms per call, _mine_ok_own 2710 calls = 10.5 M route-point distance tests - every own route point (map 4054-4448 per team + 1842-2601
        # from replay_routes.json) for every candidate. Now: own route points in MINE_OWNROUTE_M cells, 3 x 3 cells per candidate [same rule]
        g_ = self._own_route_idx(t); cx_, cz_ = int(x // MINE_OWNROUTE_M), int(z // MINE_OWNROUTE_M)
        for dx_ in (-1, 0, 1):
            for dz_ in (-1, 0, 1):
                for a, b in g_.get((cx_ + dx_, cz_ + dz_), ()):
                    if math.hypot(x - a, z - b) < MINE_OWNROUTE_M: return False
        if not own_paths: return True
        from .crew import MINE_R
        thr = MINE_R + 1.5 * self.crew.vn.c
        for pts in own_paths:
            for (ax, az), (bx, bz) in zip(pts, pts[1:]):
                dx, dz = bx - ax, bz - az; L2 = dx * dx + dz * dz
                u = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((x - ax) * dx + (z - az) * dz) / L2))
                if math.hypot(x - ax - u * dx, z - az - u * dz) < thr: return False
        return True
    def team(self, i): return self.hits.team.get(i)
    def idx(self, i, name):
        return next((ix for ix, n in self.items.by_index(i).items() if n == name), None)
    def walk(self, i, b, pl, goal, now, max_exp=5000, coarse=False):
        """'arrived' / 'moving' / 'nopath' - grid A* on the 2D nav + mover (as hunt_step). s8t379: max_exp for long walks (objective demo runs);
        coarse: s8t380 DEMOROUTE - nav.path_to (coarse field toward the goal cell, sliced, shared by every walker to it) first, A* only as the fallback"""
        if math.hypot(goal[0] - b["x"], goal[1] - b["z"]) < WALK_NEAR_M: return "arrived"
        if coarse and self.nav is not None and hasattr(self.nav, "path_to"):
            k_ = self.nav.open_k(goal[0], goal[1], 5)
            if k_ is not None:
                r_ = self.nav.path_to(pl.setdefault("pst", {}), b["x"], b["z"], k_, now)
                if r_ == "wait": self.ctx.inc("vexp_route_wait"); self.ctx.send(f"mv {i} 0 0 0 0"); return "moving"
                if r_ is not None:
                    tgt_, pts_ = r_
                    if not pts_ or (len(pts_) == 1 and math.hypot(tgt_[0] - b["x"], tgt_[1] - b["z"]) < WALK_WP_M): return "arrived"
                    pl["target"] = tgt_; pl["wp2d_pts"] = pts_; self.mover.step(i, b, pl, now); self.ctx.inc("vexp_route_step"); return "moving"
                self.ctx.inc("vexp_route_none")
        og = pl.get("goal")
        if og is None or pl.get("path") is None or math.hypot(og[0] - goal[0], og[1] - goal[1]) > 2.0:   # v53l: was any change (a vehicle's rear point jitters -> A* every tick)
            p = self.nav.astar_xz(b["x"], b["z"], goal[0], goal[1], max_exp=max_exp) if self.nav is not None else None
            if not p and WALKSNAP_ON and self.nav is not None and self.nav.open_k(b["x"], b["z"]) is None:   # s8t407 WALKSNAP (rule at WALKSNAP_M)
                k_ = self.nav.open_k(b["x"], b["z"], WALKSNAP_M)
                if k_ is not None:
                    sx_, sz_ = k_ % self.nav.w + self.nav.x0 + 0.5, k_ // self.nav.w + self.nav.z0 + 0.5
                    p = self.nav.astar_xz(sx_, sz_, goal[0], goal[1], max_exp=max_exp)
                    self.ctx.inc("walk_snap_" + ("ok" if p else "none"))
                    if p: p = [(sx_, sz_)] + list(p)
            if not p: return "nopath"
            pl["goal"] = goal; pl["path"] = p
        pth = pl["path"]
        legsight.follow(self.nav, i, b, pl, pth, WALK_WP_M, now, self.ctx)   # s8t493 LEGSIGHT
        if not pth: return "arrived"
        pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; self.mover.step(i, b, pl, now); return "moving"
    def press(self, i, pl, now, kind, tgt):
        """v52f: draw delay + confirmed launch. -> None while waiting, 'fired' (just pressed), (x, y, z, proj) once the launch is confirmed,
        'failed' after PRESS_MAX unconfirmed presses."""
        ctx = self.ctx; ok = (ctx.__dict__.get("throw_ok") or {}).get(i)
        if pl.get("pt") and ok and ok[0] >= pl["pt"] - 0.1:
            ctx.throw_ok.pop(i, None); pl["pt"] = None; pl["np"] = 0; ctx.inc(f"{kind}_confirmed"); return ok[2] + (ok[1],)
        if pl.get("pt") and now - pl["pt"] < CONFIRM_S: return None
        if pl.get("pt"): ctx.inc(f"{kind}_unconfirmed"); ctx.log(f"THROW bot{i} {kind}: no launch seen {CONFIRM_S:.1f} s after press {pl.get('np', 0)} (item {self.items.current_name(i)})")
        if pl.get("np", 0) >= PRESS_MAX: pl["pt"] = None; pl["np"] = 0; return "failed"
        if pl.get("sel_t") is None: pl["sel_t"] = now
        if now - pl["sel_t"] < DRAW_S: return None
        ctx.send(f"ctl {i} 0 0 150 1 0"); pl["pt"] = time.time(); pl["np"] = pl.get("np", 0) + 1
        ctx.__dict__.setdefault("throw_watch", {})[i] = dict(t=pl["pt"], kind=kind, tgt=tgt); return "fired"
    def friendly(self, v, t):
        vt = self.veh.vteam(v)
        if vt in (1, 2): self.last_team[v["root"]] = vt
        lt = getattr(self.veh, "last_team", {}).get(v["root"], self.last_team.get(v["root"]))   # v52q: last crew from every vehicle list, not only when an engineer looked
        return vt == t or (vt == 0 and lt == t)
    def _end(self, i, pl, now, why, cool=5.0):
        self.ctx.send(f"aim {i} 0 0 0 0"); self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
        if pl.get("wg"): self.ctx.send(f"mv {i} 0 0 0 0")   # s8t367 engweave review [11]: a running weave leg stops with the repair
        if pl.get("root") and self.claim.get(pl["root"]) == i: self.claim.pop(pl["root"], None)
        if pl.get("ask") and pl.get("obj") in self.veh.mines and not why.startswith("nobody"): self.__dict__.setdefault("_nodis", {})[(i, pl["obj"])] = now + ASK_AGAIN_S   # s8t432 MINEWAY
        self.ctx.log(f"{pl['state']} end bot{i}: {why} after {now - pl['t0']:.1f} s"); self.ctx.inc(f"{pl['state'].lower()}_end_" + why.split()[0])
        self.cool[i] = now + cool; self.ctx.plan.pop(i, None)
    # ---- decisions (idle-ish bots, no enemy in sight) ----
    def brave(self, pl):
        """s8t432 MINEBRAVE: is this the plan of a man clearing a mine for a waiting vehicle?"""
        return MINEBRAVE_ON and bool(pl) and pl.get("state") == "DISARM" and bool(pl.get("ask"))
    def decide(self, i, b, pl, now, repair_only=False, mines=False):
        if TIMED_ON: self._tcheck(now)   # s8t332: outcomes of timed charges whose fuse ran out
        t = self.team(i)
        cd_ = t is not None and now < self.cool.get(i, 0)   # s8t432 MINEWAY: the pause after laying mines does not hold a man who is asked to clear some
        if t is None or (cd_ and ((repair_only and not (mines and MINEBRAVE_ON)) or not self._asked(t, now))): return False
        if now - self.__dict__.setdefault("_chk", {}).get(i, 0) < 2.0: return False   # [D] idle-task check every 2 s per bot (mine route scan cost)
        self._chk[i] = now; t0 = time.perf_counter()
        try: return self._decide(i, b, pl, now, t, repair_only, mines) if not cd_ else (self.idx(i, "RepairPack") is not None and self.want_disarm(i, b, t, now, asked=True))
        finally: self.ctx.inc("eng_us", int((time.perf_counter() - t0) * 1e6))
    def _decide(self, i, b, pl, now, t, repair_only=False, mines=False):
        if OBJDEMO_ON and not repair_only and self.want_objdemo(i, b, t, now): return True   # s8t374 OBJDEMO (rule at OBJDEMO_ON)
        if self.idx(i, "RepairPack") is not None and self.want_repair(i, b, t, now): return True
        if repair_only: return mines and MINEBRAVE_ON and self.idx(i, "RepairPack") is not None and self.want_disarm(i, b, t, now, asked=True)   # v53l: an enemy is in sight (far, not shooting at us): only repairs start; s8t432: + mines a vehicle waits at
        if self.idx(i, "RepairPack") is not None and self.want_disarm(i, b, t, now): return True
        if self.idx(i, "Landmine") is not None and self.want_mine(i, b, t, now): return True
        if TIMED_ON and SATCHEL_EMPTY_ON and self.want_empty_gun(i, b, t, now): return True   # s8t332 (switch satchelempty): the lowest-priority idle task
        return False
    def want_repair(self, i, b, t, now):
        # v59z28 (USER s8t59: 'I didn't see any engineers repair the damaged Japanese destroyer'). FACT s8t59 [V log]: Hatsuzuki hp 300 ->
        # 181.9 (61 %), 1 repair start all round (an LCVP); the land rule needs a vehicle under 1 m/s within 40 m of its CENTRE and walks to
        # 2.5 m of it. FACT [V static trace, module doc]: the game repairs the nearest friendly armour within ITS radius + 2 m of the soldier
        # -> an engineer standing on a friendly ship's deck repairs it from where he stands, also while it sails. Ship rule [D]: on the deck
        # (naval.on_ship), the ship below SHIP_REPAIR_START, not refused recently -> repair in place (no walk, no 'moved' check).
        nv = getattr(getattr(self, "crew", None), "naval", None)
        S = nv.on_ship(b) if nv is not None else None
        if S is not None and self.veh.alive(S) and self.friendly(S, t):
            f = self.veh.frac(S)
            if f is not None and f < SHIP_REPAIR_START and now - self.norepair.get((S["root"], t), -1e9) >= REPAIR_FAIL_S:
                c = self.claim.get(S["root"])
                if c is None or c == i or c not in self.ctx.plan or self.ctx.plan[c].get("state") != "REPAIR" or SHIP_REPAIR_N > 1:
                    self.claim[S["root"]] = i
                    self.ctx.plan[i] = dict(state="REPAIR", root=S["root"], t0=now, ph="work", ship=True, tw=now, hp0=S["hp"], gain_t=now, best=S["hp"],
                                            vpos=(S["x"], S["z"]), wpos=(S["x"], S["z"]), stand=1.0)
                    self.ctx.inc("repair_start_ship"); self.ctx.log(f"REPAIR bot{i} -> {S['name']} (ship, on its deck) hp {S['hp']:.1f}/{S['hpmax']:.0f} ({100 * f:.0f} %)")
                    return True
        best = None
        rs_, sk_ = (EAGER_START, EAGER_SEEK_M) if ENG_EAGER_ON else (REPAIR_START, REPAIR_SEEK_M)   # s8t364 engeager
        from .objmode import REPAIR_START as _OB_RS, REPAIR_SEEK_M as _OB_SK   # s8t371 OBJECTIVE MAPS: own targets are rows too (objmode.rows)
        for v in self.veh.v.values():
            f = self.veh.frac(v); ob_ = bool(v.get("objective"))
            if f is None or f > (_OB_RS if ob_ else rs_) or not self.veh.alive(v) or v["speed"] > 1.0 or not self.friendly(v, t): continue
            if now - self.__dict__.setdefault("norepair", {}).get((v["root"], t), -1e9) < REPAIR_FAIL_S: continue   # v52q: no hp gain there recently
            if self._beached_craft(v, now): self.ctx.inc("repair_beach_skip"); continue   # s8t368 REPAIRBEACH (rule at REPAIR_BEACH_ON)
            c = self.claim.get(v["root"])
            if ob_:   # s8t371: a target takes objmode.REPAIR_N engineers (the game's repairs add up)
                from .objmode import REPAIR_N as _OB_N
                if sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "REPAIR" and p.get("root") == v["root"]) >= _OB_N: continue
            elif c is not None and c != i and c in self.ctx.plan and self.ctx.plan[c].get("state") == "REPAIR": continue
            d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
            if d <= (_OB_SK if ob_ else sk_) and (best is None or d < best[0]): best = (d, v)
        if not best: return False
        d, v = best; self.claim[v["root"]] = i
        self.ctx.plan[i] = dict(state="REPAIR", root=v["root"], t0=now, ph="walk", hp0=v["hp"], gain_t=None, best=v["hp"], vpos=(v["x"], v["z"]))
        if v.get("objective"):   # s8t371: a building - repaired from its stand-off (no 1 m 'closer' try into it), the longer walk allowed
            self.ctx.plan[i].update(stand=v.get("stand_m") or 5.0, max_s=max(REPAIR_MAX_S, 240.0), objective=True); self.ctx.inc("repair_start_objective")
        self.ctx.inc("repair_start"); self.ctx.log(f"REPAIR bot{i} -> {v['name']} t{self.veh.vteam(v)} at {d:.0f} m, hp {v['hp']:.1f}/{v['hpmax']:.0f} ({100 * self.veh.frac(v):.0f} %)")
        if ENG_EAGER_ON and (self.veh.frac(v) > REPAIR_START or d > REPAIR_SEEK_M): self.ctx.inc("repair_start_eager")   # s8t364: a start the old rule would not make
        return True
    def ship_first(self, i, b, pl, now):
        """s8t364 SHIPREP (rules at SHIPREP_FRAC; switch shiprep): the main loop asks before crew.want_board -> True when bot i starts the deck repair of
        the own ship under him (or waits on its deck for his kit to be read); False = as before"""
        if not SHIPREP_ON: return False
        nv = getattr(getattr(self, "crew", None), "naval", None)
        if nv is None or b.get("veh") not in (None, "0x00000000", "0"): return False
        S = nv.on_ship(b)
        if S is None or not self.veh.alive(S): return False
        t = self.team(i)
        if t is None or not self.friendly(S, t): return False
        sr_ = self.ctx.__dict__.setdefault("shiprep", {}); a_ = sr_.get(i)
        mine = bool(a_) and a_[0] == S["root"] and now - a_[1] < SHIPREP_JOB_S
        f = self.veh.frac(S)
        if f is None or f >= SHIPREP_DONE:
            if mine: sr_.pop(i, None)
            return False
        if not mine and (f >= SHIPREP_FRAC or len(shiprep_men(self.ctx, S["root"], now, skip=i)) >= SHIPREP_N): return False
        if now < self.cool.get(i, 0) or now - self.norepair.get((S["root"], t), -1e9) < REPAIR_FAIL_S: return False
        if self.idx(i, "RepairPack") is None:
            if mine:
                w_ = self.__dict__.setdefault("_srwait", {})
                if len(w_) > 200: w_.clear()
                w0_ = w_.setdefault((i, b.get("sol")), now)
                if now - w0_ < SHIPREP_KIT_WAIT_S:
                    self.ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); self.ctx.inc("eng_shiprep_kitwait"); return True
                sr_.pop(i, None); self.ctx.inc("eng_shiprep_nokit")
                self.ctx.log(f"REPAIR bot{i} ship repair spawn on {S['name']}: no RepairPack in his items {sorted(n for n in self.items.by_index(i).values() if n)} after {SHIPREP_KIT_WAIT_S:.0f} s - normal tasks")
            return False
        self.claim[S["root"]] = i; sr_.pop(i, None)
        jb_ = self.ctx.__dict__.get("spawn_job") or {}
        if (jb_.get(i) or (None, None))[1] == "repair": jb_.pop(i, None)   # the job is done: after the repair want_board plans him as any man on the deck
        self.ctx.plan[i] = dict(state="REPAIR", root=S["root"], t0=now, ph="work", ship=True, tw=now, hp0=S["hp"], gain_t=now, best=S["hp"],
                                vpos=(S["x"], S["z"]), wpos=(S["x"], S["z"]), stand=1.0, max_s=SHIPREP_MAX_S, done_f=SHIPREP_DONE, shiprep=True, lhp=S["hp"])
        self.ctx.inc("repair_start_ship"); self.ctx.inc("repair_start_shiprep" + ("_spawn" if mine else ""))
        self.ctx.log(f"REPAIR bot{i} -> {S['name']} (ship, on its deck, {'repair spawn' if mine else 'ship below %.0f %%' % (100 * SHIPREP_FRAC)}) hp {S['hp']:.1f}/{S['hpmax']:.0f} ({100 * f:.0f} %), until {100 * SHIPREP_DONE:.0f} % or {SHIPREP_MAX_S:.0f} s")
        return True
    def blocking(self, m, t, b):
        """v52c: the crewed friendly vehicle whose way this own mine blocks (corridor rule above) and that the engineer at b beats there, or None."""
        if m["team"] != t or m["kind"] != 1: return None
        de = math.hypot(m["x"] - b["x"], m["z"] - b["z"]); best = None
        for v in self.veh.v.values():
            if not occupied(v) or not self.veh.alive(v) or self.veh.vteam(v) != t or not v.get("mobile"): continue   # v52g: s6t4 disarmed an own mine 'in the way' of a stationary MG
            if v.get("speed", 0.0) >= 1.0: dx, dz = v["vx"], v["vz"]
            else: dx, dz = v["fx"], v["fz"]
            n = math.hypot(dx, dz)
            if n < 1e-6: continue
            dx, dz = dx / n, dz / n; rx, rz = m["x"] - v["x"], m["z"] - v["z"]
            ahead = rx * dx + rz * dz; side = abs(rx * dz - rz * dx)
            if not (OWN_AHEAD_MIN <= ahead <= OWN_AHEAD_MAX and side <= OWN_SIDE_M): continue
            if de / ENG_RUN_MPS > ahead / max(v.get("speed", 0.0), 0.5): continue   # the vehicle gets there first
            if best is None or ahead < best[0]: best = (ahead, v)
        return best[1] if best else None
    def _asked(self, t, now):
        """s8t432 MINEWAY: obj -> request of the mines team t's vehicles want cleared"""
        return _mw432.requests(self.ctx, t, now, self.veh.mines) if MINEWAY_ON else {}
    def want_disarm(self, i, b, t, now, asked=False, only=None):
        """v52b (USER 2026-11-01): the wrench also disarms. FACT 0x4F8210: Fire with the RepairPack while CROUCHED (bodyPose 1, the same flag
        0x20 test as 0x4F6CA0) disarms the nearest landmine (tpl +0x364) / ExpPack (+0x350) within its radius + disarmMinesDistance 2.0 -
        WITHOUT a team check. So: only enemy mines / packs this team has spotted (vehicles.mine_known), never with an own one as close.
        s8t432 MINEWAY: + the mines vehicles asked for (asked: only those; only: these objects, the driver himself)."""
        best = None; ask = self._asked(t, now); nod = self.__dict__.get("_nodis") or {}
        if only is not None: ask = {o: ask.get(o) or dict(t=now, t0=0.0, root=None, name="his vehicle") for o in only}
        if asked and not ask: return False
        men = {}
        for o, r in ask.items():
            c = self.claim.get(o)
            if c is not None and c != i and (self.ctx.plan.get(c) or {}).get("state") == "DISARM": men[r["root"]] = men.get(r["root"], 0) + 1
        own_block = {}   # v52c: own mines in the way of a friendly vehicle (own team's mines are known: the team laid them)
        for o, m in self.veh.mines.items():
            if m["team"] == t:
                v = self.blocking(m, t, b)
                if v is not None: own_block[o] = v
        for o in set(ask) if (asked or only is not None) else set(self.veh.mine_known.get(t, ())) | set(own_block) | set(ask):
            m = self.veh.mines.get(o); r_ = ask.get(o)
            if not m or (m["team"] == t and o not in own_block and r_ is None) or now < nod.get((i, o), 0.0): continue
            c = self.claim.get(o)
            if c is not None and c != i and c in self.ctx.plan and self.ctx.plan[c].get("state") == "DISARM": continue
            d = math.hypot(m["x"] - b["x"], m["z"] - b["z"])
            if r_ is not None and d <= min(ASK_SEEK_M, DISARM_SEEK_M + ASK_GROW_MPS * (now - r_["t0"])) and men.get(r_["root"], 0) < ASK_MEN:
                if best is None or 0.4 * d < best[0]: best = (0.4 * d, m, d)   # s8t432 MINEWAY: a vehicle waits for it - before others nearer by
            elif d <= DISARM_SEEK_M and (m["team"] != t or o in own_block) and (best is None or d < best[0]): best = (d, m, d)
        if not best: return False
        _, m, d = best; self.claim[m["obj"]] = i; own = m["team"] == t
        if m["obj"] in ask:
            r_ = ask[m["obj"]]; self.ctx.plan[i] = dict(state="DISARM", obj=m["obj"], root=m["obj"], t0=now, ph="walk", kind=m["kind"], own=own, ask=True, only=only is not None, tmax=DISARM_MAX_S + d / 2.0)
            self.ctx.inc("disarm_start_ask"); self.ctx.log(f"DISARM bot{i} -> {'own' if own else 'enemy'} mine {m['obj']} at ({m['x']:.1f},{m['z']:.1f}) on the road of {r_['name']}, {d:.0f} m, asked {now - r_['t0'] if r_['t0'] else 0.0:.0f} s ago")
            return True
        self.ctx.plan[i] = dict(state="DISARM", obj=m["obj"], root=m["obj"], t0=now, ph="walk", kind=m["kind"], own=own)
        self.ctx.inc("disarm_start_own" if own else "disarm_start")
        why = f"OWN mine in the way of {own_block[m['obj']]['name']} (crew {own_block[m['obj']]['crew']}, {own_block[m['obj']]['speed']:.1f} m/s)" if own else "enemy " + ("mine" if m["kind"] == 1 else "pack")
        self.ctx.log(f"DISARM bot{i} -> {why} {m['obj']} team {m['team']} at ({m['x']:.1f},{m['z']:.1f}), {d:.0f} m")
        return True
    def want_objdemo(self, i, b, t, now):
        """s8t374 OBJDEMO (rule at OBJDEMO_ON) -> True if a VEXP plan on an enemy objective target started"""
        om = getattr(self.ctx, "objmode", None)
        if om is None or not getattr(om, "T", None) or t not in (1, 2): return False
        ix = self.idx(i, "ExpPack")
        if ix is None or self.idx(i, "Detonator") is None: return False
        it = self.veh.item("ExpPack") or {}
        if self.packs_used.get((i, b.get("sol")), 0) + EXP_PACKS > int(it.get("mag") or 4): self.ctx.inc("objdemo_nopacks"); return False
        best = None
        for name, pt, key, dy, hp, f in om.enemy_targets(t):
            T = om.target_of(key)
            if T is None: continue
            d = math.hypot(T["x"] - b["x"], T["z"] - b["z"])
            if d > OBJDEMO_M: continue
            if sum(1 for j, p in self.ctx.plan.items() if j != i and p and p.get("state") == "VEXP" and p.get("tname") == T["name"]) >= OBJDEMO_N: self.ctx.inc("objdemo_full"); continue
            sc = d * (0.5 + (f if f is not None else 1.0))
            if best is None or sc < best[0]: best = (sc, d, T, key)
        if best is None: return False
        _, d, T, key = best; v = self.veh.v.get(key)
        if v is None: self.ctx.inc("objdemo_norow"); return False
        spot, how = om.demo_spot(T, b["x"], b["z"])
        self.ctx.plan[i] = dict(state="VEXP", root=key, t0=now, ph="approach", ix=ix, packs=[], thrown=0, hp0=v.get("hp"), vname=T["name"], tname=T["name"], obj=True, spot=spot, tmax=OBJDEMO_MAX_S)
        self.ctx.inc("vexp_start"); self.ctx.inc("objdemo_start")
        self.ctx.log(f"OBJDEMO bot{i} t{t} -> {T['name']} {d:.0f} m away (hp {T.get('hp')}/{T.get('hpmax')}): demo spot ({spot[0]:.1f},{spot[1]:.1f}) = {how}, {EXP_PACKS} ExpPacks")
        return True
    def want_exp(self, i, b, v, d, now):
        """VehFight: a crewed enemy vehicle this bot sees (no AT firearm). s8t332 (switch timedcharge): a kit without ExpPack -> want_timed."""
        if TIMED_ON:
            self._tcheck(now)
            if self.idx(i, "ExpPack") is None: return self.want_timed(i, b, v, d, now)
        ix = self.idx(i, "ExpPack")
        if ix is None or now < self.cool.get(i, 0): return False
        it = self.veh.item("ExpPack") or {}
        if self.packs_used.get((i, b.get("sol")), 0) + EXP_PACKS > int(it.get("mag") or 4): return False
        dm = self.veh.dmg("ExpPack", v)
        empty = not occupied(v)   # v52q: abandoned enemy armour has no gunner -> no front-arc rule, seek range EXP_SEEK_EMPTY_M
        if empty: self.ctx.inc("vexp_skip_empty"); return False   # v59z167 (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles')
        if not dm or d > (EXP_SEEK_EMPTY_M if empty else EXP_SEEK_M) or v["speed"] > EXP_MAX_SPEED: return False
        # v52h (s6t5: 4 of 4 VEXP engineers died running at a crewed PanzerIV from 37-49 m): only from outside its front arc, one per vehicle [D]
        # v53l: outside the front cone (EXP_FRONT_DEG) and the approach goes round the flank to the rear (step_exp)
        n = math.hypot(v["fx"], v["fz"]) or 1.0; off = math.degrees(math.acos(max(-1.0, min(1.0, ((b["x"] - v["x"]) * v["fx"] + (b["z"] - v["z"]) * v["fz"]) / (n * max(d, 0.1))))))
        if off < EXP_FRONT_DEG and not empty: self.ctx.inc("vexp_front_arc"); return False
        if not empty and not _va.charge_ok(self.ctx, getattr(self.veh, "data", None), v, b, d, now): self.ctx.inc("vexp_gun_arc"); return False   # s8t494 SATGUN
        c = self.claim.get(v["root"])
        if c is not None and c != i and c in self.ctx.plan and self.ctx.plan[c].get("state") == "VEXP": return False
        self.claim[v["root"]] = i
        self.ctx.plan[i] = dict(state="VEXP", root=v["root"], t0=now, ph="approach", ix=ix, packs=[], thrown=0, hp0=v["hp"], vname=v["name"])
        self.ctx.inc("vexp_start"); self.ctx.log(f"VEXP bot{i} -> {v['name']} {d:.0f} m, speed {v['speed']:.1f}, damageMod {dm}, hp {v['hp']}")
        return True
    # ---- s8t332 timed charges (switch timedcharge; RULES at the top) ----
    def _iu(self): return itemuse.get(self.veh, self.weapons)
    def _vdata(self, v):
        return ((getattr(self.veh, "data", None) or {}).get("vehicles") or {}).get((v.get("name") or "").lower()) or {}
    def timed_kit(self, i):
        """s8t332: bot i takes the timed-charge path (switch on, no ExpPack, a timed_charge item in its kit) - VehFight asks before trying other guns"""
        if not TIMED_ON or self.idx(i, "ExpPack") is not None: return False
        iu = self._iu()
        return any(n and iu.classify(n) == "timed_charge" for n in self.items.by_index(i).values())
    def static_gun(self, v):
        """s8t332: an emplaced gun that cannot drive - not mobile (vehicles.py: no AI maxSpeed, or a stationary MG), or a TIMED_STATIC_VTS type with no
        drive in the data; never a ship / plane. The FH self-propelled guns (VTArtillery with a drive) are vehicles."""
        vt = v.get("vtype")
        if vt in TIMED_NOT_VTS: return False
        if not v.get("mobile"): return True
        return vt in TIMED_STATIC_VTS and not self._vdata(v).get("drive")
    def gun_cone(self, v, d):
        """s8t332: half-angle (deg) of the cone off a static gun's facing its crew can hit a man d m away in: 0 when every gun seat fires indirect
        only (whole elevation range >= IND_MIN_EL) and its nearest reach (v^2 sin 2el / g gm over the elevation range) is beyond d - a mortar
        cannot hit inside ~49 m; min(EXP_FRONT_DEG, half its traverse + EXP_ARC_PAD_DEG) when every gun seat has a limited traverse; else
        EXP_FRONT_DEG (Flak yaw 0..0 [U]). No seat data -> EXP_FRONT_DEG"""
        seats = [s for s in (self._vdata(v).get("seats") or []) if isinstance(s, dict)
                 and any(isinstance(w, dict) and (w.get("velocity") or 0) > 0 for w in (s.get("weapons") or []))]
        if not seats: return EXP_FRONT_DEG
        try:
            from .vehicles import rocket_g; g = rocket_g(self.ctx)
        except Exception: g = 14.2
        near = None
        for s in seats:
            p = s.get("pitch") or {}; lo, hi = p.get("min"), p.get("max")
            if lo is None or hi is None or lo * hi <= 0 or min(abs(lo), abs(hi)) < IND_MIN_EL: near = None; break
            r = None
            for w in s.get("weapons") or []:
                vv = w.get("velocity") or 0.0; gm = w.get("gravity_mod") if w.get("gravity_mod") is not None else 1.0
                if vv <= 0 or g * gm <= 0: continue
                rr = vv * vv * min(math.sin(math.radians(2 * abs(lo))), math.sin(math.radians(2 * abs(hi)))) / (g * gm)
                r = rr if r is None else min(r, rr)
            if r is None: near = None; break
            near = r if near is None else min(near, r)
        if near is not None and near > d: return 0.0
        half = []
        for s in seats:
            y = s.get("yaw") or {}; lo, hi = y.get("min"), y.get("max")
            if lo is None or hi is None or (lo == 0 and hi == 0): return EXP_FRONT_DEG
            half.append((hi - lo) / 2.0)
        return min(EXP_FRONT_DEG, max(half) + EXP_ARC_PAD_DEG)
    def escape_s(self, rad):
        """s8t332: seconds a thrower needs to get out of radius rad of his charge (it lands SATCHEL_LAND_M ahead of him, ENG_RUN_MPS on foot)"""
        return max(0.0, rad - SATCHEL_LAND_M) / ENG_RUN_MPS + ESC_REACT_S
    def charge_left(self, i, sol, n, inf):
        """s8t332: uses of timed-charge item n left in this life (itemuse ammo - the shared count)"""
        a = (inf or {}).get("ammo") or int((inf or {}).get("mag") or 1)
        return int(a) - itemuse.charge_used(self.ctx, i, sol, n)
    def _breach_keep(self, i, b, t, now):
        """s8t332: the item breach.charge_item would give bot i, while a door / wire within BREACH_KEEP_M still waits for a breacher (cached 2 s per
        team and 50 m cell), else None"""
        br = getattr(self.ctx, "breach", None)
        if br is None: return None
        try:
            ci = br.charge_item(i)
            if not ci: return None
            c = self.__dict__.setdefault("_bkeep", {}); k = (t, int(b["x"] // 50.0), int(b["z"] // 50.0)); e = c.get(k)
            if e is None or now - e[0] > 2.0:
                if len(c) > 400: c.clear()
                e = c[k] = (now, br.doors_to_breach(t, [(b["x"], b["z"])], BREACH_KEEP_M))
            return ci[1] if e[1] else None
        except Exception: return None
    def timed_pick(self, i, b, v, static, now):
        """s8t332 -> (ix, name, info, charges planned, damageMod) or None (counted): see RULES"""
        iu = self._iu(); sol = b.get("sol"); t = self.team(i); keep = None; cands = []; why = None
        for ix, n in self.items.by_index(i).items():
            if not n: continue
            inf = iu.item_info(n)
            if not inf or inf["cls"] != "timed_charge" or not inf.get("at") or inf.get("selfkill") or (inf.get("slot") or 0) < 4: continue
            left = self.charge_left(i, sol, n, inf)
            if left <= 0: why = why or "none_left"; continue
            dm = self.veh.dmg(n, v) or 0.0
            if dm < TIMED_MIN_MOD: why = why or "weak"; continue
            if keep is None: keep = self._breach_keep(i, b, t, now) or ""
            if keep and n.lower() == keep.lower(): why = "keep_breach"; continue
            cands.append((ix, n, inf, left, dm))
        if not cands:
            if why: self.ctx.inc("vexp_timed_" + why)
            return None
        rad = lambda c: c[2].get("radius") or 12.0
        fz = lambda c: c[2].get("fuse") or 0.0
        ok = [c for c in cands if fz(c) >= self.escape_s(rad(c))]
        if not ok: self.ctx.inc("vexp_timed_fuse_short"); return None
        if static:
            c = max(ok, key=lambda c: (fz(c), -c[0])); n_ = min(SATCHEL_PER_GUN, c[3])
        else:
            c = min(ok, key=lambda c: (fz(c), c[0]))
            n_ = min(SATCHEL_PER_VEH, c[3]) if fz(c) - TIMED_NEXT_S >= self.escape_s(rad(c)) else 1
        return c[0], c[1], c[2], n_, c[4]
    def _empty_ok(self, i, b, v, t, now):
        """s8t332 (satchelempty): why an EMPTY static gun is worth a charge, or None (counted) - enemy side (last crew, else its spawner) and within
        EMPTY_CP_M of a point team t holds or can take, or an enemy crewed it within EMPTY_RECENT_S"""
        lt = getattr(self.veh, "last_team", {}).get(v["root"], self.last_team.get(v["root"]))
        if lt is None:
            try: lt = self.veh.spawn_team(v)
            except Exception: lt = None
        if lt not in (1, 2) or lt == t: self.ctx.inc("vexp_empty_not_enemy"); return None
        ct = (getattr(self.veh, "crew_t", None) or {}).get(v["root"])
        if ct and ct[1] in (1, 2) and ct[1] != t and now - ct[0] <= EMPTY_RECENT_S: return f"enemy crew in it {now - ct[0]:.0f} s ago"
        own = self.cps.owner if self.cps is not None else {}; only = getattr(self.ctx, "cp_only", None) or {}
        capt = (getattr(self.veh, "mapd", None) or {}).get("cp_capturable") or {}
        for n, c in (self.nav.cps.items() if self.nav is not None and getattr(self.nav, "cps", None) else []):
            dc = math.hypot(c[0] - v["x"], c[1] - v["z"])
            if dc > EMPTY_CP_M: continue
            if own.get(n) == t: return f"{dc:.0f} m from {n} (held)"
            if capt.get(n) is not False and only.get(n) in (None, 0, t): return f"{dc:.0f} m from {n} (to take)"
        self.ctx.inc("vexp_empty_far"); return None
    def want_timed(self, i, b, v, d, now):
        """s8t332: a VEXP plan with a timed charge at v (a crewed enemy static gun / slow vehicle; an empty enemy-side gun with satchelempty) -> True"""
        if now < self.cool.get(i, 0): return False
        t = self.team(i); static = self.static_gun(v); empty = not occupied(v); why_e = None
        if empty:
            why_e = self._empty_ok(i, b, v, t, now) if (SATCHEL_EMPTY_ON and static and self.veh.alive(v)) else None
            if why_e is None: self.ctx.inc("vexp_skip_empty"); return False   # v59z167 (USER 2026-11-22: 'Bots shouldn't target empty enemy vehicles')
        elif not static and v["speed"] > EXP_MAX_SPEED: return False
        if d > EXP_SEEK_M: return False
        c = self.claim.get(v["root"])
        if c is not None and c != i and c in self.ctx.plan and self.ctx.plan[c].get("state") == "VEXP": self.ctx.inc("vexp_timed_claimed"); return False
        pk = self.timed_pick(i, b, v, static, now)
        if pk is None: return False
        ix, nm, inf, n_, dm = pk
        n = math.hypot(v["fx"], v["fz"]) or 1.0; off = math.degrees(math.acos(max(-1.0, min(1.0, ((b["x"] - v["x"]) * v["fx"] + (b["z"] - v["z"]) * v["fz"]) / (n * max(d, 0.1))))))
        cone = self.gun_cone(v, d) if static else EXP_FRONT_DEG
        if off < cone and not empty: self.ctx.inc("vexp_front_arc"); return False
        if not static and not empty and not _va.charge_ok(self.ctx, getattr(self.veh, "data", None), v, b, d, now): self.ctx.inc("vexp_gun_arc"); return False   # s8t494 SATGUN: the gun, not the hull
        self.claim[v["root"]] = i; rad = inf.get("radius") or 12.0; fuse = inf.get("fuse") or 9.0
        self.ctx.plan[i] = dict(state="VEXP", root=v["root"], t0=now, ph="approach", ix=ix, packs=[], thrown=0, hp0=v["hp"], vname=v["name"], timed=True,
                                item=nm, cls=inf["cls"], fuse=fuse, rad=rad, n=n_, static=static, empty=empty, crumbs=[], dodge_own=True,
                                esc_s=self.escape_s(rad), fd=inf.get("fire_delay") or 0.5)
        self.ctx.inc("vexp_start"); self.ctx.inc("vexp_timed_start"); self.ctx.inc("vexp_timed_start_" + ("empty" if empty else "gun" if static else "vehicle"))
        self.ctx.log(f"VEXP bot{i} -> {v['name']} ({v.get('vtype')}, {'EMPTY: ' + why_e if empty else 'crew ' + str(v['crew'])}) {d:.0f} m, {off:.0f} deg off its facing "
                     f"(cone {cone:.0f}), speed {v['speed']:.1f}: {nm} ({inf['cls']}, fuse {fuse:g} s, radius {rad:g} m) x{n_}, damageMod {dm}, hp {v['hp']}")
        return True
    def want_empty_gun(self, i, b, t, now):
        """s8t332 (switch satchelempty): the nearest EMPTY static guns within EXP_SEEK_M (want_timed decides: enemy side, near a point / crewed lately)"""
        if not self.timed_kit(i): return False
        vs = sorted(((math.hypot(v["x"] - b["x"], v["z"] - b["z"]), v) for v in self.veh.v.values()
                     if not occupied(v) and self.veh.alive(v) and self.static_gun(v)), key=lambda q: q[0])
        for d, v in vs[:3]:
            if d > EXP_SEEK_M: break
            if self.want_timed(i, b, v, d, now): return True
        return False
    def _own_near(self, i, v, rad):
        """s8t332: an own bot (on foot or seated) or own player within rad of vehicle v -> 'botN' / 'player N', else None"""
        t = self.team(i)
        for j, o in self.ctx.bots.items():
            if j == i or o.get("kind") != 2 or o.get("x") is None or self.hits.team.get(j) != t: continue
            if math.hypot(o["x"] - v["x"], o["z"] - v["z"]) < rad: return f"bot{j}"
        hr = getattr(getattr(self, "crew", None), "hrec", None)
        for k, h in ((getattr(hr, "H", None) or {}).items() if hr is not None else ()):
            if h.get("team") == t and h.get("alive") and h.get("last") and math.hypot(h["last"][1] - v["x"], h["last"][2] - v["z"]) < rad: return f"player {k}"
        return None
    def _dodge(self):
        return getattr(self, "dodge", None) or self.ctx.__dict__.get("dodge") or getattr(getattr(self.ctx, "breach", None), "dodge", None)
    def _pid(self, i):
        return next((p for p, j in (getattr(self.hits, "pid", None) or {}).items() if j == i), i)
    def _tcheck(self, now):
        """s8t332: the outcome of every timed charge whose fuse has run out (due = launch + fuse + TIMED_CHECK_PAD_S) - logged and counted once,
        also when the plan ended before (an abort, a dodge)"""
        q = self.__dict__.get("tchecks")
        if not q: return
        for c in [c for c in q if now >= c["due"]]:
            q.remove(c); ctx = self.ctx; v = self.veh.v.get(c["root"]); b = ctx.bots.get(c["i"]) or {}
            hp = None if v is None else v.get("hp")
            if v is None or not self.veh.alive(v): ctx.inc("vexp_timed_destroyed"); res = "DESTROYED (hp 0)" if v is not None else "gone from the list (destroyed?)"
            elif hp is not None and c["hp0"] is not None and hp < c["hp0"] - 0.05: ctx.inc("vexp_timed_hit"); res = f"hit, hp {c['hp0']:.1f} -> {hp:.1f}"
            else: ctx.inc("vexp_timed_nodmg"); res = f"no damage seen (hp {c['hp0']} -> {hp})"
            dt = math.hypot(b["x"] - c["land"][0], b["z"] - c["land"][1]) if b.get("x") is not None else None
            if dt is not None: ctx.inc("vexp_timed_inside" if dt < c["rad"] else "vexp_timed_safe")
            ctx.log(f"VEXP bot{c['i']} timed check {now - c['t0']:.1f} s after launch #{c['n']}: {c['item']} ({c['cls']}, fuse {c['fuse']:g} s) on {c['vname']}: {res}; "
                    + (f"thrower {dt:.1f} m from the charge ({'INSIDE' if dt < c['rad'] else 'outside'} its {c['rad']:g} m radius)" if dt is not None else "thrower position unknown"))
    def want_ambush(self, i, b, v, now):
        """v59z62g (USER s8t126: 'The half track then crossed the bridge. The Japanese Engineer did nothing to stop it. I proceeded to quickly throw a mine
        in it's path and blew it up. That should be how bots handle such situations'): an enemy land vehicle this engineer SEES, moving > AMB_MIN_V on a
        straight line that passes within AMB_LAT_M of him -> run to the line (a point AMB_SIDE_M on his side of it), face it, throw mines onto it
        (step_mine, 'amb' = the vehicle; ends when it has passed). Feasible only if he gets there AMB_MARGIN_S before the vehicle [D]."""
        if self.idx(i, "Landmine") is None or v.get("vtype") not in AMB_VT or not occupied(v) or now < self.cool.get(i, 0): return False   # v59z63: + cool-down (s8t132: 772 restarts)
        it = self.veh.item("Landmine") or {}
        if self.mines_used.get((i, b.get("sol")), 0) >= int(it.get("mag") or 4): return False
        spd = v.get("speed") or 0.0; n = math.hypot(v.get("fx") or 0.0, v.get("fz") or 0.0)
        if spd < AMB_MIN_V or n < 1e-3: return False
        fx, fz = v["fx"] / n, v["fz"] / n; rx, rz = b["x"] - v["x"], b["z"] - v["z"]
        along = rx * fx + rz * fz; lat = rx * fz - rz * fx
        if along < AMB_MIN_ALONG_M or abs(lat) > AMB_LAT_M: return False
        px, pz = v["x"] + fx * along, v["z"] + fz * along   # the bot's foot point on the vehicle's line
        sg = 1.0 if lat >= 0 else -1.0; sx, sz = px + fz * AMB_SIDE_M * sg, pz - fx * AMB_SIDE_M * sg   # stand beside the line, his side
        t_bot = math.hypot(sx - b["x"], sz - b["z"]) / AMB_RUN_V + AMB_THROW_S; t_veh = (along - 4.0) / spd
        if t_bot > t_veh - AMB_MARGIN_S: self.ctx.inc("amb_too_late"); return False
        if t_veh > AMB_MAX_T_S: self.ctx.inc("amb_too_far"); return False   # v59z62j (s8t128 FACT: MINEAMB on an M3A1 379 m / 133 s away - the plan ends after 25 s)
        if self.nav is not None and getattr(self.nav, "open_k", None) and self.nav.open_k(sx, sz, 2) is None: self.ctx.inc("amb_spot_blocked"); return False
        dv = (px - sx, pz - sz); dn = math.hypot(*dv) or 1.0
        self.ctx.plan[i] = dict(state="MINE", spot=(round(sx, 1), round(sz, 1)), dirv=(dv[0] / dn, dv[1] / dn), t0=now, ph="walk", nl=0, side=0, amb=v["root"], amb_line=(v["x"], v["z"], fx, fz, along))
        self.ctx.inc("amb_start")
        self.ctx.log(f"MINEAMB bot{i} -> {v.get('name')} at {spd:.1f} m/s: its line passes {abs(lat):.1f} m from him, {along:.0f} m ahead of it; "
                     f"spot ({sx:.1f},{sz:.1f}) in {t_bot:.1f} s, vehicle there in {t_veh:.1f} s")
        return True
    def want_mine(self, i, b, t, now):
        it = self.veh.item("Landmine") or {}; ttl = it.get("ttl") or 360.0
        self.mines[t] = [m for m in self.mines.get(t, []) if now - m[2] < ttl]
        live = (self.ctx.__dict__.get("team_mines_live") or {}).get(t)
        if live is not None: self.mines[t] = live + [m for m in self.mines[t] if len(m) > 3 and isinstance(m[3], int) and now - m[2] < 3.0]   # v52b: game positions + just laid
        if len(self.mines[t]) >= MINE_TEAM_MAX: return False
        if self.mines_used.get((i, b.get("sol")), 0) >= int(it.get("mag") or 4): return False
        if sum(1 for p in self.ctx.plan.values() if p and p.get("state") == "MINE") >= MINE_LAYERS_MAX: return False   # [D] layers at a time; v58i 2 -> MINE_LAYERS_MAX
        only_ = getattr(self.ctx, "cp_only", None) or {}
        # v59z46 (USER s8t88: 'Allied engineers tend to put mines all over the beach cap point, which has led to some friendly fire'; FACT [V log]: US
        # engineers mined 'enemy vehicle route to sandBase_Cpoint' - a point only the US can take (onlyTakeableByTeam 2), on their own landing
        # beach): no mines for points the enemy cannot capture, nor on enemy routes TO them
        ours = [(c[0], c[1]) for n, c in (self.nav.cps.items() if self.nav else []) if self.cps.owner.get(n) == t and only_.get(n) not in (t,)]
        if not ours: return False
        best = None
        # v53w (USER 2026-11-01: no mines near the own MAIN base unless it is under attack and enemy vehicles are expected): main base = a CP
        # this team holds that cannot be captured (vehicles.json cp_capturable False); 'expected' = enemy armour / vehicles the team knows
        # within MINE_BASE_ALERT_M of it
        md_ = self.veh.mapd; capt = md_.get("cp_capturable") or {}
        cps_ = dict(self.nav.cps.items()) if self.nav else {}; t0_ = md_.get("cp_team") or {}
        bases = [(c[0], c[1]) for n, c in cps_.items() if capt.get(n) is False and self.cps.owner.get(n) == t]
        if not bases:   # no uncapturable CP for this team (Tobruk allies): its rear-most initial CP still held = farthest from the enemy's initial CPs
            en_ = [(c[0], c[1]) for n, c in cps_.items() if t0_.get(n) not in (0, t, None)]
            own_ = [(n, c) for n, c in cps_.items() if t0_.get(n) == t and self.cps.owner.get(n) == t]
            if en_ and own_: n_, c_ = max(own_, key=lambda nc: min(math.hypot(nc[1][0] - ex, nc[1][1] - ez) for ex, ez in en_)); bases = [(c_[0], c_[1])]
        alert = [bx_ for bx_ in bases if any(self.veh.vteam(v) not in (0, t) and math.hypot(v["x"] - bx_[0], v["z"] - bx_[1]) < MINE_BASE_ALERT_M
                                             for v in self.veh.known_for(t, now))]
        quiet = [bx_ for bx_ in bases if bx_ not in alert]
        own_paths = self._own_paths(t, now=now)
        if own_paths is None: self.ctx.inc("mine_wait_ownpaths"); return False   # v59z26: still building the own planner paths (sliced)
        if MINEKEEP_ON: own_paths = own_paths + self._live_paths(t, b)   # s8t432
        for r in (self.veh.mapd.get("tank_routes") or []):
            if r["team"] == t or not self._route_live(r): continue   # routes of the ENEMY team's vehicles (v59z138: from CPs that team holds)
            if only_.get(r.get("to")) == t: self.ctx.inc("mine_rej_onlyours"); continue   # v59z46
            pts = r["pts"]
            for k in range(2, len(pts) - 1):
                x, z = pts[k]; db = math.hypot(x - b["x"], z - b["z"])
                if db > MINE_SEEK_M: continue
                dc = min(math.hypot(x - cx, z - cz) for cx, cz in ours)
                if dc > MINE_OURCP_M: continue
                if any(math.hypot(x - qx, z - qz) < MINE_BASE_M for qx, qz in quiet): self.ctx.inc("mine_rej_base"); continue   # v53w
                if not self._mine_ok_own(x, z, t, own_paths): self.ctx.inc("mine_rej_ownroute"); continue   # v59z26
                if any(math.hypot(x - m[0], z - m[1]) < MINE_SPACING_M for m in self.mines[t]): continue
                if any(sp.get("pos") and math.hypot(x - sp["pos"][0], z - sp["pos"][2]) < MINE_SPAWN_CLEAR_M for sp in (self.veh.mapd.get("vehicle_spawns") or [])): continue   # v52g   # v59z63 (USER s8t132 'vehicles should be aware of friendly mines'. FACT [V s8t132 MINE lines vs vehicles.json]: 34 of 81 US mines lay 4-45 m from airfield spawners listed team 1 - they follow their control point, the US held it): no mines near ANY vehicle spawner (a spawn changes hands with its point)
                if any(p and p.get("state") == "MINE" and math.hypot(x - p["spot"][0], z - p["spot"][1]) < MINE_SPACING_M for p in self.ctx.plan.values()): continue
                sc = db + 0.5 * dc
                if best is None or sc < best[0]:
                    px, pz = pts[k + 1][0] - pts[k - 1][0], pts[k + 1][1] - pts[k - 1][1]; n = math.hypot(px, pz) or 1.0
                    best = (sc, (x, z), (px / n, pz / n), r["to"])
        if not best: return False
        _, spot, dirv, to = best
        self.ctx.plan[i] = dict(state="MINE", spot=spot, dirv=dirv, t0=now, ph="walk", nl=0, side=0)
        self.ctx.inc("mine_start"); self.ctx.log(f"MINE bot{i} -> enemy vehicle route to {to} at ({spot[0]:.1f},{spot[1]:.1f}), {math.hypot(spot[0] - b['x'], spot[1] - b['z']):.0f} m away; team mines {len(self.mines[t])}")
        return True
    # ---- steps ----
    def step(self, i, b, pl, now):
        if TIMED_ON: self._tcheck(now)   # s8t332
        st = pl["state"]
        if st == "REPAIR": return self.step_repair(i, b, pl, now)
        if st == "VEXP": return self.step_exp(i, b, pl, now)
        if st == "MINE": return self.step_mine(i, b, pl, now)
        if st == "DISARM": return self.step_disarm(i, b, pl, now)
    def _hull_stand(self, v, ux, uz):
        """s8t368 REPAIRHULL -> metres from craft v's centre along world unit (ux, uz) to REPAIR_HULL_PAD_M outside its hull box (naval extent), else None"""
        nv = getattr(getattr(self, "crew", None), "naval", None)
        ex = (nv.sd(v).get("extent") if nv is not None and hasattr(nv, "sd") else None) or None
        fx, fz = v.get("fx"), v.get("fz")
        if not ex or fx is None or fz is None: return None
        fn = math.hypot(fx, fz)
        if fn < 1e-6: return None
        fx, fz = fx / fn, fz / fn; lx = ux * fz - uz * fx; lz = ux * fx + uz * fz   # +x = (fz, -fx) as crew._ew, +z = nose
        tx = ((ex["x"][1] if lx > 0 else -ex["x"][0]) / abs(lx)) if abs(lx) > 1e-6 else float("inf")
        tz = ((ex["z"][1] if lz > 0 else -ex["z"][0]) / abs(lz)) if abs(lz) > 1e-6 else float("inf")
        t = min(tx, tz)
        return None if t == float("inf") else t + REPAIR_HULL_PAD_M
    def _beached_craft(self, v, now):
        """s8t368 REPAIRBEACH (rule at REPAIR_BEACH_ON) -> True when v is a landing craft lying at a beach (naval.beached)"""
        if not REPAIR_BEACH_ON or v.get("vtype") != "VTLcvp": return False
        nv = getattr(getattr(self, "crew", None), "naval", None)
        try: return bool(nv is not None and nv.beached(v, now))
        except Exception: self.ctx.inc("repair_beach_exc"); return False
    def _obj_stand(self, v, ux, uz, base):
        """s8t400 OBJSTAND -> stand-off (m) from an objective's origin along (ux, uz): the first of two open nav cells going out, else base"""
        nv = self.nav
        if nv is None or not hasattr(nv, "_k") or not hasattr(nv, "grid"): return base
        k = max(1, int(base))
        while k <= OBJSTAND_MAX_M:
            a_ = nv._k(v["x"] + ux * k, v["z"] + uz * k); b_ = nv._k(v["x"] + ux * (k + 1), v["z"] + uz * (k + 1))
            if a_ is None or b_ is None: break
            if not nv.grid[a_] and not nv.grid[b_]: return max(base, k + 1.0)
            k += 1
        self.ctx.inc("repair_objstand_none"); return base
    def _raidcover(self, i, b, pl, v, now):
        """s8t416 RAIDCOVER -> True while the engineer takes cover from a bomb run on his objective (this tick handled)"""
        ctx = self.ctx; R = getattr(ctx, "air_raids", None) or {}; w_ = time.time(); t = self.team(i); raid = None
        for x_, z_, tt_, px_, pz_, tm_ in list(R.values()):
            if tm_ != t and w_ - tt_ < RAIDCOVER_HOLD_S and math.hypot(x_ - v["x"], z_ - v["z"]) < RAIDCOVER_TGT_M and math.hypot(px_ - v["x"], pz_ - v["z"]) < RAIDCOVER_NEAR_M: raid = (px_, pz_); break
        if raid is None:
            if pl.get("cover"):
                pl["cover"] = False; pl["ph"] = "walk"; pl["path"] = None; pl["ostand"] = None; ctx.inc("repair_raid_back")
                ctx.log(f"REPAIR bot{i} at {v.get('name')}: the raid is over - back to repairing")
            return False
        if not pl.get("cover"):
            dx, dz = b["x"] - v["x"], b["z"] - v["z"]; n = math.hypot(dx, dz)
            if n < 1.0: dx, dz, n = v["x"] - raid[0], v["z"] - raid[1], max(1.0, math.hypot(v["x"] - raid[0], v["z"] - raid[1]))
            pl["cover"] = True; pl["cov_goal"] = (round(v["x"] + dx / n * RAIDCOVER_M, 1), round(v["z"] + dz / n * RAIDCOVER_M, 1)); pl["path"] = None; pl["cov_t"] = now; ctx.inc("repair_raid_cover")
            ctx.log(f"REPAIR bot{i} at {v.get('name')}: an enemy plane dives on it ({math.hypot(raid[0] - v['x'], raid[1] - v['z']):.0f} m out) - takes cover {RAIDCOVER_M:.0f} m away")
        pl["t0"] = min(now, pl["t0"] + max(0.0, now - pl.get("cov_last", now))); pl["cov_last"] = now   # cover time is not repair time
        if math.hypot(b["x"] - v["x"], b["z"] - v["z"]) >= RAIDCOVER_M - 3.0: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return True
        r = self.walk(i, b, pl, pl["cov_goal"], now)
        if r in ("nopath", "arrived"): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
        return True
    def step_repair(self, i, b, pl, now):
        ctx = self.ctx; v = self.veh.v.get(pl["root"])
        if v is None or not self.veh.alive(v): return self._end(i, pl, now, "vehicle gone")
        if not pl.get("ship") and self._beached_craft(v, now): self.ctx.inc("repair_beach_end"); return self._end(i, pl, now, "landing craft beached - no use repairing it")   # s8t368 REPAIRBEACH
        if RAIDCOVER_ON and pl.get("objective") and not pl.get("ship"):   # s8t416 RAIDCOVER (rule at RAIDCOVER_ON)
            if self._raidcover(i, b, pl, v, now): return
        if now - pl["t0"] > pl.get("max_s", REPAIR_MAX_S): return self._end(i, pl, now, "time limit")   # v59z52: a player-requested repair walks farther
        if v.get("hp") is not None and v.get("hpmax") and v["hp"] >= v["hpmax"] - 0.01:
            return self._end(i, pl, now, f"full ({pl['hp0']:.1f} -> {v['hp']:.1f} of {v['hpmax']:.0f})", cool=2.0)
        if pl.get("done_f") and v.get("hp") is not None and v.get("hpmax") and v["hp"] >= pl["done_f"] * v["hpmax"]:   # s8t364 shiprep: near-full is done
            return self._end(i, pl, now, f"full ({pl['hp0']:.1f} -> {v['hp']:.1f} of {v['hpmax']:.0f}, ship repair to {100 * pl['done_f']:.0f} %)", cool=2.0)
        if pl.get("shiprep") and v.get("hp") is not None:   # s8t364 shiprep: a ship under fire may never pass its best hp - a rise between readings is a gain
            if pl.get("lhp") is not None and v["hp"] > pl["lhp"] + 0.01: pl["gain_t"] = now
            pl["lhp"] = v["hp"]
        if pl["ph"] == "walk":
            if math.hypot(v["x"] - pl["vpos"][0], v["z"] - pl["vpos"][1]) > REPAIR_MOVED_M: pl["vpos"] = (v["x"], v["z"]); pl["path"] = None
            dx, dz = b["x"] - v["x"], b["z"] - v["z"]; n = math.hypot(dx, dz) or 1.0
            sm = pl.get("stand", REPAIR_STAND_M); inhull_ = False
            if REPAIR_HULL_ON and v.get("vtype") == "VTLcvp":   # s8t368 REPAIRHULL (rule at REPAIR_HULL_ON): outside the craft's hull on his side
                hs_ = self._hull_stand(v, dx / n, dz / n)
                if hs_ is not None:
                    sm = max(sm, hs_); inhull_ = n < hs_ - REPAIR_HULL_PAD_M   # review: nearer the centre than the hull edge on his line = inside the hull
                    if not pl.get("hull"): pl["hull"] = True; ctx.inc("repair_craft_outside")
            ux_, uz_ = pl["udir"] if pl.get("udir") else (dx / n, dz / n)   # s8t371: a side picked after a nopath stays fixed (no circling)
            if OBJSTAND_ON and pl.get("objective"):   # s8t400 OBJSTAND (rules at OBJSTAND_ON)
                if pl.get("ostand") is None:
                    pl["ostand"] = self._obj_stand(v, ux_, uz_, sm) + OBJSTAND_PUSH_M * pl.get("opush", 0)
                    if pl.get("olog") is None or abs(pl["olog"] - pl["ostand"]) > 0.5:
                        pl["olog"] = pl["ostand"]; ctx.log(f"REPAIR bot{i} {v.get('name')}: stands {pl['ostand']:.1f} m from its centre on side ({ux_:+.2f},{uz_:+.2f}) - outside its walls")
                sm = max(sm, pl["ostand"])
            goal = (round(v["x"] + ux_ * sm, 1), round(v["z"] + uz_ * sm, 1))
            r = self.walk(i, b, pl, goal, now, max_exp=OBJDEMO_EXP, coarse=True) if (REPAIRROUTE_ON and pl.get("objective")) else self.walk(i, b, pl, goal, now)   # s8t386 REPAIRROUTE
            if r == "nopath" and pl.get("objective") and pl.get("nrot", 0) < 3:   # s8t371: an objective building - the next side (review: a 5 m stand inside the factory)
                pl["nrot"] = pl.get("nrot", 0) + 1; pl["udir"] = (-uz_, ux_); pl["path"] = None; pl["ostand"] = None; ctx.inc("repair_objective_side"); return
            if r == "nopath" and OBJSTAND_ON and pl.get("objective") and pl.get("opush", 0) < OBJSTAND_PUSHES:   # s8t400 OBJSTAND: farther out, all sides again
                pl["opush"] = pl.get("opush", 0) + 1; pl["nrot"] = 0; pl["udir"] = (dx / n, dz / n); pl["path"] = None; pl["ostand"] = None; ctx.inc("repair_objective_push"); return
            if r == "nopath":
                if NOPATHNOTE_ON and not pl.get("objective"):   # s8t506: Broodseinde - 36 tries of 6 men in 2 minutes on one trench gun nobody can walk to
                    k_ = (v["root"], self.team(i)); q_ = self.__dict__.setdefault("_npn", {}); n_, t_ = q_.get(k_, (0, -1e9)); n_ = n_ + 1 if now - t_ < REPAIR_FAIL_S else 1; q_[k_] = (n_, now)
                    if n_ >= 2: self.norepair[k_] = now; ctx.inc("repair_nopath_note")
                return self._end(i, pl, now, "nopath")
            if inhull_ and (r == "arrived" or n <= sm + 0.5): ctx.inc("repair_craft_outside_inhull"); return   # review: no repair from inside the hull - out first
            if r == "arrived" or n <= sm + 0.5:
                pl["ph"] = "work"; pl["tw"] = now; pl["gain_t"] = now; pl["wpos"] = (v["x"], v["z"]); ctx.set_pose(i, "stand"); ctx.inc("repair_arrived")
                ctx.log(f"REPAIR bot{i} at {v['name']} ({n:.1f} m from its centre) after {now - pl['t0']:.1f} s, hp {v['hp']:.1f}")
            return
        if pl.get("ship"):   # v59z28: a ship sails - no 'moved' check; the engineer must still be on its deck
            nv = getattr(getattr(self, "crew", None), "naval", None); S = nv.on_ship(b) if nv is not None else None
            if S is None or S["root"] != v["root"]: return self._end(i, pl, now, "left the ship")
        elif math.hypot(v["x"] - pl["wpos"][0], v["z"] - pl["wpos"][1]) > REPAIR_MOVED_M: pl["ph"] = "walk"; pl["path"] = None; ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        ix = self.idx(i, "RepairPack")
        if ix is None: return self._end(i, pl, now, "no RepairPack")
        if not self.items.select(i, ix, now): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        if b.get("pose") == 1:   # crouched = DISARM mode (0x4F8210, no team check) -> never press Fire crouched while repairing
            ctx.set_pose(i, "stand"); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); ctx.inc("repair_wait_stand"); return
        if v["hp"] > pl["best"] + 0.01: pl["best"] = v["hp"]; pl["gain_t"] = now
        if REPAIRGAIN_ON:   # s8t386 REPAIRGAIN: any rise since the last tick (bomb damage hides the repair from the best-hp test)
            if v["hp"] > pl.get("last_hp", v["hp"]) + 0.01: pl["gain_t"] = now
            pl["last_hp"] = v["hp"]
        if now - pl["gain_t"] > REPAIR_NO_GAIN_S and not pl.get("stand") and not pl.get("hull"):   # s8t368 REPAIRHULL: no 1 m try into a craft's hull
            # v52q (s6t9: 2 empty MG nests got no hp at 3.5-4.4 m while an own-crewed nest / T34 were repaired at 4.2 / 3.9 m): one closer try
            # (1.0 m from the centre) to tell distance from a refusal by the game (repair needs PCO team 0 or own, 0x4F8210) [D]
            pl["stand"] = 1.0; pl["ph"] = "walk"; pl["path"] = None; ctx.inc("repair_closer"); ctx.log(f"REPAIR bot{i} no hp gain at {math.hypot(v['x'] - b['x'], v['z'] - b['z']):.1f} m -> closer (1.0 m)"); return
        if now - pl["gain_t"] > REPAIR_NO_GAIN_S and pl.get("objective") and (pl.get("stand") or 0.0) > 2.5:   # s8t371: one closer try at a target building
            pl["stand"] = 2.5; pl["ph"] = "walk"; pl["path"] = None; ctx.inc("repair_closer_objective"); ctx.log(f"REPAIR bot{i} no hp gain at {v.get('oname') or v['name']} -> closer (2.5 m)"); return
        if now - pl["gain_t"] > REPAIR_NO_GAIN_S:
            self.norepair[(v["root"], self.team(i))] = now; ctx.inc("repair_refused")
            return self._end(i, pl, now, f"no hp gain for {REPAIR_NO_GAIN_S:.0f} s (hp {v['hp']:.1f}, {math.hypot(v['x'] - b['x'], v['z'] - b['z']):.1f} m)")
        if ENGWEAVE_ON and not pl.get("ship"):
            try: self._weave(i, b, pl, v, now)
            except Exception as e_:
                ctx.inc("engweave_exc")
                if ctx.stats.get("engweave_exc", 0) <= 3: ctx.log(f"ENGWEAVE exception bot{i}: {e_!r}")
        ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0"); ctx.inc("repair_fire_ticks")
    def _weave(self, i, b, pl, v, now):
        """s8t367 engweave (rule at ENGWEAVE_ON): under fire while repairing -> round the hull away from the shooter, or zig-zag along it"""
        ctx = self.ctx
        if now - pl.get("wdg_t", -1e9) >= ENGW_DG_S:
            pl["wdg_t"] = now; pl["wdg"] = self.perc.danger(i, b, now, self.hits) if self.perc is not None else ""
        if not pl.get("wdg"):
            if pl.pop("wg", None): ctx.send(f"mv {i} 0 0 0 0")   # review [11]: the last leg's mv (1 s) stops with the weave
            return
        from .medic import walk_ok
        vx, vz = v["x"], v["z"]; r_ = math.hypot(b["x"] - vx, b["z"] - vz)
        if r_ < 0.5 or self.nav is None or self.nav.is_wet(b["x"], b["z"]): return
        a0 = math.atan2(b["x"] - vx, b["z"] - vz); th = None
        lh = self.hits.last_hit.get(i) if self.hits is not None else None
        sk = lh[3] if (lh and len(lh) > 3 and now - lh[0] < 3.0) else None
        o = self.perc._obj(sk) if (sk is not None and self.perc is not None) else None
        if o and o.get("x") is not None: th = (o["x"], o["z"])
        elif b.get("t"): th = (b["t"][0], b["t"][2])
        g = pl.get("wg")
        if th is not None:
            ac = math.atan2(th[0] - vx, th[1] - vz) + math.pi   # the vehicle's far side from the shooter
            da = (ac - a0 + math.pi) % (2 * math.pi) - math.pi
            if abs(math.degrees(da)) <= ENGW_COVER_DEG:   # the hull is between: stay
                if pl.pop("wg", None): ctx.send(f"mv {i} 0 0 0 0")
                ctx.inc("engweave_cover"); return
            if g is None or math.hypot(g[0] - b["x"], g[1] - b["z"]) < 0.5 or now >= pl.get("wg_t", 0.0):
                st_ = max(-ENGW_LEG_M / r_, min(ENGW_LEG_M / r_, da)); a1 = a0 + st_
                c_ = (vx + math.sin(a1) * r_, vz + math.cos(a1) * r_)
                g = c_ if (not ctx.crowded(i, c_[0], c_[1]) and walk_ok(self.nav, b["x"], b["z"], c_[0], c_[1])) else None
                pl["wg"] = g; pl["wg_t"] = now + ENGW_LEG_S; ctx.inc("engweave_tocover" if g else "engweave_noroom")
                if g and ctx.rn("engweave_log") <= 20: ctx.inc("engweave_log"); ctx.log(f"ENGWEAVE bot{i} repairing {v.get('name')} under fire ({pl['wdg']}) -> round the hull away from the shooter")
        elif g is None or math.hypot(g[0] - b["x"], g[1] - b["z"]) < 0.5 or now >= pl.get("wg_t", 0.0):
            g = None; sd = -pl.get("wsd", 1)
            for s_ in (sd, -sd):
                a1 = a0 + s_ * ENGW_LEG_M / r_; c_ = (vx + math.sin(a1) * r_, vz + math.cos(a1) * r_)
                if not ctx.crowded(i, c_[0], c_[1]) and walk_ok(self.nav, b["x"], b["z"], c_[0], c_[1]): g = c_; sd = s_; break
            pl["wsd"] = sd; pl["wg"] = g; pl["wg_t"] = now + ENGW_LEG_S; ctx.inc("engweave_zig" if g else "engweave_noroom")
        if g is not None: ctx.send(f"mv {i} {g[0]:.2f} {g[1]:.2f} 1 {CTL_MS}")
    def step_exp(self, i, b, pl, now):
        if pl.get("timed"): return self.step_timed(i, b, pl, now)   # s8t332: a timed charge (plans of want_timed only)
        ctx = self.ctx; v = self.veh.v.get(pl["root"]); it = self.veh.item("ExpPack") or {}; rad = it.get("radius") or 12.0
        if now - pl["t0"] > pl.get("tmax", EXP_MAX_S): return self._end(i, pl, now, "time limit", cool=10.0)   # s8t374: an objective demo walk has its own limit
        ph = pl["ph"]
        if ph == "approach" and pl.get("obj"):   # s8t374 OBJDEMO: walk to the target's demo spot (it never moves, never has a crew)
            om = getattr(ctx, "objmode", None); T = om.target_of(pl["root"]) if om is not None else None
            if T is None or T.get("gone"): return self._end(i, pl, now, "target gone")
            pl["root"] = T["key"]   # review s8t374 [7]: follow the target's key (obj:<name> -> the DLL root after its first reply)
            sx, sz = pl["spot"]; ds_ = math.hypot(sx - b["x"], sz - b["z"])
            if ds_ <= OBJDEMO_SPOT_M:
                pl["ph"] = "throw"; pl["tt"] = now; pl["next"] = now; ctx.inc("vexp_reached"); ctx.inc("objdemo_reached")
                if pl.get("crouch_on"): ctx.set_pose(i, "stand"); pl["crouch_on"] = False
                return
            want_c = ds_ < 25.0
            if want_c != pl.get("crouch_on", False): ctx.set_pose(i, "crouch" if want_c else "stand"); pl["crouch_on"] = want_c; ctx.posed.add(i)
            w_ = self.walk(i, b, pl, (round(sx, 1), round(sz, 1)), now, max_exp=OBJDEMO_EXP if DEMOWALK_ON else 5000, coarse=DEMOROUTE_ON)   # s8t379 DEMOWALK: 1 m cells - 5000 expansions end ~70 m out (FACT: 'VEXP end nopath after 0.0 s' 82-396 m)
            if w_ == "nopath": return self._end(i, pl, now, "nopath", cool=30.0)
            if w_ == "arrived":   # review s8t374 [1]: the path ends at the open cell nearest the spot - throw from there when close, else the spot is out of reach
                if ds_ > OBJDEMO_NEAR_M: return self._end(i, pl, now, f"spot out of reach ({ds_:.1f} m off)", cool=60.0)
                pl["ph"] = "throw"; pl["tt"] = now; pl["next"] = now; ctx.inc("vexp_reached"); ctx.inc("objdemo_reached_near")
                if pl.get("crouch_on"): ctx.set_pose(i, "stand"); pl["crouch_on"] = False
            return
        if ph == "approach":
            if v is None or not self.veh.alive(v) or not occupied(v): return self._end(i, pl, now, "target gone" if v is None or not self.veh.alive(v) else "vehicle empty")   # v59z167 (USER: no empty enemy vehicle is a target; was v52p)
            if v["speed"] > EXP_MAX_SPEED * 2: return self._end(i, pl, now, f"target moving {v['speed']:.1f} m/s")
            n = math.hypot(v["fx"], v["fz"]) or 1.0; rear = (round(v["x"] - v["fx"] / n * (EXP_THROW_M - 1.0), 1), round(v["z"] - v["fz"] / n * (EXP_THROW_M - 1.0), 1))
            d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
            if d <= EXP_THROW_M:
                pl["ph"] = "throw"; pl["tt"] = now; pl["next"] = now; ctx.inc("vexp_reached")
                if pl.get("crouch_on"): ctx.set_pose(i, "stand"); pl["crouch_on"] = False   # throw standing (as tested in s6t13)
                return
            # v53l (USER: from behind, using cover): while the engineer is within EXP_FRONT_ARC of the vehicle's front, walk first to a flank point
            # EXP_FLANK_M to the vehicle's side on the engineer's side, then to the rear point; crouch inside 25 m
            off = math.degrees(math.acos(max(-1.0, min(1.0, ((b["x"] - v["x"]) * v["fx"] + (b["z"] - v["z"]) * v["fz"]) / (n * max(d, 0.1))))))
            goal = rear
            if off < EXP_FRONT_ARC and not pl.get("flanked"):
                rx, rz = v["fz"] / n, -v["fx"] / n; sd = 1.0 if (b["x"] - v["x"]) * rx + (b["z"] - v["z"]) * rz >= 0 else -1.0
                goal = (round(v["x"] + rx * sd * EXP_FLANK_M, 1), round(v["z"] + rz * sd * EXP_FLANK_M, 1)); ctx.inc("vexp_flank_ticks")
                if math.hypot(goal[0] - b["x"], goal[1] - b["z"]) < 3.0: pl["flanked"] = True
            want_c = d < 25.0
            if want_c != pl.get("crouch_on", False): ctx.set_pose(i, "crouch" if want_c else "stand"); pl["crouch_on"] = want_c; ctx.posed.add(i)
            if self.walk(i, b, pl, goal, now) == "nopath":
                if self.walk(i, b, pl, (round(v["x"], 1), round(v["z"], 1)), now) == "nopath": return self._end(i, pl, now, "nopath")
            return
        if ph == "throw":
            if v is None: return self._end(i, pl, now, "target gone")
            if not self.items.select(i, pl["ix"], now): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            dx, dz = v["x"] - b["x"], v["z"] - b["z"]; raw = -self.fm.PITCH_SIGN * (OBJDEMO_PITCH if pl.get("obj") else -20.0) / self.fm.GUN_PITCH_K   # [D] 20 deg down; s8t374: a target's door a little up, as the human threw
            ctx.send(f"aim {i} {dx:.3f} {dz:.3f} {raw:.3f} {CTL_MS}")
            hd = b.get("ghd") if b.get("ghd") is not None else b["hd"]; err = abs(((math.degrees(math.atan2(dx, dz)) - hd) + 180) % 360 - 180)
            if now < pl["next"] or err > 10.0: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            if now - pl["tt"] > 12.0: return self._end(i, pl, now, "could not throw")
            r = self.press(i, pl, now, "pack", (v["x"], v["y"], v["z"]))
            if r is None or r == "fired": ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0") if r is None else None; return
            if r == "failed": return self._end(i, pl, now, "pack never left the hand", cool=10.0)
            n = math.hypot(dx, dz) or 1.0; pk = (b["x"] + dx / n * 2.0, b["z"] + dz / n * 2.0)   # [U] landing ~2 m ahead of the launch (6 m/s, 20 deg down)
            pl["packs"].append(pk); pl["thrown"] += 1; pl.setdefault("pids", []).append("0x%08X" % r[3])   # v52s: the pack object (= MINEOBJ key)
            k = (i, b.get("sol")); self.packs_used[k] = self.packs_used.get(k, 0) + 1; ctx.inc("vexp_packs")
            ctx.log(f"VEXP bot{i} pack {pl['thrown']} launched at ({r[0]:.1f},{r[1]:.1f},{r[2]:.1f}) proj {r[3]:#x}, ~lands ({pk[0]:.1f},{pk[1]:.1f}); {v['name']} {math.hypot(dx, dz):.1f} m, hp {v['hp']}")
            pl["next"] = now + (it.get("fire_delay") or 0.4) + 0.3
            if pl["thrown"] >= EXP_PACKS: pl["ph"] = "retreat"; pl["tr"] = now + 0.5; pl["path"] = None; ctx.send(f"aim {i} 0 0 0 0")
            return
        cx = sum(p[0] for p in pl["packs"]) / len(pl["packs"]); cz = sum(p[1] for p in pl["packs"]) / len(pl["packs"])
        dmin = min(math.hypot(p[0] - b["x"], p[1] - b["z"]) for p in pl["packs"])
        if ph == "retreat":
            if now < pl["tr"]: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            if dmin >= rad + EXP_SAFE_EXTRA_M or now - pl["tr"] > 14.0:
                pl["ph"] = "switch"; pl["ts"] = now; pl["alt_t"] = 0.0; ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
                ctx.log(f"VEXP bot{i} retreated to {dmin:.1f} m from its packs (need {rad + EXP_SAFE_EXTRA_M:.0f}) after {now - pl['tr']:.1f} s"); return
            dx, dz = b["x"] - cx, b["z"] - cz; n = math.hypot(dx, dz) or 1.0
            for turn in (0.0, 45.0, -45.0, 90.0, -90.0):
                a = math.atan2(dx, dz) + math.radians(turn); goal = (round(cx + math.sin(a) * EXP_RETREAT_M, 1), round(cz + math.cos(a) * EXP_RETREAT_M, 1))
                if self.walk(i, b, pl, goal, now) != "nopath": return
            return self._end(i, pl, now, "no retreat path", cool=10.0)
        if ph == "switch":   # AltFire with the ExpPack in hand selects the Detonator (soldier event 7)
            det = self.idx(i, "Detonator"); cur = self.items.current(i)
            if det is not None and cur == det: pl["ph"] = "detonate"; pl["td"] = now; pl["det_t"] = now; ctx.inc("vexp_det_selected"); return
            if cur != pl["ix"] and not self.items.select(i, pl["ix"], now): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            if now - pl["alt_t"] > 1.2: ctx.send(f"alt {i} 120"); pl["alt_t"] = now; ctx.inc("vexp_alt")
            if now - pl["ts"] > 8.0: return self._end(i, pl, now, f"detonator not selected (cur {cur}, det {det})", cool=10.0)
            ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        if ph == "detonate":
            mates = [j for j, o in self.ctx.bots.items() if j != i and o["kind"] == 2 and self.hits.team.get(j) == self.team(i)
                     and min(math.hypot(o["x"] - p[0], o["z"] - p[1]) for p in pl["packs"]) < rad]
            vnear = v is not None and (bool(pl.get("obj")) or min(math.hypot(v["x"] - p[0], v["z"] - p[1]) for p in pl["packs"]) <= EXP_HIT_M)   # s8t374: a static target never leaves its packs
            if (mates or not vnear) and now - pl["td"] < EXP_WAIT_S: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            if not vnear: return self._end(i, pl, now, "vehicle left the packs", cool=10.0)
            # v52s (s6t13: DETONATE pressed in the tick the Detonator became current -> both packs stayed in the game list 38 s, no damage;
            # same as the v52f mine presses during the draw): wait DRAW_S after the Detonator is in hand
            if now - pl.get("det_t", now) < DRAW_S: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            pl["np_det"] = pl.get("np_det", 0) + 1
            ctx.send(f"ctl {i} 0 0 150 1 0"); pl["ph"] = "check"; pl["tc"] = now; pl["hpd"] = v["hp"] if v else None; ctx.inc("vexp_detonations")
            ctx.log(f"VEXP bot{i} DETONATE: {pl['vname']} hp {pl['hpd']} at {min(math.hypot(v['x'] - p[0], v['z'] - p[1]) for p in pl['packs']):.1f} m from a pack; me {dmin:.1f} m; mates near {mates}")
            return
        if ph == "check":
            if now - pl["tc"] < DET_CHECK_S: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            live = [o for o in pl.get("pids", []) if o in self.veh.mines]   # v52s: did the packs leave the game list (= exploded)?
            if live and pl.get("np_det", 0) < DET_PRESS_MAX:
                ctx.inc("vexp_det_retry"); ctx.log(f"VEXP bot{i} packs {live} still in the game {DET_CHECK_S:.1f} s after detonate press {pl['np_det']} (holding {self.items.current_name(i)}) -> press again")
                pl["ph"] = "detonate"; pl["det_t"] = now - DRAW_S; return
            ctx.inc("vexp_exploded" if not live else "vexp_det_failed"); ctx.log(f"VEXP bot{i} packs {'GONE (exploded)' if not live else 'STILL THERE ' + str(live)} after {pl.get('np_det', 0)} press(es)")
            return self._end(i, pl, now, f"done: hp {pl['hp0']} -> {pl['hpd']} -> {v['hp'] if v else 'gone (destroyed?)'}", cool=10.0)
    def step_timed(self, i, b, pl, now):
        """s8t332: one tick of a timed-charge VEXP plan - approach -> throw (hold / select / aim / confirmed press, 1-2 charges) -> run -> wait for the
        blast -> end (no detonator phases). The outcome check: _tcheck."""
        ctx = self.ctx; v = self.veh.v.get(pl["root"]); ph = pl["ph"]; rad = pl["rad"]
        if now - pl["t0"] > EXP_MAX_S and ph in ("approach", "throw") and not pl["thrown"]: return self._end(i, pl, now, "time limit", cool=10.0)
        if ph == "approach":
            if v is None or not self.veh.alive(v): return self._end(i, pl, now, "target gone")
            if not occupied(v) and not pl.get("empty"): return self._end(i, pl, now, "vehicle empty")   # v59z167 (USER: no empty enemy vehicle is a target)
            if occupied(v) and pl.get("empty") and self.veh.vteam(v) == self.team(i): return self._end(i, pl, now, "own team got in")
            if not pl["static"] and v["speed"] > EXP_MAX_SPEED * 2: return self._end(i, pl, now, f"target moving {v['speed']:.1f} m/s")
            cr = pl["crumbs"]   # the approach trail = the way back (breach.py v59z199: walked = walkable)
            if not cr or math.hypot(b["x"] - cr[-1][0], b["z"] - cr[-1][1]) >= 1.0:
                cr.append((b["x"], b["z"]))
                if len(cr) > 160: del cr[:len(cr) - 160]
            d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
            if d <= SATCHEL_THROW_MAX_M:
                pl["ph"] = "throw"; pl["tt"] = now; pl["next"] = now; ctx.inc("vexp_reached"); ctx.inc("vexp_timed_reached"); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
                if pl.get("crouch_on"): ctx.set_pose(i, "stand"); pl["crouch_on"] = False
                return
            if not pl["static"] and not pl.get("empty") and now - pl["t0"] > 0.7 and not _va.charge_ok(ctx, getattr(self.veh, "data", None), v, b, d, now):   # s8t494 SATGUN: its gun turned on him
                ctx.inc("vexp_gun_turned"); return self._end(i, pl, now, "gun turned on him", cool=3.0)
            n = math.hypot(v["fx"], v["fz"]) or 1.0
            if pl["static"]:   # straight in: outside the gun's cone already (want_timed), the line keeps that angle
                ux, uz = (b["x"] - v["x"]) / max(d, 0.1), (b["z"] - v["z"]) / max(d, 0.1)
                goal = (round(v["x"] + ux * SATCHEL_GOAL_M, 1), round(v["z"] + uz * SATCHEL_GOAL_M, 1))
            else:   # v53l as the ExpPack approach: round the flank to the rear
                goal = (round(v["x"] - v["fx"] / n * SATCHEL_GOAL_M, 1), round(v["z"] - v["fz"] / n * SATCHEL_GOAL_M, 1))
                off = math.degrees(math.acos(max(-1.0, min(1.0, ((b["x"] - v["x"]) * v["fx"] + (b["z"] - v["z"]) * v["fz"]) / (n * max(d, 0.1))))))
                if off < EXP_FRONT_ARC and not pl.get("flanked"):
                    rx, rz = v["fz"] / n, -v["fx"] / n; sd = 1.0 if (b["x"] - v["x"]) * rx + (b["z"] - v["z"]) * rz >= 0 else -1.0
                    goal = (round(v["x"] + rx * sd * EXP_FLANK_M, 1), round(v["z"] + rz * sd * EXP_FLANK_M, 1)); ctx.inc("vexp_flank_ticks")
                    if math.hypot(goal[0] - b["x"], goal[1] - b["z"]) < 3.0: pl["flanked"] = True
            want_c = d < 25.0
            if want_c != pl.get("crouch_on", False): ctx.set_pose(i, "crouch" if want_c else "stand"); pl["crouch_on"] = want_c; ctx.posed.add(i)
            r_ = self.walk(i, b, pl, goal, now)
            if r_ == "nopath":
                r_ = self.walk(i, b, pl, (round(v["x"], 1), round(v["z"], 1)), now)
                if r_ == "nopath": return self._end(i, pl, now, "nopath")
            if r_ == "arrived":   # walk stops within WALK_WP_M of its goal: the last metres straight at the centre (the throw starts at SATCHEL_THROW_MAX_M)
                pl["target"] = (v["x"], v["z"]); pl["wp2d_pts"] = [(v["x"], v["z"])]; self.mover.step(i, b, pl, now); ctx.inc("vexp_timed_last_m")
            return
        if ph == "throw":
            if v is None or not self.veh.alive(v):
                return self._run(i, b, pl, now, "target gone") if pl["thrown"] else self._end(i, pl, now, "target gone")
            d = math.hypot(v["x"] - b["x"], v["z"] - b["z"])
            if not pl["thrown"] and d > SATCHEL_THROW_MAX_M + 2.0: pl["ph"] = "approach"; pl["path"] = None; ctx.inc("vexp_timed_reapproach"); return
            if pl["thrown"] and now >= pl["run_by"]: return self._run(i, b, pl, now, f"next charge not out {pl['run_by'] - pl['t_l0']:.1f} s after the first")
            near = self._own_near(i, v, rad)   # spec: no own man inside the blast radius of the target
            if near:
                if pl["thrown"]: return self._run(i, b, pl, now, f"{near} inside the radius - no further charge")
                if pl.get("hold_t") is None: pl["hold_t"] = now; ctx.inc("vexp_timed_hold"); ctx.log(f"VEXP bot{i} holds its {pl['item']}: {near} within {rad:g} m of {pl['vname']}")
                if now - pl["hold_t"] > EXP_CLEAR_WAIT_S: return self._end(i, pl, now, f"own men near the target ({near})", cool=10.0)
                ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            pl["hold_t"] = None
            if not self.items.select(i, pl["ix"], now): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            dx, dz = v["x"] - b["x"], v["z"] - b["z"]; raw = -self.fm.PITCH_SIGN * SATCHEL_AIM_DEG / self.fm.GUN_PITCH_K
            ctx.send(f"aim {i} {dx:.3f} {dz:.3f} {raw:.3f} {CTL_MS}")
            hd = b.get("ghd") if b.get("ghd") is not None else b["hd"]; err = abs(((math.degrees(math.atan2(dx, dz)) - hd) + 180) % 360 - 180)
            if now < pl["next"] or err > 10.0: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            if now - pl["tt"] > 12.0: return self._run(i, b, pl, now, "could not throw again") if pl["thrown"] else self._end(i, pl, now, "could not throw")
            tl = (ctx.__dict__.get("throw_ok") or {}).get(i)
            r = self.press(i, pl, now, "vexp_timed", (v["x"], v["y"], v["z"]))
            if r is None or r == "fired":
                if r is None: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
                return
            if r == "failed":
                return self._run(i, b, pl, now, "next charge never left the hand") if pl["thrown"] else self._end(i, pl, now, f"{pl['item']} never left the hand", cool=10.0)
            t_l = min(now, tl[0]) if tl else now   # the round recorder's receipt time (<= POLL 0.25 s after the launch)
            ux, uz = v["x"] - r[0], v["z"] - r[2]; nn = math.hypot(ux, uz) or 1.0; ux, uz = ux / nn, uz / nn
            land = (r[0] + ux * SATCHEL_LAND_M, r[2] + uz * SATCHEL_LAND_M)
            pl["thrown"] += 1; pl["packs"].append(land); pl.setdefault("pids", []).append("0x%08X" % r[3])
            if pl["thrown"] == 1: pl["t_l0"] = t_l; pl["run_by"] = t_l + pl["fuse"] - pl["esc_s"]
            pl["tb"] = max(pl.get("tb", 0.0), t_l + pl["fuse"])
            sol = b.get("sol"); itemuse.charge_book(ctx, i, sol, pl["item"]); ctx.inc("vexp_timed_thrown")
            dg = self._dodge()
            if dg is not None:
                try: dg.add_charge(land, t_l, t_l + pl["fuse"], r[3], self._pid(i), self.team(i), ux, uz, rad + 1.0, rad + EXP_SAFE_EXTRA_M, keep=i); ctx.inc("vexp_timed_dodge")
                except Exception: ctx.inc("vexp_timed_dodge_exc")
            self.__dict__.setdefault("tchecks", []).append(dict(i=i, root=v["root"], vname=v["name"], hp0=v.get("hp"), t0=t_l, due=t_l + pl["fuse"] + TIMED_CHECK_PAD_S,
                                                                land=land, rad=rad, item=pl["item"], cls=pl["cls"], fuse=pl["fuse"], n=pl["thrown"]))
            inf = self._iu().item_info(pl["item"]) or {}; left = self.charge_left(i, sol, pl["item"], inf)
            ctx.log(f"VEXP bot{i} {pl['item']} ({pl['cls']}, fuse {pl['fuse']:g} s) #{pl['thrown']} launched at ({r[0]:.1f},{r[1]:.1f},{r[2]:.1f}) proj {r[3]:#x}, ~lands "
                    f"({land[0]:.1f},{land[1]:.1f}); {v['name']} {d:.1f} m, hp {v['hp']}; {left} left")
            pl["next"] = now + pl["fd"] + 0.3
            if pl["thrown"] >= pl["n"] or left <= 0: return self._run(i, b, pl, now, f"{pl['thrown']} charge(s) out")
            return
        if ph == "run":
            cx, cz = pl["c"]; safe = rad + EXP_SAFE_EXTRA_M; dt = math.hypot(b["x"] - cx, b["z"] - cz)
            if now >= pl["tb"] + TIMED_CHECK_PAD_S:
                self._tcheck(now); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
                return self._end(i, pl, now, f"done: {pl['thrown']} x {pl['item']}, {dt:.1f} m from the charges at the blast", cool=10.0)
            if dt >= safe or now - pl["tr"] > TIMED_RUN_MAX_S:
                if not pl.get("safe_t"):
                    pl["safe_t"] = now; ctx.inc("vexp_timed_run_safe" if dt >= safe else "vexp_timed_run_short")
                    ctx.log(f"VEXP bot{i} {dt:.1f} m from its {pl['item']} after {now - pl['tr']:.1f} s (safe {safe:g} m), blast in {pl['tb'] - now:.1f} s")
                ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
            rt = pl.get("route") or []
            while rt and math.hypot(rt[0][0] - b["x"], rt[0][1] - b["z"]) < WALK_WP_M: rt.pop(0)
            if rt: pl["target"] = rt[0]; pl["wp2d_pts"] = rt[:6]; self.mover.step(i, b, pl, now); return
            dx, dz = b["x"] - cx, b["z"] - cz; L = max(EXP_RETREAT_M, safe + 2.0)
            for turn in (0.0, 45.0, -45.0, 90.0, -90.0):   # the trail ran out short of the safe distance: away from the charges (as the ExpPack retreat)
                a = math.atan2(dx, dz) + math.radians(turn); goal = (round(cx + math.sin(a) * L, 1), round(cz + math.cos(a) * L, 1))
                if self.walk(i, b, pl, goal, now) != "nopath": return
            ctx.inc("vexp_timed_run_nopath"); return self._end(i, pl, now, "no retreat path - the dodge takes over", cool=10.0)
        return self._end(i, pl, now, f"unknown phase {ph}")
    def _run(self, i, b, pl, now, why):
        """s8t332: charges out -> phase 'run' back along the approach trail (breach.escape_route) to radius + EXP_SAFE_EXTRA_M of the charges"""
        ctx = self.ctx; ctx.send(f"aim {i} 0 0 0 0")
        if pl.get("crouch_on"): ctx.set_pose(i, "stand"); pl["crouch_on"] = False
        if not pl["thrown"]: return self._end(i, pl, now, why, cool=10.0)
        from .breach import escape_route
        cx = sum(p[0] for p in pl["packs"]) / len(pl["packs"]); cz = sum(p[1] for p in pl["packs"]) / len(pl["packs"]); safe = pl["rad"] + EXP_SAFE_EXTRA_M
        pl["route"] = escape_route(pl.get("crumbs") or [], b["x"], b["z"], cx, cz, safe)
        pl["ph"] = "run"; pl["tr"] = now; pl["c"] = (cx, cz); pl["path"] = None; pl["goal"] = None; ctx.inc("vexp_timed_run")
        ctx.log(f"VEXP bot{i} runs from its {pl['item']} ({why}): {len(pl['route'])} trail points back to {safe:g} m"
                + (f", trail end {math.hypot(pl['route'][-1][0] - cx, pl['route'][-1][1] - cz):.1f} m from the charges" if pl["route"] else " - no trail, straight away")
                + f"; blast in {pl['tb'] - now:.1f} s")
    def step_mine(self, i, b, pl, now):
        ctx = self.ctx; t = self.team(i); it = self.veh.item("Landmine") or {}
        if now - pl["t0"] > 60.0: return self._end(i, pl, now, "time limit", cool=MINE_COOL_S)
        if pl.get("amb"):   # v59z62g ambush: the vehicle gone / past the spot / off its line -> done
            av = self.veh.v.get(pl["amb"]); x0, z0, fx, fz, al = pl["amb_line"]
            if av is None or not self.veh.alive(av): return self._end(i, pl, now, "ambush target gone", cool=5.0)
            a_ = (av["x"] - x0) * fx + (av["z"] - z0) * fz; l_ = abs((av["x"] - x0) * fz - (av["z"] - z0) * fx)
            if a_ > al + 3.0 or l_ > 10.0 or now - pl["t0"] > 25.0: return self._end(i, pl, now, "ambush over (vehicle past / turned)", cool=5.0)
        spot = (pl["spot"][0] + pl["dirv"][1] * MINE_SIDE_M * pl["side"], pl["spot"][1] - pl["dirv"][0] * MINE_SIDE_M * pl["side"])
        if pl["ph"] == "walk":
            r = self.walk(i, b, pl, (round(spot[0], 1), round(spot[1], 1)), now)
            if r == "nopath": return self._end(i, pl, now, "nopath", cool=MINE_COOL_S)
            if r == "arrived": pl["ph"] = "place"; pl["tp"] = now; pl["next"] = now
            return
        ix = self.idx(i, "Landmine")
        if ix is None: return self._end(i, pl, now, "no mines left", cool=MINE_COOL_S)
        if not self.items.select(i, ix, now): ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        dx, dz = pl["dirv"]; raw = -self.fm.PITCH_SIGN * (-45.0) / self.fm.GUN_PITCH_K   # [D] 45 deg down along the route
        ctx.send(f"aim {i} {dx:.3f} {dz:.3f} {raw:.3f} {CTL_MS}")
        if now < pl["next"]: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        if now - pl["tp"] > 10.0: return self._end(i, pl, now, "could not place", cool=MINE_COOL_S)
        r = self.press(i, pl, now, "mine", (b["x"] + dx, b["y"] - 1.0, b["z"] + dz))
        if r is None: ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return
        if r == "fired": return
        if r == "failed": return self._end(i, pl, now, "mine never left the hand", cool=MINE_COOL_S)
        m = (r[0] + dx * 1.0, r[2] + dz * 1.0, now, i)   # [U] lands ~1 m ahead of the launch point (3 m/s, 45 deg down); MINEPROBE reads the real spot
        self.mines.setdefault(t, []).append(m); k = (i, b.get("sol")); self.mines_used[k] = self.mines_used.get(k, 0) + 1; pl["nl"] += 1; ctx.inc("mines_laid")
        ctx.log(f"MINE bot{i} laid #{pl['nl']} at ~({m[0]:.1f},{m[1]:.1f}) team{t} mines {len(self.mines[t])}")
        pl["next"] = now + (it.get("fire_delay") or 0.4) + 0.4
        if pl["nl"] >= MINE_PER_TASK: ctx.send(f"aim {i} 0 0 0 0"); return self._end(i, pl, now, f"laid {pl['nl']}", cool=MINE_COOL_S)
        pl["side"] = 1 if pl["side"] == 0 else -pl["side"]; pl["ph"] = "walk"; pl["path"] = None; pl["sel_t"] = None; ctx.send(f"aim {i} 0 0 0 0")
    def step_disarm(self, i, b, pl, now):
        ctx = self.ctx; m = self.veh.mines.get(pl["obj"]); t = self.team(i)
        if m is None:
            if pl["ph"] == "work": ctx.inc("disarm_done_own" if pl.get("own") else "disarm_done"); ctx.set_pose(i, "stand"); return self._end(i, pl, now, f"disarmed (object gone from the game list after {now - pl['tw']:.1f} s of work)", cool=2.0)
            return self._end(i, pl, now, "target gone")
        if now - pl["t0"] > pl.get("tmax", DISARM_MAX_S): ctx.set_pose(i, "stand"); return self._end(i, pl, now, "time limit")
        d = math.hypot(m["x"] - b["x"], m["z"] - b["z"])
        if pl.get("ask") and pl["ph"] == "walk" and not pl.get("only") and pl["obj"] not in self._asked(t, now): return self._end(i, pl, now, "nobody asks for it any more", cool=2.0)   # s8t432 MINEWAY
        if pl.get("own") and not pl.get("ask") and self.blocking(m, t, b) is None:   # v52c: the purpose is gone (vehicle turned away / passed / left / got there first)
            if pl["ph"] != "walk": ctx.set_pose(i, "stand")
            return self._end(i, pl, now, "own mine no longer in a friendly vehicle's way")
        if pl["ph"] == "walk":
            r = self.walk(i, b, pl, (round(m["x"], 1), round(m["z"], 1)), now, max_exp=OBJDEMO_EXP, coarse=True) if pl.get("ask") and not pl.get("direct") else self.walk(i, b, pl, (round(m["x"], 1), round(m["z"], 1)), now)   # s8t432: long walks (as OBJDEMO)
            if r == "nopath": return self._end(i, pl, now, "nopath")
            if r == "arrived" and pl.get("ask") and d > ASK_ARRIVE_M:   # the coarse route ends at the nearest open cell: the last metres straight
                if now - pl.setdefault("far_t", now) > 4.0: return self._end(i, pl, now, f"nopath for the last {d:.0f} m")
                pl["direct"] = True; pl["path"] = None; pl["goal"] = None; return
            if r == "arrived" or d <= WALK_NEAR_M: pl["ph"] = "crouch"; pl["tc"] = now; ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
            return
        # the game disarms the NEAREST disarmable object in reach (no team check): an own mine / pack closer than the target -> stop
        own = [o for o, x in self.veh.mines.items() if o != pl["obj"] and x["team"] == t and math.hypot(x["x"] - b["x"], x["z"] - b["z"]) <= d + 0.5]
        if pl.get("ask"):   # s8t432 MINEWAY: own mines beside the asked one may go first (the game takes the nearest); an own pack may not
            nr_ = sum(1 for o in own if self.veh.mines[o]["kind"] == 1); own = [o for o in own if self.veh.mines[o]["kind"] != 1]
            if nr_ != pl.get("nr", nr_) and pl["ph"] == "work": pl["tw"] = now; ctx.inc("disarm_beside")
            pl["nr"] = nr_
        if own: ctx.set_pose(i, "stand"); return self._end(i, pl, now, f"another own mine/pack as close ({own[0]})")
        ix = self.idx(i, "RepairPack")
        if ix is None: return self._end(i, pl, now, "no RepairPack")
        if pl["ph"] == "crouch":
            ctx.set_pose(i, "crouch"); ctx.posed.add(i); sel = self.items.select(i, ix, now); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0")
            if b.get("pose") == 1 and sel: pl["ph"] = "work"; pl["tw"] = now; ctx.inc("disarm_crouched"); ctx.log(f"DISARM bot{i} crouched {d:.1f} m from {pl['obj']} after {now - pl['tc']:.1f} s"); return
            if now - pl["tc"] > DISARM_CROUCH_S: ctx.set_pose(i, "stand"); return self._end(i, pl, now, f"not crouched / no wrench (pose {b.get('pose')}, sel {sel})")
            return
        if b.get("pose") != 1: ctx.set_pose(i, "crouch"); ctx.send(f"ctl {i} 0 0 {CTL_MS} 0 0"); return   # never Fire standing here (= repair)
        if now - pl["tw"] > DISARM_WORK_S: ctx.set_pose(i, "stand"); return self._end(i, pl, now, f"no effect after {DISARM_WORK_S:.0f} s ({d:.1f} m)")
        ctx.send(f"ctl {i} 0 0 {CTL_MS} 1 0"); ctx.inc("disarm_fire_ticks")
